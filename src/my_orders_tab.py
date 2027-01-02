"""My Warframe.market Orders Tab (`📦 我的挂单`) embedded inside `RivenControlPanel`.

Strict Design Guarantees:
  - Zero authentication / zero tokens: fetches player orders, item Top-10 online
    market prices, and 48h historical trade volume strictly via public read-only
    Warframe.market endpoints.
  - Strict global rate-limit protection (<= 2.5 req/s): shares `WM_GLOBAL_RATE_LIMITER`
    (>= 400ms between HTTP calls across all modules) and runs a two-phase serial queue
    (`WMMarketQueueWorker`):
      * Phase 1 (Priority): Top-10 online market prices (12-min slug cache)
      * Phase 2 (Background): 48h closed trade volume (6-hour local disk+memory cache)
  - Lifecycle-safe: switching away from this tab or minimizing/hiding the control
    panel immediately pauses the queue; returning resumes cleanly without duplicates.
  - Full theme sync (6 presets + 4 custom color slots), global font scaling (10px~24px),
    and multi-language zero-Chinese-leak support.
"""

from __future__ import annotations

import html
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QPointF, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QColor, QGuiApplication, QIcon, QPainter, QPen
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QStyle,
    QStyleOptionButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from src.companion_overlays import WorkingSpinnerWidget
