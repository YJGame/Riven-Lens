"""Manual Warframe.market Price Lookup & Watchlist Tab (`🔍 市场查价`) for `RivenControlPanel`.

Strict Design Guarantees:
  - Zero authentication / zero tokens: uses ONLY public read-only Warframe.market endpoints
    via shared `WM_MARKET_CACHE` & `WM_VOLUME_CACHE` under `WM_GLOBAL_RATE_LIMITER`.
  - Background QThread workers with generation guards, 429 stale-cache fallback, and safe
    `shutdown()` lifecycle retention (never blocks UI thread).
  - Smart bilingual `/w` whisper matching both app UI language and seller `user.locale`.
  - Persistent favorites, target price alerts, price deltas, and search history stored
    The unified watchlist is persisted via `WishlistStore` (`get_data_dir() / "wishlist.json"`).
"""

from __future__ import annotations

import threading
from typing import Dict, List, Optional, Tuple

from PyQt6.QtCore import QStringListModel, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QWheelEvent
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.data_updater import HotDataManager
from src.icon_manager import IconManager, infer_item_category_key
from src.wishlist_store import (
    VALID_ORDER_DISPLAY_LIMITS,
    WishlistItem,
    WishlistStore,
    evaluate_target_price_hit,
)
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    clamp_overlay_font_size,
    load_user_settings,
    resolve_theme_colors,
    save_user_settings,
    scale_ui_font_px,
)
from src.trade_helper import (
    LOCAL_ITEM_DICT,
    WM_ITEM_WEB_URL,
    WM_MARKET_CACHE,
    WM_VOLUME_CACHE,
    LocalItemDictionary,
    WMItemEntry,
    WMItemVolumeCache,
    WMMarketPriceCache,
    WMPublicItemOrder,
    build_wm_whisper_message,
    compute_market_top10_from_orders,
    filter_top_ingame_orders,
    find_prime_related_items,
    format_wm_locale_badge,
    is_wm_locale_matching_app_lang,
)

_ORPHAN_WORKERS: List[QThread] = []


def _retain_orphan_worker(worker: QThread) -> None:
    """Keep a still-running QThread alive until finished so Qt never aborts on GC."""
    if worker in _ORPHAN_WORKERS:
        return
    _ORPHAN_WORKERS.append(worker)

    def _release(w: QThread = worker) -> None:
        if w in _ORPHAN_WORKERS:
            _ORPHAN_WORKERS.remove(w)
        try:
            w.deleteLater()
        except RuntimeError:
            pass

    try:
        worker.finished.connect(_release)
    except Exception:
        pass
    if not worker.isRunning():
        _release()


def _is_zh(lang: str) -> bool:
    return lang in ("zh_CN", "zh_TW")


def _t(lang: str, zh: str, en: str) -> str:
    return zh if _is_zh(lang) else en


def _blend_hex(c1_hex: str, c2_hex: str, ratio: float) -> str:
    a = QColor(c1_hex)
    b = QColor(c2_hex)
    r = max(0, min(255, int(round(a.red() * (1.0 - ratio) + b.red() * ratio))))
    g = max(0, min(255, int(round(a.green() * (1.0 - ratio) + b.green() * ratio))))
    bl = max(0, min(255, int(round(a.blue() * (1.0 - ratio) + b.blue() * ratio))))
    return f"#{r:02X}{g:02X}{bl:02X}"


def _rgba_str(c_hex: str, alpha: float) -> str:
    c = QColor(c_hex)
    a = max(0, min(255, int(round(alpha * 255))))
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {a})"


def _contrast_text_hex(bg_hex: str) -> str:
    c = QColor(bg_hex)
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return "#0B0F19" if lum >= 150 else "#FFFFFF"


def _fmt_price(val: Optional[float | int]) -> str:
    if val is None:
        return "--"
    fv = float(val)
    if abs(fv - round(fv)) < 0.05:
        return f"{int(round(fv))}"
    return f"{fv:.1f}"


class _MarketItemQueryWorker(QThread):
    """Background worker fetching public WM orders and 48h closed stats for a single item."""

    query_finished = pyqtSignal(int, str, str, object, object, object, bool)
    # (generation, slug, status, orders_list, vol_48h_or_None, avg_48h_or_None, from_cache)

    def __init__(
        self,
        generation: int,
        slug: str,
        *,
        mod_rank: Optional[int],
        force_refresh: bool,
        market_cache: WMMarketPriceCache,
        volume_cache: WMItemVolumeCache,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._generation = int(generation)
        self._slug = str(slug or "").strip().lower()
        self._mod_rank = mod_rank
        self._force_refresh = bool(force_refresh)
        self._market_cache = market_cache
        self._volume_cache = volume_cache
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:  # noqa: N802
        if self._cancel_event.is_set():
            return
        status, orders, _wall_ts, from_cache = self._market_cache.fetch_slug_orders(
            self._slug,
            force_refresh=self._force_refresh,
            cancel_event=self._cancel_event,
        )
        if self._cancel_event.is_set():
            return
        vol_48h: Optional[int] = None
        avg_48h: Optional[float] = None
        if status == "ok":
            st_status, vol_48h, avg_48h, _st_cache = self._volume_cache.fetch_48h_stats(
                self._slug,
                mod_rank=self._mod_rank,
                force_refresh=self._force_refresh,
                cancel_event=self._cancel_event,
            )
            if st_status != "ok":
                cached = self._volume_cache.get_cached_48h_stats(
                    self._slug, mod_rank=self._mod_rank, allow_stale=True
                )
                if cached is not None:
                    vol_48h, avg_48h = cached
        if self._cancel_event.is_set():
            return
        self.query_finished.emit(
            self._generation,
            self._slug,
            status,
            orders,
            vol_48h,
            avg_48h,
            from_cache,
        )


class _WatchlistRefreshWorker(QThread):
    """Serial rate-limited background worker refreshing all favorited items."""

    item_refreshed = pyqtSignal(int, str, object, object, str, int, int)
    # (generation, slug, sell_best_or_None, buy_best_or_None, status, index_1based, total)
    all_finished = pyqtSignal(int, int, int)
    # (generation, ok_count, total)

    def __init__(
        self,
        generation: int,
        items: List[Tuple[str, Optional[int]]],
        *,
        market_cache: WMMarketPriceCache,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._generation = int(generation)
        self._items = list(items)
        self._market_cache = market_cache
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:  # noqa: N802
        total = len(self._items)
        ok_count = 0
        for idx, (slug, rank_filter) in enumerate(self._items, start=1):
            if self._cancel_event.is_set():
                return
            status, orders, wall_ts, from_cache = self._market_cache.fetch_slug_orders(
                slug,
                force_refresh=True,
                cancel_event=self._cancel_event,
            )
            if self._cancel_event.is_set():
                return
            sell_best: Optional[int] = None
            buy_best: Optional[int] = None
            if status == "ok":
                ok_count += 1
                s_sum = compute_market_top10_from_orders(
                    orders,
                    item_slug=slug,
                    order_type="sell",
                    mod_rank=rank_filter,
                    fetched_at=wall_ts,
                    from_cache=from_cache,
                )
                b_sum = compute_market_top10_from_orders(
                    orders,
                    item_slug=slug,
                    order_type="buy",
                    mod_rank=rank_filter,
                    fetched_at=wall_ts,
                    from_cache=from_cache,
                )
                sell_best = s_sum.best_price
                buy_best = b_sum.best_price
            self.item_refreshed.emit(
                self._generation,
                slug,
                sell_best,
                buy_best,
                status,
                idx,
                total,
            )
            if status == "rate_limited":
                break
        if not self._cancel_event.is_set():
            self.all_finished.emit(self._generation, ok_count, total)


class _TargetPriceDialog(QDialog):
    """Lightweight dialog to configure or clear a watchlist item's target alert price."""

    def __init__(
        self,
        item: WishlistItem,
        *,
        lang: str,
        theme_colors: Dict[str, str],
        font_px: int,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self._lang = lang
        has_target = bool(item.target_price and item.target_price > 0)
        init_dir = (item.target_direction or "buy_below") if has_target else ""
        self._result_direction = init_dir
        self._result_price = item.target_price if has_target else None

        zh_n = getattr(item, "name_zh", None) or getattr(item, "zh_name", "") or ""
        en_n = getattr(item, "name_en", None) or getattr(item, "en_name", "") or item.slug
        disp = zh_n if (_is_zh(lang) and zh_n) else en_n
        self.setWindowTitle(_t(lang, f"设置目标价 · {disp}", f"Target Price · {disp}"))
        self.setMinimumWidth(340)

        lay = QVBoxLayout(self)
        lay.setSpacing(10)
        lay.setContentsMargins(14, 14, 14, 14)

        lbl = QLabel(
            _t(
                lang,
                f"物品：{disp}（当前最低卖价：{_fmt_price(item.last_sell_price)}）",
                f"Item: {disp} (Lowest Sell: {_fmt_price(item.last_sell_price)})",
            )
        )
        lbl.setWordWrap(True)
        lay.addWidget(lbl)

        row = QHBoxLayout()
        row.setSpacing(8)
        self._cmb_dir = QComboBox()
        self._cmb_dir.addItem(_t(lang, "关闭目标价", "Disabled"), "")
        self._cmb_dir.addItem(_t(lang, "≤ 目标价（买入提醒）", "≤ Target (Buy Alert)"), "buy_below")
        self._cmb_dir.addItem(_t(lang, "≥ 目标价（卖出提醒）", "≥ Target (Sell Alert)"), "sell_above")
        idx = self._cmb_dir.findData(init_dir)
        if idx >= 0:
            self._cmb_dir.setCurrentIndex(idx)
        row.addWidget(self._cmb_dir, stretch=1)

        self._spin_price = QSpinBox()
        self._spin_price.setRange(1, 999999)
        default_p = item.target_price or item.last_sell_price or 50
        self._spin_price.setValue(max(1, int(default_p)))
        self._spin_price.setEnabled(bool(init_dir))
        row.addWidget(self._spin_price)
        lay.addLayout(row)

        self._cmb_dir.currentIndexChanged.connect(
            lambda _i: self._spin_price.setEnabled(bool(self._cmb_dir.currentData()))
        )

        btns = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        btns.accepted.connect(self._on_accept)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

        c_bg = theme_colors.get("bg", "#120C20")
        c_border = theme_colors.get("border", "#A876FF")
        c_accent = theme_colors.get("accent", "#FFD166")
        c_text = theme_colors.get("text", "#EFE4FF")
        fs = scale_ui_font_px(12, font_px, min_px=10, max_px=20)
        self.setStyleSheet(
            f"QDialog {{ background-color: {c_bg}; color: {c_text}; font-size: {fs}px; }}"
            f"QLabel {{ color: {c_text}; font-size: {fs}px; }}"
            f"QComboBox, QSpinBox {{ background-color: {_blend_hex(c_bg, c_text, 0.08)}; "
            f"color: {c_text}; border: 1px solid {_rgba_str(c_border, 0.55)}; "
            f"border-radius: 5px; padding: 4px 8px; font-size: {fs}px; }}"
            f"QPushButton {{ background-color: {_blend_hex(c_bg, c_border, 0.25)}; "
            f"color: {c_text}; border: 1px solid {_rgba_str(c_border, 0.6)}; "
            f"border-radius: 5px; padding: 5px 12px; font-size: {fs}px; }}"
            f"QPushButton:hover {{ border-color: {c_accent}; }}"
        )

    def _on_accept(self) -> None:
        self._result_direction = str(self._cmb_dir.currentData() or "")
        self._result_price = int(self._spin_price.value()) if self._result_direction else None
        self.accept()

    def get_result(self) -> Tuple[str, Optional[int]]:
        return self._result_direction, self._result_price


class _HorizontalWheelScrollArea(QScrollArea):
    """Single-row horizontal chip scroll area that maps vertical wheel scrolls horizontally."""

    def wheelEvent(self, event: QWheelEvent) -> None:  # type: ignore[override]
        hbar = self.horizontalScrollBar()
        if hbar is not None and hbar.maximum() > hbar.minimum():
            delta = event.angleDelta().x() or event.angleDelta().y()
            if delta:
                step = int(delta / 2) or (1 if delta > 0 else -1)
                hbar.setValue(hbar.value() - step)
                event.accept()
                return
        super().wheelEvent(event)


class MarketPriceTabWidget(QWidget):
    """Top-level `🔍 市场查价` tab with fuzzy search, watchlist, 48h stats, rank filter & smart whisper."""

    open_url_requested = pyqtSignal(str)
    target_price_alert_triggered = pyqtSignal(str, str, str)  # (title, detail, badge_text)

    _COL_PLAYER = 0
    _COL_PRICE = 1
    _COL_QTY = 2
    _COL_RANK = 3
    _COL_ACTION = 4

    def __init__(
        self,
        *,
        initial_lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        dictionary: Optional[LocalItemDictionary] = None,
        market_cache: Optional[WMMarketPriceCache] = None,
        volume_cache: Optional[WMItemVolumeCache] = None,
        wishlist_store: Optional[WishlistStore] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = str(initial_lang or "zh_CN")
        self._theme_colors = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._font_px = clamp_overlay_font_size(font_px)

        self._dict = dictionary if dictionary is not None else LOCAL_ITEM_DICT
        self._market_cache = market_cache if market_cache is not None else WM_MARKET_CACHE
        self._volume_cache = volume_cache if volume_cache is not None else WM_VOLUME_CACHE
        self._wishlist = wishlist_store if wishlist_store is not None else WishlistStore.instance()

        self._is_active = False
        self._query_generation = 0
        self._watchlist_generation = 0
        self._watchlist_expanded = False
        self._saved_splitter_sizes: List[int] = [220, 420]
        try:
            _persisted_sizes = load_user_settings().market_watchlist_splitter_sizes
            if isinstance(_persisted_sizes, list) and len(_persisted_sizes) == 2:
                self._saved_splitter_sizes = [int(_persisted_sizes[0]), int(_persisted_sizes[1])]
        except Exception:
            pass
        self._query_worker: Optional[_MarketItemQueryWorker] = None
        self._watchlist_worker: Optional[_WatchlistRefreshWorker] = None

        # Current item state
        self._current_entry: Optional[WMItemEntry] = None
        self._current_orders: List[WMPublicItemOrder] = []
        self._current_side: str = "sell"        # "sell" (WTS) | "buy" (WTB)
        self._current_rank_mode: str = "all"    # "all" | "zero" | "max"
        self._order_display_limit: int = self._wishlist.get_order_display_limit()
        self._current_max_rank: Optional[int] = None
        self._current_vol_48h: Optional[int] = None
        self._current_avg_48h: Optional[float] = None
        self._current_status_msg: str = ""

        # Session deduplication for target price alerts: (slug, direction, target_price)
        self._alerted_target_keys: set[Tuple[str, str, int]] = set()

        # Completer lookup index
        self._display_to_entry: Dict[str, WMItemEntry] = {}

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(self._clear_toast)

        self._splitter_save_timer = QTimer(self)
        self._splitter_save_timer.setSingleShot(True)
        self._splitter_save_timer.setInterval(300)
        self._splitter_save_timer.timeout.connect(self._persist_splitter_sizes)

        self._build_ui()
        self._load_completer_items()
        self._rebuild_history_chips()
        self._rebuild_watchlist_cards()
        self._retranslate()
        self._apply_theme()
        self._hot_mgr = HotDataManager.instance()
        self._hot_mgr.data_hot_reloaded.connect(self._on_data_hot_reloaded)

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # ==============================================================
        # 1. Top Search Bar + Recent 10 History Chips (Fixed vertical height)
        # ==============================================================
        self._search_frame = QFrame(self)
        self._search_frame.setObjectName("MarketTopCard")
        self._search_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        s_lay = QVBoxLayout(self._search_frame)
        s_lay.setContentsMargins(10, 8, 10, 8)
        s_lay.setSpacing(6)

        search_row = QHBoxLayout()
        search_row.setSpacing(6)
        self._inp_search = QLineEdit(self._search_frame)
        self._inp_search.setObjectName("MarketSearchInput")
        self._inp_search.setClearButtonEnabled(True)
        self._completer_model = QStringListModel(self)
        self._completer = QCompleter(self._completer_model, self)
        self._completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._completer.setMaxVisibleItems(12)
        self._completer.activated.connect(self._on_completer_activated)
        self._inp_search.setCompleter(self._completer)
        self._inp_search.returnPressed.connect(self._on_search_submitted)
        search_row.addWidget(self._inp_search, stretch=1)

        self._btn_search = QPushButton(self._search_frame)
        self._btn_search.setObjectName("MarketAccentBtn")
        self._btn_search.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_search.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_search.clicked.connect(self._on_search_submitted)
        search_row.addWidget(self._btn_search)
        s_lay.addLayout(search_row)

        # Compact search history strip
        self._history_row_widget = QWidget(self._search_frame)
        self._history_row_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        h_outer = QHBoxLayout(self._history_row_widget)
        h_outer.setContentsMargins(0, 0, 0, 0)
        h_outer.setSpacing(5)
        self._lbl_history_title = QLabel(self._history_row_widget)
        self._lbl_history_title.setObjectName("MarketSubtleLabel")
        h_outer.addWidget(self._lbl_history_title)

        self._history_scroll = _HorizontalWheelScrollArea(self._history_row_widget)
        self._history_scroll.setObjectName("MarketChipScroll")
        self._history_scroll.setWidgetResizable(True)
        self._history_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._history_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._history_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._history_scroll.setMinimumHeight(38)
        self._history_container = QWidget()
        self._history_chips_lay = QHBoxLayout(self._history_container)
        self._history_chips_lay.setContentsMargins(0, 2, 0, 2)
        self._history_chips_lay.setSpacing(5)
        self._history_chips_lay.addStretch(1)
        self._history_scroll.setWidget(self._history_container)
        h_outer.addWidget(self._history_scroll, stretch=1)
        s_lay.addWidget(self._history_row_widget)

        root.addWidget(self._search_frame)

        # ==============================================================
        # 2 & 3. Vertical QSplitter: Watchlist (Top) + Price Lookup Result (Bottom)
        # ==============================================================
        self._main_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self._main_splitter.setObjectName("MarketMainSplitter")
        self._main_splitter.setChildrenCollapsible(False)
        self._main_splitter.setHandleWidth(6)

        self._watchlist_frame = QFrame(self._main_splitter)
        self._watchlist_frame.setObjectName("MarketTopCard")
        self._watchlist_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        w_lay = QVBoxLayout(self._watchlist_frame)
        w_lay.setContentsMargins(10, 8, 10, 8)
        w_lay.setSpacing(6)

        self._watchlist_hdr_widget = QWidget(self._watchlist_frame)
        self._watchlist_hdr_widget.setObjectName("MarketTransparentRow")
        w_hdr = QHBoxLayout(self._watchlist_hdr_widget)
        w_hdr.setContentsMargins(0, 0, 0, 0)
        w_hdr.setSpacing(8)
        self._lbl_watchlist_title = QLabel(self._watchlist_hdr_widget)
        self._lbl_watchlist_title.setObjectName("MarketSectionTitle")
        w_hdr.addWidget(self._lbl_watchlist_title)

        self._lbl_watchlist_status = QLabel(self._watchlist_hdr_widget)
        self._lbl_watchlist_status.setObjectName("MarketSubtleLabel")
        w_hdr.addWidget(self._lbl_watchlist_status, stretch=1)

        self._btn_refresh_watchlist = QPushButton(self._watchlist_hdr_widget)
        self._btn_refresh_watchlist.setObjectName("MarketBtn")
        self._btn_refresh_watchlist.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_refresh_watchlist.clicked.connect(self._on_refresh_all_watchlist)
        w_hdr.addWidget(self._btn_refresh_watchlist)

        self._btn_toggle_watchlist = QPushButton(self._watchlist_hdr_widget)
        self._btn_toggle_watchlist.setObjectName("MarketBtn")
        self._btn_toggle_watchlist.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_toggle_watchlist.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_watchlist.clicked.connect(self._on_toggle_watchlist_expanded)
        w_hdr.addWidget(self._btn_toggle_watchlist)
        w_lay.addWidget(self._watchlist_hdr_widget)

        self._watchlist_scroll = QScrollArea(self._watchlist_frame)
        self._watchlist_scroll.setObjectName("MarketWatchlistScroll")
        self._watchlist_scroll.setWidgetResizable(True)
        self._watchlist_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._watchlist_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._watchlist_scroll.setMinimumHeight(56)
        self._watchlist_container = QWidget()
        self._watchlist_cards_lay = QVBoxLayout(self._watchlist_container)
        self._watchlist_cards_lay.setContentsMargins(0, 0, 2, 0)
        self._watchlist_cards_lay.setSpacing(4)
        self._watchlist_cards_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self._watchlist_scroll.setWidget(self._watchlist_container)
        w_lay.addWidget(self._watchlist_scroll, stretch=1)

        self._lbl_watchlist_empty = QLabel(self._watchlist_frame)
        self._lbl_watchlist_empty.setObjectName("MarketSubtleLabel")
        w_lay.addWidget(self._lbl_watchlist_empty)

        self._main_splitter.addWidget(self._watchlist_frame)

        # ==============================================================
        # 3. Current Price Lookup Result Section (Bottom pane of QSplitter)
        # ==============================================================
        self._result_frame = QFrame(self._main_splitter)
        self._result_frame.setObjectName("MarketResultCard")
        self._result_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._result_frame.setMinimumHeight(180)
        r_lay = QVBoxLayout(self._result_frame)
        r_lay.setContentsMargins(10, 10, 10, 10)
        r_lay.setSpacing(8)

        # 3a. Empty state placeholder (centered inside result_frame)
        self._empty_container = QWidget(self._result_frame)
        emp_lay = QVBoxLayout(self._empty_container)
        emp_lay.setContentsMargins(16, 20, 16, 20)
        emp_lay.addStretch(1)
        self._lbl_empty_hint = QLabel(self._empty_container)
        self._lbl_empty_hint.setObjectName("MarketEmptyHint")
        self._lbl_empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_empty_hint.setWordWrap(True)
        emp_lay.addWidget(self._lbl_empty_hint)
        emp_lay.addStretch(1)
        r_lay.addWidget(self._empty_container, stretch=1)

        # 3b. Active result container
        self._active_result_widget = QWidget(self._result_frame)
        ar_lay = QVBoxLayout(self._active_result_widget)
        ar_lay.setContentsMargins(0, 0, 0, 0)
        ar_lay.setSpacing(7)

        # Item title + actions
        title_row = QHBoxLayout()
        title_row.setSpacing(6)
        self._lbl_item_icon = IconManager.instance().create_clickable_icon(
            "resource",
            "",
            size=20,
            lang=self._lang,
            theme_colors=self._theme_colors,
            parent=self._active_result_widget,
        )
        title_row.addWidget(self._lbl_item_icon, 0, Qt.AlignmentFlag.AlignVCenter)

        self._lbl_item_title = QLabel(self._active_result_widget)
        self._lbl_item_title.setObjectName("MarketItemTitle")
        self._lbl_item_title.setWordWrap(False)
        title_row.addWidget(self._lbl_item_title, stretch=1)

        self._btn_toggle_fav = QPushButton(self._active_result_widget)
        self._btn_toggle_fav.setObjectName("MarketBtn")
        self._btn_toggle_fav.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_toggle_fav.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_fav.clicked.connect(self._on_toggle_current_favorite)
        self._btn_toggle_fav.hide()

        self._btn_wishlist = QPushButton("♡", self._active_result_widget)
        self._btn_wishlist.setObjectName("MarketBtn")
        self._btn_wishlist.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_wishlist.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_wishlist.clicked.connect(self._on_toggle_current_wishlist)
        title_row.addWidget(self._btn_wishlist)
        self._wishlist.wishlist_changed.connect(self._on_wishlist_changed)

        self._btn_refresh_item = QPushButton(self._active_result_widget)
        self._btn_refresh_item.setObjectName("MarketBtn")
        self._btn_refresh_item.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_refresh_item.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_refresh_item.clicked.connect(self._on_refresh_current_item)
        title_row.addWidget(self._btn_refresh_item)

        self._btn_open_wm = QPushButton(self._active_result_widget)
        self._btn_open_wm.setObjectName("MarketBtn")
        self._btn_open_wm.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_open_wm.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_open_wm.clicked.connect(self._on_open_current_wm)
        title_row.addWidget(self._btn_open_wm)
        ar_lay.addLayout(title_row)

        # 48h stats + lowest sell / highest buy summary bar
        metrics_row = QHBoxLayout()
        metrics_row.setSpacing(6)
        self._lbl_metric_sell = QLabel(self._active_result_widget)
        self._lbl_metric_sell.setObjectName("MarketMetricPill")
        self._lbl_metric_buy = QLabel(self._active_result_widget)
        self._lbl_metric_buy.setObjectName("MarketMetricPill")
        self._lbl_metric_avg48 = QLabel(self._active_result_widget)
        self._lbl_metric_avg48.setObjectName("MarketMetricPill")
        self._lbl_metric_vol48 = QLabel(self._active_result_widget)
        self._lbl_metric_vol48.setObjectName("MarketMetricPill")
        for pill in (
            self._lbl_metric_sell,
            self._lbl_metric_buy,
            self._lbl_metric_avg48,
            self._lbl_metric_vol48,
        ):
            pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            metrics_row.addWidget(pill, stretch=1)
        ar_lay.addLayout(metrics_row)

        # Controls row: WTS / WTB + Rank Filter (All / R0 / Max) + status toast
        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(6)
        self._btn_side_sell = QPushButton(self._active_result_widget)
        self._btn_side_sell.setObjectName("MarketSegBtn")
        self._btn_side_sell.setCheckable(True)
        self._btn_side_sell.setChecked(True)
        self._btn_side_sell.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_side_sell.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_side_sell.clicked.connect(lambda: self._set_side("sell"))
        ctrl_row.addWidget(self._btn_side_sell)

        self._btn_side_buy = QPushButton(self._active_result_widget)
        self._btn_side_buy.setObjectName("MarketSegBtn")
        self._btn_side_buy.setCheckable(True)
        self._btn_side_buy.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_side_buy.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_side_buy.clicked.connect(lambda: self._set_side("buy"))
        ctrl_row.addWidget(self._btn_side_buy)

        # Rank filter container (auto-hidden for unranked items)
        self._rank_filter_widget = QWidget(self._active_result_widget)
        rf_lay = QHBoxLayout(self._rank_filter_widget)
        rf_lay.setContentsMargins(8, 0, 0, 0)
        rf_lay.setSpacing(4)
        self._btn_rank_all = QPushButton(self._rank_filter_widget)
        self._btn_rank_zero = QPushButton(self._rank_filter_widget)
        self._btn_rank_max = QPushButton(self._rank_filter_widget)
        for btn, mode in (
            (self._btn_rank_all, "all"),
            (self._btn_rank_zero, "zero"),
            (self._btn_rank_max, "max"),
        ):
            btn.setObjectName("MarketRankBtn")
            btn.setCheckable(True)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, m=mode: self._set_rank_mode(m))
            rf_lay.addWidget(btn)
        self._btn_rank_all.setChecked(True)
        self._rank_filter_widget.setVisible(False)
        ctrl_row.addWidget(self._rank_filter_widget)

        # Order display count selector (10 / 20 / 30 / 50 / All)
        self._lbl_limit = QLabel(self._active_result_widget)
        self._lbl_limit.setObjectName("MarketSubtleLabel")
        ctrl_row.addWidget(self._lbl_limit)

        self._cmb_limit = QComboBox(self._active_result_widget)
        self._cmb_limit.setObjectName("MarketLimitCombo")
        self._cmb_limit.setCursor(Qt.CursorShape.PointingHandCursor)
        for lim in VALID_ORDER_DISPLAY_LIMITS:
            self._cmb_limit.addItem("", lim)
        lim_idx = self._cmb_limit.findData(self._order_display_limit)
        if lim_idx >= 0:
            self._cmb_limit.setCurrentIndex(lim_idx)
        self._cmb_limit.currentIndexChanged.connect(self._on_limit_changed)
        ctrl_row.addWidget(self._cmb_limit)

        self._lbl_query_status = QLabel(self._active_result_widget)
        self._lbl_query_status.setObjectName("MarketSubtleLabel")
        self._lbl_query_status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        ctrl_row.addWidget(self._lbl_query_status, stretch=1)
        ar_lay.addLayout(ctrl_row)

        # Top-10 ingame orders table
        self._table = QTableWidget(0, 5, self._active_result_widget)
        self._table.setObjectName("MarketOrdersTable")
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.verticalHeader().setDefaultSectionSize(34)
        self._table.setShowGrid(False)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._on_orders_table_context_menu)
        self._rendered_table_orders: List[WMOrder] = []
        hdr = self._table.horizontalHeader()
        hdr.setHighlightSections(False)
        hdr.setSectionResizeMode(self._COL_PLAYER, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(self._COL_PRICE, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(self._COL_QTY, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(self._COL_RANK, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(self._COL_ACTION, QHeaderView.ResizeMode.ResizeToContents)
        ar_lay.addWidget(self._table, stretch=1)

        # Prime Set <-> Parts quick switch bar (hidden for non-Prime items)
        self._prime_bar_widget = QWidget(self._active_result_widget)
        self._prime_bar_widget.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        pb_lay = QHBoxLayout(self._prime_bar_widget)
        pb_lay.setContentsMargins(0, 2, 0, 0)
        pb_lay.setSpacing(5)
        self._lbl_prime_title = QLabel(self._prime_bar_widget)
        self._lbl_prime_title.setObjectName("MarketSubtleLabel")
        pb_lay.addWidget(self._lbl_prime_title)

        self._prime_scroll = _HorizontalWheelScrollArea(self._prime_bar_widget)
        self._prime_scroll.setObjectName("MarketChipScroll")
        self._prime_scroll.setWidgetResizable(True)
        self._prime_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._prime_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._prime_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._prime_scroll.setMinimumHeight(38)
        self._prime_container = QWidget()
        self._prime_chips_lay = QHBoxLayout(self._prime_container)
        self._prime_chips_lay.setContentsMargins(0, 2, 0, 2)
        self._prime_chips_lay.setSpacing(5)
        self._prime_chips_lay.addStretch(1)
        self._prime_scroll.setWidget(self._prime_container)
        pb_lay.addWidget(self._prime_scroll, stretch=1)
        self._prime_bar_widget.setVisible(False)
        ar_lay.addWidget(self._prime_bar_widget)

        self._active_result_widget.setVisible(False)
        r_lay.addWidget(self._active_result_widget, stretch=1)

        self._main_splitter.addWidget(self._result_frame)
        self._main_splitter.setStretchFactor(0, 0)
        self._main_splitter.setStretchFactor(1, 1)
        handle = self._main_splitter.handle(1)
        if handle is not None:
            handle.setCursor(Qt.CursorShape.SplitVCursor)
        self._main_splitter.splitterMoved.connect(self._on_splitter_moved)

        root.addWidget(self._main_splitter, stretch=1)

    # ------------------------------------------------------------------
    # Completer & Search
    # ------------------------------------------------------------------
    def _load_completer_items(self) -> None:
        self._display_to_entry.clear()
        labels: List[str] = []
        is_zh = _is_zh(self._lang)
        for entry in self._dict.all_entries():
            if not entry.slug:
                continue
            if is_zh and entry.zh_name and entry.zh_name.lower() != entry.en_name.lower():
                disp = f"{entry.zh_name} · {entry.en_name}"
            else:
                disp = entry.en_name or entry.slug
            if disp not in self._display_to_entry:
                self._display_to_entry[disp] = entry
                labels.append(disp)
        labels.sort(key=lambda s: s.lower())
        self._completer_model.setStringList(labels)

    def _on_completer_activated(self, text: str) -> None:
        entry = self._display_to_entry.get(text)
        if entry is not None:
            self.query_item(entry, force_refresh=False)

    def _on_search_submitted(self) -> None:
        raw = self._inp_search.text().strip()
        if not raw:
            return
        entry = self._display_to_entry.get(raw)
        if entry is None:
            entry = self._dict.lookup_by_name(raw)
        if entry is None:
            hits = self._dict.search_items(raw, limit=1)
            if hits:
                entry = hits[0]
        if entry is None:
            self._show_toast(
                _t(self._lang, f"未在词库中找到「{raw}」", f"Item not found: '{raw}'")
            )
            return
        self.query_item(entry, force_refresh=False)

    # ------------------------------------------------------------------
    # Public Lifecycle & Theme/Language Sync
    # ------------------------------------------------------------------
    def activate_tab(self) -> None:
        self._is_active = True

    def deactivate_tab(self) -> None:
        self._is_active = False
        IconManager.instance().hide_preview()

    def shutdown(self) -> None:
        self._is_active = False
        self._query_generation += 1
        self._watchlist_generation += 1
        try:
            self._wishlist.wishlist_changed.disconnect(self._on_wishlist_changed)
        except (TypeError, RuntimeError):
            pass
        try:
            self._hot_mgr.data_hot_reloaded.disconnect(self._on_data_hot_reloaded)
        except (TypeError, RuntimeError):
            pass
        if self._toast_timer.isActive():
            self._toast_timer.stop()
        if self._splitter_save_timer.isActive():
            self._splitter_save_timer.stop()
        for attr in ("_query_worker", "_watchlist_worker"):
            worker = getattr(self, attr, None)
            if worker is not None:
                setattr(self, attr, None)
                try:
                    worker.cancel()
                except Exception:
                    pass
                try:
                    if worker.isRunning():
                        worker.wait(500)
                except RuntimeError:
                    pass
                try:
                    if worker.isRunning():
                        _retain_orphan_worker(worker)
                    else:
                        worker.deleteLater()
                except RuntimeError:
                    pass

    def set_language(self, lang: str) -> None:
        self._lang = str(lang or "zh_CN")
        self._retranslate()
        self._load_completer_items()
        self._rebuild_history_chips()
        self._rebuild_watchlist_cards()
        if self._current_entry is not None:
            self._render_current_result()
        elif hasattr(self, "_lbl_item_icon"):
            self._lbl_item_icon.update_item(
                category_key="resource",
                item_name="",
                lang=self._lang,
                theme_colors=self._theme_colors,
            )

    def set_font_size(self, font_px: int) -> None:
        self._font_px = clamp_overlay_font_size(font_px)
        self._apply_theme()

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        if isinstance(colors, dict) and colors:
            self._theme_colors = dict(colors)
            self._apply_theme()

    # ------------------------------------------------------------------
    # Query Execution
    # ------------------------------------------------------------------
    def query_slug(self, slug: str, *, force_refresh: bool = False) -> bool:
        """Look up `slug` in the local WM item index and trigger a market price query."""
        target = str(slug or "").strip().lower()
        if not target:
            return False
        entry = self._dict.lookup_by_slug(target)
        if entry is not None:
            self.query_item(entry, force_refresh=force_refresh)
            return True
        return False

    def query_item(
        self,
        entry: WMItemEntry,
        *,
        force_refresh: bool = False,
        rank_filter: Optional[int] = None,
    ) -> None:
        """Start background WM price + 48h stats query for `entry`."""
        self._current_entry = entry
        self._current_max_rank = entry.max_rank
        if rank_filter is not None and entry.max_rank is not None:
            if rank_filter == 0:
                self._current_rank_mode = "zero"
            elif rank_filter >= entry.max_rank:
                self._current_rank_mode = "max"
            else:
                self._current_rank_mode = "all"
        else:
            self._current_rank_mode = "all"

        self._wishlist.add_history(entry.slug, entry.en_name, entry.zh_name, entry.max_rank)
        self._rebuild_history_chips()

        self._empty_container.setVisible(False)
        self._active_result_widget.setVisible(True)
        self._current_status_msg = _t(self._lang, "正在查询 WM 实时行情...", "Fetching live WM orders...")
        self._current_orders = []
        self._current_vol_48h = None
        self._current_avg_48h = None
        self._sync_rank_buttons()
        self._render_current_result()

        # Cancel any prior single-item query worker
        self._query_generation += 1
        gen = self._query_generation
        old = self._query_worker
        if old is not None:
            self._query_worker = None
            try:
                old.cancel()
            except Exception:
                pass
            if old.isRunning():
                _retain_orphan_worker(old)
            else:
                try:
                    old.deleteLater()
                except RuntimeError:
                    pass

        worker = _MarketItemQueryWorker(
            gen,
            entry.slug,
            mod_rank=self._effective_rank_filter(),
            force_refresh=force_refresh,
            market_cache=self._market_cache,
            volume_cache=self._volume_cache,
            parent=None,
        )
        self._btn_search.setEnabled(False)
        self._btn_refresh_item.setEnabled(False)
        worker.query_finished.connect(self._on_query_finished)
        self._query_worker = worker
        worker.start()

    def _effective_rank_filter(self) -> Optional[int]:
        if self._current_max_rank is None or self._current_max_rank <= 0:
            return None
        if self._current_rank_mode == "zero":
            return 0
        if self._current_rank_mode == "max":
            return int(self._current_max_rank)
        return None

    def _on_query_finished(
        self,
        generation: int,
        slug: str,
        status: str,
        orders: object,
        vol_48h: object,
        avg_48h: object,
        from_cache: bool,
    ) -> None:
        if generation != self._query_generation:
            return
        self._btn_search.setEnabled(True)
        self._btn_refresh_item.setEnabled(True)
        if self._current_entry is None or self._current_entry.slug != slug:
            return

        if status == "ok" and isinstance(orders, list):
            self._current_orders = orders
            # Infer max_rank from orders if dictionary lacked max_rank
            if self._current_max_rank is None:
                ranks = [o.mod_rank for o in orders if o.mod_rank is not None]
                if ranks and max(ranks) > 0:
                    self._current_max_rank = max(ranks)
            self._current_vol_48h = vol_48h if isinstance(vol_48h, int) else None
            self._current_avg_48h = float(avg_48h) if isinstance(avg_48h, (int, float)) else None
            self._current_status_msg = (
                _t(self._lang, "来自缓存", "Cached")
                if from_cache
                else _t(self._lang, "已更新", "Updated")
            )

            # If this item is tracked in WishlistStore, sync its latest price & check target hit
            wl_item = self._wishlist.find_item(slug=slug)
            if wl_item is not None:
                rf = wl_item.rank_filter if wl_item.rank_filter is not None else self._effective_rank_filter()
                s_sum = compute_market_top10_from_orders(
                    orders, item_slug=slug, order_type="sell", mod_rank=rf
                )
                b_sum = compute_market_top10_from_orders(
                    orders, item_slug=slug, order_type="buy", mod_rank=rf
                )
                updated_wl, hit = self._wishlist.record_market_price_update(
                    slug, s_sum.best_price, b_sum.best_price
                )
                if hit and updated_wl is not None:
                    self._maybe_emit_target_alert(updated_wl)
        elif status == "rate_limited":
            self._current_status_msg = _t(
                self._lang, "WM 接口限流中，请稍后再试", "WM rate-limited, try again shortly"
            )
        else:
            self._current_status_msg = _t(
                self._lang, "网络异常或未找到挂单", "Network error or no orders found"
            )

        self._sync_rank_buttons()
        self._render_current_result()

    # ------------------------------------------------------------------
    # Side / Rank / Prime Switchers
    # ------------------------------------------------------------------
    def _set_side(self, side: str) -> None:
        self._current_side = "buy" if side == "buy" else "sell"
        self._btn_side_sell.setChecked(self._current_side == "sell")
        self._btn_side_buy.setChecked(self._current_side == "buy")
        if self._current_entry is not None:
            self._render_orders_table()

    def _set_rank_mode(self, mode: str) -> None:
        if mode not in ("all", "zero", "max"):
            mode = "all"
        self._current_rank_mode = mode
        self._sync_rank_buttons()
        if self._current_entry is None:
            return
        # Update 48h stats from local cache for the newly selected rank
        rf = self._effective_rank_filter()
        cached_stats = self._volume_cache.get_cached_48h_stats(
            self._current_entry.slug, mod_rank=rf, allow_stale=True
        )
        if cached_stats is not None:
            self._current_vol_48h, self._current_avg_48h = cached_stats
        elif rf is not None and self._volume_cache.get_cached_48h_stats(
            self._current_entry.slug, mod_rank=None, allow_stale=True
        ) is not None:
            # Base 48h statistics were fetched, so missing rank entry means 0 closed trades in 48h.
            self._current_vol_48h = 0
            self._current_avg_48h = None
        self._render_current_result()

    def _sync_rank_buttons(self) -> None:
        has_rank = self._current_max_rank is not None and self._current_max_rank > 0
        self._rank_filter_widget.setVisible(has_rank)
        if has_rank:
            self._btn_rank_all.setText(_t(self._lang, "全部", "All"))
            self._btn_rank_zero.setText(_t(self._lang, "0级", "R0"))
            self._btn_rank_max.setText(
                _t(self._lang, f"满级 (R{self._current_max_rank})", f"Max (R{self._current_max_rank})")
            )
            self._btn_rank_all.setChecked(self._current_rank_mode == "all")
            self._btn_rank_zero.setChecked(self._current_rank_mode == "zero")
            self._btn_rank_max.setChecked(self._current_rank_mode == "max")

    def _on_refresh_current_item(self) -> None:
        if self._current_entry is not None:
            self.query_item(
                self._current_entry,
                force_refresh=True,
                rank_filter=self._effective_rank_filter(),
            )

    def _on_open_current_wm(self) -> None:
        if self._current_entry is not None:
            self.open_url_requested.emit(WM_ITEM_WEB_URL.format(slug=self._current_entry.slug))

    def _on_toggle_current_favorite(self) -> None:
        self._on_toggle_current_wishlist()

    # ------------------------------------------------------------------
    # Rendering Current Result
    # ------------------------------------------------------------------
    def _on_wishlist_changed(self) -> None:
        self._update_fav_button_label()
        self._rebuild_watchlist_cards()

    def _on_data_hot_reloaded(self, updated_modules: list) -> None:
        mods_set = {str(m).lower() for m in (updated_modules or [])}
        if "market" in mods_set:
            self._dict.reload()
            self._load_completer_items()

    def _on_toggle_current_wishlist(self) -> None:
        if self._current_entry is None:
            return
        e = self._current_entry
        wl = self._wishlist
        existing = wl.find_item(slug=e.slug)
        if existing is not None:
            wl.remove_item(existing.id)
        else:
            rf = self._effective_rank_filter()
            s_sum = compute_market_top10_from_orders(
                self._current_orders, item_slug=e.slug, order_type="sell", mod_rank=rf
            )
            b_sum = compute_market_top10_from_orders(
                self._current_orders, item_slug=e.slug, order_type="buy", mod_rank=rf
            )
            wl.add_market_item(
                e.slug,
                e.en_name,
                e.zh_name,
                last_sell_price=s_sum.best_price,
                last_buy_price=b_sum.best_price,
                max_rank=self._current_max_rank,
                rank_filter=rf,
                thumb_url=getattr(e, "thumb", ""),
                icon_category=getattr(e, "icon_category", ""),
            )
        self._update_fav_button_label()
        self._rebuild_watchlist_cards()

    def _update_fav_button_label(self) -> None:
        in_wl = self._current_entry is not None and (
            self._wishlist.find_item(slug=self._current_entry.slug) is not None
        )
        self._btn_toggle_fav.setText(_t(self._lang, "♥ 已追踪" if in_wl else "♡ 加入追踪", "♥ Tracking" if in_wl else "♡ Track"))
        if hasattr(self, "_btn_wishlist"):
            self._btn_wishlist.setText(
                _t(self._lang, "♥ 已追踪" if in_wl else "♡ 加入追踪", "♥ Tracking" if in_wl else "♡ Track")
            )

    def _render_current_result(self) -> None:
        e = self._current_entry
        if e is None:
            self._empty_container.setVisible(True)
            self._active_result_widget.setVisible(False)
            return

        if _is_zh(self._lang) and e.zh_name and e.zh_name.lower() != e.en_name.lower():
            self._lbl_item_title.setText(f"{e.zh_name}  ({e.en_name})")
            disp_item = e.zh_name
        else:
            self._lbl_item_title.setText(e.en_name or e.slug)
            disp_item = e.en_name or e.slug
        self._lbl_item_icon.update_item(
            category_key=infer_item_category_key(
                slug=e.slug,
                en_name=e.en_name,
                zh_name=e.zh_name,
                max_rank=e.max_rank,
                icon_category=getattr(e, "icon_category", ""),
            ),
            item_name=disp_item,
            thumb_url=getattr(e, "thumb", ""),
            wiki_name=e.en_name,
            slug=e.slug,
            en_name=e.en_name,
            zh_name=e.zh_name,
            lang=self._lang,
            theme_colors=self._theme_colors,
        )
        self._update_fav_button_label()

        rf = self._effective_rank_filter()
        s_sum = compute_market_top10_from_orders(
            self._current_orders, item_slug=e.slug, order_type="sell", mod_rank=rf
        )
        b_sum = compute_market_top10_from_orders(
            self._current_orders, item_slug=e.slug, order_type="buy", mod_rank=rf
        )

        self._lbl_metric_sell.setText(
            _t(self._lang, f"在线最低卖: {_fmt_price(s_sum.best_price)}", f"Low Sell: {_fmt_price(s_sum.best_price)}")
        )
        self._lbl_metric_buy.setText(
            _t(self._lang, f"在线最高买: {_fmt_price(b_sum.best_price)}", f"High Buy: {_fmt_price(b_sum.best_price)}")
        )
        self._lbl_metric_avg48.setText(
            _t(self._lang, f"48h 均价: {_fmt_price(self._current_avg_48h)}", f"48h Avg: {_fmt_price(self._current_avg_48h)}")
        )
        vol_txt = (
            f"{self._current_vol_48h}" + _t(self._lang, " 件", "")
            if self._current_vol_48h is not None
            else "--"
        )
        self._lbl_metric_vol48.setText(
            _t(self._lang, f"48h 成交量: {vol_txt}", f"48h Vol: {vol_txt}")
        )
        self._lbl_query_status.setText(self._current_status_msg)

        self._render_orders_table()
        self._rebuild_prime_chips()

    def _on_limit_changed(self, _index: int) -> None:
        data = self._cmb_limit.currentData()
        if data is None:
            return
        self._order_display_limit = self._wishlist.set_order_display_limit(int(data))
        if self._current_entry is not None:
            self._render_orders_table()

    def _build_player_cell_widget(self, ign: str, locale: str) -> QWidget:
        box = QWidget(self._table)
        box.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        lay = QHBoxLayout(box)
        lay.setContentsMargins(6, 2, 6, 2)
        lay.setSpacing(6)

        badge = format_wm_locale_badge(locale)
        if badge:
            is_match = is_wm_locale_matching_app_lang(self._lang, locale)
            lbl_pill = QLabel(badge, box)
            lbl_pill.setObjectName("MarketLocalePillMatch" if is_match else "MarketLocalePillOther")
            lbl_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_pill.setFixedWidth(36)
            lay.addWidget(lbl_pill)
        else:
            lay.addSpacing(36)

        lbl_ign = QLabel(ign or "-", box)
        lbl_ign.setObjectName("MarketPlayerNameLbl")
        lay.addWidget(lbl_ign)

        lay.addStretch(1)
        box.setToolTip(f"{ign or '-'} ({locale or 'unknown'})")
        return box

    def _render_orders_table(self) -> None:
        self._table.clearContents()
        self._table.setRowCount(0)
        e = self._current_entry
        if e is None:
            return
        rf = self._effective_rank_filter()
        top_orders = filter_top_ingame_orders(
            self._current_orders,
            order_type=self._current_side,
            mod_rank=rf,
            top_n=self._order_display_limit,
        )
        self._table.setRowCount(len(top_orders))
        self._rendered_table_orders = list(top_orders)
        for row_idx, order in enumerate(top_orders):
            # Col 0: Player IGN + colored locale pill badge
            ign_text = order.user_ingame_name or "-"
            self._table.setCellWidget(
                row_idx,
                self._COL_PLAYER,
                self._build_player_cell_widget(ign_text, order.user_locale),
            )

            # Col 1: Price
            it_price = QTableWidgetItem(f"{order.platinum}")
            it_price.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._table.setItem(row_idx, self._COL_PRICE, it_price)

            # Col 2: Qty
            it_qty = QTableWidgetItem(f"×{order.quantity}")
            it_qty.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._table.setItem(row_idx, self._COL_QTY, it_qty)

            # Col 3: Rank
            rk_text = f"R{order.mod_rank}" if order.mod_rank is not None else "-"
            it_rank = QTableWidgetItem(rk_text)
            it_rank.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self._table.setItem(row_idx, self._COL_RANK, it_rank)

            # Col 4: Copy Whisper button
            btn_w = QPushButton(_t(self._lang, "💬 复制密语", "💬 Whisper"))
            btn_w.setObjectName("MarketWhisperBtn")
            btn_w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_w.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_w.clicked.connect(
                lambda _checked=False, o=order, item=e: self._copy_whisper_for_order(item, o)
            )
            self._table.setCellWidget(row_idx, self._COL_ACTION, btn_w)

    def _copy_whisper_for_order(self, entry: WMItemEntry, order: WMPublicItemOrder) -> None:
        msg = build_wm_whisper_message(
            player_ign=order.user_ingame_name,
            order_type=order.order_type,
            item_en=entry.en_name,
            item_zh=entry.zh_name,
            platinum=order.platinum,
            app_lang=self._lang,
            seller_locale=order.user_locale,
            mod_rank=order.mod_rank,
        )
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(msg)
        self._show_toast(_t(self._lang, f"✓ 已复制密语 ({order.user_ingame_name})", f"✓ Copied whisper ({order.user_ingame_name})"))

    def _copy_market_text(self, text: str) -> None:
        val = str(text or "").strip()
        if not val:
            return
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(val)
        self._show_toast(_t(self._lang, f"✓ 已复制：{val}", f"✓ Copied: {val}"))

    def _on_orders_table_context_menu(self, pos) -> None:
        from PyQt6.QtWidgets import QMenu
        from src.settings_manager import build_themed_menu_qss

        e = self._current_entry
        if e is None:
            return
        row_idx = self._table.rowAt(pos.y())
        order = (
            self._rendered_table_orders[row_idx]
            if 0 <= row_idx < len(self._rendered_table_orders)
            else None
        )
        menu = QMenu(self._table)
        menu.setStyleSheet(
            build_themed_menu_qss(
                self._theme_colors,
                scale_ui_font_px(12, self._font_px, min_px=10, max_px=20),
            )
        )
        if e.zh_name:
            act_zh = menu.addAction(_t(self._lang, f"📋 复制中文名：{e.zh_name}", f"📋 Copy ZH: {e.zh_name}"))
            act_zh.triggered.connect(lambda _c=False, t=e.zh_name: self._copy_market_text(t))
        if e.en_name:
            act_en = menu.addAction(_t(self._lang, f"📋 复制英文名：{e.en_name}", f"📋 Copy EN: {e.en_name}"))
            act_en.triggered.connect(lambda _c=False, t=e.en_name: self._copy_market_text(t))
        if order is not None:
            menu.addSeparator()
            act_w = menu.addAction(_t(self._lang, f"💬 复制密语 ({order.user_ingame_name})", f"💬 Copy Whisper ({order.user_ingame_name})"))
            act_w.triggered.connect(lambda _c=False, item=e, o=order: self._copy_whisper_for_order(item, o))
        menu.addSeparator()
        act_web = menu.addAction(_t(self._lang, "🌐 在浏览器打开 WM 页面", "🌐 Open on warframe.market"))
        act_web.triggered.connect(self._on_open_current_wm)
        menu.exec(self._table.viewport().mapToGlobal(pos))
        menu.deleteLater()

    def _on_watchlist_card_context_menu(self, card: QWidget, pos, fav) -> None:
        from PyQt6.QtWidgets import QMenu
        from src.settings_manager import build_themed_menu_qss

        menu = QMenu(card)
        menu.setStyleSheet(
            build_themed_menu_qss(
                self._theme_colors,
                scale_ui_font_px(12, self._font_px, min_px=10, max_px=20),
            )
        )
        if fav.name_zh:
            act_zh = menu.addAction(_t(self._lang, f"📋 复制中文名：{fav.name_zh}", f"📋 Copy ZH: {fav.name_zh}"))
            act_zh.triggered.connect(lambda _c=False, t=fav.name_zh: self._copy_market_text(t))
        if fav.name_en:
            act_en = menu.addAction(_t(self._lang, f"📋 复制英文名：{fav.name_en}", f"📋 Copy EN: {fav.name_en}"))
            act_en.triggered.connect(lambda _c=False, t=fav.name_en: self._copy_market_text(t))
        if fav.slug:
            menu.addSeparator()
            url = f"https://warframe.market/items/{fav.slug}"
            act_web = menu.addAction(_t(self._lang, "🌐 在浏览器打开 WM 页面", "🌐 Open on warframe.market"))
            act_web.triggered.connect(lambda _c=False, u=url: self.open_url_requested.emit(u))
        menu.addSeparator()
        act_rm = menu.addAction(_t(self._lang, "✕ 从盯盘移除", "✕ Remove from Watchlist"))
        act_rm.triggered.connect(lambda _c=False, fid=fav.id: self._wishlist.remove_item(fid))
        menu.exec(card.mapToGlobal(pos))
        menu.deleteLater()

    def _rebuild_prime_chips(self) -> None:
        while self._prime_chips_lay.count() > 0:
            item = self._prime_chips_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        if self._current_entry is None:
            self._prime_bar_widget.setVisible(False)
            return

        related = find_prime_related_items(self._current_entry, self._dict)
        if not related:
            self._prime_bar_widget.setVisible(False)
            return

        for zh_lbl, en_lbl, rel_entry in related:
            btn = QPushButton(zh_lbl if _is_zh(self._lang) else en_lbl)
            is_cur = rel_entry.slug == self._current_entry.slug
            btn.setObjectName("MarketPrimeChipActive" if is_cur else "MarketChipBtn")
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(
                lambda _checked=False, target=rel_entry: self.query_item(target, force_refresh=False)
            )
            self._prime_chips_lay.addWidget(btn)
        self._prime_chips_lay.addStretch(1)
        self._prime_bar_widget.setVisible(True)

    # ------------------------------------------------------------------
    # Search History & Watchlist Cards
    # ------------------------------------------------------------------
    def _rebuild_history_chips(self) -> None:
        while self._history_chips_lay.count() > 0:
            item = self._history_chips_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

        history = self._wishlist.get_history()
        self._history_row_widget.setVisible(bool(history))
        for h in history:
            label = h.zh_name if (_is_zh(self._lang) and h.zh_name) else h.en_name
            btn = QPushButton(label)
            btn.setObjectName("MarketChipBtn")
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(
                f"{h.zh_name} · {h.en_name}" if (_is_zh(self._lang) and h.zh_name) else h.en_name
            )
            btn.clicked.connect(
                lambda _checked=False, slug=h.slug, en=h.en_name, zh=h.zh_name, mr=h.max_rank: self._query_by_slug(
                    slug, en, zh, mr
                )
            )
            self._history_chips_lay.addWidget(btn)
        self._history_chips_lay.addStretch(1)

    def _query_by_slug(
        self,
        slug: str,
        en_name: str,
        zh_name: str,
        max_rank: Optional[int],
        *,
        rank_filter: Optional[int] = None,
    ) -> None:
        entry = self._dict.lookup_by_slug(slug) or WMItemEntry(
            item_id="",
            slug=slug,
            en_name=en_name,
            zh_name=zh_name,
            max_rank=max_rank,
        )
        self.query_item(entry, force_refresh=False, rank_filter=rank_filter)

    def _sync_watchlist_visibility(self, *, has_favs: Optional[bool] = None) -> None:
        if has_favs is None:
            has_favs = bool(self._wishlist.list_market_tracked_items())
        expanded = bool(self._watchlist_expanded)
        self._watchlist_scroll.setVisible(expanded and has_favs)
        self._lbl_watchlist_empty.setVisible(expanded and not has_favs)
        self._lbl_watchlist_status.setVisible(expanded)
        self._btn_refresh_watchlist.setVisible(expanded)
        self._btn_toggle_watchlist.setText(
            _t(self._lang, "▾ 收起", "▾ Hide") if expanded else _t(self._lang, "▸ 展开", "▸ Show")
        )
        handle = self._main_splitter.handle(1)
        if not expanded:
            hdr_h = max(36, self._watchlist_hdr_widget.sizeHint().height() + 16)
            self._watchlist_frame.setMinimumHeight(hdr_h)
            self._watchlist_frame.setMaximumHeight(hdr_h)
            self._main_splitter.setHandleWidth(2)
            if handle is not None:
                handle.setEnabled(False)
                handle.setCursor(Qt.CursorShape.ArrowCursor)
        else:
            min_h = 110 if has_favs else 76
            self._watchlist_frame.setMinimumHeight(min_h)
            self._watchlist_frame.setMaximumHeight(16777215)
            self._main_splitter.setHandleWidth(6)
            if handle is not None:
                handle.setEnabled(True)
                handle.setCursor(Qt.CursorShape.SplitVCursor)
            self._main_splitter.setSizes(list(self._saved_splitter_sizes))

    def _on_splitter_moved(self, _pos: int, _index: int) -> None:
        if not self._watchlist_expanded:
            return
        sizes = self._main_splitter.sizes()
        if len(sizes) == 2 and sizes[0] > 0 and sizes[1] > 0:
            self._saved_splitter_sizes = [int(sizes[0]), int(sizes[1])]
            self._splitter_save_timer.start()

    def _persist_splitter_sizes(self) -> None:
        try:
            settings = load_user_settings()
            settings.market_watchlist_splitter_sizes = list(self._saved_splitter_sizes)
            save_user_settings(settings)
        except Exception:
            pass

    def _on_toggle_watchlist_expanded(self) -> None:
        self._watchlist_expanded = not self._watchlist_expanded
        self._sync_watchlist_visibility()
        collapsed = not self._watchlist_expanded
        if getattr(self, "_habits_settings", None) is not None:
            self._habits_settings.market_watchlist_collapsed = collapsed
            try:
                from src.settings_manager import update_ui_habit_fields

                update_ui_habit_fields(market_watchlist_collapsed=collapsed)
            except Exception:
                pass

    def get_active_search_input(self) -> Optional[QLineEdit]:
        return getattr(self, "_inp_search", None)

    def apply_saved_habits(self, settings: Any) -> None:
        self._habits_settings = settings
        want_expanded = not bool(getattr(settings, "market_watchlist_collapsed", True))
        if want_expanded != self._watchlist_expanded:
            self._watchlist_expanded = want_expanded
            self._sync_watchlist_visibility()

    def _rebuild_watchlist_cards(self) -> None:
        self._watchlist_container.setUpdatesEnabled(False)
        try:
            while self._watchlist_cards_lay.count() > 0:
                item = self._watchlist_cards_lay.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()

            tracked = self._wishlist.list_market_tracked_items()
            self._lbl_watchlist_title.setText(
                _t(self._lang, f"⭐ 我的盯盘 ({len(tracked)})", f"⭐ Watchlist ({len(tracked)})")
            )
            self._btn_refresh_watchlist.setEnabled(bool(tracked))
            self._sync_watchlist_visibility(has_favs=bool(tracked))

            for fav in tracked:
                hit = fav.is_market_target_hit()
                card = QFrame(self._watchlist_container)
                card.setObjectName("MarketFavCardHit" if hit else "MarketFavCard")
                card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                card.customContextMenuRequested.connect(
                    lambda pos, c=card, f=fav: self._on_watchlist_card_context_menu(c, pos, f)
                )
                c_lay = QHBoxLayout(card)
                c_lay.setContentsMargins(8, 4, 6, 4)
                c_lay.setSpacing(6)

                disp = fav.name_zh if (_is_zh(self._lang) and fav.name_zh) else fav.name_en
                fav_ic = IconManager.instance().create_clickable_icon(
                    fav.effective_icon_category()
                    or infer_item_category_key(
                        slug=fav.slug,
                        en_name=fav.name_en,
                        zh_name=fav.name_zh,
                        max_rank=fav.max_rank,
                    ),
                    disp,
                    thumb_url=fav.thumb_url,
                    wiki_name=fav.wiki_name or fav.name_en,
                    slug=fav.slug,
                    en_name=fav.name_en,
                    zh_name=fav.name_zh,
                    size=20,
                    lang=self._lang,
                    theme_colors=self._theme_colors,
                    parent=card,
                )
                c_lay.addWidget(fav_ic, 0, Qt.AlignmentFlag.AlignVCenter)

                btn_disp = f"{disp} (R{fav.rank_filter})" if fav.rank_filter is not None else disp
                btn_open = QPushButton(btn_disp, card)
                btn_open.setObjectName("MarketFavNameBtn")
                btn_open.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
                btn_open.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_open.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_open.clicked.connect(
                    lambda _checked=False, f=fav: self._query_by_slug(
                        f.slug, f.name_en, f.name_zh, f.max_rank, rank_filter=f.rank_filter
                    )
                )
                c_lay.addWidget(btn_open, 1, Qt.AlignmentFlag.AlignVCenter)

                # Price + Delta badge
                price_str = _fmt_price(fav.last_sell_price)
                delta = fav.price_delta
                if delta is not None and delta != 0:
                    sign = "+" if delta > 0 else ""
                    delta_str = f" ({sign}{delta})"
                else:
                    delta_str = ""
                lbl_p = QLabel(f"{price_str}{delta_str}", card)
                lbl_p.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
                if delta is not None and delta < 0:
                    lbl_p.setObjectName("MarketDeltaDown")
                elif delta is not None and delta > 0:
                    lbl_p.setObjectName("MarketDeltaUp")
                else:
                    lbl_p.setObjectName("MarketPriceLabel")
                c_lay.addWidget(lbl_p, 0, Qt.AlignmentFlag.AlignVCenter)

                # Optional target badge
                if fav.target_price and fav.target_price > 0:
                    t_dir = fav.target_direction or "buy_below"
                    sym = "≤" if t_dir == "buy_below" else "≥"
                    lbl_t = QLabel(f"🎯 {sym}{fav.target_price}", card)
                    lbl_t.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
                    lbl_t.setObjectName("MarketTargetHitBadge" if hit else "MarketTargetBadge")
                    c_lay.addWidget(lbl_t, 0, Qt.AlignmentFlag.AlignVCenter)

                btn_target = QPushButton(_t(self._lang, "目标", "Target"), card)
                btn_target.setObjectName("MarketMiniBtn")
                btn_target.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                btn_target.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_target.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_target.clicked.connect(
                    lambda _checked=False, f=fav: self._on_edit_target_price(f)
                )
                c_lay.addWidget(btn_target, 0, Qt.AlignmentFlag.AlignVCenter)

                btn_del = QPushButton("✕", card)
                btn_del.setObjectName("MarketMiniBtn")
                btn_del.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                btn_del.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_del.setFixedWidth(26)
                btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_del.clicked.connect(
                    lambda _checked=False, item_id=fav.id: self._on_remove_favorite(item_id)
                )
                c_lay.addWidget(btn_del, 0, Qt.AlignmentFlag.AlignVCenter)

                self._watchlist_cards_lay.addWidget(card)
        finally:
            self._watchlist_container.setUpdatesEnabled(True)

    def _on_edit_target_price(self, fav: WishlistItem) -> None:
        dlg = _TargetPriceDialog(
            fav,
            lang=self._lang,
            theme_colors=self._theme_colors,
            font_px=self._font_px,
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            t_dir, t_price = dlg.get_result()
            self._wishlist.update_market_target(
                fav.id,
                t_price if t_dir else None,
                t_dir or "buy_below",
            )
            # Clear dedup key for this slug so a newly configured target can alert once
            self._alerted_target_keys = {k for k in self._alerted_target_keys if k[0] != fav.slug}

    def _on_remove_favorite(self, item_id_or_slug: str) -> None:
        if not self._wishlist.remove_item(item_id_or_slug):
            existing = self._wishlist.find_item(slug=item_id_or_slug)
            if existing is not None:
                self._wishlist.remove_item(existing.id)

    # ------------------------------------------------------------------
    # Watchlist Batch Refresh
    # ------------------------------------------------------------------
    def _on_refresh_all_watchlist(self) -> None:
        favs = self._wishlist.list_market_tracked_items()
        if not favs:
            return
        self._watchlist_generation += 1
        gen = self._watchlist_generation
        old = self._watchlist_worker
        if old is not None:
            self._watchlist_worker = None
            try:
                old.cancel()
            except Exception:
                pass
            if old.isRunning():
                _retain_orphan_worker(old)
            else:
                try:
                    old.deleteLater()
                except RuntimeError:
                    pass

        self._btn_refresh_watchlist.setEnabled(False)
        self._lbl_watchlist_status.setText(
            _t(self._lang, f"正在刷新 0/{len(favs)}...", f"Refreshing 0/{len(favs)}...")
        )
        pairs = [(f.slug, f.rank_filter) for f in favs]
        worker = _WatchlistRefreshWorker(
            gen,
            pairs,
            market_cache=self._market_cache,
            parent=None,
        )
        worker.item_refreshed.connect(self._on_watchlist_item_refreshed)
        worker.all_finished.connect(self._on_watchlist_refresh_finished)
        self._watchlist_worker = worker
        worker.start()

    def _on_watchlist_item_refreshed(
        self,
        generation: int,
        slug: str,
        sell_best: object,
        buy_best: object,
        status: str,
        idx: int,
        total: int,
    ) -> None:
        if generation != self._watchlist_generation:
            return
        if status == "ok":
            sp = sell_best if isinstance(sell_best, int) else None
            bp = buy_best if isinstance(buy_best, int) else None
            updated, hit = self._wishlist.record_market_price_update(slug, sp, bp)
            if hit and updated is not None:
                self._maybe_emit_target_alert(updated)
        self._lbl_watchlist_status.setText(
            _t(self._lang, f"正在刷新 {idx}/{total}...", f"Refreshing {idx}/{total}...")
        )

    def _on_watchlist_refresh_finished(self, generation: int, ok_count: int, total: int) -> None:
        if generation != self._watchlist_generation:
            return
        self._btn_refresh_watchlist.setEnabled(bool(self._wishlist.list_market_tracked_items()))
        self._lbl_watchlist_status.setText(
            _t(self._lang, f"已刷新 {ok_count}/{total}", f"Refreshed {ok_count}/{total}")
        )

    def _maybe_emit_target_alert(self, fav: WishlistItem) -> None:
        if not fav.target_price or fav.target_price <= 0:
            return
        t_dir = fav.target_direction or "buy_below"
        dedup_key = (fav.slug, t_dir, int(fav.target_price))
        if dedup_key in self._alerted_target_keys:
            return
        self._alerted_target_keys.add(dedup_key)
        zh_n = getattr(fav, "name_zh", None) or getattr(fav, "zh_name", "") or ""
        en_n = getattr(fav, "name_en", None) or getattr(fav, "en_name", "") or fav.slug
        disp = zh_n if (_is_zh(self._lang) and zh_n) else en_n
        sym = "≤" if t_dir == "buy_below" else "≥"
        action = (
            _t(self._lang, "买入目标价", "Buy Target")
            if t_dir == "buy_below"
            else _t(self._lang, "卖出目标价", "Sell Target")
        )
        title = _t(self._lang, f"🎯 {disp} 已达目标价", f"🎯 {disp} Hit Target Price")
        detail = _t(
            self._lang,
            f"当前最低卖价 {_fmt_price(fav.last_sell_price)}（目标 {sym}{fav.target_price} · {action}）",
            f"Current Low Sell {_fmt_price(fav.last_sell_price)} (Target {sym}{fav.target_price} · {action})",
        )
        badge = _t(self._lang, "市场盯盘提醒", "Market Watchlist")
        self.target_price_alert_triggered.emit(title, detail, badge)

    # ------------------------------------------------------------------
    # Toast, Retranslate & Theme
    # ------------------------------------------------------------------
    def _show_toast(self, text: str) -> None:
        self._lbl_query_status.setText(text)
        self._toast_timer.start(3500)

    def _clear_toast(self) -> None:
        if self._current_entry is not None:
            self._lbl_query_status.setText(self._current_status_msg)
        else:
            self._lbl_query_status.setText("")

    def _retranslate(self) -> None:
        self._inp_search.setPlaceholderText(
            _t(
                self._lang,
                "输入中/英文物品名查价（如：赋能充沛 / Wisp Prime 一套 / 膛线）...",
                "Search Warframe.market item (EN / ZH)...",
            )
        )
        self._btn_search.setText(_t(self._lang, "🔍 查询", "🔍 Search"))
        self._lbl_history_title.setText(_t(self._lang, "最近:", "Recent:"))
        self._btn_refresh_watchlist.setText(_t(self._lang, "🔄 刷新全部追踪", "🔄 Refresh All"))
        self._lbl_watchlist_empty.setText(
            _t(
                self._lang,
                "暂无追踪物品 — 查询任意物品后点击「♡ 加入追踪」即可同步至「我想要」并设置目标价。",
                "No tracked items yet — search an item and click '♡ Track' to sync with Wishlist & set target prices.",
            )
        )
        self._lbl_empty_hint.setText(
            _t(
                self._lang,
                "🔍 在上方输入物品中英文名并回车，或点击喜爱/历史记录快速查价\n"
                "支持 48h 成交均价与成交量防钓鱼、Mod/赋能等级筛选、Prime 整套↔散件联动、智能双语 /w 密语",
                "🔍 Search an item above or click a watched/recent chip to check live Warframe.market prices\n"
                "Supports 48h avg & volume, Mod/Arcane rank filter, Prime set/parts links & smart /w whispers",
            )
        )
        self._btn_refresh_item.setText(_t(self._lang, "🔄 刷新", "🔄 Refresh"))
        self._btn_open_wm.setText("🌐 WM")
        self._btn_side_sell.setText(_t(self._lang, "出售单 (WTS)", "Sellers (WTS)"))
        self._btn_side_buy.setText(_t(self._lang, "求购单 (WTB)", "Buyers (WTB)"))
        self._lbl_limit.setText(_t(self._lang, "显示:", "Show:"))
        self._cmb_limit.blockSignals(True)
        for idx in range(self._cmb_limit.count()):
            val = self._cmb_limit.itemData(idx)
            if val == 0:
                self._cmb_limit.setItemText(idx, _t(self._lang, "全部", "All"))
            else:
                self._cmb_limit.setItemText(idx, _t(self._lang, f"{val} 条", f"{val}"))
        self._cmb_limit.blockSignals(False)
        self._lbl_prime_title.setText(_t(self._lang, "Prime 联动:", "Prime Set:"))
        self._table.setHorizontalHeaderLabels(
            [
                _t(self._lang, "语言 / 玩家 ID", "Lang / Player"),
                _t(self._lang, "价格", "Price"),
                _t(self._lang, "数量", "Qty"),
                _t(self._lang, "等级", "Rank"),
                _t(self._lang, "操作", "Action"),
            ]
        )
        self._update_fav_button_label()
        self._sync_rank_buttons()

    def _apply_theme(self) -> None:
        c_bg = self._theme_colors.get("bg", "#120C20")
        c_border = self._theme_colors.get("border", "#A876FF")
        c_accent = self._theme_colors.get("accent", "#FFD166")
        c_text = self._theme_colors.get("text", "#EFE4FF")
        qc_bg = QColor(c_bg)
        is_light = (0.299 * qc_bg.red() + 0.587 * qc_bg.green() + 0.114 * qc_bg.blue()) / 255.0 >= 0.55
        elev = "#000000" if is_light else "#FFFFFF"
        c_card = _blend_hex(c_bg, elev, 0.045 if is_light else 0.075)
        c_card_alt = _blend_hex(c_bg, elev, 0.075 if is_light else 0.115)
        c_card_hover = _blend_hex(c_bg, elev, 0.105 if is_light else 0.14)
        c_card_pressed = _blend_hex(c_bg, elev, 0.025 if is_light else 0.03)
        c_input_bg = _blend_hex(c_bg, "#FFFFFF" if is_light else "#000000", 0.35 if is_light else 0.22)
        c_btn_bg = c_card_alt
        c_card_border = "rgba(0, 0, 0, 0.14)" if is_light else "rgba(255, 255, 255, 0.14)"
        c_subtle_border = "rgba(0, 0, 0, 0.10)" if is_light else "rgba(255, 255, 255, 0.10)"
        c_hover_border = _rgba_str(c_accent, 0.65)
        c_muted = _rgba_str(c_text, 0.58)
        c_accent_fg = _contrast_text_hex(c_accent)

        fs_base = scale_ui_font_px(12, self._font_px, min_px=10, max_px=20)
        fs_sm = scale_ui_font_px(11, self._font_px, min_px=9, max_px=18)
        fs_title = scale_ui_font_px(14, self._font_px, min_px=11, max_px=22)

        chip_scroll_h = max(38, fs_base + 26)
        self._history_scroll.setMinimumHeight(chip_scroll_h)
        self._history_scroll.setMaximumHeight(chip_scroll_h + 10)
        self._prime_scroll.setMinimumHeight(chip_scroll_h)
        self._prime_scroll.setMaximumHeight(chip_scroll_h + 10)

        self.setStyleSheet(
            f"""
            QFrame#MarketTopCard, QFrame#MarketResultCard {{
                background-color: {c_card};
                border: 1px solid {c_card_border};
                border-radius: 8px;
            }}
            QWidget#MarketTransparentRow {{
                background: transparent;
            }}
            QLabel#MarketSectionTitle {{
                background: transparent;
                color: {c_accent};
                font-size: {fs_base}px;
                font-weight: 700;
            }}
            QLabel#MarketItemTitle {{
                background: transparent;
                color: {c_text};
                font-size: {fs_title}px;
                font-weight: 700;
            }}
            QLabel#MarketSubtleLabel, QLabel#MarketEmptyHint {{
                background: transparent;
                color: {c_muted};
                font-size: {fs_sm}px;
            }}
            QLabel#MarketMetricPill {{
                background-color: {c_card_alt};
                border: 1px solid {c_subtle_border};
                border-radius: 8px;
                color: {c_text};
                padding: 5px 10px;
                font-size: {fs_sm}px;
                font-weight: 600;
            }}
            QLineEdit#MarketSearchInput {{
                background-color: {c_input_bg};
                color: {c_text};
                border: 1px solid {c_card_border};
                border-radius: 6px;
                padding: 6px 10px;
                font-size: {fs_base}px;
            }}
            QLineEdit#MarketSearchInput:focus {{
                border-color: {c_hover_border};
            }}
            QPushButton#MarketAccentBtn {{
                background-color: {c_accent};
                color: {c_accent_fg};
                border: none;
                border-radius: 6px;
                padding: 5px 12px;
                font-size: {fs_base}px;
                font-weight: 700;
            }}
            QPushButton#MarketAccentBtn:hover {{
                background-color: {_blend_hex(c_accent, "#FFFFFF" if c_accent_fg == "#0B0F19" else "#000000", 0.12)};
            }}
            QPushButton#MarketAccentBtn:pressed {{
                background-color: {_blend_hex(c_accent, "#000000", 0.14)};
            }}
            QPushButton#MarketBtn, QPushButton#MarketSegBtn, QPushButton#MarketRankBtn {{
                background-color: {c_btn_bg};
                color: {c_text};
                border: 1px solid {c_card_border};
                border-radius: 6px;
                padding: 5px 10px;
                font-size: {fs_sm}px;
                font-weight: 600;
            }}
            QPushButton#MarketBtn:hover, QPushButton#MarketSegBtn:hover, QPushButton#MarketRankBtn:hover {{
                background-color: {c_card_hover};
                border-color: {c_hover_border};
            }}
            QPushButton#MarketBtn:pressed, QPushButton#MarketSegBtn:pressed, QPushButton#MarketRankBtn:pressed {{
                background-color: {c_card_pressed};
                border-color: {c_accent};
            }}
            QPushButton#MarketSegBtn:checked, QPushButton#MarketRankBtn:checked {{
                background-color: {c_accent};
                color: {c_accent_fg};
                border-color: {c_accent};
                font-weight: 700;
            }}
            QPushButton#MarketChipBtn {{
                background-color: {c_card_alt};
                color: {c_text};
                border: 1px solid {c_card_border};
                border-radius: 10px;
                padding: 3px 10px;
                font-size: {fs_sm}px;
            }}
            QPushButton#MarketChipBtn:hover {{
                background-color: {c_card_hover};
                border-color: {c_hover_border};
            }}
            QPushButton#MarketChipBtn:pressed {{
                background-color: {c_card_pressed};
            }}
            QPushButton#MarketPrimeChipActive {{
                background-color: {c_accent};
                color: {c_accent_fg};
                border: 1px solid {c_accent};
                border-radius: 10px;
                padding: 3px 10px;
                font-size: {fs_sm}px;
                font-weight: 700;
            }}
            QSplitter#MarketMainSplitter::handle:vertical {{
                height: 6px;
                margin: 1px 40px;
                border-radius: 3px;
                background-color: {c_card_border};
            }}
            QSplitter#MarketMainSplitter::handle:vertical:hover {{
                background-color: {c_hover_border};
            }}
            QScrollArea#MarketChipScroll, QScrollArea#MarketWatchlistScroll {{
                background: transparent;
                border: none;
            }}
            QScrollArea#MarketChipScroll > QWidget > QWidget,
            QScrollArea#MarketWatchlistScroll > QWidget > QWidget {{
                background: transparent;
            }}
            QScrollArea#MarketChipScroll QScrollBar:horizontal {{
                background: transparent;
                height: 4px;
                margin: 0px;
                border-radius: 2px;
            }}
            QScrollArea#MarketChipScroll QScrollBar::handle:horizontal {{
                background: {_rgba_str(c_text, 0.22)};
                min-width: 24px;
                border-radius: 2px;
            }}
            QScrollArea#MarketChipScroll QScrollBar::handle:horizontal:hover {{
                background: {_rgba_str(c_accent, 0.65)};
            }}
            QScrollArea#MarketChipScroll QScrollBar::add-line:horizontal,
            QScrollArea#MarketChipScroll QScrollBar::sub-line:horizontal {{
                width: 0px;
                height: 0px;
                border: none;
                background: none;
            }}
            QScrollArea#MarketChipScroll QScrollBar::add-page:horizontal,
            QScrollArea#MarketChipScroll QScrollBar::sub-page:horizontal {{
                background: none;
            }}
            QFrame#MarketFavCard {{
                background-color: {c_card_alt};
                border: 1px solid {c_card_border};
                border-radius: 8px;
            }}
            QFrame#MarketFavCard:hover {{
                border-color: {c_hover_border};
            }}
            QFrame#MarketFavCardHit {{
                background-color: rgba(34, 197, 94, 42);
                border: 1px solid rgba(34, 197, 94, 0.65);
                border-radius: 8px;
            }}
            QPushButton#MarketFavNameBtn {{
                background: transparent;
                border: none;
                color: {c_text};
                text-align: left;
                font-size: {fs_sm}px;
                font-weight: 600;
                padding: 2px 4px;
            }}
            QPushButton#MarketFavNameBtn:hover {{
                color: {c_accent};
            }}
            QLabel#MarketPriceLabel {{
                background: transparent;
                color: {c_accent};
                font-size: {fs_sm}px;
                font-weight: 700;
            }}
            QLabel#MarketDeltaDown {{
                background: transparent;
                color: #4ADE80;
                font-size: {fs_sm}px;
                font-weight: 700;
            }}
            QLabel#MarketDeltaUp {{
                background: transparent;
                color: #FB7185;
                font-size: {fs_sm}px;
                font-weight: 700;
            }}
            QLabel#MarketTargetBadge {{
                background-color: {_rgba_str(c_border, 0.22)};
                color: {c_text};
                border-radius: 4px;
                padding: 1px 5px;
                font-size: {fs_sm}px;
            }}
            QLabel#MarketTargetHitBadge {{
                background-color: #22C55E;
                color: #052E16;
                border-radius: 4px;
                padding: 1px 5px;
                font-size: {fs_sm}px;
                font-weight: 700;
            }}
            QPushButton#MarketMiniBtn {{
                background-color: {c_btn_bg};
                color: {c_text};
                border: 1px solid {_rgba_str(c_border, 0.40)};
                border-radius: 4px;
                padding: 2px 6px;
                font-size: {fs_sm}px;
            }}
            QPushButton#MarketMiniBtn:hover {{
                border-color: {c_accent};
            }}
            QPushButton#MarketWhisperBtn {{
                background-color: {_blend_hex(c_bg, c_accent, 0.20)};
                color: {c_accent};
                border: 1px solid {_rgba_str(c_accent, 0.55)};
                border-radius: 5px;
                padding: 3px 8px;
                font-size: {fs_sm}px;
                font-weight: 600;
            }}
            QPushButton#MarketWhisperBtn:hover {{
                background-color: {c_accent};
                color: {c_accent_fg};
            }}
            QComboBox#MarketLimitCombo {{
                background-color: {c_btn_bg};
                color: {c_text};
                border: 1px solid {_rgba_str(c_border, 0.45)};
                border-radius: 6px;
                padding: 3px 8px;
                font-size: {fs_sm}px;
                min-width: 66px;
            }}
            QComboBox#MarketLimitCombo:hover {{
                border-color: {c_accent};
            }}
            QLabel#MarketPlayerNameLbl {{
                color: {c_text};
                font-size: {fs_sm}px;
                background: transparent;
            }}
            QLabel#MarketLocalePillMatch {{
                background-color: rgba(16, 185, 129, 55);
                color: #6EE7B7;
                border: 1px solid #10B981;
                border-radius: 8px;
                padding: 1px 2px;
                font-size: {max(9, fs_sm - 1)}px;
                font-weight: 700;
            }}
            QLabel#MarketLocalePillOther {{
                background-color: {_rgba_str(c_text, 0.08)};
                color: {_rgba_str(c_text, 0.60)};
                border: 1px solid {_rgba_str(c_border, 0.28)};
                border-radius: 8px;
                padding: 1px 2px;
                font-size: {max(9, fs_sm - 1)}px;
            }}
            QTableWidget#MarketOrdersTable {{
                background-color: {c_bg};
                alternate-background-color: {c_card_alt};
                color: {c_text};
                border: 1px solid {_rgba_str(c_border, 0.35)};
                border-radius: 6px;
                font-size: {fs_sm}px;
            }}
            QTableWidget#MarketOrdersTable QHeaderView::section {{
                background-color: {c_card_alt};
                color: {c_accent};
                border: none;
                padding: 5px 6px;
                font-size: {fs_sm}px;
                font-weight: 700;
            }}
            """
        )