from src.icon_manager import IconManager, infer_item_category_key
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    clamp_overlay_font_size,
    is_paper_brutal_theme,
    resolve_safe_theme_tokens_from_colors,
    resolve_theme_colors,
    scale_ui_font_px,
)
from src.trade_helper import (
    LOCAL_ITEM_DICT,
    WM_AUCTION_WEB_URL,
    WM_ITEM_WEB_URL,
    WM_MARKET_CACHE,
    WM_ORDER_VERIFIER,
    WM_VOLUME_CACHE,
    LocalItemDictionary,
    PriceDeviation,
    WMItemVolumeCache,
    WMMarketPriceCache,
    WMMarketTop10Summary,
    WMUserAuction,
    WMUserOrder,
    WMUserOrderVerifier,
    chinese_pinyin_sort_key,
    compute_price_deviation,
    format_auction_trade_text,
    is_meaningful_subtype,
    normalize_wm_user_slug,
    resolve_element_display,
    resolve_lich_ephemera_name,
    resolve_polarity_display,
    resolve_riven_attr_display,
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


def _fmt_price(val: Optional[float]) -> str:
    if val is None:
        return "-"
    if abs(val - round(val)) < 0.05:
        return f"{int(round(val))}"
    return f"{val:.1f}"


class _CheckMarkCheckBox(QCheckBox):
    """QCheckBox that paints a crisp high-contrast checkmark inside styled indicators."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(text, parent)
        self._check_color = QColor("#0B0F19")

    def set_check_color(self, color_hex: str) -> None:
        self._check_color = QColor(color_hex)
        self.update()

    def paintEvent(self, event) -> None:  # type: ignore[override]
        super().paintEvent(event)
        if not self.isChecked():
            return
        opt = QStyleOptionButton()
        self.initStyleOption(opt)
        rect = self.style().subElementRect(QStyle.SubElement.SE_CheckBoxIndicator, opt, self)
        if not rect.isValid():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(self._check_color, 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        x, y, w, h = float(rect.x()), float(rect.y()), float(rect.width()), float(rect.height())
        p1 = QPointF(x + w * 0.24, y + h * 0.52)
        p2 = QPointF(x + w * 0.43, y + h * 0.72)
        p3 = QPointF(x + w * 0.78, y + h * 0.30)
        painter.drawLine(p1, p2)
        painter.drawLine(p2, p3)
        painter.end()


@dataclass
class _OrderRowView:
    """Resolved presentation data for one row in the My Orders table."""

    order: WMUserOrder
    slug: str
    zh_name: str
    en_name: str
    max_rank: Optional[int]
    market: Optional[WMMarketTop10Summary]
    deviation: Optional[PriceDeviation]
    volume_48h: Optional[int]
    avg_7d: Optional[float] = None
    stats_loaded: bool = False


@dataclass
class _AuctionRowView:
    """Resolved presentation data for one Riven / Lich / Sister / Coda auction row."""

    auction: WMUserAuction
    weapon_slug: str
    zh_name: str
    en_name: str
    element_zh: str = ""
    element_en: str = ""
    ephemera_zh: str = ""
    ephemera_en: str = ""


class WMUserOrdersFetchWorker(QThread):
    """Background worker fetching a player's public Warframe.market orders & auctions."""

    # (gen, status, orders_list, from_cache, wall_epoch)
    fetched = pyqtSignal(int, str, object, bool, float)
    # (gen, status, auctions_list, from_cache, wall_epoch)
    auctions_fetched = pyqtSignal(int, str, object, bool, float)

    def __init__(
        self,
        *,
        generation: int,
        ign: str,
        force_refresh: bool,
        verifier: WMUserOrderVerifier,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._gen = int(generation)
        self._ign = str(ign or "").strip()
        self._force_refresh = bool(force_refresh)
        self._verifier = verifier

    def run(self) -> None:
        try:
            status, orders, from_cache = self._verifier.fetch_user_orders(
                self._ign,
                force_refresh=self._force_refresh,
                include_hidden=True,
            )
            wall_ts = self._verifier.get_cached_orders_wall_time(self._ign)
            if wall_ts <= 0.0 and status == "ok":
                wall_ts = time.time()
            self.fetched.emit(self._gen, status, list(orders), bool(from_cache), float(wall_ts))
        except Exception:
            self.fetched.emit(self._gen, "error", [], False, 0.0)

        try:
            a_status, auctions, a_from_cache = self._verifier.fetch_user_auctions(
                self._ign,
                force_refresh=self._force_refresh,
                include_hidden=True,
            )
            a_wall_ts = self._verifier.get_cached_auctions_wall_time(self._ign)
            if a_wall_ts <= 0.0 and a_status == "ok":
                a_wall_ts = time.time()
            self.auctions_fetched.emit(
                self._gen, a_status, list(auctions), bool(a_from_cache), float(a_wall_ts)
            )
        except Exception:
            self.auctions_fetched.emit(self._gen, "error", [], False, 0.0)


class WMMarketQueueWorker(QThread):
    """Cooperative, pausable, rate-limited two-phase background sync queue.

    Phase 1: Serial Top-10 market price fetch per unique `item_slug` (priority).
    Phase 2: Serial 48h closed trade volume fetch per uncached `(slug, mod_rank)`
             (never blocks Phase 1; backed by 6-hour local disk+memory cache).
    """

    # (gen, slug, fetch_status)
    slug_synced = pyqtSignal(int, str, str)
    # (gen, slug, fetch_status)
    volume_synced = pyqtSignal(int, str, str)
    # (gen, phase, done_count, total_count, current_label)  phase in ("price", "volume")
    progress_updated = pyqtSignal(int, str, int, int, str)
    # (gen, hit_rate_limit, cancelled)
    queue_finished = pyqtSignal(int, bool, bool)

    def __init__(
        self,
        *,
        generation: int,
        price_targets: Sequence[Tuple[str, str]],
        volume_targets: Sequence[Tuple[str, Optional[int], str]],
        force_refresh_prices: bool,
        market_cache: WMMarketPriceCache,
        volume_cache: WMItemVolumeCache,
        start_paused: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._gen = int(generation)
        self._price_targets = list(price_targets)
        self._volume_targets = list(volume_targets)
        self._force_refresh_prices = bool(force_refresh_prices)
        self._market_cache = market_cache
        self._volume_cache = volume_cache

        self._cancel_event = threading.Event()
        self._run_gate = threading.Event()
        if not start_paused:
            self._run_gate.set()

    @property
    def generation(self) -> int:
        return self._gen

    def pause(self) -> None:
        self._run_gate.clear()

    def resume(self) -> None:
        if not self._cancel_event.is_set():
            self._run_gate.set()

    def cancel(self) -> None:
        self._cancel_event.set()
        self._run_gate.set()

    def is_paused(self) -> bool:
        return not self._run_gate.is_set() and not self._cancel_event.is_set()

    def _wait_if_paused(self) -> bool:
        """Return True if runnable, False if cancelled while paused."""
        while not self._run_gate.is_set():
            if self._cancel_event.is_set():
                return False
            self._run_gate.wait(0.15)
        return not self._cancel_event.is_set()

    def run(self) -> None:
        hit_rate_limit = False

        # --- Phase 1: Real-time Top-10 Market Prices (priority) ---
        total_p = len(self._price_targets)
        done_p = 0
        for slug, label in self._price_targets:
            if not self._wait_if_paused():
                self.queue_finished.emit(self._gen, hit_rate_limit, True)
                return

            self.progress_updated.emit(self._gen, "price", done_p, total_p, label or slug)
            try:
                status, _orders, _wall, _from_cache = self._market_cache.fetch_slug_orders(
                    slug,
                    force_refresh=self._force_refresh_prices,
                    cancel_event=self._cancel_event,
                )
            except Exception:
                status = "error"

            if status == "cancelled" or self._cancel_event.is_set():
                self.queue_finished.emit(self._gen, hit_rate_limit, True)
                return

            done_p += 1
            if status == "rate_limited":
                hit_rate_limit = True
            self.slug_synced.emit(self._gen, slug, status)
            self.progress_updated.emit(self._gen, "price", done_p, total_p, label or slug)

            if status == "rate_limited":
                self.queue_finished.emit(self._gen, True, False)
                return

        # --- Phase 2: 7d Sold Avg & 48h Historical Volume (6-hour local cache; silent fallback) ---
        # Deduplicate by slug since one /statistics call populates ALL ranks of a slug!
        dedup_vol: List[Tuple[str, Optional[int], str]] = []
        seen_vol_slugs: set[str] = set()
        for slug, mod_rank, label in self._volume_targets:
            if not slug or slug in seen_vol_slugs:
                continue
            if not self._force_refresh_prices and self._volume_cache.has_fresh_7d_entry(slug, mod_rank=mod_rank):
                continue
            seen_vol_slugs.add(slug)
            dedup_vol.append((slug, mod_rank, label))

        total_v = len(dedup_vol)
        done_v = 0
        for slug, mod_rank, label in dedup_vol:
            if not self._wait_if_paused():
                self.queue_finished.emit(self._gen, hit_rate_limit, True)
                return

            self.progress_updated.emit(self._gen, "volume", done_v, total_v, label or slug)
            try:
                status, _vol, _avg7d, _from_cache = self._volume_cache.fetch_item_stats(
                    slug,
                    mod_rank=mod_rank,
                    force_refresh=self._force_refresh_prices,
                    cancel_event=self._cancel_event,
                )
            except Exception:
                status = "error"

            if status == "cancelled" or self._cancel_event.is_set():
                self.queue_finished.emit(self._gen, hit_rate_limit, True)
                return

            done_v += 1
            if status == "rate_limited":
                hit_rate_limit = True
            self.volume_synced.emit(self._gen, slug, status)
            self.progress_updated.emit(self._gen, "volume", done_v, total_v, label or slug)

            if status == "rate_limited":
                break

        self.queue_finished.emit(self._gen, hit_rate_limit, False)


class MyOrdersTabWidget(QWidget):
    """Interactive Warframe.market personal orders dashboard with Top-10 avg & 48h volume."""

    wm_ign_changed = pyqtSignal(str)
    open_url_requested = pyqtSignal(str)
    jump_to_settings_requested = pyqtSignal()
    whisper_push_toggled = pyqtSignal(bool)

    _COL_NAME = 0
    _COL_QTY = 1
    _COL_MY_PRICE = 2
    _COL_MARKET = 3

    def __init__(
        self,
        initial_lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        *,
        initial_ign: str = "",
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        dictionary: Optional[LocalItemDictionary] = None,
        order_verifier: Optional[WMUserOrderVerifier] = None,
        market_cache: Optional[WMMarketPriceCache] = None,
        volume_cache: Optional[WMItemVolumeCache] = None,
        auto_fetch: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = initial_lang
        self._theme_colors = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._font_px: int = clamp_overlay_font_size(font_px)
        self._ign: str = str(initial_ign or "").strip()
        self._dict = dictionary if dictionary is not None else LOCAL_ITEM_DICT
        self._verifier = order_verifier if order_verifier is not None else WM_ORDER_VERIFIER
        self._market_cache = market_cache if market_cache is not None else WM_MARKET_CACHE
        self._volume_cache = volume_cache if volume_cache is not None else WM_VOLUME_CACHE
        self._auto_fetch = bool(auto_fetch)

        self._tab_active: bool = False
        self._orders: List[WMUserOrder] = []
        self._orders_loaded_once: bool = False
        self._orders_fetch_status: str = ""  # "" | "ok" | "no_ign" | "not_found" | "rate_limited" | "error"
        self._last_orders_wall_ts: float = 0.0
        self._auctions: List[WMUserAuction] = []
        self._auctions_loaded_once: bool = False
        self._auctions_fetch_status: str = ""
        self._slug_error_status: Dict[str, str] = {}

        # Filter & Sort state
        self._order_type_filter: str = "sell"   # "sell" (default) | "buy" | "riven" | "lich"
        self._visible_only: bool = True
        self._deviation_filter: str = "all"     # "all" | "high" | "low"
        self._search_text: str = ""
        self._sort_key: str = "name"            # "name" | "price" | "quantity" | "diff" | "volume_48h"
        self._sort_desc: bool = False
        self._compact_toolbar: bool = False

        # Background workers & generation guards
        self._orders_gen: int = 0
        self._orders_fetching: bool = False
        self._orders_workers: List[WMUserOrdersFetchWorker] = []

        self._queue_gen: int = 0
        self._queue_worker: Optional[WMMarketQueueWorker] = None
        self._retired_queue_workers: List[WMMarketQueueWorker] = []
        self._queue_phase: str = "price"  # "price" | "volume"
        self._queue_done: int = 0
        self._queue_total: int = 0
        self._queue_paused_notice: bool = False
        self._queue_rate_limited: bool = False

        # Current rendered rows for O(1) incremental updates
        self._rendered_rows: List[_OrderRowView] = []
        self._rendered_auctions: List[_AuctionRowView] = []
        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.setInterval(2600)
        self._toast_timer.timeout.connect(self._clear_toast)

        # Quick mobile whisper push toggle state (synced with Settings / Webhook panel)
        self._webhook_notify_whisper: bool = False
        self._webhook_enabled: bool = False
        self._webhook_provider: str = "none"
        self._webhook_url_configured: bool = False
        self._syncing_whisper_push: bool = False

        self._build_ui()
        self._apply_theme()
        self._retranslate_chrome()
        self._sync_ign_input()
        self._rebuild_table()

    # ---- Public API ----

    @property
    def is_tab_active(self) -> bool:
        return self._tab_active

    @property
    def current_ign(self) -> str:
        return self._ign

    @property
    def orders(self) -> List[WMUserOrder]:
        return list(self._orders)

    @property
    def auctions(self) -> List[WMUserAuction]:
        return list(self._auctions)

    def _is_auction_mode(self) -> bool:
        return self._order_type_filter in ("riven", "lich")

    @property
    def deviation_filter(self) -> str:
        return self._deviation_filter

    @property
    def is_market_sync_running(self) -> bool:
        return self._queue_worker is not None and self._queue_worker.isRunning()

    @property
    def is_market_sync_paused(self) -> bool:
        return self._queue_worker is not None and self._queue_worker.isRunning() and self._queue_worker.is_paused()

    def _fpx(self, base_px: int) -> int:
        return scale_ui_font_px(base_px, self._font_px)

    def _theme_tokens(self) -> Dict[str, object]:
        return resolve_safe_theme_tokens_from_colors(
            self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        )

    def _is_light_theme(self) -> bool:
        return bool(self._theme_tokens()["is_light"])

    def set_language(self, lang: str) -> None:
        if not lang:
            return
        self._lang = lang
        if hasattr(self, "_lbl_summary_plat_icon"):
            self._lbl_summary_plat_icon.setToolTip(
                _t(self._lang, "所有价格单位均为白金", "All prices are in Platinum")
            )
        self._retranslate_chrome()
        self._rebuild_table()

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        if isinstance(colors, dict) and colors:
            self._theme_colors = dict(colors)
            self._apply_theme()
            self._sync_filter_buttons()
            self._update_status_line()
            self._rebuild_table()

    def set_font_size(self, px: int) -> None:
        self._font_px = clamp_overlay_font_size(px)
        self._apply_theme()
        self._rebuild_table()

    def set_ign(self, ign: str, *, auto_refresh_if_active: bool = False) -> None:
        """Synchronize player IGN from Settings / EE.log auto-discovery."""
        cleaned = str(ign or "").strip()
        changed = normalize_wm_user_slug(cleaned) != normalize_wm_user_slug(self._ign)
        self._ign = cleaned
        self._sync_ign_input()
        if changed:
            self._orders_gen += 1
            self._orders_fetching = False
            self._btn_refresh_orders.setEnabled(True)
            self._btn_apply_ign.setEnabled(True)
            self._cancel_market_queue()
            self._orders = []
            self._orders_loaded_once = False
            self._orders_fetch_status = ""
            self._auctions = []
            self._auctions_loaded_once = False
            self._auctions_fetch_status = ""
            self._last_orders_wall_ts = 0.0
            self._slug_error_status.clear()
            self._deviation_filter = "all"
            self._rebuild_table()
            if auto_refresh_if_active and self._tab_active and self._auto_fetch and cleaned:
                self.refresh_orders(force=False)
        else:
            self._update_status_line()

    def refresh_local_dictionary(self) -> None:
        """Re-render table after local ZH/EN dictionary reloads."""
        self._rebuild_table()

    def set_orders_for_display(
        self,
        orders: Sequence[WMUserOrder],
        *,
        fetched_wall_ts: Optional[float] = None,
        status: str = "ok",
    ) -> None:
        """Inject orders directly (used by background worker & deterministic unit tests)."""
        self._orders = list(orders)
        self._orders_loaded_once = True
        self._orders_fetch_status = status
        if fetched_wall_ts is not None:
            self._last_orders_wall_ts = float(fetched_wall_ts)
        self._rebuild_table()

    def set_auctions_for_display(
        self,
        auctions: Sequence[WMUserAuction],
        *,
        fetched_wall_ts: Optional[float] = None,
        status: str = "ok",
    ) -> None:
        """Inject auctions directly (used by background worker & deterministic unit tests)."""
        self._auctions = list(auctions)
        self._auctions_loaded_once = True
        self._auctions_fetch_status = status
        if fetched_wall_ts is not None and fetched_wall_ts > self._last_orders_wall_ts:
            self._last_orders_wall_ts = float(fetched_wall_ts)
        self._rebuild_table()

    def set_order_type_filter(self, order_type: str) -> None:
        raw = str(order_type).strip().lower()
        otype = raw if raw in ("sell", "buy", "riven", "lich") else "sell"
        if self._order_type_filter == otype:
            self._sync_filter_buttons()
            self._validate_sort_key_for_mode()
            return
        self._order_type_filter = otype
        self._deviation_filter = "all"
        self._sync_filter_buttons()
        self._validate_sort_key_for_mode()
        self._update_headers()
        self._rebuild_table()
        if otype in ("sell", "buy") and self._tab_active and self._auto_fetch and self._orders:
            self._start_market_queue(force_refresh_prices=False, only_if_missing=True)
        if getattr(self, "_habits_settings", None) is not None:
            self._habits_settings.my_orders_side_filter = otype
            try:
                from src.settings_manager import update_ui_habit_fields

                update_ui_habit_fields(my_orders_side_filter=otype)
            except Exception:
                pass

    def get_active_search_input(self) -> Optional[QLineEdit]:
        return getattr(self, "_inp_search", None)

    def apply_saved_habits(self, settings: Any) -> None:
        self._habits_settings = settings
        side = str(getattr(settings, "my_orders_side_filter", "sell") or "sell")
        if side in ("sell", "buy", "riven", "lich") and side != self._order_type_filter:
            self._order_type_filter = side
            self._sync_filter_buttons()
            self._validate_sort_key_for_mode()
        sk = str(getattr(settings, "my_orders_sort_key", "name") or "name")
        if sk in ("name", "price", "quantity", "diff", "volume_48h"):
            self._sort_key = sk
        self._sort_desc = not bool(getattr(settings, "my_orders_sort_asc", True))
        self._validate_sort_key_for_mode()
        self._update_headers()
        self._rebuild_table()

    def set_visible_only(self, visible_only: bool) -> None:
        val = bool(visible_only)
        if self._visible_only == val:
            return
        self._visible_only = val
        self._chk_visible_only.blockSignals(True)
        self._chk_visible_only.setChecked(val)
        self._chk_visible_only.blockSignals(False)
        self._rebuild_table()

    def set_deviation_filter(self, mode: str) -> None:
        """Set quick deviation filter (`'all'`, `'high'`, or `'low'`)."""
        m = mode if mode in ("all", "high", "low") else "all"
        if self._deviation_filter == m:
            self._sync_deviation_filter_buttons()
            return
        self._deviation_filter = m
        self._sync_deviation_filter_buttons()
        self._rebuild_table()

    def set_search_text(self, text: str) -> None:
        self._search_text = str(text or "").strip()
        if self._inp_search.text() != self._search_text:
            self._inp_search.blockSignals(True)
            self._inp_search.setText(self._search_text)
            self._inp_search.blockSignals(False)
        self._rebuild_table()

    def set_sort(self, sort_key: str, *, descending: Optional[bool] = None) -> None:
        if sort_key not in ("name", "price", "quantity", "diff", "volume_48h"):
            return
        self._sort_key = sort_key
        if descending is not None:
            self._sort_desc = bool(descending)
        self._update_headers()
        self._rebuild_table()

    def activate_tab(self) -> None:
        """Called when the My Orders tab becomes visible or window is restored."""
        self._tab_active = True
        self._queue_paused_notice = False

        if self._queue_worker is not None and self._queue_worker.isRunning():
            self._queue_worker.resume()
            self._update_status_line()
            return

        if not self._ign:
            self._update_status_line()
            return

        if not self._auctions_loaded_once:
            cached_a = self._verifier.get_cached_auctions(self._ign, include_hidden=True)
            if cached_a is not None:
                self._auctions = cached_a
                self._auctions_loaded_once = True
                self._auctions_fetch_status = "ok"

        if not self._orders_loaded_once:
            cached = self._verifier.get_cached_orders(self._ign, include_hidden=True)
            if cached is not None:
                self._orders = cached
                self._orders_loaded_once = True
                self._orders_fetch_status = "ok"
                self._last_orders_wall_ts = self._verifier.get_cached_orders_wall_time(self._ign) or time.time()
                self._rebuild_table()
                if self._auto_fetch and not self._is_auction_mode():
                    self._start_market_queue(force_refresh_prices=False, only_if_missing=True)
                return

        if self._auto_fetch and not self._orders_loaded_once and not self._orders_fetching:
            self.refresh_orders(force=False)
        elif self._auto_fetch and self._orders and not self._is_auction_mode():
            self._start_market_queue(force_refresh_prices=False, only_if_missing=True)
        self._update_status_line()

    def deactivate_tab(self) -> None:
        """Immediately pause any pending market/volume queue when tab is hidden or minimized."""
        self._tab_active = False
        if self._queue_worker is not None and self._queue_worker.isRunning():
            self._queue_worker.pause()
            self._queue_paused_notice = True
            self._update_status_line()

    def shutdown(self) -> None:
        """Cancel and join all background workers cleanly before application exit."""
        self._tab_active = False
        self._toast_timer.stop()
        self._spinner.stop()
        self._cancel_market_queue(wait_ms=1500)
        for w in list(self._orders_workers):
            for sig in (w.fetched, w.auctions_fetched, w.finished):
                try:
                    sig.disconnect()
                except Exception:
                    pass
            if w.isRunning():
                w.setParent(None)
                if not w.wait(1500) and w.isRunning():
                    _retain_orphan_worker(w)
        self._orders_workers.clear()
        for qw in list(self._retired_queue_workers):
            for sig in (qw.slug_synced, qw.volume_synced, qw.progress_updated, qw.queue_finished, qw.finished):
                try:
                    sig.disconnect()
                except Exception:
                    pass
            qw.cancel()
            if qw.isRunning():
                qw.setParent(None)
                if not qw.wait(1000) and qw.isRunning():
                    _retain_orphan_worker(qw)
        self._retired_queue_workers.clear()

    def refresh_orders(self, *, force: bool = True) -> None:
        """Fetch the player's public WM order list off the GUI thread."""
        if force and hasattr(self, "_inp_search") and self._inp_search.text():
            self._inp_search.blockSignals(True)
            self._inp_search.clear()
            self._inp_search.blockSignals(False)
            self._search_text = ""
        if not self._ign:
            self._orders_fetch_status = "no_ign"
            self._update_status_line()
            self._rebuild_table()
            return
        if self._orders_fetching:
            return

        self._orders_fetching = True
        self._orders_gen += 1
        gen = self._orders_gen
        self._btn_refresh_orders.setEnabled(False)
        self._btn_apply_ign.setEnabled(False)
        self._spinner.show()
        self._spinner.start()
        self._update_status_line()

        worker = WMUserOrdersFetchWorker(
            generation=gen,
            ign=self._ign,
            force_refresh=force,
            verifier=self._verifier,
            parent=self,
        )
        worker.fetched.connect(self._on_orders_fetched)
        worker.auctions_fetched.connect(self._on_auctions_fetched)
        worker.finished.connect(lambda w=worker: self._cleanup_orders_worker(w))
        self._orders_workers.append(worker)
        worker.start()

    def refresh_market_prices(self, *, force: bool = True) -> None:
        """Start or stop the rate-limited Top-10 market price + 48h volume sync queue."""
        if self.is_market_sync_running and force:
            self._cancel_market_queue()
            self._update_status_line()
            return
        if not self._orders:
            if self._ign:
                self.refresh_orders(force=False)
            return
        self._start_market_queue(force_refresh_prices=force, only_if_missing=not force)

    # ---- UI Construction ----

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(10)

        # --- Compact Top Control Card ---
        self._ctrl_frame = QFrame()
        self._ctrl_frame.setObjectName("MyOrdersCtrlCard")
        self._ctrl_frame.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        ctrl_lay = QVBoxLayout(self._ctrl_frame)
        ctrl_lay.setContentsMargins(10, 8, 10, 8)
        ctrl_lay.setSpacing(6)

        # Permanent Row 1: Search input + compact More/Hide drawer toggle
        row_search = QHBoxLayout()
        row_search.setContentsMargins(0, 0, 0, 0)
        row_search.setSpacing(6)
        self._row_search = row_search

        self._inp_search = QLineEdit()
        self._inp_search.setClearButtonEnabled(True)
        self._inp_search.setMinimumWidth(80)
        self._inp_search.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._inp_search.textChanged.connect(self._on_search_text_changed)
        row_search.addWidget(self._inp_search, stretch=1)

        self._drawer_expanded = False
        self._btn_toggle_drawer = QPushButton("")
        self._btn_toggle_drawer.setObjectName("SecondaryBtn")
        self._btn_toggle_drawer.setCheckable(True)
        self._btn_toggle_drawer.setChecked(False)
        self._btn_toggle_drawer.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_toggle_drawer.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_toggle_drawer.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_drawer.toggled.connect(self._on_toggle_drawer)
        row_search.addWidget(self._btn_toggle_drawer)
        ctrl_lay.addLayout(row_search)

        # Permanent Row 2: 4 Category Tabs + Refresh Orders + Refresh Avg
        row2 = QHBoxLayout()
        row2.setContentsMargins(0, 0, 0, 0)
        row2.setSpacing(4)

        self._btn_side_sell = QPushButton("")
        self._btn_side_sell.setObjectName("OrdersSideBtn")
        self._btn_side_sell.setCheckable(True)
        self._btn_side_sell.setChecked(True)
        self._btn_side_sell.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_side_sell.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_side_sell.clicked.connect(lambda: self.set_order_type_filter("sell"))
        row2.addWidget(self._btn_side_sell)

        self._btn_side_buy = QPushButton("")
        self._btn_side_buy.setObjectName("OrdersSideBtn")
        self._btn_side_buy.setCheckable(True)
        self._btn_side_buy.setChecked(False)
        self._btn_side_buy.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_side_buy.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_side_buy.clicked.connect(lambda: self.set_order_type_filter("buy"))
        row2.addWidget(self._btn_side_buy)

        self._btn_side_riven = QPushButton("")
        self._btn_side_riven.setObjectName("OrdersSideBtn")
        self._btn_side_riven.setCheckable(True)
        self._btn_side_riven.setChecked(False)
        self._btn_side_riven.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_side_riven.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_side_riven.clicked.connect(lambda: self.set_order_type_filter("riven"))
        row2.addWidget(self._btn_side_riven)

        self._btn_side_lich = QPushButton("")
        self._btn_side_lich.setObjectName("OrdersSideBtn")
        self._btn_side_lich.setCheckable(True)
        self._btn_side_lich.setChecked(False)
        self._btn_side_lich.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_side_lich.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_side_lich.clicked.connect(lambda: self.set_order_type_filter("lich"))
        row2.addWidget(self._btn_side_lich)

        row2.addStretch(1)

        self._btn_refresh_orders = QPushButton("")
        self._btn_refresh_orders.setObjectName("AccentBtn")
        self._btn_refresh_orders.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_refresh_orders.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_refresh_orders.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_refresh_orders.clicked.connect(lambda: self.refresh_orders(force=True))
        row2.addWidget(self._btn_refresh_orders)

        self._btn_refresh_prices = QPushButton("")
        self._btn_refresh_prices.setObjectName("SecondaryBtn")
        self._btn_refresh_prices.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_refresh_prices.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_refresh_prices.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_refresh_prices.clicked.connect(lambda: self.refresh_market_prices(force=True))
        row2.addWidget(self._btn_refresh_prices)
        ctrl_lay.addLayout(row2)

        # Collapsible Drawer (default collapsed): IGN, Settings, Status, Progress Bar, Visible toggle, Summary strip
        self._filter_drawer = QWidget(self._ctrl_frame)
        self._filter_drawer.setObjectName("MyOrdersFilterDrawer")
        self._filter_drawer.setStyleSheet("QWidget#MyOrdersFilterDrawer { background: transparent; border: none; }")
        drawer_lay = QVBoxLayout(self._filter_drawer)
        drawer_lay.setContentsMargins(0, 2, 0, 0)
        drawer_lay.setSpacing(6)

        row1 = QHBoxLayout()
        row1.setContentsMargins(0, 0, 0, 0)
        row1.setSpacing(6)
        self._drawer_row1 = row1

        self._lbl_ign = QLabel("")
        self._lbl_ign.setObjectName("MyOrdersMeta")
        row1.addWidget(self._lbl_ign)

        self._inp_ign = QLineEdit()
        self._inp_ign.setReadOnly(True)
        self._inp_ign.setClearButtonEnabled(False)
        self._inp_ign.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._inp_ign.setMinimumWidth(120)
        self._inp_ign.setMaximumWidth(180)
        self._inp_ign.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        row1.addWidget(self._inp_ign)

        self._btn_apply_ign = QPushButton("")
        self._btn_apply_ign.setObjectName("SecondaryBtn")
        self._btn_apply_ign.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_apply_ign.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_apply_ign.clicked.connect(self._on_ign_apply_clicked)
        self._btn_apply_ign.hide()

        self._btn_jump_settings = QPushButton("")
        self._btn_jump_settings.setObjectName("SecondaryBtn")
        self._btn_jump_settings.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_jump_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_jump_settings.clicked.connect(self.jump_to_settings_requested.emit)
        row1.addWidget(self._btn_jump_settings)

        self._chk_visible_only = _CheckMarkCheckBox("")
        self._chk_visible_only.setObjectName("MyOrdersVisibleChk")
        self._chk_visible_only.setChecked(True)
        self._chk_visible_only.setCursor(Qt.CursorShape.PointingHandCursor)
        self._chk_visible_only.toggled.connect(self._on_visible_only_toggled)
        row1.addWidget(self._chk_visible_only)

        # Whisper push quick toggle: lives inside More drawer (disabled) when unconfigured,
        # and automatically moves to permanent top row when a valid Webhook URL is configured.
        self._btn_toggle_whisper_push = QPushButton("", self._filter_drawer)
        self._btn_toggle_whisper_push.setObjectName("OrdersWhisperPushBtn")
        self._btn_toggle_whisper_push.setCheckable(True)
        self._btn_toggle_whisper_push.setChecked(False)
        self._btn_toggle_whisper_push.setEnabled(False)
        self._btn_toggle_whisper_push.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_toggle_whisper_push.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_toggle_whisper_push.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_whisper_push.toggled.connect(self._on_whisper_push_toggled)
        row1.addWidget(self._btn_toggle_whisper_push)

        self._spinner = WorkingSpinnerWidget(size_px=16, parent=self._filter_drawer)
        self._spinner.hide()
        row1.addWidget(self._spinner)

        self._lbl_status = QLabel("")
        self._lbl_status.setObjectName("MyOrdersMeta")
        self._lbl_status.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._lbl_status.setWordWrap(True)
        row1.addWidget(self._lbl_status, stretch=1)
        drawer_lay.addLayout(row1)

        # Thin sync progress bar (visible only during Top-10 / 48h sync)
        self._sync_progress = QProgressBar()
        self._sync_progress.setRange(0, 100)
        self._sync_progress.setValue(0)
        self._sync_progress.setTextVisible(False)
        self._sync_progress.setFixedHeight(5)
        self._sync_progress.hide()
        drawer_lay.addWidget(self._sync_progress)

        # --- Compact Summary Strip with Interactive High / Low Filter Capsules ---
        self._summary_bar = QFrame()
        self._summary_bar.setObjectName("MyOrdersSummaryBar")
        self._summary_bar.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        sum_lay = QHBoxLayout(self._summary_bar)
        sum_lay.setContentsMargins(10, 5, 10, 5)
        sum_lay.setSpacing(6)

        self._lbl_summary_plat_icon = IconManager.instance().create_static_icon_label(
            "platinum",
            size=16,
            tooltip=_t(self._lang, "所有价格单位均为白金", "All prices are in Platinum"),
            parent=self._summary_bar,
        )
        sum_lay.addWidget(self._lbl_summary_plat_icon, 0, Qt.AlignmentFlag.AlignVCenter)

        self._lbl_summary = QLabel("")
        self._lbl_summary.setObjectName("MyOrdersSummary")
        sum_lay.addWidget(self._lbl_summary)

        self._btn_filter_high = QPushButton("")
        self._btn_filter_high.setObjectName("OrdersHighFilterPill")
        self._btn_filter_high.setCheckable(True)
        self._btn_filter_high.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_filter_high.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_filter_high.clicked.connect(self._on_filter_high_clicked)
        self._btn_filter_high.hide()
        sum_lay.addWidget(self._btn_filter_high)

        self._btn_filter_low = QPushButton("")
        self._btn_filter_low.setObjectName("OrdersLowFilterPill")
        self._btn_filter_low.setCheckable(True)
        self._btn_filter_low.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_filter_low.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_filter_low.clicked.connect(self._on_filter_low_clicked)
        self._btn_filter_low.hide()
        sum_lay.addWidget(self._btn_filter_low)

        sum_lay.addStretch(1)

        self._lbl_toast = QLabel("")
        self._lbl_toast.setObjectName("MyOrdersToast")
        self._lbl_toast.hide()
        sum_lay.addWidget(self._lbl_toast)
        drawer_lay.addWidget(self._summary_bar)

        self._filter_drawer.setVisible(False)
        ctrl_lay.addWidget(self._filter_drawer)

        root.addWidget(self._ctrl_frame)

        # --- Empty / Guidance Banner ---
        self._empty_frame = QFrame()
        self._empty_frame.setObjectName("MyOrdersEmptyCard")
        empty_lay = QVBoxLayout(self._empty_frame)
        empty_lay.setContentsMargins(18, 22, 18, 22)
        empty_lay.setSpacing(8)
        empty_lay.addStretch(1)
        self._lbl_empty_title = QLabel("")
        self._lbl_empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_empty_title.setWordWrap(True)
        empty_lay.addWidget(self._lbl_empty_title)
        self._lbl_empty_sub = QLabel("")
        self._lbl_empty_sub.setObjectName("MyOrdersMeta")
        self._lbl_empty_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_empty_sub.setWordWrap(True)
        empty_lay.addWidget(self._lbl_empty_sub)
        self._btn_empty_action = QPushButton("")
        self._btn_empty_action.setObjectName("AccentBtn")
        self._btn_empty_action.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_empty_action.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_empty_action.clicked.connect(self._on_empty_action_clicked)
        self._btn_empty_action.hide()
        self._empty_action_kind: str = ""
        empty_lay.addWidget(self._btn_empty_action, 0, Qt.AlignmentFlag.AlignHCenter)
        empty_lay.addStretch(1)
        self._empty_frame.hide()
        root.addWidget(self._empty_frame, stretch=1)

        # --- Orders Table ---
        self._table = QTableWidget(0, 4)
        self._table.setObjectName("MyOrdersTable")
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.setShowGrid(False)
        self._table.setWordWrap(True)
        self._table.setTextElideMode(Qt.TextElideMode.ElideNone)
        self._table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._table.verticalHeader().setVisible(False)
        self._table.setHorizontalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._table.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self._table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._on_table_context_menu)
        self._table.cellDoubleClicked.connect(self._on_table_double_clicked)

        hdr = self._table.horizontalHeader()
        hdr.setSectionsClickable(True)
        hdr.setHighlightSections(False)
        hdr.setStretchLastSection(False)
        hdr.setMinimumSectionSize(40)
        hdr.setCursor(Qt.CursorShape.PointingHandCursor)
        for _col in (self._COL_NAME, self._COL_QTY, self._COL_MY_PRICE, self._COL_MARKET):
            hdr.setSectionResizeMode(_col, QHeaderView.ResizeMode.Fixed)
        hdr.sectionClicked.connect(self._on_header_clicked)
        self._order_col_widths_initialized = False
        self._syncing_row_heights = False

        root.addWidget(self._table, stretch=1)

    # ---- Styling & Localization ----

    def _apply_theme(self) -> None:
        tokens = self._theme_tokens()
        bg = str(tokens["bg"])
        border = str(tokens["border"])
        accent = str(tokens["accent"])
        accent_text = str(tokens["accent_text"])
        text = str(tokens["text"])

        is_light = bool(tokens["is_light"])
        is_brutal = bool(tokens["is_paper_brutal"])
        elev = "#000000" if is_light else "#FFFFFF"
        surface = str(tokens["bg_card"])
        surface_alt = "#FBF8F3" if is_brutal else _blend_hex(bg, elev, 0.035 if is_light else 0.045)
        surface_hdr = "#FFFFFF" if is_brutal else str(tokens["bg_elevated"])
        surface_pressed = "#EDE6DA" if is_brutal else _blend_hex(bg, elev, 0.02 if is_light else 0.025)
        border_soft = "#181818" if is_brutal else _rgba_str(accent_text, 0.65)
        border_dim = "rgba(24, 24, 24, 0.22)" if is_brutal else str(tokens["border_card"])
        # 3-tier text contrast hierarchy derived from WCAG-healed tokens
        text_tier2 = "#181818" if is_brutal else text
        muted = str(tokens["text_muted"])
        disabled_fg = _rgba_str(text, 0.38)
        disabled_bg = _blend_hex(bg, elev, 0.02)
        accent_bg = _blend_hex(bg, accent, 0.16 if is_light else 0.20)
        accent_fg = str(tokens["accent_fg"])
        hover_bg = "#F7F3EC" if is_brutal else str(tokens["bg_elevated"])
        toast_fg = str(tokens["success_text"])
        high_pill_bg = "rgba(234, 88, 12, 0.12)" if is_light else "rgba(251, 146, 60, 26)"
        high_pill_fg = "#9A3412" if is_light else "#FDBA74"
        high_pill_bd = "#EA580C" if is_light else "rgba(251, 146, 60, 120)"
        high_pill_hover_bg = "rgba(234, 88, 12, 0.22)" if is_light else "rgba(251, 146, 60, 52)"
        high_pill_hover_fg = "#7C2D12" if is_light else "#FFF7ED"
        low_pill_bg = "rgba(225, 29, 72, 0.10)" if is_light else "rgba(244, 63, 94, 28)"
        low_pill_fg = "#9F1239" if is_light else "#FDA4AF"
        low_pill_bd = "#E11D48" if is_light else "rgba(244, 63, 94, 130)"
        low_pill_hover_bg = "rgba(225, 29, 72, 0.20)" if is_light else "rgba(244, 63, 94, 58)"
        low_pill_hover_fg = "#881337" if is_light else "#FFF1F2"
        card_border_css = (
            "border: 2px solid #181818; border-right: 4px solid #181818; "
            "border-bottom: 4px solid #181818; border-radius: 2px;"
            if is_brutal
            else f"border: 1px solid {border_dim}; border-radius: 8px;"
        )
        pill_rad = "2px" if is_brutal else "10px"
        side_btn_rad = "2px" if is_brutal else "6px"
        side_btn_border = "2px solid #181818" if is_brutal else f"1px solid {border_dim}"

        f13 = self._fpx(13)
        f12 = self._fpx(12)
        f11 = self._fpx(11)
        f10 = self._fpx(10)
        act_btn_min_h = max(24, f11 + 12)
        price_pill_min_h = max(19, f11 + 8)

        # Compact IGN width stays within 160px ~ 200px as font scales
        ign_w = max(160, min(200, int(f13 * 13.5)))
        if hasattr(self, "_inp_ign"):
            self._inp_ign.setFixedWidth(ign_w)

        self.setStyleSheet(
            f"""
            QFrame#MyOrdersCtrlCard {{
                background-color: {surface};
                {card_border_css}
            }}
            QFrame#MyOrdersSummaryBar {{
                background-color: {surface_hdr};
                border: {"2px solid #181818" if is_brutal else "none"};
                border-radius: {"2px" if is_brutal else "6px"};
            }}
            QFrame#MyOrdersEmptyCard {{
                background-color: {surface};
                border: 1px dashed {border_dim};
                border-radius: {"2px" if is_brutal else "8px"};
            }}
            QLabel#MyOrdersMeta {{
                color: {muted};
                font-size: {f12}px;
                background: transparent;
                border: none;
            }}
            QLabel#MyOrdersSummary {{
                color: {text_tier2};
                font-size: {f12}px;
                font-weight: 600;
                background: transparent;
                border: none;
            }}
            QLabel#MyOrdersToast {{
                color: {toast_fg};
                font-size: {f11}px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QPushButton#OrdersWhisperPushBtn {{
                background-color: {surface_alt};
                color: {text if is_brutal else muted};
                border: {side_btn_border};
                border-radius: {side_btn_rad};
                padding: 4px 10px;
                font-size: {f11}px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#OrdersWhisperPushBtn:hover {{
                background-color: {hover_bg};
                color: {accent if is_brutal else text};
                border-color: {"#181818" if is_brutal else border_soft};
            }}
            QPushButton#OrdersWhisperPushBtn:pressed {{
                background-color: {surface_pressed};
            }}
            QPushButton#OrdersWhisperPushBtn:checked {{
                background-color: {accent};
                color: {accent_fg};
                border: {"2px solid #181818" if is_brutal else f"1px solid {accent}"};
                font-weight: bold;
            }}
            QPushButton#OrdersWhisperPushBtn:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border: 1px solid {border_dim};
                font-weight: normal;
            }}
            QPushButton#OrdersSideBtn {{
                background-color: {surface_alt};
                color: {text if is_brutal else muted};
                border: {side_btn_border};
                border-radius: {side_btn_rad};
                padding: 4px 10px;
                font-size: {f12}px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#OrdersSideBtn:hover {{
                background-color: {hover_bg};
                color: {accent if is_brutal else text};
                border-color: {"#181818" if is_brutal else border_soft};
            }}
            QPushButton#OrdersSideBtn:pressed {{
                background-color: {surface_pressed};
            }}
            QPushButton#OrdersSideBtn:checked {{
                background-color: {accent};
                color: {accent_fg};
                border: {"2px solid #181818" if is_brutal else f"1px solid {accent}"};
                font-weight: bold;
            }}
            QPushButton#OrdersSideBtn:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QPushButton#OrdersHighFilterPill {{
                background-color: {high_pill_bg};
                color: {high_pill_fg};
                border: 1px solid {high_pill_bd};
                border-radius: {pill_rad};
                padding: 2px 10px;
                font-size: {f11}px;
                font-weight: bold;
                outline: none;
            }}
            QPushButton#OrdersHighFilterPill:hover {{
                background-color: {high_pill_hover_bg};
                border-color: #EA580C;
                color: {high_pill_hover_fg};
            }}
            QPushButton#OrdersHighFilterPill:pressed {{
                background-color: rgba(234, 88, 12, 180);
                border-color: #FED7AA;
            }}
            QPushButton#OrdersHighFilterPill:checked {{
                background-color: #EA580C;
                color: #FFFFFF;
                border: 1.5px solid {"#181818" if is_brutal else "#FED7AA"};
            }}
            QPushButton#OrdersHighFilterPill:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QPushButton#OrdersLowFilterPill {{
                background-color: {low_pill_bg};
                color: {low_pill_fg};
                border: 1px solid {low_pill_bd};
                border-radius: {pill_rad};
                padding: 2px 10px;
                font-size: {f11}px;
                font-weight: bold;
                outline: none;
            }}
            QPushButton#OrdersLowFilterPill:hover {{
                background-color: {low_pill_hover_bg};
                border-color: #E11D48;
                color: {low_pill_hover_fg};
            }}
            QPushButton#OrdersLowFilterPill:pressed {{
                background-color: rgba(225, 29, 72, 180);
                border-color: #FECDD3;
            }}
            QPushButton#OrdersLowFilterPill:checked {{
                background-color: #E11D48;
                color: #FFFFFF;
                border: 1.5px solid {"#181818" if is_brutal else "#FECDD3"};
            }}
            QPushButton#OrdersLowFilterPill:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QMenu#MyOrdersContextMenu {{
                background-color: {surface};
                color: {text};
                border: 1px solid {border_soft};
                border-radius: 6px;
                padding: 4px 0px;
                font-size: {f12}px;
            }}
            QMenu#MyOrdersContextMenu::item {{
                padding: 6px 14px;
                background-color: transparent;
            }}
            QMenu#MyOrdersContextMenu::item:selected {{
                background-color: {hover_bg};
                color: {accent};
            }}
            QMenu#MyOrdersContextMenu::separator {{
                height: 1px;
                background-color: {border_dim};
                margin: 4px 8px;
            }}
            QPushButton#MarketPriceChip {{
                background-color: {surface_hdr};
                color: {accent};
                border: 1px solid {border_dim};
                border-radius: 4px;
                padding: 1px 6px;
                min-height: {price_pill_min_h}px;
                font-size: {f11}px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#MarketPriceChip:hover {{
                background-color: {hover_bg};
                border-color: {accent};
                color: {text};
            }}
            QPushButton#MarketPriceChip:pressed {{
                background-color: {surface_pressed};
            }}
            QPushButton#MarketPriceChip:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QTableWidget#MyOrdersTable {{
                background-color: {"#FFFFFF" if is_brutal else bg};
                alternate-background-color: {surface_alt};
                color: {text};
                {card_border_css}
                font-size: {f12}px;
                selection-background-color: {hover_bg};
                selection-color: {text};
                outline: none;
            }}
            QTableWidget#MyOrdersTable::item {{
                padding: 4px 6px;
                border-bottom: 1px solid {border_dim};
            }}
            QTableWidget#MyOrdersTable QHeaderView::section {{
                background-color: {surface_hdr};
                color: {accent};
                border: none;
                border-bottom: 1px solid {border_soft};
                padding: 6px 6px;
                font-size: {f12}px;
                font-weight: bold;
                outline: none;
            }}
            QTableWidget#MyOrdersTable QHeaderView::section:hover {{
                background-color: {hover_bg};
                color: {text};
            }}
            QTableWidget#MyOrdersTable QHeaderView::section:pressed {{
                background-color: {surface_pressed};
            }}
            QCheckBox#MyOrdersVisibleChk {{
                spacing: 6px;
                color: {text};
                font-size: {f12}px;
                outline: none;
            }}
            QCheckBox#MyOrdersVisibleChk::indicator {{
                width: 16px;
                height: 16px;
                border-radius: 4px;
                border: 1.5px solid {border};
                background-color: {surface_alt};
            }}
            QCheckBox#MyOrdersVisibleChk::indicator:hover {{
                border-color: {accent};
            }}
            QCheckBox#MyOrdersVisibleChk::indicator:checked {{
                background-color: {accent};
                border-color: {accent};
            }}
            """
        )
        if hasattr(self, "_chk_visible_only") and isinstance(self._chk_visible_only, _CheckMarkCheckBox):
            self._chk_visible_only.set_check_color(accent_fg)

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        self._schedule_autofit_columns()

    def _schedule_autofit_columns(self) -> None:
        if not hasattr(self, "_autofit_timer") or self._autofit_timer is None:
            self._autofit_timer = QTimer(self)
            self._autofit_timer.setSingleShot(True)
            self._autofit_timer.setInterval(0)
            self._autofit_timer.timeout.connect(self._run_autofit_columns)
        self._autofit_timer.start()

    def _run_autofit_columns(self) -> None:
        if not self.isVisible():
            return
        if self._order_type_filter == "riven" and self._table.rowCount() > 0:
            self._sync_riven_row_heights()
        elif not self._is_auction_mode():
            self._apply_default_order_column_widths(force=True)
            if self._table.rowCount() > 0:
                self._sync_order_row_heights()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        w = self.width()
        if w > 0:
            want_compact = w < 780
            if want_compact != self._compact_toolbar:
                self._compact_toolbar = want_compact
                self._retranslate_chrome()
        if self._order_type_filter == "riven" and self._table.rowCount() > 0:
            self._sync_riven_row_heights()
        elif not self._is_auction_mode():
            self._apply_default_order_column_widths(force=True)
            if self._table.rowCount() > 0:
                self._sync_order_row_heights()

    def _apply_default_order_column_widths(self, force: bool = False) -> None:
        if self._is_auction_mode():
            return
        if self._order_col_widths_initialized and not force:
            return
        vp_w = self._table.viewport().width()
        if vp_w < 160:
            vp_w = max(360, self.width() - 28)
        avail = max(160, vp_w - 2)
        w_qty = max(40, int(avail * 0.09))
        w_price = max(48, int(avail * 0.12))
        w_mkt = max(116, int(avail * 0.44))
        w_name = avail - w_qty - w_price - w_mkt
        if w_name < max(88, int(avail * 0.28)):
            w_qty = max(36, int(avail * 0.09))
            w_price = max(44, int(avail * 0.12))
            w_mkt = max(100, int(avail * 0.44))
            w_name = max(76, avail - w_qty - w_price - w_mkt)
        self._table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._table.setColumnWidth(self._COL_NAME, w_name)
        self._table.setColumnWidth(self._COL_QTY, w_qty)
        self._table.setColumnWidth(self._COL_MY_PRICE, w_price)
        self._table.setColumnWidth(self._COL_MARKET, w_mkt)
        self._order_col_widths_initialized = True

    def _sync_order_row_heights(self) -> None:
        if self._is_auction_mode() or self._syncing_row_heights:
            return
        self._syncing_row_heights = True
        try:
            col0_w = max(90, self._table.columnWidth(self._COL_NAME))
            col3_w = max(110, self._table.columnWidth(self._COL_MARKET))
            min_h = max(48, int(self._fpx(13) * 3.7))
            for row_idx in range(self._table.rowCount()):
                row_h = min_h
                name_w = self._table.cellWidget(row_idx, self._COL_NAME)
                if name_w is not None:
                    name_w.setFixedWidth(col0_w)
                    lay = name_w.layout()
                    if lay is not None:
                        lay.activate()
                        nh = lay.totalHeightForWidth(col0_w)
                        if nh <= 0:
                            nh = name_w.sizeHint().height()
                    else:
                        nh = name_w.sizeHint().height()
                    name_w.setMinimumWidth(0)
                    name_w.setMaximumWidth(16777215)
                    row_h = max(row_h, int(nh) + 10)
                mkt_w = self._table.cellWidget(row_idx, self._COL_MARKET)
                if mkt_w is not None:
                    mkt_w.setFixedWidth(col3_w)
                    lay_m = mkt_w.layout()
                    if lay_m is not None:
                        lay_m.activate()
                        mh = lay_m.totalHeightForWidth(col3_w)
                        if mh <= 0:
                            mh = mkt_w.sizeHint().height()
                    else:
                        mh = mkt_w.sizeHint().height()
                    mkt_w.setMinimumWidth(0)
                    mkt_w.setMaximumWidth(16777215)
                    row_h = max(row_h, int(mh) + 6)
                self._table.setRowHeight(row_idx, row_h)
        finally:
            self._syncing_row_heights = False

    def _sync_riven_row_heights(self) -> None:
        if self._order_type_filter != "riven":
            return
        vp_w = max(240, self._table.viewport().width())
        min_h = max(72, int(self._fpx(13) * 5.2))
        for row_idx in range(self._table.rowCount()):
            cw = self._table.cellWidget(row_idx, 0)
            if cw is None:
                continue
            cw.setFixedWidth(vp_w)
            lay = cw.layout()
            if lay is not None:
                lay.activate()
                h = lay.totalHeightForWidth(vp_w)
                if h <= 0:
                    h = cw.sizeHint().height()
            else:
                h = cw.sizeHint().height()
            cw.setMinimumWidth(0)
            cw.setMaximumWidth(16777215)
            self._table.setRowHeight(row_idx, max(min_h, int(h) + 6))

    def _on_toggle_drawer(self, checked: bool) -> None:
        self._drawer_expanded = bool(checked)
        self._filter_drawer.setVisible(self._drawer_expanded)
        self._update_drawer_toggle_btn()

    def _update_drawer_toggle_btn(self) -> None:
        if not hasattr(self, "_btn_toggle_drawer"):
            return
        lang = self._lang
        busy_or_filtered = bool(self.is_market_sync_running) or bool(self._deviation_filter)
        if self._drawer_expanded:
            txt = _t(lang, "收起 ▴", "Hide ▴")
        elif busy_or_filtered:
            txt = _t(lang, "更多 • ▾", "More • ▾")
        else:
            txt = _t(lang, "更多 ▾", "More ▾")
        self._btn_toggle_drawer.setText(txt)
        self._btn_toggle_drawer.setToolTip(
            _t(lang, "展开或收起 ID、状态、筛选开关与汇总栏", "Toggle IGN, status, filters & summary bar")
        )
        if not self._drawer_expanded and busy_or_filtered:
            accent = str(self._theme_tokens()["accent"])
            self._btn_toggle_drawer.setStyleSheet(f"border-color: {accent}; color: {accent}; font-weight: bold;")
        else:
            self._btn_toggle_drawer.setStyleSheet("")

    def _retranslate_chrome(self) -> None:
        lang = self._lang
        compact = self._compact_toolbar
        self._update_drawer_toggle_btn()
        self._update_whisper_push_btn()
        self._lbl_ign.setText("ID:" if compact else _t(lang, "游戏 ID：", "IGN:"))
        self._inp_ign.setPlaceholderText(
            _t(lang, "输入游戏 ID (WM 用户名)", "Enter Warframe IGN")
        )
        self._btn_apply_ign.setText(_t(lang, "绑定", "Bind"))
        self._btn_jump_settings.setText("⚙" if compact else _t(lang, "设置", "Settings"))
        self._btn_jump_settings.setToolTip(
            _t(lang, "跳转到设置页配置游戏 ID 与 EE.log 监听", "Jump to Settings to configure IGN & EE.log")
        )
        self._btn_refresh_orders.setText("⟳" if compact else _t(lang, "⟳ 刷新挂单", "⟳ Orders"))
        self._btn_refresh_orders.setToolTip(_t(lang, "刷新挂单（同时清空搜索词）", "Refresh Orders (clears search)"))
        self._chk_visible_only.setText("👁" if compact else _t(lang, "仅可见", "Visible"))
        self._chk_visible_only.setToolTip(
            _t(lang, "仅显示对外可见 (Visible) 的挂单", "Show only publicly visible orders")
        )
        self._inp_search.setPlaceholderText(
            _t(lang, "搜索物品（中 / 英文）...", "Search item (EN / ZH)...")
        )

        self._validate_sort_key_for_mode()
        self._sync_filter_buttons()
        self._update_headers()
        self._update_status_line()

    def _validate_sort_key_for_mode(self) -> None:
        if self._order_type_filter in ("riven", "lich"):
            valid_keys = {"name", "price", "quantity"}
        else:
            valid_keys = {"name", "price", "quantity", "diff", "volume_48h"}
        if self._sort_key not in valid_keys:
            self._sort_key = "name"
            self._sort_desc = False

    def _update_headers(self) -> None:
        lang = self._lang
        arrow = " ↓" if self._sort_desc else " ↑"
        hdr = self._table.horizontalHeader()
        if self._order_type_filter == "riven":
            hdr.setVisible(False)
            hdr.setSectionResizeMode(self._COL_NAME, QHeaderView.ResizeMode.Stretch)
            cols = [
                _t(lang, "紫卡拍卖", "Riven Auctions"),
                "",
                "",
                "",
            ]
            self._table.setHorizontalHeaderLabels(cols)
            return
        hdr.setVisible(True)
        if self._order_type_filter == "lich":
            hdr.setSectionResizeMode(self._COL_NAME, QHeaderView.ResizeMode.Stretch)
            hdr.setSectionResizeMode(self._COL_MARKET, QHeaderView.ResizeMode.Stretch)
            cols = [
                _t(lang, "武器 / 类型", "Weapon / Type") + (arrow if self._sort_key == "name" else ""),
                _t(lang, "元素 / 加成", "Element / %") + (arrow if self._sort_key == "quantity" else ""),
                _t(lang, "起拍 / 一口价", "Start / Buyout") + (arrow if self._sort_key == "price" else ""),
                _t(lang, "幻纹 / 备注", "Ephemera / Note"),
            ]
            self._table.setHorizontalHeaderLabels(cols)
            return
        for _col in (self._COL_NAME, self._COL_QTY, self._COL_MY_PRICE, self._COL_MARKET):
            hdr.setSectionResizeMode(_col, QHeaderView.ResizeMode.Fixed)
        market_hdr = (
            _t(lang, "7天均价 · 48h成交", "7d Avg · 48h Vol") + arrow
            if self._sort_key == "volume_48h"
            else _t(lang, "7天出售均价 / 偏离", "7d Sold Avg / Diff")
            + (arrow if self._sort_key == "diff" else "")
        )
        cols = [
            _t(lang, "物品名称", "Item") + (arrow if self._sort_key == "name" else ""),
            _t(lang, "数量", "Qty") + (arrow if self._sort_key == "quantity" else ""),
            _t(lang, "价格", "Price") + (arrow if self._sort_key == "price" else ""),
            market_hdr,
        ]
        self._table.setHorizontalHeaderLabels(cols)

    def _sync_ign_input(self) -> None:
        self._inp_ign.blockSignals(True)
        self._inp_ign.setText(self._ign)
        self._inp_ign.blockSignals(False)

    def _sync_filter_buttons(self) -> None:
        lang = self._lang
        sell_cnt = sum(1 for o in self._orders if o.order_type == "sell" and (o.visible or not self._visible_only))
        buy_cnt = sum(1 for o in self._orders if o.order_type == "buy" and (o.visible or not self._visible_only))
        riven_cnt = sum(
            1 for a in self._auctions if a.category == "riven" and (a.visible or not self._visible_only)
        )
        lich_cnt = sum(
            1 for a in self._auctions if a.category == "lich" and (a.visible or not self._visible_only)
        )

        for btn in (self._btn_side_sell, self._btn_side_buy, self._btn_side_riven, self._btn_side_lich):
            btn.blockSignals(True)
        self._btn_side_sell.setChecked(self._order_type_filter == "sell")
        self._btn_side_buy.setChecked(self._order_type_filter == "buy")
        self._btn_side_riven.setChecked(self._order_type_filter == "riven")
        self._btn_side_lich.setChecked(self._order_type_filter == "lich")
        compact = self._compact_toolbar
        self._btn_side_sell.setToolTip(_t(lang, f"出售挂单 ({sell_cnt})", f"Sell Orders ({sell_cnt})"))
        self._btn_side_buy.setToolTip(_t(lang, f"求购挂单 ({buy_cnt})", f"Buy Orders ({buy_cnt})"))
        self._btn_side_riven.setToolTip(_t(lang, f"紫卡拍卖 ({riven_cnt})", f"Riven Auctions ({riven_cnt})"))
        self._btn_side_lich.setToolTip(_t(lang, f"玄骸拍卖 ({lich_cnt})", f"Lich Auctions ({lich_cnt})"))
        tokens = self._theme_tokens()
        is_brutal = bool(tokens["is_paper_brutal"])
        active_ic_col = str(tokens["accent_fg"])
        idle_ic_col = str(tokens["text"]) if is_brutal else str(tokens["text_muted"])
        im = IconManager.instance()
        side_glyphs = (
            (self._btn_side_sell, "tag", False),
            (self._btn_side_buy, "cart", False),
            (self._btn_side_riven, "mod", True),
            (self._btn_side_lich, "skull", False),
        )
        for btn, glyph, use_tinted in side_glyphs:
            btn.setIconSize(QSize(15, 15))
            ic_col = active_ic_col if btn.isChecked() else idle_ic_col
            if use_tinted:
                btn.setIcon(im.get_tinted_qicon(glyph, size=15, color_hex=ic_col, active=btn.isChecked()))
            else:
                btn.setIcon(im.get_mono_glyph_icon(glyph, size=15, color_hex=ic_col))
        if compact:
            self._btn_side_sell.setText(f"{sell_cnt}" if self._orders_loaded_once else "")
            self._btn_side_buy.setText(f"{buy_cnt}" if self._orders_loaded_once else "")
            self._btn_side_riven.setText(f"{riven_cnt}" if self._auctions_loaded_once else "")
            self._btn_side_lich.setText(f"{lich_cnt}" if self._auctions_loaded_once else "")
        else:
            self._btn_side_sell.setText(
                _t(lang, f"出售 ({sell_cnt})", f"Sell ({sell_cnt})")
                if self._orders_loaded_once
                else _t(lang, "出售 (Sell)", "Sell")
            )
            self._btn_side_buy.setText(
                _t(lang, f"求购 ({buy_cnt})", f"Buy ({buy_cnt})")
                if self._orders_loaded_once
                else _t(lang, "求购 (Buy)", "Buy")
            )
            self._btn_side_riven.setText(
                _t(lang, f"紫卡拍卖 ({riven_cnt})", f"Rivens ({riven_cnt})")
                if self._auctions_loaded_once
                else _t(lang, "紫卡拍卖 (0)", "Rivens (0)")
            )
            self._btn_side_lich.setText(
                _t(lang, f"玄骸拍卖 ({lich_cnt})", f"Liches ({lich_cnt})")
                if self._auctions_loaded_once
                else _t(lang, "玄骸拍卖 (0)", "Liches (0)")
            )
        for btn in (self._btn_side_sell, self._btn_side_buy, self._btn_side_riven, self._btn_side_lich):
            btn.blockSignals(False)
        self._btn_refresh_prices.setVisible(not self._is_auction_mode())

    def _sync_deviation_filter_buttons(self) -> None:
        self._btn_filter_high.blockSignals(True)
        self._btn_filter_low.blockSignals(True)
        self._btn_filter_high.setChecked(self._deviation_filter == "high")
        self._btn_filter_low.setChecked(self._deviation_filter == "low")
        self._btn_filter_high.blockSignals(False)
        self._btn_filter_low.blockSignals(False)

    def _update_status_line(self) -> None:
        self._update_drawer_toggle_btn()
        lang = self._lang
        running_q = self.is_market_sync_running
        paused_q = self.is_market_sync_paused

        compact = self._compact_toolbar
        if running_q:
            self._btn_refresh_prices.setIcon(QIcon())
            self._btn_refresh_prices.setText("⏹" if compact else _t(lang, "⏹ 停止", "⏹ Stop"))
            self._btn_refresh_prices.setToolTip(_t(lang, "停止均价同步", "Stop market price sync"))
        else:
            tokens = self._theme_tokens()
            self._btn_refresh_prices.setIconSize(QSize(15, 15))
            self._btn_refresh_prices.setIcon(
                IconManager.instance().get_mono_glyph_icon("chart", size=15, color_hex=str(tokens["text"]))
            )
            self._btn_refresh_prices.setText("" if compact else _t(lang, "刷新均价", "Avg"))
            self._btn_refresh_prices.setToolTip(_t(lang, "刷新全部挂单的市场均价", "Refresh market average prices"))

        if self._orders_fetching:
            self._lbl_status.setText(_t(lang, "拉取挂单中...", "Loading orders..."))
            self._sync_progress.hide()
            return

        if running_q and self._queue_total > 0:
            if paused_q or self._queue_paused_notice:
                self._lbl_status.setText(
                    _t(
                        lang,
                        f"已暂停 ({self._queue_done}/{self._queue_total})",
                        f"Paused ({self._queue_done}/{self._queue_total})",
                    )
                )
            elif self._queue_phase == "volume":
                self._lbl_status.setText(
                    _t(
                        lang,
                        f"同步 48h 成交量: {self._queue_done}/{self._queue_total}...",
                        f"Syncing 48h vol: {self._queue_done}/{self._queue_total}...",
                    )
                )
            else:
                self._lbl_status.setText(
                    _t(
                        lang,
                        f"同步均价: {self._queue_done}/{self._queue_total}...",
                        f"Syncing avg: {self._queue_done}/{self._queue_total}...",
                    )
                )
            self._sync_progress.setRange(0, max(1, self._queue_total))
            self._sync_progress.setValue(min(self._queue_done, self._queue_total))
            self._sync_progress.show()
            if not paused_q:
                self._spinner.show()
                self._spinner.start()
            else:
                self._spinner.stop()
                self._spinner.hide()
            return

        self._spinner.stop()
        self._spinner.hide()
        self._sync_progress.hide()

        if not self._ign:
            self._lbl_status.setText(_t(lang, "未绑定游戏 ID", "IGN not bound"))
            return

        ts_txt = (
            datetime.fromtimestamp(self._last_orders_wall_ts).strftime("%H:%M:%S")
            if self._last_orders_wall_ts > 0.0
            else "--:--:--"
        )
        if self._orders_fetch_status == "rate_limited" or self._queue_rate_limited:
            self._lbl_status.setText(
                _t(lang, f"更新 {ts_txt} · 限流冷却中", f"{ts_txt} · 429 cooldown")
            )
        elif self._orders_fetch_status == "not_found":
            self._lbl_status.setText(_t(lang, f"未找到用户「{self._ign}」", f"User '{self._ign}' not found"))
        elif self._orders_fetch_status == "error":
            self._lbl_status.setText(_t(lang, "拉取失败，请重试", "Fetch failed — retry"))
        elif self._orders_loaded_once:
            self._lbl_status.setText(_t(lang, f"上次更新 {ts_txt}", f"Updated {ts_txt}"))
        else:
            self._lbl_status.setText(_t(lang, "点击刷新同步挂单", "Click Orders to sync"))

    # ---- Data Resolution, Filtering & Sorting ----

    def _resolve_order_view(self, order: WMUserOrder) -> _OrderRowView:
        entry = None
        if order.item_id:
            entry = self._dict.lookup_by_id(order.item_id)
        if entry is None and order.item_slug:
            entry = self._dict.lookup_by_slug(order.item_slug)

        slug = (order.item_slug or (entry.slug if entry else "")).strip().lower()
        en_name = (entry.en_name if entry and entry.en_name else slug.replace("_", " ").title() or order.item_id)
        zh_name = (entry.zh_name if entry and entry.zh_name else en_name)
        max_rank = entry.max_rank if entry is not None else None

        market = None
        vol_48h: Optional[int] = None
        avg_7d: Optional[float] = None
        stats_loaded = False
        if slug:
            market = self._market_cache.get_cached_top10(
                slug,
                order_type=order.order_type,
                mod_rank=order.mod_rank,
                subtype=order.subtype if is_meaningful_subtype(order.subtype) else "",
            )
            if market is None and slug in self._slug_error_status:
                market = WMMarketTop10Summary(
                    item_slug=slug,
                    order_type=order.order_type,
                    mod_rank=order.mod_rank,
                    subtype=order.subtype,
                    status=self._slug_error_status[slug],
                )
            vol_48h = self._volume_cache.get_cached_48h_volume(slug, mod_rank=order.mod_rank, allow_stale=True)
            avg_7d = self._volume_cache.get_cached_7d_avg(slug, mod_rank=order.mod_rank, allow_stale=True)
            stats_loaded = self._volume_cache.has_fresh_7d_entry(slug, mod_rank=order.mod_rank)

        dev = compute_price_deviation(order.platinum, avg_7d) if avg_7d is not None else None
        return _OrderRowView(
            order=order,
            slug=slug,
            zh_name=zh_name,
            en_name=en_name,
            max_rank=max_rank,
            market=market,
            deviation=dev,
            volume_48h=vol_48h,
            avg_7d=avg_7d,
            stats_loaded=stats_loaded,
        )

    def _build_filtered_sorted_views(self) -> Tuple[List[_OrderRowView], List[_OrderRowView]]:
        """Return `(displayed_views, base_views_before_deviation_filter)`."""
        q = self._search_text.lower()
        base_views: List[_OrderRowView] = []
        for o in self._orders:
            if o.order_type != self._order_type_filter:
                continue
            if self._visible_only and not o.visible:
                continue
            v = self._resolve_order_view(o)
            if q:
                if q not in v.zh_name.lower() and q not in v.en_name.lower() and q not in v.slug.lower():
                    continue
            base_views.append(v)

        if self._deviation_filter == "high":
            views = [v for v in base_views if v.deviation is not None and v.deviation.level == "high"]
        elif self._deviation_filter == "low":
            views = [v for v in base_views if v.deviation is not None and v.deviation.level == "low"]
        else:
            views = list(base_views)

        use_zh = _is_zh(self._lang)
        if self._sort_key == "name":
            if use_zh:
                views.sort(
                    key=lambda v: (
                        chinese_pinyin_sort_key(v.zh_name),
                        v.en_name.lower(),
                        -1 if v.order.mod_rank is None else v.order.mod_rank,
                    ),
                    reverse=self._sort_desc,
                )
            else:
                views.sort(
                    key=lambda v: (
                        v.en_name.lower(),
                        -1 if v.order.mod_rank is None else v.order.mod_rank,
                    ),
                    reverse=self._sort_desc,
                )
        elif self._sort_key == "price":
            views.sort(
                key=lambda v: (v.order.platinum, v.en_name.lower()),
                reverse=self._sort_desc,
            )
        elif self._sort_key == "quantity":
            views.sort(
                key=lambda v: (v.order.quantity, v.order.platinum),
                reverse=self._sort_desc,
            )
        elif self._sort_key == "diff":
            def _diff_sort_key(v: _OrderRowView) -> Tuple[int, float]:
                if v.deviation is None:
                    return (1, 0.0)
                val = v.deviation.diff_pct
                return (0, -val if self._sort_desc else val)

            views.sort(key=_diff_sort_key)
        elif self._sort_key == "volume_48h":
            def _vol_sort_key(v: _OrderRowView) -> Tuple[int, float]:
                if v.volume_48h is None:
                    return (1, 0.0)
                val = float(v.volume_48h)
                return (0, -val if self._sort_desc else val)

            views.sort(key=_vol_sort_key)

        return views, base_views

    def _rebuild_table(self) -> None:
        self._sync_filter_buttons()
        self._update_status_line()
        self._update_headers()
        if self._is_auction_mode():
            self._rebuild_auction_table()
            return
        self._rendered_auctions = []
        views, base_views = self._build_filtered_sorted_views()
        self._rendered_rows = views
        self._update_summary_bar(views, base_views)

        if not views:
            self._table.clearContents()
            self._table.setRowCount(0)
            self._table.hide()
            self._update_empty_state()
            self._empty_frame.show()
            return

        self._empty_frame.hide()
        self._table.show()
        self._table.setUpdatesEnabled(False)
        try:
            self._table.clearSpans()
            self._table.clearContents()
            self._table.setRowCount(0)
            self._table.setRowCount(len(views))
            self._apply_default_order_column_widths(force=True)
            row_h = max(48, int(self._fpx(13) * 3.7))
            for row_idx, view in enumerate(views):
                self._table.setRowHeight(row_idx, row_h)
                self._populate_row(row_idx, view)
            self._sync_order_row_heights()
        finally:
            self._table.setUpdatesEnabled(True)
        self._schedule_autofit_columns()

    # ---- Auction Resolution & Rendering (Riven / Lich / Sister / Coda) ----

    def _resolve_auction_view(self, auction: WMUserAuction) -> _AuctionRowView:
        slug = auction.weapon_url_name.strip().lower()
        entry = self._dict.lookup_by_slug(slug) if slug else None
        if entry is None and slug:
            entry = self._dict.lookup_by_name(slug.replace("_", " "))
        en_name = (
            entry.en_name
            if entry and entry.en_name
            else (slug.replace("_", " ").title() if slug else auction.adversary_name)
        )
        zh_name = entry.zh_name if entry and entry.zh_name else en_name
        if not en_name and not zh_name:
            if auction.item_type == "coda":
                en_name = "Technocyte Coda"
                zh_name = "1999 终幕体"
            elif auction.item_type == "sister":
                en_name = "Sister of Parvos"
                zh_name = "帕尔沃斯的姐妹"
            else:
                en_name = "Kuva Lich"
                zh_name = "赤毒玄骸"
        elem_zh, elem_en = resolve_element_display(auction.element)
        eph_zh, eph_en = (
            resolve_lich_ephemera_name(auction.item_type, auction.element, auction.ephemera_slug)
            if auction.having_ephemera
            else ("", "")
        )
        return _AuctionRowView(
            auction=auction,
            weapon_slug=slug,
            zh_name=zh_name,
            en_name=en_name,
            element_zh=elem_zh,
            element_en=elem_en,
            ephemera_zh=eph_zh,
            ephemera_en=eph_en,
        )

    def _build_filtered_sorted_auctions(self) -> List[_AuctionRowView]:
        cat = self._order_type_filter  # "riven" | "lich"
        q = self._search_text.lower()
        views: List[_AuctionRowView] = []
        for a in self._auctions:
            if a.category != cat:
                continue
            if self._visible_only and not a.visible:
                continue
            v = self._resolve_auction_view(a)
            if q:
                haystack_parts = [
                    v.zh_name,
                    v.en_name,
                    v.weapon_slug,
                    a.riven_name,
                    a.adversary_name,
                    v.element_zh,
                    v.element_en,
                    v.ephemera_zh,
                    v.ephemera_en,
                    a.note,
                ]
                for attr in a.attributes:
                    azh, aen, _ = resolve_riven_attr_display(attr.url_name)
                    haystack_parts.extend((azh, aen, attr.url_name))
                if not any(q in str(p or "").lower() for p in haystack_parts):
                    continue
            views.append(v)

        use_zh = _is_zh(self._lang)
        if self._sort_key == "price":
            views.sort(
                key=lambda v: (v.auction.effective_price, v.en_name.lower()),
                reverse=self._sort_desc,
            )
        elif self._sort_key == "quantity":
            if cat == "riven":
                views.sort(
                    key=lambda v: (
                        -1 if v.auction.re_rolls is None else v.auction.re_rolls,
                        v.auction.effective_price,
                    ),
                    reverse=self._sort_desc,
                )
            else:
                views.sort(
                    key=lambda v: (
                        -1 if v.auction.damage is None else v.auction.damage,
                        v.auction.effective_price,
                    ),
                    reverse=self._sort_desc,
                )
        else:
            if use_zh:
                views.sort(
                    key=lambda v: (chinese_pinyin_sort_key(v.zh_name), v.en_name.lower(), v.auction.riven_name.lower()),
                    reverse=self._sort_desc,
                )
            else:
                views.sort(
                    key=lambda v: (v.en_name.lower(), v.auction.riven_name.lower()),
                    reverse=self._sort_desc,
                )
        return views

    def _rebuild_auction_table(self) -> None:
        self._rendered_rows = []
        views = self._build_filtered_sorted_auctions()
        self._rendered_auctions = views

        lang = self._lang
        total_plat = sum(v.auction.effective_price for v in views)
        cat_lbl = (
            _t(lang, "紫卡拍卖", "Riven Auctions")
            if self._order_type_filter == "riven"
            else _t(lang, "玄骸拍卖", "Lich Auctions")
        )
        self._lbl_summary.setText(
            _t(
                lang,
                f"{cat_lbl} {len(views)} 项  ·  标价合计 {total_plat:,}",
                f"{cat_lbl}: {len(views)}  ·  Total {total_plat:,}",
            )
        )
        self._btn_filter_high.hide()
        self._btn_filter_low.hide()

        if not views:
            self._table.clearContents()
            self._table.setRowCount(0)
            self._table.hide()
            self._update_empty_state()
            self._empty_frame.show()
            return

        self._empty_frame.hide()
        self._table.show()
        self._table.setUpdatesEnabled(False)
        try:
            self._table.clearSpans()
            self._table.clearContents()
            self._table.setRowCount(0)
            self._table.setRowCount(len(views))
            if self._order_type_filter == "riven":
                min_h = max(72, int(self._fpx(13) * 5.2))
                for row_idx, view in enumerate(views):
                    self._table.setSpan(row_idx, 0, 1, 4)
                    card = self._build_riven_auction_card_widget(view)
                    self._table.setCellWidget(row_idx, 0, card)
                    self._table.setRowHeight(row_idx, min_h)
                self._sync_riven_row_heights()
            else:
                row_h = max(54, int(self._fpx(13) * 4.0))
                for row_idx, view in enumerate(views):
                    self._table.setRowHeight(row_idx, row_h)
                    self._populate_auction_row(row_idx, view)
        finally:
            self._table.setUpdatesEnabled(True)

    def _build_riven_auction_card_widget(self, view: _AuctionRowView) -> QWidget:
        """Multi-line adaptive card for Riven auctions (never clips on narrow panels)."""
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        t = resolve_safe_theme_tokens_from_colors(colors)
        text_hex = t["text"]
        accent_hex = t["accent_text"]
        muted_hex = t["text_muted"]
        pos_col = t["success_text"]
        neg_col = t["danger_text"]
        f13 = self._fpx(13)
        f12 = self._fpx(12)
        f11 = self._fpx(11)
        lang = self._lang
        use_zh = _is_zh(lang)
        a = view.auction

        box = QWidget(self._table)
        box.setStyleSheet("background: transparent;")
        outer = QVBoxLayout(box)
        outer.setContentsMargins(10, 7, 12, 7)
        outer.setSpacing(3)

        # Row 1: [Icon] Weapon + Riven suffix + (English name)  |  Price + Buyout/Start (no wrap)
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(8)

        primary = view.zh_name if use_zh else view.en_name
        secondary = view.en_name if use_zh else (view.zh_name if view.zh_name != view.en_name else "")
        auc_slug = str(getattr(a, "weapon_url_name", "") or "").strip().lower()
        auc_ic = IconManager.instance().create_clickable_icon(
            "mod",
            primary,
            wiki_name=view.en_name,
            slug=auc_slug,
            en_name=view.en_name,
            zh_name=view.zh_name,
            size=20,
            lang=lang,
            theme_colors=self._theme_colors,
            parent=box,
        )
        top_row.addWidget(auc_ic, 0, Qt.AlignmentFlag.AlignTop)

        title_parts = [f"<span style='color:{text_hex}; font-weight:600;'>{html.escape(primary)}</span>"]
        if a.riven_name:
            title_parts.append(
                f"<span style='color:{accent_hex}; font-weight:bold;'>{html.escape(a.riven_name.title())}</span>"
            )
        if secondary and secondary.lower() != primary.lower():
            title_parts.append(
                f"<span style='color:{muted_hex}; font-size:{f11}px;'>({html.escape(secondary)})</span>"
            )
        if not a.visible:
            title_parts.append(
                f"<span style='color:{muted_hex}; font-size:{f11}px;'>{html.escape(_t(lang, '[隐藏]', '[Hidden]'))}</span>"
            )
        lbl_title = QLabel(" ".join(title_parts), box)
        lbl_title.setTextFormat(Qt.TextFormat.RichText)
        lbl_title.setWordWrap(True)
        lbl_title.setStyleSheet(f"font-size: {f13}px; background: transparent; border: none;")
        top_row.addWidget(lbl_title, 1)

        if a.is_direct_sell or (a.buyout_price is not None and a.buyout_price == a.starting_price):
            p = a.buyout_price or a.starting_price
            price_num = f"{p}" if p > 0 else "-"
            price_tag = _t(lang, "一口价", "Direct")
            price_html = (
                f"<span style='white-space:nowrap; color:{accent_hex}; font-size:{f13}px; font-weight:bold;'>{html.escape(price_num)}</span>"
                f" <span style='white-space:nowrap; color:{muted_hex}; font-size:{f11}px;'>{html.escape(price_tag)}</span>"
            )
        else:
            start_txt = _t(lang, f"起拍 {a.starting_price}", f"Start {a.starting_price}") if a.starting_price > 0 else "-"
            bo_txt = (
                _t(lang, f"一口 {a.buyout_price}", f"BO {a.buyout_price}")
                if a.buyout_price is not None
                else _t(lang, "仅竞价", "Bid only")
            )
            price_html = (
                f"<span style='white-space:nowrap; color:{accent_hex}; font-size:{f12}px; font-weight:bold;'>{html.escape(start_txt)}</span>"
                f" <span style='white-space:nowrap; color:{muted_hex}; font-size:{f11}px;'>· {html.escape(bo_txt)}</span>"
            )
        lbl_price = QLabel(price_html, box)
        lbl_price.setTextFormat(Qt.TextFormat.RichText)
        lbl_price.setWordWrap(False)
        lbl_price.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        lbl_price.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Preferred)
        lbl_price.setStyleSheet("background: transparent; border: none;")
        top_row.addWidget(lbl_price, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(top_row)

        # Row 2: Rolls · MR · Rank · Polarity (wraps cleanly)
        meta_parts: List[str] = []
        if a.re_rolls is not None:
            meta_parts.append(_t(lang, f"{a.re_rolls} 洗", f"{a.re_rolls}r"))
        if a.mastery_level is not None:
            meta_parts.append(f"MR{a.mastery_level}")
        if a.mod_rank is not None:
            meta_parts.append(f"R{a.mod_rank}")
        pol_zh, pol_en = resolve_polarity_display(a.polarity)
        pol_txt = pol_zh if use_zh else pol_en
        if pol_txt and pol_txt != "-":
            meta_parts.append(pol_txt)
        lbl_meta = QLabel(" · ".join(meta_parts) if meta_parts else "-", box)
        lbl_meta.setWordWrap(True)
        lbl_meta.setStyleSheet(f"color: {muted_hex}; font-size: {f11}px; background: transparent; border: none;")
        outer.addWidget(lbl_meta)

        # Row 3-4: Positive / Negative attributes (natural wrap, never crushed to single chars)
        pos_chunks: List[str] = []
        neg_chunks: List[str] = []
        for attr in a.attributes:
            zh_n, en_n, unit = resolve_riven_attr_display(attr.url_name)
            label = zh_n if use_zh else en_n
            val_abs = abs(attr.value)
            val_str = f"{int(round(val_abs))}" if abs(val_abs - round(val_abs)) < 0.05 else f"{val_abs:.1f}"
            if attr.positive:
                pos_chunks.append(f"+{val_str}{unit} {label}")
            else:
                neg_chunks.append(f"-{val_str}{unit} {label}")
        if pos_chunks:
            pos_html = f" <span style='color:{muted_hex};'>·</span> ".join(
                f"<span style='white-space:nowrap;'>{html.escape(c)}</span>" for c in pos_chunks
            )
            lbl_pos = QLabel(pos_html, box)
            lbl_pos.setTextFormat(Qt.TextFormat.RichText)
            lbl_pos.setWordWrap(True)
            lbl_pos.setStyleSheet(f"color: {pos_col}; font-size: {f11}px; font-weight: 600; background: transparent; border: none;")
            outer.addWidget(lbl_pos)
        if neg_chunks:
            neg_html = f" <span style='color:{muted_hex};'>·</span> ".join(
                f"<span style='white-space:nowrap;'>{html.escape(c)}</span>" for c in neg_chunks
            )
            lbl_neg = QLabel(neg_html, box)
            lbl_neg.setTextFormat(Qt.TextFormat.RichText)
            lbl_neg.setWordWrap(True)
            lbl_neg.setStyleSheet(f"color: {neg_col}; font-size: {f11}px; font-weight: 600; background: transparent; border: none;")
            outer.addWidget(lbl_neg)
        return box

    def _build_auction_name_widget(self, view: _AuctionRowView) -> QWidget:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        text_hex = colors.get("text", "#F3ECFF")
        accent_hex = colors.get("accent", "#FFD166")
        muted_rgba = _rgba_str(text_hex, 0.58)
        f13 = self._fpx(13)
        f11 = self._fpx(11)
        use_zh = _is_zh(self._lang)
        a = view.auction

        box = QWidget()
        box.setStyleSheet("background: transparent;")
        outer = QHBoxLayout(box)
        outer.setContentsMargins(4, 2, 4, 2)
        outer.setSpacing(6)

        primary = view.zh_name if use_zh else view.en_name
        secondary = view.en_name if use_zh else (view.zh_name if view.zh_name != view.en_name else "")

        auc_slug = str(getattr(a, "weapon_url_name", "") or "").strip().lower()
        if a.item_type == "riven":
            auc_cat = "mod"
        else:
            auc_cat = infer_item_category_key(slug=auc_slug, en_name=view.en_name, zh_name=view.zh_name)
            if auc_cat == "default":
                auc_cat = "rifle"
        auc_ic = IconManager.instance().create_clickable_icon(
            auc_cat,
            primary,
            wiki_name=view.en_name,
            slug=auc_slug,
            en_name=view.en_name,
            zh_name=view.zh_name,
            size=20,
            lang=self._lang,
            theme_colors=self._theme_colors,
            parent=box,
        )
        outer.addWidget(auc_ic, 0, Qt.AlignmentFlag.AlignVCenter)

        lay = QVBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        outer.addLayout(lay, stretch=1)
        badges: List[str] = []
        if a.item_type == "riven" and a.riven_name:
            badges.append(
                f"<span style='color:{accent_hex}; font-weight:bold;'>{html.escape(a.riven_name.title())}</span>"
            )
        elif a.item_type in ("lich", "sister", "coda"):
            is_light = self._is_light_theme()
            tag_map = {
                "lich": (_t(self._lang, "[赤毒玄骸]", "[Lich]"), "#B91C1C" if is_light else "#FCA5A5"),
                "sister": (_t(self._lang, "[姐妹]", "[Sister]"), "#1D4ED8" if is_light else "#93C5FD"),
                "coda": (_t(self._lang, "[1999终幕体]", "[Coda]"), "#047857" if is_light else "#6EE7B7"),
            }
            t_txt, t_col = tag_map[a.item_type]
            badges.append(f"<span style='color:{t_col}; font-weight:bold;'>{html.escape(t_txt)}</span>")
        if not a.visible:
            hid_col = "#475569" if self._is_light_theme() else "#94A3B8"
            badges.append(f"<span style='color:{hid_col};'>{html.escape(_t(self._lang, '[隐藏]', '[Hidden]'))}</span>")
        badge_html = (" " + " ".join(badges)) if badges else ""

        lbl_main = QLabel(
            f"<span style='color:{text_hex}; font-weight:600;'>{html.escape(primary)}</span>{badge_html}"
        )
        lbl_main.setStyleSheet(f"font-size: {f13}px; background: transparent;")
        lbl_main.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(lbl_main)

        sub_parts: List[str] = []
        if secondary and secondary.lower() != primary.lower():
            sub_parts.append(secondary)
        if a.item_type != "riven" and a.adversary_name and a.adversary_name.lower() != primary.lower():
            sub_parts.append(a.adversary_name)
        if sub_parts:
            lbl_sub = QLabel(" · ".join(sub_parts))
            lbl_sub.setStyleSheet(f"color: {muted_rgba}; font-size: {f11}px; background: transparent;")
            lay.addWidget(lbl_sub)
        return box

    def _build_auction_meta_widget(self, view: _AuctionRowView) -> QWidget:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        text_hex = colors.get("text", "#F3ECFF")
        muted_rgba = _rgba_str(text_hex, 0.62)
        f12 = self._fpx(12)
        f11 = self._fpx(11)
        lang = self._lang
        use_zh = _is_zh(lang)
        a = view.auction

        box = QWidget()
        box.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(1)

        if a.item_type == "riven":
            line1_parts: List[str] = []
            if a.re_rolls is not None:
                line1_parts.append(_t(lang, f"{a.re_rolls} 洗", f"{a.re_rolls}r"))
            if a.mastery_level is not None:
                line1_parts.append(f"MR{a.mastery_level}")
            if a.mod_rank is not None:
                line1_parts.append(f"R{a.mod_rank}")
            lbl1 = QLabel(" · ".join(line1_parts) if line1_parts else "-")
            lbl1.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl1.setStyleSheet(f"color: {text_hex}; font-size: {f12}px; font-weight: 600; background: transparent;")
            lay.addWidget(lbl1)

            pol_zh, pol_en = resolve_polarity_display(a.polarity)
            lbl2 = QLabel(pol_zh if use_zh else pol_en)
            lbl2.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl2.setStyleSheet(f"color: {muted_rgba}; font-size: {f11}px; background: transparent;")
            lay.addWidget(lbl2)
        else:
            elem_txt = view.element_zh if use_zh else view.element_en
            elem_colors = {
                "heat": "#FB923C",
                "cold": "#7DD3FC",
                "electricity": "#C084FC",
                "electric": "#C084FC",
                "toxin": "#4ADE80",
                "magnetic": "#60A5FA",
                "radiation": "#FACC15",
                "impact": "#E2E8F0",
            }
            ecol = elem_colors.get(a.element.lower(), text_hex)
            if a.damage is not None and elem_txt:
                txt = f"{elem_txt} {a.damage}%"
            elif a.damage is not None:
                txt = f"{a.damage}%"
            elif elem_txt:
                txt = elem_txt
            else:
                txt = "-"
            lbl1 = QLabel(txt)
            lbl1.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl1.setStyleSheet(f"color: {ecol}; font-size: {f12}px; font-weight: bold; background: transparent;")
            lay.addWidget(lbl1)
        return box

    def _build_auction_price_widget(self, view: _AuctionRowView) -> QWidget:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        accent_hex = colors.get("accent", "#FFD166")
        muted_rgba = _rgba_str(colors.get("text", "#F3ECFF"), 0.60)
        f12 = self._fpx(12)
        f11 = self._fpx(11)
        lang = self._lang
        a = view.auction

        box = QWidget()
        box.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(1)

        if a.is_direct_sell or (a.buyout_price is not None and a.buyout_price == a.starting_price):
            p = a.buyout_price or a.starting_price
            lbl1 = QLabel(f"{p}" if p > 0 else "-")
            lbl1.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl1.setStyleSheet(f"color: {accent_hex}; font-size: {f12}px; font-weight: bold; background: transparent;")
            lay.addWidget(lbl1)
            lbl2 = QLabel(_t(lang, "一口价", "Direct"))
            lbl2.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl2.setStyleSheet(f"color: {muted_rgba}; font-size: {f11}px; background: transparent;")
            lay.addWidget(lbl2)
        else:
            start_txt = _t(lang, f"起拍 {a.starting_price}", f"Start {a.starting_price}") if a.starting_price > 0 else "-"
            lbl1 = QLabel(start_txt)
            lbl1.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl1.setStyleSheet(f"color: {accent_hex}; font-size: {f12}px; font-weight: bold; background: transparent;")
            lay.addWidget(lbl1)
            bo_txt = (
                _t(lang, f"一口 {a.buyout_price}", f"BO {a.buyout_price}")
                if a.buyout_price is not None
                else _t(lang, "仅竞价", "Bid only")
            )
            lbl2 = QLabel(bo_txt)
            lbl2.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl2.setStyleSheet(f"color: {muted_rgba}; font-size: {f11}px; background: transparent;")
            lay.addWidget(lbl2)
        return box

    def _build_auction_detail_widget(self, view: _AuctionRowView) -> QWidget:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        text_hex = colors.get("text", "#F3ECFF")
        muted_rgba = _rgba_str(text_hex, 0.60)
        f11 = self._fpx(11)
        lang = self._lang
        use_zh = _is_zh(lang)
        a = view.auction

        box = QWidget()
        box.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(1)

        is_light = self._is_light_theme()
        if a.item_type == "riven":
            pos_chunks: List[str] = []
            neg_chunks: List[str] = []
            for attr in a.attributes:
                zh_n, en_n, unit = resolve_riven_attr_display(attr.url_name)
                label = zh_n if use_zh else en_n
                val_abs = abs(attr.value)
                val_str = f"{int(round(val_abs))}" if abs(val_abs - round(val_abs)) < 0.05 else f"{val_abs:.1f}"
                if attr.positive:
                    pos_chunks.append(f"+{val_str}{unit} {label}")
                else:
                    neg_chunks.append(f"-{val_str}{unit} {label}")
            if pos_chunks:
                pos_html = " <span style='color:#64748B;'>·</span> ".join(
                    f"<span style='white-space:nowrap;'>{html.escape(c)}</span>" for c in pos_chunks
                )
                lbl_pos = QLabel(pos_html)
                lbl_pos.setTextFormat(Qt.TextFormat.RichText)
                lbl_pos.setWordWrap(True)
                pos_col = "#047857" if is_light else "#86EFAC"
                lbl_pos.setStyleSheet(f"color: {pos_col}; font-size: {f11}px; font-weight: 600; background: transparent;")
                lay.addWidget(lbl_pos)
            if neg_chunks:
                neg_html = " <span style='color:#64748B;'>·</span> ".join(
                    f"<span style='white-space:nowrap;'>{html.escape(c)}</span>" for c in neg_chunks
                )
                lbl_neg = QLabel(neg_html)
                lbl_neg.setTextFormat(Qt.TextFormat.RichText)
                lbl_neg.setWordWrap(True)
                neg_col = "#BE123C" if is_light else "#FDA4AF"
                lbl_neg.setStyleSheet(f"color: {neg_col}; font-size: {f11}px; font-weight: 600; background: transparent;")
                lay.addWidget(lbl_neg)
            if not pos_chunks and not neg_chunks:
                lbl_empty = QLabel("-")
                lbl_empty.setStyleSheet(f"color: {muted_rgba}; font-size: {f11}px; background: transparent;")
                lay.addWidget(lbl_empty)
        else:
            if a.having_ephemera:
                eph_txt = view.ephemera_zh if use_zh else view.ephemera_en
                lbl_e = QLabel(f"✦ {eph_txt}")
                eph_col = "#B45309" if is_light else "#FDE047"
                lbl_e.setStyleSheet(f"color: {eph_col}; font-size: {f11}px; font-weight: bold; background: transparent;")
                lay.addWidget(lbl_e)
            else:
                lbl_e = QLabel(_t(lang, "无幻纹", "No Ephemera"))
                lbl_e.setStyleSheet(f"color: {muted_rgba}; font-size: {f11}px; background: transparent;")
                lay.addWidget(lbl_e)
            if a.note:
                note_short = a.note.replace("\n", " ").strip()
                if len(note_short) > 48:
                    note_short = note_short[:45] + "..."
                lbl_n = QLabel(note_short)
                lbl_n.setStyleSheet(f"color: {muted_rgba}; font-size: {f11}px; background: transparent;")
                lay.addWidget(lbl_n)
        return box

    def _populate_auction_row(self, row_idx: int, view: _AuctionRowView) -> None:
        self._table.setCellWidget(row_idx, self._COL_NAME, self._build_auction_name_widget(view))
        self._table.setCellWidget(row_idx, self._COL_QTY, self._build_auction_meta_widget(view))
        self._table.setCellWidget(row_idx, self._COL_MY_PRICE, self._build_auction_price_widget(view))
        self._table.setCellWidget(row_idx, self._COL_MARKET, self._build_auction_detail_widget(view))

    def _update_summary_bar(
        self,
        displayed_views: Sequence[_OrderRowView],
        base_views: Sequence[_OrderRowView],
    ) -> None:
        lang = self._lang
        total_plat = sum(v.order.platinum * v.order.quantity for v in displayed_views)
        high_cnt = sum(1 for v in base_views if v.deviation is not None and v.deviation.level == "high")
        low_cnt = sum(1 for v in base_views if v.deviation is not None and v.deviation.level == "low")
        side_txt = _t(lang, "出售", "Sell") if self._order_type_filter == "sell" else _t(lang, "求购", "Buy")

        self._lbl_summary.setText(
            _t(
                lang,
                f"{side_txt} {len(displayed_views)} 项  ·  合计 {total_plat:,}",
                f"{side_txt}: {len(displayed_views)}  ·  Total {total_plat:,}",
            )
        )

        # Interactive clickable high / low filter pills
        self._btn_filter_high.setText(_t(lang, f"▲ 偏高 {high_cnt}", f"▲ High {high_cnt}"))
        self._btn_filter_high.setToolTip(
            _t(lang, "点击仅显示偏高挂单，再次点击恢复全部", "Click to filter High-priced orders (click again to clear)")
        )
        self._btn_filter_high.setVisible(high_cnt > 0 or self._deviation_filter == "high")

        self._btn_filter_low.setText(_t(lang, f"▼ 偏低 {low_cnt}", f"▼ Low {low_cnt}"))
        self._btn_filter_low.setToolTip(
            _t(lang, "点击仅显示偏低挂单，再次点击恢复全部", "Click to filter Low-priced orders (click again to clear)")
        )
        self._btn_filter_low.setVisible(low_cnt > 0 or self._deviation_filter == "low")

        self._sync_deviation_filter_buttons()

    def _update_empty_state(self) -> None:
        lang = self._lang
        if not self._ign:
            self._lbl_empty_title.setText(_t(lang, "尚未设置 Warframe 游戏 ID", "Warframe IGN Not Configured"))
            self._lbl_empty_sub.setText(
                _t(
                    lang,
                    "在上方输入你的游戏内 ID 并点击「绑定」（无需登录 warframe.market 账号或 Token），\n启动游戏时也可自动从 EE.log 无感识别。",
                    "Enter your in-game name above and click Bind (zero login / zero tokens required).\nIGN is also auto-detected from EE.log when Warframe starts.",
                )
            )
            return
        if self._orders_fetching:
            self._lbl_empty_title.setText(_t(lang, "正在从 warframe.market 拉取公开挂单...", "Fetching public orders from warframe.market..."))
            self._lbl_empty_sub.setText("")
            return
        if self._orders_fetch_status == "not_found":
            self._lbl_empty_title.setText(_t(lang, f"未在 warframe.market 找到玩家「{self._ign}」", f"Player '{self._ign}' not found on warframe.market"))
            self._lbl_empty_sub.setText(
                _t(lang, "请确认拼写与 WM 用户名一致（不含跨平台 #数字 后缀）。", "Check spelling matches your WM profile username (without #digits).")
            )
            return
        if self._orders_fetch_status == "rate_limited":
            self._lbl_empty_title.setText(_t(lang, "WM 接口触发限流保护（HTTP 429）", "WM API Rate-Limited (HTTP 429)"))
            self._lbl_empty_sub.setText(_t(lang, "请等待十几秒后再点击「刷新挂单」。", "Please wait ~15 seconds before refreshing again."))
            self._empty_action_kind = "retry"
            self._btn_empty_action.setText(_t(lang, "🔄 立即重试", "🔄 Retry Now"))
            self._btn_empty_action.show()
            return
        if self._orders_fetch_status == "error":
            self._lbl_empty_title.setText(_t(lang, "网络连接超时或请求失败", "Network Timeout or Request Error"))
            self._lbl_empty_sub.setText(_t(lang, "请检查网络连接后点击「刷新挂单」重试。", "Check your connection and click Orders to retry."))
            self._empty_action_kind = "retry"
            self._btn_empty_action.setText(_t(lang, "🔄 立即重试", "🔄 Retry Now"))
            self._btn_empty_action.show()
            return
        if self._deviation_filter in ("high", "low"):
            lbl = _t(lang, "偏高", "High") if self._deviation_filter == "high" else _t(lang, "偏低", "Low")
            self._lbl_empty_title.setText(_t(lang, f"当前筛选条件下没有{lbl}挂单", f"No {lbl}-priced orders match current filters"))
            self._lbl_empty_sub.setText(_t(lang, "再次点击汇总栏中的筛选胶囊可恢复显示全部挂单。", "Click the active filter pill again to restore all orders."))
            self._empty_action_kind = "clear"
            self._btn_empty_action.setText(_t(lang, "✕ 清空筛选", "✕ Clear Filters"))
            self._btn_empty_action.show()
            return
        if self._search_text:
            self._lbl_empty_title.setText(_t(lang, f"未找到匹配「{self._search_text}」的挂单", f"No orders matching '{self._search_text}'"))
            self._lbl_empty_sub.setText(_t(lang, "可清空搜索框或切换上方分类标签。", "Clear search or switch category tabs."))
            self._empty_action_kind = "clear"
            self._btn_empty_action.setText(_t(lang, "✕ 清空筛选", "✕ Clear Filters"))
            self._btn_empty_action.show()
            return
        self._empty_action_kind = ""
        self._btn_empty_action.hide()
        if self._order_type_filter == "riven":
            self._lbl_empty_title.setText(_t(lang, "当前没有紫卡拍卖", "No active Riven auctions"))
            self._lbl_empty_sub.setText(
                _t(lang, "可点击「刷新挂单」同步，或取消勾选「仅可见」查看隐藏拍卖。", "Click Orders to sync, or uncheck Visible.")
            )
            return
        if self._order_type_filter == "lich":
            self._lbl_empty_title.setText(_t(lang, "当前没有玄骸 / 姐妹 / 终幕体拍卖", "No active Lich / Sister / Coda auctions"))
            self._lbl_empty_sub.setText(
                _t(lang, "可点击「刷新挂单」同步，或取消勾选「仅可见」查看隐藏拍卖。", "Click Orders to sync, or uncheck Visible.")
            )
            return
        side_label = _t(lang, "出售", "selling") if self._order_type_filter == "sell" else _t(lang, "求购", "buying")
        self._lbl_empty_title.setText(_t(lang, f"当前没有{side_label}挂单", f"No active {side_label} orders"))
        self._lbl_empty_sub.setText(
            _t(lang, "可切换出售/求购筛选，或取消勾选「仅可见」查看隐藏挂单。", "Try switching Sell/Buy or unchecking Visible.")
        )

    def _format_rank_badge(self, view: _OrderRowView) -> str:
        lang = self._lang
        r = view.order.mod_rank
        if r is None:
            return ""
        if view.max_rank is not None and view.max_rank > 0 and r >= view.max_rank:
            return _t(lang, f"[满级 R{r}]", f"[Max R{r}]")
        return f"[R{r}]"

    def _format_subtype_badge(self, view: _OrderRowView) -> str:
        """Return formatted subtype badge, filtering out meaningless 'regular' subtype."""
        if not is_meaningful_subtype(view.order.subtype):
            return ""
        return f"[{view.order.subtype.strip().title()}]"

    def _build_name_widget(self, view: _OrderRowView) -> QWidget:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        text_hex = colors.get("text", "#F3ECFF")
        accent_hex = colors.get("accent", "#FFD166")
        muted_rgba = _rgba_str(text_hex, 0.58)

        f13 = self._fpx(13)
        f11 = self._fpx(11)
        use_zh = _is_zh(self._lang)

        primary = view.zh_name if use_zh else view.en_name
        secondary = view.en_name if use_zh else (view.zh_name if view.zh_name != view.en_name else "")
        rank_badge = self._format_rank_badge(view)
        hidden_badge = _t(self._lang, "[隐藏]", "[Hidden]") if not view.order.visible else ""
        sub_badge = self._format_subtype_badge(view)

        box = QWidget()
        box.setStyleSheet("background: transparent;")
        outer = QHBoxLayout(box)
        outer.setContentsMargins(4, 4, 6, 4)
        outer.setSpacing(6)

        ic_lbl = IconManager.instance().create_clickable_icon(
            infer_item_category_key(
                slug=view.slug,
                en_name=view.en_name,
                zh_name=view.zh_name,
                mod_rank=view.order.mod_rank,
            ),
            primary,
            wiki_name=view.en_name,
            slug=view.slug,
            en_name=view.en_name,
            zh_name=view.zh_name,
            size=20,
            lang=self._lang,
            theme_colors=self._theme_colors,
            parent=box,
        )
        outer.addWidget(ic_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

        lay = QVBoxLayout()
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(1)
        outer.addLayout(lay, stretch=1)

        tokens = self._theme_tokens()
        rank_col = str(tokens["danger_text"]) if bool(tokens["is_light"]) else str(tokens["accent_text"])
        sub_col = str(tokens["info_text"])
        hid_col = str(tokens["text_muted"])
        text_hex = str(tokens["text"])
        muted_rgba = str(tokens["text_muted"])

        badges = []
        if rank_badge:
            badges.append(
                f"<span style='color:{rank_col}; font-weight:bold; white-space:nowrap;'>{html.escape(rank_badge)}</span>"
            )
        if sub_badge:
            badges.append(
                f"<span style='color:{sub_col}; font-weight:600; white-space:nowrap;'>{html.escape(sub_badge)}</span>"
            )
        if hidden_badge:
            badges.append(
                f"<span style='color:{hid_col}; white-space:nowrap;'>{html.escape(hidden_badge)}</span>"
            )
        badge_html = (" " + " ".join(badges)) if badges else ""

        safe_primary = html.escape(primary)
        lbl_main = QLabel(f"<span style='color:{text_hex}; font-weight:600;'>{safe_primary}</span>{badge_html}")
        lbl_main.setStyleSheet(f"font-size: {f13}px; background: transparent; border: none;")
        lbl_main.setTextFormat(Qt.TextFormat.RichText)
        lbl_main.setWordWrap(True)
        lay.addWidget(lbl_main)

        if secondary and secondary.lower() != primary.lower():
            lbl_sub = QLabel(secondary)
            lbl_sub.setWordWrap(True)
            lbl_sub.setStyleSheet(f"color: {muted_rgba}; font-size: {f11}px; background: transparent; border: none;")
            lay.addWidget(lbl_sub)

        return box

    def _build_volume_label(self, view: _OrderRowView, muted_hex: str) -> QLabel:
        lang = self._lang
        f10 = self._fpx(10)
        vol = view.volume_48h
        if vol is None:
            txt = _t(lang, "48h --", "48h --")
            color = muted_hex
        elif vol <= 0:
            txt = _t(lang, "48h 暂无成交", "48h: 0 sold")
            color = muted_hex
        else:
            txt = _t(lang, f"48h 成交 {vol} 件", f"48h: {vol} sold")
            color = str(self._theme_tokens()["info_text"])
        lbl = QLabel(txt)
        lbl.setStyleSheet(f"color: {color}; font-size: {f10}px; background: transparent; border: none;")
        return lbl

    def _build_market_widget(self, view: _OrderRowView) -> QWidget:
        lang = self._lang
        tokens = self._theme_tokens()
        text_hex = str(tokens["text"])
        muted_hex = str(tokens["text_muted"])

        f12 = self._fpx(12)
        f11 = self._fpx(11)

        box = QWidget()
        box.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(box)
        lay.setContentsMargins(4, 3, 12, 3)
        lay.setSpacing(2)

        m = view.market
        if m is None and view.avg_7d is None and not view.stats_loaded:
            txt = (
                _t(lang, "等待同步...", "Queued...")
                if self.is_market_sync_running
                else _t(lang, "点击刷新均价", "Click Avg")
            )
            lbl = QLabel(txt)
            lbl.setStyleSheet(f"color: {muted_hex}; font-size: {f11}px; background: transparent;")
            lay.addWidget(lbl)
            lay.addWidget(self._build_volume_label(view, muted_hex))
            return box

        if m is not None and m.status == "rate_limited" and view.avg_7d is None and not view.stats_loaded:
            lbl = QLabel(_t(lang, "限流保护 · 稍后重试", "429 · retry later"))
            rl_col = str(tokens["warning_text"])
            lbl.setStyleSheet(f"color: {rl_col}; font-size: {f11}px; background: transparent; border: none;")
            lay.addWidget(lbl)
            lay.addWidget(self._build_volume_label(view, muted_hex))
            return box

        # Line 1: 7d Closed (Sold) Avg + clickable Best Price chip
        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(6)

        is_sell = view.order.order_type == "sell"
        best_label = _t(lang, "最低", "Min") if is_sell else _t(lang, "最高", "Max")

        if view.avg_7d is not None:
            avg_str = _fmt_price(view.avg_7d)
            lbl_avg = QLabel(_t(lang, f"7天均价 {avg_str}", f"7d Avg {avg_str}"))
            lbl_avg.setStyleSheet(f"color: {text_hex}; font-size: {f12}px; font-weight: 600; background: transparent;")
            lbl_avg.setToolTip(
                _t(
                    lang,
                    "基于近 7 天已成交 (出售) 数据的成交量加权均价",
                    "Volume-weighted avg of closed sales over the last 7 days",
                )
            )
        elif not view.stats_loaded and self.is_market_sync_running:
            lbl_avg = QLabel(_t(lang, "7天均价 同步中...", "7d Avg syncing..."))
            lbl_avg.setStyleSheet(f"color: {muted_hex}; font-size: {f11}px; background: transparent;")
        else:
            lbl_avg = QLabel(_t(lang, "7天均价 -", "7d Avg -"))
            lbl_avg.setStyleSheet(f"color: {muted_hex}; font-size: {f11}px; background: transparent;")
            lbl_avg.setToolTip(
                _t(
                    lang,
                    "近 7 天暂无已成交记录",
                    "No closed sales recorded in the last 7 days",
                )
            )
        top_row.addWidget(lbl_avg)

        if m is not None and m.status == "ok" and m.best_price is not None and m.best_price > 0:
            best_p = int(m.best_price)
            btn_best = QPushButton(f"{best_label} {best_p}")
            btn_best.setObjectName("MarketPriceChip")
            btn_best.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_best.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_best.setToolTip(
                _t(
                    lang,
                    (
                        f"点击复制 {best_p}p 到剪贴板（当前在线最低卖价），切回网页直接 Ctrl+V 改价"
                        if is_sell
                        else f"点击复制 {best_p}p 到剪贴板（当前在线最高买价），切回网页直接 Ctrl+V 改价"
                    ),
                    (
                        f"Click to copy {best_p}p to clipboard (lowest online sell) — Ctrl+V on warframe.market"
                        if is_sell
                        else f"Click to copy {best_p}p to clipboard (highest online buy) — Ctrl+V on warframe.market"
                    ),
                )
            )
            btn_best.clicked.connect(lambda _=False, p=best_p: self._copy_target_price(p, undercut=False))
            top_row.addWidget(btn_best)
        elif m is not None and m.status == "no_data":
            lbl_none = QLabel(_t(lang, "暂无在线", "No ingame"))
            lbl_none.setStyleSheet(f"color: {muted_hex}; font-size: {f11}px; background: transparent;")
            top_row.addWidget(lbl_none)

        top_row.addStretch(1)
        lay.addLayout(top_row)

        # Line 2: Deviation badge + 48h closed trade volume
        bot_row = QHBoxLayout()
        bot_row.setContentsMargins(0, 0, 0, 0)
        bot_row.setSpacing(6)

        dev = view.deviation
        if dev is not None:
            pct_str = f"{dev.diff_pct:+.0f}%"
            if dev.level == "normal":
                dev_color = str(tokens["success_text"])
                dev_txt = _t(lang, f"✓ 持平 ({pct_str})", f"✓ Fair ({pct_str})")
            elif dev.level == "high":
                dev_color = str(tokens["warning_text"]) if is_sell else str(tokens["danger_text"])
                hint = _t(lang, "偏高", "High")
                dev_txt = f"▲ {pct_str} {hint}"
            elif dev.level == "low":
                dev_color = str(tokens["danger_text"]) if is_sell else str(tokens["info_text"])
                hint = _t(lang, "偏低·防卖亏", "Low!") if is_sell else _t(lang, "偏低", "Low")
                dev_txt = f"⚠ {pct_str} {hint}" if is_sell else f"▼ {pct_str} {hint}"
            elif dev.level == "slightly_high":
                dev_color = str(tokens["warning_text"])
                dev_txt = _t(lang, f"略高 ({pct_str})", f"Slight High ({pct_str})")
            else:
                dev_color = str(tokens["info_text"])
                dev_txt = _t(lang, f"略低 ({pct_str})", f"Slight Low ({pct_str})")

            lbl_dev = QLabel(dev_txt)
            lbl_dev.setStyleSheet(
                f"color: {dev_color}; font-size: {f11}px; font-weight: bold; background: transparent; border: none;"
            )
            bot_row.addWidget(lbl_dev)

        bot_row.addWidget(self._build_volume_label(view, muted_hex))
        bot_row.addStretch(1)
        lay.addLayout(bot_row)

        return box

    def _populate_row(self, row_idx: int, view: _OrderRowView) -> None:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        accent_hex = colors.get("accent", "#FFD166")

        self._table.setCellWidget(row_idx, self._COL_NAME, self._build_name_widget(view))

        self._table.removeCellWidget(row_idx, self._COL_QTY)
        qty_item = QTableWidgetItem(f"×{view.order.quantity}")
        qty_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self._table.setItem(row_idx, self._COL_QTY, qty_item)

        self._table.removeCellWidget(row_idx, self._COL_MY_PRICE)
        price_item = QTableWidgetItem(f"{view.order.platinum}")
        price_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        price_item.setForeground(QColor(accent_hex))
        f = price_item.font()
        f.setBold(True)
        price_item.setFont(f)
        self._table.setItem(row_idx, self._COL_MY_PRICE, price_item)

        self._table.setCellWidget(row_idx, self._COL_MARKET, self._build_market_widget(view))

    # ---- Market & Volume Queue Control ----

    def _collect_sync_targets(
        self,
        *,
        only_missing_prices: bool,
    ) -> Tuple[List[Tuple[str, str]], List[Tuple[str, Optional[int], str]]]:
        """Collect deduplicated Phase 1 price targets and Phase 2 48h volume targets."""
        price_targets: List[Tuple[str, str]] = []
        seen_price: set[str] = set()
        vol_targets: List[Tuple[str, Optional[int], str]] = []
        seen_vol: set[Tuple[str, Optional[int]]] = set()

        for o in self._orders:
            if o.order_type != self._order_type_filter:
                continue
            if self._visible_only and not o.visible:
                continue
            v = self._resolve_order_view(o)
            if not v.slug:
                continue
            label = v.zh_name if _is_zh(self._lang) else v.en_name
            if v.slug not in seen_price:
                if not only_missing_prices or not self._market_cache.has_fresh_slug(v.slug):
                    seen_price.add(v.slug)
                    price_targets.append((v.slug, label))
            vkey = (v.slug, o.mod_rank)
            if vkey not in seen_vol and (
                not only_missing_prices or not self._volume_cache.has_fresh_7d_entry(v.slug, mod_rank=o.mod_rank)
            ):
                seen_vol.add(vkey)
                vol_targets.append((v.slug, o.mod_rank, label))

        return price_targets, vol_targets

    def _start_market_queue(self, *, force_refresh_prices: bool, only_if_missing: bool) -> None:
        price_targets, vol_targets = self._collect_sync_targets(only_missing_prices=only_if_missing)
        if not price_targets and not vol_targets:
            self._update_status_line()
            return

        if force_refresh_prices:
            self._slug_error_status.clear()
        self._queue_rate_limited = False
        self._cancel_market_queue()

        self._queue_gen += 1
        gen = self._queue_gen
        self._queue_phase = "price" if price_targets else "volume"
        self._queue_done = 0
        self._queue_total = len(price_targets) if price_targets else len(vol_targets)
        self._queue_paused_notice = not self._tab_active

        worker = WMMarketQueueWorker(
            generation=gen,
            price_targets=price_targets,
            volume_targets=vol_targets,
            force_refresh_prices=force_refresh_prices,
            market_cache=self._market_cache,
            volume_cache=self._volume_cache,
            start_paused=not self._tab_active,
            parent=self,
        )
        worker.slug_synced.connect(self._on_queue_slug_synced)
        self._btn_refresh_prices.setEnabled(False)
        worker.volume_synced.connect(self._on_queue_volume_synced)
        worker.progress_updated.connect(self._on_queue_progress)
        worker.queue_finished.connect(self._on_queue_finished)
        worker.finished.connect(lambda w=worker: self._cleanup_queue_worker(w))
        self._queue_worker = worker
        self._update_status_line()
        worker.start()

    def _cancel_market_queue(self, *, wait_ms: int = 0) -> None:
        w = self._queue_worker
        self._queue_worker = None
        self._queue_done = 0
        self._queue_total = 0
        self._queue_paused_notice = False
        if w is not None:
            for sig in (w.slug_synced, w.volume_synced, w.progress_updated, w.queue_finished):
                try:
                    sig.disconnect()
                except Exception:
                    pass
            w.cancel()
            if wait_ms > 0 and w.isRunning():
                try:
                    w.finished.disconnect()
                except Exception:
                    pass
                w.setParent(None)
                if not w.wait(wait_ms) and w.isRunning():
                    _retain_orphan_worker(w)
            elif w.isRunning():
                self._retired_queue_workers.append(w)

    # ---- Worker Slots ----

    def _on_orders_fetched(
        self,
        gen: int,
        status: str,
        orders_obj: object,
        _from_cache: bool,
        wall_ts: float,
    ) -> None:
        if gen != self._orders_gen:
            return
        self._orders_fetching = False
        self._btn_refresh_orders.setEnabled(True)
        self._btn_apply_ign.setEnabled(True)
        self._orders_fetch_status = status

        if status == "ok" and isinstance(orders_obj, list):
            self._orders = list(orders_obj)
            self._orders_loaded_once = True
            self._last_orders_wall_ts = wall_ts if wall_ts > 0.0 else time.time()
            self._rebuild_table()
            if self._tab_active and self._auto_fetch and self._orders and not self._is_auction_mode():
                self._start_market_queue(force_refresh_prices=False, only_if_missing=True)
        else:
            if status == "not_found":
                self._orders = []
                self._orders_loaded_once = False
            self._rebuild_table()

    def _on_auctions_fetched(
        self,
        gen: int,
        status: str,
        auctions_obj: object,
        _from_cache: bool,
        wall_ts: float,
    ) -> None:
        if gen != self._orders_gen:
            return
        self._auctions_fetch_status = status
        if status == "ok" and isinstance(auctions_obj, list):
            self._auctions = list(auctions_obj)
            self._auctions_loaded_once = True
            if wall_ts > self._last_orders_wall_ts:
                self._last_orders_wall_ts = wall_ts
            self._sync_filter_buttons()
            if self._is_auction_mode():
                self._rebuild_table()
        elif status == "not_found":
            self._auctions = []
            self._auctions_loaded_once = False
            self._sync_filter_buttons()
            if self._is_auction_mode():
                self._rebuild_table()

    def _cleanup_orders_worker(self, worker: WMUserOrdersFetchWorker) -> None:
        if worker in self._orders_workers:
            self._orders_workers.remove(worker)
        worker.deleteLater()

    def _on_queue_slug_synced(self, gen: int, slug: str, status: str) -> None:
        if gen != self._queue_gen:
            return
        if status == "ok":
            self._slug_error_status.pop(slug, None)
        elif status in ("rate_limited", "error"):
            self._slug_error_status[slug] = status
            if status == "rate_limited":
                self._queue_rate_limited = True
        if self._is_auction_mode():
            return

        # Re-sort / re-filter if currently sorting by diff or filtering by high/low deviation
        if self._sort_key == "diff" or self._deviation_filter != "all":
            self._rebuild_table()
            return

        updated_any = False
        for row_idx, old_view in enumerate(self._rendered_rows):
            if old_view.slug == slug:
                new_view = self._resolve_order_view(old_view.order)
                self._rendered_rows[row_idx] = new_view
                if row_idx < self._table.rowCount():
                    self._table.setCellWidget(row_idx, self._COL_MARKET, self._build_market_widget(new_view))
                updated_any = True
        if updated_any:
            views, base_views = self._build_filtered_sorted_views()
            self._update_summary_bar(views, base_views)

    def _on_queue_volume_synced(self, gen: int, slug: str, status: str) -> None:
        if gen != self._queue_gen:
            return
        if status == "rate_limited":
            self._queue_rate_limited = True
        if self._is_auction_mode():
            return
        if self._sort_key in ("volume_48h", "diff") or self._deviation_filter != "all":
            self._rebuild_table()
            return
        updated_any = False
        for row_idx, old_view in enumerate(self._rendered_rows):
            if old_view.slug == slug:
                new_view = self._resolve_order_view(old_view.order)
                self._rendered_rows[row_idx] = new_view
                if row_idx < self._table.rowCount():
                    self._table.setCellWidget(row_idx, self._COL_MARKET, self._build_market_widget(new_view))
                updated_any = True
        if updated_any:
            views, base_views = self._build_filtered_sorted_views()
            self._update_summary_bar(views, base_views)

    def _on_queue_progress(self, gen: int, phase: str, done: int, total: int, _label: str) -> None:
        if gen != self._queue_gen:
            return
        self._queue_phase = phase
        self._queue_done = int(done)
        self._queue_total = int(total)
        self._update_status_line()

    def _on_queue_finished(self, gen: int, hit_rate_limit: bool, cancelled: bool) -> None:
        if gen != self._queue_gen:
            return
        if hit_rate_limit:
            self._queue_rate_limited = True
        self._queue_worker = None
        self._queue_paused_notice = False
        self._btn_refresh_prices.setEnabled(True)
        self._update_status_line()
        if self._is_auction_mode():
            return
        if self._orders:
            if any(not v.stats_loaded or v.market is None for v in self._rendered_rows):
                self._rebuild_table()
            elif not cancelled:
                views, base_views = self._build_filtered_sorted_views()
                self._update_summary_bar(views, base_views)
            self._schedule_autofit_columns()

    def _cleanup_queue_worker(self, worker: WMMarketQueueWorker) -> None:
        if worker is self._queue_worker:
            self._queue_worker = None
            self._btn_refresh_prices.setEnabled(True)
        if worker in self._retired_queue_workers:
            self._retired_queue_workers.remove(worker)
        worker.deleteLater()
        self._update_status_line()

    # ---- Interactive Slots ----

    def _commit_ign_from_input(self, *, emit_only_if_changed: bool = False) -> None:
        cleaned = self._inp_ign.text().strip()
        if emit_only_if_changed and cleaned == self._ign:
            return
        changed = cleaned != self._ign
        self._ign = cleaned
        if changed:
            self._orders_gen += 1
            self._orders_fetching = False
            self._btn_refresh_orders.setEnabled(True)
            self._btn_apply_ign.setEnabled(True)
            self._cancel_market_queue()
            self._orders = []
            self._orders_loaded_once = False
            self._orders_fetch_status = ""
            self._auctions = []
            self._auctions_loaded_once = False
            self._auctions_fetch_status = ""
            self._last_orders_wall_ts = 0.0
            self._slug_error_status.clear()
            self._deviation_filter = "all"
            self.wm_ign_changed.emit(cleaned)

    def _on_ign_apply_clicked(self) -> None:
        self._commit_ign_from_input(emit_only_if_changed=False)
        if self._ign:
            self.refresh_orders(force=True)
        else:
            self._rebuild_table()

    def _on_visible_only_toggled(self, checked: bool) -> None:
        self._visible_only = bool(checked)
        self._rebuild_table()

    def _on_empty_action_clicked(self) -> None:
        if self._empty_action_kind == "retry":
            self.refresh_orders(force=True)
        elif self._empty_action_kind == "clear":
            self._deviation_filter = "all"
            self._btn_filter_high.setChecked(False)
            self._btn_filter_low.setChecked(False)
            if self._inp_search.text():
                self._inp_search.clear()
            else:
                self._rebuild_table()

    def _on_filter_high_clicked(self, checked: bool) -> None:
        self.set_deviation_filter("high" if checked else "all")

    def _on_filter_low_clicked(self, checked: bool) -> None:
        self.set_deviation_filter("low" if checked else "all")

    def _on_search_text_changed(self, text: str) -> None:
        self._search_text = str(text or "").strip()
        self._rebuild_table()

    def _on_header_clicked(self, logical_index: int) -> None:
        if self._is_auction_mode() and logical_index == self._COL_MARKET:
            return
        if logical_index == self._COL_MARKET and self._sort_key == "volume_48h":
            self._sort_desc = not self._sort_desc
            self._update_headers()
            self._rebuild_table()
        else:
            col_to_sort = {
                self._COL_NAME: "name",
                self._COL_QTY: "quantity",
                self._COL_MY_PRICE: "price",
                self._COL_MARKET: "diff",
            }
            target = col_to_sort.get(logical_index)
            if not target:
                return
            if self._sort_key == target:
                self._sort_desc = not self._sort_desc
            else:
                self._sort_key = target
                self._sort_desc = target in ("price", "quantity", "diff")
            self._update_headers()
            self._rebuild_table()
        if getattr(self, "_habits_settings", None) is not None:
            self._habits_settings.my_orders_sort_key = self._sort_key
            self._habits_settings.my_orders_sort_asc = not self._sort_desc
            try:
                from src.settings_manager import update_ui_habit_fields

                update_ui_habit_fields(
                    my_orders_sort_key=self._sort_key,
                    my_orders_sort_asc=not self._sort_desc,
                )
            except Exception:
                pass

    def _on_table_double_clicked(self, row: int, _col: int) -> None:
        if self._is_auction_mode():
            if 0 <= row < len(self._rendered_auctions):
                self._open_wm_auction_page(self._rendered_auctions[row].auction.auction_id)
            return
        if 0 <= row < len(self._rendered_rows):
            self._open_wm_item_page(self._rendered_rows[row].slug)

    def _build_table_context_menu(self, row: int) -> Optional[QMenu]:
        lang = self._lang
        if self._is_auction_mode():
            if not (0 <= row < len(self._rendered_auctions)):
                return None
            aview = self._rendered_auctions[row]
            from src.settings_manager import build_themed_menu_qss

            menu = QMenu(self)
            menu.setObjectName("MyOrdersContextMenu")
            menu.setStyleSheet(build_themed_menu_qss(self._theme_colors, self._fpx(12)))
            act_copy = QAction(_t(lang, "复制交易文本", "Copy Trade Text"), menu)
            act_copy.triggered.connect(lambda _=False, v=aview: self._copy_auction_trade_text(v))
            menu.addAction(act_copy)
            act_open = QAction(_t(lang, "在浏览器打开 WM 拍卖详情页", "Open WM Auction Page"), menu)
            act_open.triggered.connect(
                lambda _=False, aid=aview.auction.auction_id: self._open_wm_auction_page(aid)
            )
            menu.addAction(act_open)
            return menu

        if not (0 <= row < len(self._rendered_rows)):
            return None
        view = self._rendered_rows[row]

        from src.settings_manager import build_themed_menu_qss

        menu = QMenu(self)
        menu.setObjectName("MyOrdersContextMenu")
        menu.setStyleSheet(build_themed_menu_qss(self._theme_colors, self._fpx(12)))
        act_copy_en = QAction(_t(lang, f"复制英文名：{view.en_name}", f"Copy EN: {view.en_name}"), menu)
        act_copy_en.triggered.connect(lambda _=False, v=view: self._copy_item_name(v, prefer_zh=False))
        menu.addAction(act_copy_en)

        if view.zh_name and view.zh_name != view.en_name:
            act_copy_zh = QAction(_t(lang, f"复制中文名：{view.zh_name}", f"Copy ZH: {view.zh_name}"), menu)
            act_copy_zh.triggered.connect(lambda _=False, v=view: self._copy_item_name(v, prefer_zh=True))
            menu.addAction(act_copy_zh)

        if view.market is not None and view.market.status == "ok" and view.market.best_price:
            best_p = int(view.market.best_price)
            is_sell = view.order.order_type == "sell"
            step_p = max(1, best_p - 1) if is_sell else (best_p + 1)
            menu.addSeparator()
            act_copy_best = QAction(
                _t(
                    lang,
                    f"复制市场最低价：{best_p}" if is_sell else f"复制市场最高价：{best_p}",
                    f"Copy Min Price: {best_p}" if is_sell else f"Copy Max Price: {best_p}",
                ),
                menu,
            )
            act_copy_best.triggered.connect(lambda _=False, p=best_p: self._copy_target_price(p, undercut=False))
            menu.addAction(act_copy_best)

            act_copy_step = QAction(
                _t(
                    lang,
                    f"复制压价目标：{step_p}（最低价 -1）" if is_sell else f"复制加价目标：{step_p}（最高价 +1）",
                    f"Copy Undercut: {step_p} (Min - 1)" if is_sell else f"Copy Overbid: {step_p} (Max + 1)",
                ),
                menu,
            )
            act_copy_step.triggered.connect(lambda _=False, p=step_p: self._copy_target_price(p, undercut=True))
            menu.addAction(act_copy_step)

        menu.addSeparator()
        act_open = QAction(_t(lang, "在浏览器打开 warframe.market 页面", "Open warframe.market Page"), menu)
        act_open.triggered.connect(lambda _=False, s=view.slug: self._open_wm_item_page(s))
        menu.addAction(act_open)

        if view.slug:
            act_refresh_one = QAction(_t(lang, "刷新此物品市场均价与成交量", "Refresh Item Avg & 48h Vol"), menu)
            act_refresh_one.triggered.connect(lambda _=False, v=view: self._refresh_single_slug(v))
            menu.addAction(act_refresh_one)

        return menu

    def _on_table_context_menu(self, pos) -> None:
        row = self._table.rowAt(pos.y())
        menu = self._build_table_context_menu(row)
        if menu is None:
            return
        try:
            menu.exec(self._table.viewport().mapToGlobal(pos))
        finally:
            menu.deleteLater()

    def _refresh_single_slug(self, view: _OrderRowView) -> None:
        if not view.slug:
            return
        self._slug_error_status.pop(view.slug, None)
        self._cancel_market_queue()
        self._queue_gen += 1
        gen = self._queue_gen
        self._queue_phase = "price"
        self._queue_done = 0
        self._queue_total = 1
        label = view.zh_name if _is_zh(self._lang) else view.en_name
        vol_targets = [(view.slug, view.order.mod_rank, label)]
        worker = WMMarketQueueWorker(
            generation=gen,
            price_targets=[(view.slug, label)],
            volume_targets=vol_targets,
            force_refresh_prices=True,
            market_cache=self._market_cache,
            volume_cache=self._volume_cache,
            start_paused=False,
            parent=self,
        )
        worker.slug_synced.connect(self._on_queue_slug_synced)
        self._btn_refresh_prices.setEnabled(False)
        worker.volume_synced.connect(self._on_queue_volume_synced)
        worker.progress_updated.connect(self._on_queue_progress)
        worker.queue_finished.connect(self._on_queue_finished)
        worker.finished.connect(lambda w=worker: self._cleanup_queue_worker(w))
        self._queue_worker = worker
        self._update_status_line()
        worker.start()

    def _copy_item_name(self, view: _OrderRowView, *, prefer_zh: bool) -> None:
        text = (view.zh_name if prefer_zh else view.en_name) or view.en_name or view.zh_name
        if not text:
            return
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        self._show_toast(_t(self._lang, f"✓ 已复制：{text}", f"✓ Copied: {text}"))

    def _copy_target_price(self, price: int, *, undercut: bool = False) -> None:
        p = max(1, int(price))
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(str(p))
        if undercut:
            self._show_toast(_t(self._lang, f"✓ 已复制改价目标：{p}", f"✓ Copied target: {p}"))
        else:
            self._show_toast(_t(self._lang, f"✓ 已复制价格：{p}", f"✓ Copied price: {p}"))

    def _open_wm_item_page(self, slug: str) -> None:
        s = str(slug or "").strip().lower()
        if not s:
            return
        url = WM_ITEM_WEB_URL.format(slug=s)
        self.open_url_requested.emit(url)

    def _copy_auction_trade_text(self, view: _AuctionRowView) -> None:
        text = format_auction_trade_text(
            view.auction,
            weapon_en=view.en_name,
            weapon_zh=view.zh_name,
            lang=self._lang,
        )
        if not text:
            return
        cb = QGuiApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        self._show_toast(_t(self._lang, "✓ 已复制拍卖交易文本", "✓ Copied auction text"))

    def _open_wm_auction_page(self, auction_id: str) -> None:
        aid = str(auction_id or "").strip()
        if not aid:
            return
        url = WM_AUCTION_WEB_URL.format(auction_id=aid)
        self.open_url_requested.emit(url)

    def sync_webhook_state(self, settings_or_vals: Any) -> None:
        """Synchronize whisper push toggle state from UserSettings or webhook_settings_changed dict."""
        if settings_or_vals is None:
            return
        if isinstance(settings_or_vals, dict):
            if "webhook_notify_whisper" in settings_or_vals:
                self._webhook_notify_whisper = bool(settings_or_vals["webhook_notify_whisper"])
            if "webhook_enabled" in settings_or_vals:
                self._webhook_enabled = bool(settings_or_vals["webhook_enabled"])
            if "webhook_provider" in settings_or_vals:
                self._webhook_provider = str(settings_or_vals["webhook_provider"] or "none").strip().lower()
            if "webhook_url" in settings_or_vals:
                self._webhook_url_configured = bool(str(settings_or_vals["webhook_url"] or "").strip())
        else:
            self._webhook_notify_whisper = bool(getattr(settings_or_vals, "webhook_notify_whisper", False))
            self._webhook_enabled = bool(getattr(settings_or_vals, "webhook_enabled", False))
            self._webhook_provider = str(getattr(settings_or_vals, "webhook_provider", "none") or "none").strip().lower()
            self._webhook_url_configured = bool(str(getattr(settings_or_vals, "webhook_url", "") or "").strip())

        if hasattr(self, "_btn_toggle_whisper_push"):
            configured = self._has_valid_webhook_target()
            self._syncing_whisper_push = True
            try:
                self._btn_toggle_whisper_push.setEnabled(configured)
                self._btn_toggle_whisper_push.setChecked(bool(configured and self._webhook_notify_whisper))
            finally:
                self._syncing_whisper_push = False
            self._sync_whisper_push_placement()
            self._update_whisper_push_btn()

    def _has_valid_webhook_target(self) -> bool:
        return self._webhook_provider not in ("", "none") and self._webhook_url_configured

    def _sync_whisper_push_placement(self) -> None:
        if not hasattr(self, "_btn_toggle_whisper_push"):
            return
        btn = self._btn_toggle_whisper_push
        configured = self._has_valid_webhook_target()
        if configured:
            if self._row_search.indexOf(btn) < 0:
                self._drawer_row1.removeWidget(btn)
                btn.setParent(self._ctrl_frame)
                idx = self._row_search.indexOf(self._btn_toggle_drawer)
                if idx >= 0:
                    self._row_search.insertWidget(idx, btn)
                else:
                    self._row_search.addWidget(btn)
                btn.show()
        else:
            if self._drawer_row1.indexOf(btn) < 0:
                self._row_search.removeWidget(btn)
                btn.setParent(self._filter_drawer)
                idx = self._drawer_row1.indexOf(self._chk_visible_only)
                if idx >= 0:
                    self._drawer_row1.insertWidget(idx + 1, btn)
                else:
                    self._drawer_row1.addWidget(btn)
                btn.show()

    def _update_whisper_push_btn(self) -> None:
        if not hasattr(self, "_btn_toggle_whisper_push"):
            return
        lang = self._lang
        if not self._has_valid_webhook_target():
            self._btn_toggle_whisper_push.setText(_t(lang, "手机私聊提醒: 未配置", "Whisper Push: Unconfigured"))
            self._btn_toggle_whisper_push.setToolTip(
                _t(
                    lang,
                    "尚未配置推送地址，请前往「设置 → 手机通知推送」完成配置",
                    "Webhook URL not configured. Go to Settings → Mobile Push to set it up.",
                )
            )
            return
        if self._webhook_notify_whisper:
            txt = _t(lang, "手机私聊提醒: 开", "Whisper Push: On")
        else:
            txt = _t(lang, "手机私聊提醒: 关", "Whisper Push: Off")
        self._btn_toggle_whisper_push.setText(txt)
        tip = _t(
            lang,
            "一键开关挂机私聊手机推送（仅发送对方玩家名，防漏单）",
            "Quick toggle mobile push for incoming in-game whispers (player name only)",
        )
        if self._webhook_notify_whisper and not self._webhook_enabled:
            tip += "\n" + _t(
                lang,
                "提示：请同时在「设置 → 手机通知推送」勾选启用总开关",
                "Note: also enable Mobile Push in Settings → Mobile Push.",
            )
        self._btn_toggle_whisper_push.setToolTip(tip)

    def _on_whisper_push_toggled(self, checked: bool) -> None:
        if self._syncing_whisper_push:
            return
        if not self._has_valid_webhook_target():
            self._syncing_whisper_push = True
            try:
                self._btn_toggle_whisper_push.setChecked(False)
                self._btn_toggle_whisper_push.setEnabled(False)
            finally:
                self._syncing_whisper_push = False
            self._update_whisper_push_btn()
            return
        self._webhook_notify_whisper = bool(checked)
        self._update_whisper_push_btn()
        if getattr(self, "_habits_settings", None) is not None and hasattr(self._habits_settings, "webhook_notify_whisper"):
            self._habits_settings.webhook_notify_whisper = self._webhook_notify_whisper
        self.whisper_push_toggled.emit(self._webhook_notify_whisper)

    def _show_toast(self, msg: str) -> None:
        self._lbl_toast.setText(msg)
        self._lbl_toast.show()
        self._toast_timer.start()

    def _clear_toast(self) -> None:
        self._lbl_toast.clear()
        self._lbl_toast.hide()
