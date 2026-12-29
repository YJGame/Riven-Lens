"""Relic ("💎 遗物") Tab for `RivenControlPanel`.

Features:
  - Bi-directional real-time fuzzy search (CN/EN): search by Relic name OR by Prime
    Warframe/Weapon/Part name (active/obtainable on top, vaulted collapsible at bottom).
  - Dynamic 6-state status badges (`Active`, `Resurgence`, `Tau Prime Legends`,
    `Railjack`, `Baro Exclusive`, `Vaulted`) powered by `src/relic_data.py`.
  - Clickable Fissure Wiki Text Icons (`ItemImagePreviewPopup`), 6-drop breakdown with
    Intact/Radiant/4-player odds, Ducats, Plat avg (no redundant `p`), Ducat/Plat ratio,
    EV comparison, and 1-click CN/EN Radshare recruitment copy.
  - Fastest-farm node ranking with Disruption B/C control badge, Varzia Aya farming tips,
    and live Void Fissure highlight (`🔥 当前有裂缝（可边刷边开）`).
  - Wishlist intersection filter highlighting multi-hit relics (`≥ 2` missing parts)
    and `focus_relic(relic_name)` API for direct cross-tab jumps from Wishlist.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Set, Tuple

from PyQt6.QtCore import QPoint, QRect, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QApplication,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.data_updater import HotDataManager, format_last_updated_tooltip
from src.icon_manager import IconManager
from src.ocr_worker import QThreadRetainer
from src.relic_prices import PRIME_PRICE_STORE, is_evergreen_prime_junk
from src.relic_data import (
    RARITY_COLORS,
    RARITY_ZH,
    RELIC_TIER_ZH,
    RelicDrop,
    RelicFarmSource,
    RelicRecord,
    RelicRepository,
    format_radshare_chat,
)
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    clamp_overlay_font_size,
    is_paper_brutal_theme,
    resolve_theme_colors,
    scale_ui_font_px,
)
from src.wishlist_store import WishlistStore, normalize_match_key

_PAGE_BATCH_SIZE = 50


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
    lum = (0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()) / 255.0
    return "#10141C" if lum >= 0.56 else "#F6F8FC"


def _clear_layout(layout: Any) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


def _format_expiry_remaining(iso_str: str, lang: str) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        secs = int((dt - datetime.now(tz=timezone.utc)).total_seconds())
        if secs <= 0:
            return ""
        days, rem = divmod(secs, 86400)
        hours, rem = divmod(rem, 3600)
        mins = rem // 60
        if days > 0:
            return f"{days}天 {hours}时" if _is_zh(lang) else f"{days}d {hours}h"
        return f"{hours}时 {mins}分" if _is_zh(lang) else f"{hours}h {mins}m"
    except Exception:
        return ""


class _RelicFetchWorker(QThread):
    """Background worker refreshing the Relic catalog without blocking the UI thread."""

    finished_ok = pyqtSignal(int)
    failed = pyqtSignal(str)
    progress = pyqtSignal(str)

    def __init__(self, repo: RelicRepository, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._repo = repo

    def run(self) -> None:
        try:
            recs = self._repo.refresh_from_network(progress_cb=lambda msg: self.progress.emit(msg))
            self.finished_ok.emit(len(recs))
        except Exception as exc:
            self.failed.emit(str(exc))


class _FlowLayout(QLayout):
    """Pure PyQt6 responsive wrapping layout (equivalent to CSS `flex-wrap: wrap`)."""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        h_spacing: int = 4,
        v_spacing: int = 4,
    ) -> None:
        super().__init__(parent)
        self._items: List[QLayoutItem] = []
        self._h_space = max(0, int(h_spacing))
        self._v_space = max(0, int(v_spacing))
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> Optional[QLayoutItem]:  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> Optional[QLayoutItem]:  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QRect(0, 0, max(1, width), 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize(0, 0)
        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_height = 0
        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_space
            if next_x - self._h_space > eff.right() + 1 and line_height > 0:
                x = eff.x()
                y = y + line_height + self._v_space
                next_x = x + hint.width() + self._h_space
                line_height = 0
            if not test_only:
                avail_w = max(1, eff.right() - x + 1)
                item.setGeometry(QRect(QPoint(x, y), QSize(min(hint.width(), avail_w), hint.height())))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + m.bottom()


class RelicTabWidget(QWidget):
    """Top-level Relic Explorer & Farm Ranker tab (`💎 遗物`)."""

    catalog_updated = pyqtSignal()
    open_market_item_requested = pyqtSignal(str)

    def __init__(
        self,
        *,
        repo: Optional[RelicRepository] = None,
        store: Optional[WishlistStore] = None,
        initial_lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._repo = repo or RelicRepository.instance()
        self._store = store or WishlistStore.instance()
        self._lang = str(initial_lang or "zh_CN")
        self._theme_colors = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._font_px = clamp_overlay_font_size(font_px)

        self._status_filter: str = "all"
        self._tier_filter: str = "all"
        self._wishlist_only: bool = False
        self._sort_mode: str = "default"
        self._ducanator_mode: bool = False
        self._compact_toolbar: bool = False
        self._expanded_slugs: Set[str] = set()
        self._vaulted_expanded: bool = False
        self._display_limit: int = _PAGE_BATCH_SIZE
        self._rendered_cards: List[Dict[str, Any]] = []

        self._retainer = QThreadRetainer()
        self._fetch_worker: Optional[_RelicFetchWorker] = None
        self._auto_loaded_once: bool = False

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(120)
        self._search_timer.timeout.connect(self._reset_and_render)

        self._build_ui()
        self._apply_styles()

        self._store.wishlist_changed.connect(self._on_wishlist_changed_lazy)
        # Load local cache immediately if available (zero network); render lazily on first activation/show
        self._repo.load_cache()
        self._rendered_once: bool = False

    def _fpx(self, base: int) -> int:
        return scale_ui_font_px(base, self._font_px)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)

        # 1. Top Control Card (Ignored horizontally so narrow 600px mode never locks width)
        self._top_card = QFrame(self)
        self._top_card.setObjectName("RelicTopCard")
        self._top_card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Maximum)
        top_lay = QVBoxLayout(self._top_card)
        top_lay.setContentsMargins(10, 8, 10, 8)
        top_lay.setSpacing(6)

        # Search row (permanent single line): Search input + Filters drawer toggle
        r_search = QHBoxLayout()
        r_search.setContentsMargins(0, 0, 0, 0)
        r_search.setSpacing(6)
        self._inp_search = QLineEdit(self._top_card)
        self._inp_search.setObjectName("RelicSearchInput")
        self._inp_search.setClearButtonEnabled(True)
        self._inp_search.textChanged.connect(lambda _t: self._search_timer.start())
        r_search.addWidget(self._inp_search, stretch=1)

        self._filter_drawer_open = False
        self._btn_toggle_filters = QPushButton(self._top_card)
        self._btn_toggle_filters.setObjectName("RelicToggleBtn")
        self._btn_toggle_filters.setCheckable(True)
        self._btn_toggle_filters.setChecked(False)
        self._btn_toggle_filters.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_toggle_filters.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_toggle_filters.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_filters.toggled.connect(self._on_toggle_filter_drawer)
        r_search.addWidget(self._btn_toggle_filters)
        top_lay.addLayout(r_search)

        # Collapsible filter drawer (default collapsed to keep search bar clean on narrow screens)
        self._filter_drawer = QWidget(self._top_card)
        self._filter_drawer.setObjectName("RelicFilterDrawer")
        self._filter_drawer.setStyleSheet("QWidget#RelicFilterDrawer { background: transparent; border: none; }")
        drawer_lay = QVBoxLayout(self._filter_drawer)
        drawer_lay.setContentsMargins(0, 2, 0, 0)
        drawer_lay.setSpacing(6)

        r1_btns = _FlowLayout(h_spacing=6, v_spacing=4)

        self._btn_wl_only = QPushButton(self._filter_drawer)
        self._btn_wl_only.setObjectName("RelicToggleBtn")
        self._btn_wl_only.setCheckable(True)
        self._btn_wl_only.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_wl_only.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_wl_only.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_wl_only.toggled.connect(self._on_toggle_wishlist_only)
        r1_btns.addWidget(self._btn_wl_only)

        self._btn_ducanator = QPushButton(self._filter_drawer)
        self._btn_ducanator.setObjectName("RelicToggleBtn")
        self._btn_ducanator.setCheckable(True)
        self._btn_ducanator.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_ducanator.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_ducanator.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_ducanator.toggled.connect(self._on_toggle_ducanator)
        r1_btns.addWidget(self._btn_ducanator)

        self._btn_refresh = QPushButton(self._filter_drawer)
        self._btn_refresh.setObjectName("RelicSmallBtn")
        self._btn_refresh.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_refresh.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_refresh.clicked.connect(self._on_hot_update_clicked)
        r1_btns.addWidget(self._btn_refresh)
        drawer_lay.addLayout(r1_btns)

        self._hot_mgr = HotDataManager.instance()
        self._hot_reset_timer = QTimer(self)
        self._hot_reset_timer.setSingleShot(True)
        self._hot_reset_timer.timeout.connect(self._reset_hot_update_btn)
        self._hot_mgr.hot_update_state_changed.connect(self._on_hot_update_state_changed)
        self._hot_mgr.hot_update_finished.connect(self._on_hot_update_finished)
        self._hot_mgr.data_hot_reloaded.connect(self._on_data_hot_reloaded)

        # Relic-only filter rows (auto-hidden when viewing Ducanator ranking)
        self._relic_filters_wrap = QWidget(self._filter_drawer)
        self._relic_filters_wrap.setObjectName("RelicFiltersWrap")
        self._relic_filters_wrap.setStyleSheet("QWidget#RelicFiltersWrap { background: transparent; border: none; }")
        rf_lay = QVBoxLayout(self._relic_filters_wrap)
        rf_lay.setContentsMargins(0, 0, 0, 0)
        rf_lay.setSpacing(6)

        # Status Filter Chips (adaptive FlowLayout: single row on wide, wraps gracefully on narrow)
        r_status = _FlowLayout(h_spacing=4, v_spacing=4)
        self._status_btns: Dict[str, QPushButton] = {}
        status_keys = ("all", "active", "resurgence", "tau_legends", "railjack", "baro", "vaulted")
        for key in status_keys:
            btn = QPushButton(self._relic_filters_wrap)
            btn.setObjectName("RelicChipBtn")
            btn.setCheckable(True)
            btn.setChecked(key == "all")
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, k=key: self._set_status_filter(k))
            r_status.addWidget(btn)
            self._status_btns[key] = btn
        rf_lay.addLayout(r_status)

        # Tier Filter Chips (adaptive FlowLayout) + Sort & Status Row
        r_tier = _FlowLayout(h_spacing=4, v_spacing=4)
        self._tier_btns: Dict[str, QPushButton] = {}
        tier_keys = ("all", "Lith", "Meso", "Neo", "Axi", "Requiem", "Vanguard")
        for key in tier_keys:
            btn = QPushButton(self._relic_filters_wrap)
            btn.setObjectName("RelicChipBtn")
            btn.setCheckable(True)
            btn.setChecked(key == "all")
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, k=key: self._set_tier_filter(k))
            r_tier.addWidget(btn)
            self._tier_btns[key] = btn
        rf_lay.addLayout(r_tier)

        r_sort = QHBoxLayout()
        r_sort.setContentsMargins(0, 0, 0, 0)
        r_sort.setSpacing(6)
        self._cmb_sort = QComboBox(self._relic_filters_wrap)
        self._cmb_sort.setObjectName("RelicSortCombo")
        self._cmb_sort.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cmb_sort.addItem("", "default")
        self._cmb_sort.addItem("", "ev_rad")
        self._cmb_sort.addItem("", "ev_intact")
        self._cmb_sort.addItem("", "ev_gain")
        self._cmb_sort.addItem("", "ev_ducats")
        self._cmb_sort.currentIndexChanged.connect(self._on_sort_changed)
        r_sort.addWidget(self._cmb_sort)

        self._lbl_status = QLabel("", self._relic_filters_wrap)
        self._lbl_status.setObjectName("RelicMeta")
        self._lbl_status.setWordWrap(True)
        self._lbl_status.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        r_sort.addWidget(self._lbl_status, 1)
        rf_lay.addLayout(r_sort)
        drawer_lay.addWidget(self._relic_filters_wrap)
        self._filter_drawer.setVisible(False)
        top_lay.addWidget(self._filter_drawer)

        root.addWidget(self._top_card)

        # 2. Main Scrollable Relic List
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("RelicScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._list_container = QWidget(self._scroll)
        self._list_container.setObjectName("RelicListContainer")
        self._list_lay = QVBoxLayout(self._list_container)
        self._list_lay.setContentsMargins(0, 0, 12, 8)
        self._list_lay.setSpacing(6)
        self._list_lay.addStretch(1)
        self._scroll.setWidget(self._list_container)
        root.addWidget(self._scroll, stretch=1)

        self._retranslate_static()

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        w = self.width()
        if w > 0:
            want_compact = w < 680
            if want_compact != self._compact_toolbar:
                self._compact_toolbar = want_compact
                self._retranslate_static()
                if self._ducanator_mode:
                    self._render_ducanator_view(self._inp_search.text().strip())

    def _has_active_filters(self) -> bool:
        return (
            self._status_filter != "all"
            or self._tier_filter != "all"
            or bool(self._wishlist_only)
            or bool(self._ducanator_mode)
        )

    def _on_toggle_filter_drawer(self, checked: bool) -> None:
        self._filter_drawer_open = bool(checked)
        self._filter_drawer.setVisible(self._filter_drawer_open)
        self._update_filter_toggle_btn()

    def _update_filter_toggle_btn(self) -> None:
        if not hasattr(self, "_btn_toggle_filters"):
            return
        lang = self._lang
        active = self._has_active_filters()
        if self._filter_drawer_open:
            txt = _t(lang, "收起 ▴", "Hide ▴")
        elif active:
            txt = _t(lang, "筛选 • ▾", "Filters • ▾")
        else:
            txt = _t(lang, "筛选 ▾", "Filters ▾")
        self._btn_toggle_filters.setText(txt)
        if not self._filter_drawer_open and active:
            self._btn_toggle_filters.setToolTip(
                _t(lang, "当前已启用筛选条件，点击展开查看或修改", "Active filters applied — click to expand")
            )
            accent = self._theme_colors.get("accent", "#D62828")
            self._btn_toggle_filters.setStyleSheet(f"border-color: {accent}; color: {accent}; font-weight: bold;")
        else:
            self._btn_toggle_filters.setToolTip(
                _t(lang, "展开或收起筛选与排序面板", "Toggle filters and sort panel")
            )
            self._btn_toggle_filters.setStyleSheet("")

    def _retranslate_static(self) -> None:
        lang = self._lang
        compact = self._compact_toolbar
        self._update_filter_toggle_btn()
        self._inp_search.setPlaceholderText(
            _t(
                lang,
                "双向模糊搜索：遗物名（如 后纪 K1 / Axi K1）或 Prime 战甲/武器/部件...",
                "Search Relic (e.g. Axi K1) or Prime Warframe / Weapon / Part...",
            )
        )
        self._btn_wl_only.setText(_t(lang, "★ 愿望单交集", "★ Wishlist Hits"))
        self._btn_wl_only.setToolTip(_t(lang, "仅显示包含愿望单缺件的遗物", "Show only relics matching missing wishlist parts"))
        self._btn_ducanator.setText(_t(lang, "🪙 杜卡德榜", "🪙 Ducanator"))
        self._btn_ducanator.setToolTip(
            _t(
                lang,
                "查看今日「每白金可换杜卡德」性价比 Top 40（杜卡德/白金 越高越适合换杜卡）",
                "View Top 40 Ducats-per-Plat Prime parts (higher ratio = better for Ducats)",
            )
        )
        sort_labels = [
            _t(lang, "默认排序", "Default Sort"),
            _t(lang, "光辉期望 EV↓", "Radiant EV↓"),
            _t(lang, "完整期望 EV↓", "Intact EV↓"),
            _t(lang, "精炼增值↓", "Refine Gain↓"),
            _t(lang, "杜卡德期望↓", "Ducat EV↓"),
        ]
        self._cmb_sort.blockSignals(True)
        for idx, txt in enumerate(sort_labels):
            if idx < self._cmb_sort.count():
                self._cmb_sort.setItemText(idx, txt)
        self._cmb_sort.blockSignals(False)
        self._reset_hot_update_btn()

        status_labels = {
            "all": _t(lang, "全部", "All"),
            "active": _t(lang, "常规在池", "Active"),
            "resurgence": _t(lang, "Prime 重生", "Resurgence"),
            "tau_legends": _t(lang, "Tau 永久", "Tau Legends"),
            "railjack": _t(lang, "九重天", "Railjack"),
            "baro": _t(lang, "奸商", "Baro"),
            "vaulted": _t(lang, "已入库", "Vaulted"),
        }
        for k, txt in status_labels.items():
            if k in self._status_btns:
                self._status_btns[k].setText(txt)

        tier_labels = {
            "all": _t(lang, "全纪元", "All Tiers"),
            "Lith": _t(lang, "古纪", "Lith"),
            "Meso": _t(lang, "前纪", "Meso"),
            "Neo": _t(lang, "中纪", "Neo"),
            "Axi": _t(lang, "后纪", "Axi"),
            "Requiem": _t(lang, "安魂", "Requiem"),
            "Vanguard": _t(lang, "先锋", "Vanguard"),
        }
        for k, txt in tier_labels.items():
            if k in self._tier_btns:
                self._tier_btns[k].setText(txt)

    def _apply_styles(self) -> None:
        bg = self._theme_colors["bg"]
        border = self._theme_colors["border"]
        accent = self._theme_colors["accent"]
        text = self._theme_colors["text"]
        c_bg = QColor(bg)
        is_light = (0.299 * c_bg.red() + 0.587 * c_bg.green() + 0.114 * c_bg.blue()) / 255.0 >= 0.55
        is_brutal = is_paper_brutal_theme(self._theme_colors)
        elev = "#000000" if is_light else "#FFFFFF"
        card_bg = "#FFFFFF" if is_brutal else _blend_hex(bg, elev, 0.045 if is_light else 0.075)
        card_hover = "#FBF8F3" if is_brutal else _blend_hex(bg, elev, 0.075 if is_light else 0.115)
        card_pressed = "#EDE6DA" if is_brutal else _blend_hex(bg, elev, 0.025 if is_light else 0.03)
        detail_bg = "#F7F3EC" if is_brutal else _blend_hex(bg, "#000000", 0.04 if is_light else 0.16)
        input_bg = "#FFFFFF" if is_brutal else _blend_hex(bg, "#FFFFFF" if is_light else "#000000", 0.35 if is_light else 0.22)
        card_border = "#181818" if is_brutal else ("rgba(0, 0, 0, 0.14)" if is_light else "rgba(255, 255, 255, 0.14)")
        subtle_border = "rgba(24, 24, 24, 0.25)" if is_brutal else ("rgba(0, 0, 0, 0.10)" if is_light else "rgba(255, 255, 255, 0.10)")
        hover_border = accent if is_brutal else _rgba_str(accent, 0.65)
        sub_text = "rgba(24, 24, 24, 0.58)" if is_brutal else _rgba_str(text, 0.58)
        brutal_card_css = (
            "border: 2px solid #181818; border-right: 4px solid #181818; "
            "border-bottom: 4px solid #181818; border-radius: 2px;"
            if is_brutal
            else f"border: 1px solid {card_border}; border-radius: 8px;"
        )
        brutal_btn_css = (
            "border: 2px solid #181818; border-right: 4px solid #181818; "
            "border-bottom: 4px solid #181818; border-radius: 2px;"
            if is_brutal
            else f"border: 1px solid {card_border}; border-radius: 6px;"
        )
        brutal_input_css = (
            "border: 2px solid #181818; border-radius: 2px;"
            if is_brutal
            else f"border: 1px solid {card_border}; border-radius: 6px;"
        )
        chip_rad = "2px" if is_brutal else "10px"
        chip_bg = "#FFFFFF" if is_brutal else "transparent"
        chip_fg = "#181818" if is_brutal else sub_text
        chip_chk_bg = accent if is_brutal else _rgba_str(accent, 0.18)
        chip_chk_fg = "#FFFFFF" if is_brutal else accent
        chip_chk_bd = "#181818" if is_brutal else hover_border
        f11 = self._fpx(11)
        f12 = self._fpx(12)
        f13 = self._fpx(13)

        self.setStyleSheet(
            f"""
            QWidget#RelicListContainer {{ background: transparent; }}
            QWidget#RelicListContainer QLabel {{ background: transparent; border: none; }}
            QScrollArea#RelicScroll {{ background: transparent; border: none; }}
            QFrame#RelicTopCard {{
                background-color: {card_bg};
                {brutal_card_css}
            }}
            QFrame#RelicCard {{
                background-color: {card_bg};
                {brutal_card_css}
            }}
            QFrame#RelicCard:hover {{
                background-color: {card_hover};
                border-color: {"#181818" if is_brutal else hover_border};
            }}
            QFrame#RelicDetailPanel {{
                background-color: {detail_bg};
                border-top: 1px solid {subtle_border};
                border-bottom-left-radius: {"2px" if is_brutal else "8px"};
                border-bottom-right-radius: {"2px" if is_brutal else "8px"};
            }}
            QLineEdit#RelicSearchInput {{
                background-color: {input_bg};
                color: {text}; {brutal_input_css}
                padding: 6px 10px; font-size: {f12}px;
            }}
            QLineEdit#RelicSearchInput:focus {{
                border-color: {hover_border};
            }}
            QPushButton#RelicToggleBtn, QPushButton#RelicSmallBtn {{
                background-color: {"#FFFFFF" if is_brutal else card_hover};
                color: {text}; {brutal_btn_css}
                padding: 5px 10px; font-size: {f11}px; font-weight: 600;
            }}
            QPushButton#RelicToggleBtn:hover, QPushButton#RelicSmallBtn:hover {{
                border-color: {"#181818" if is_brutal else hover_border}; background-color: {card_hover if is_brutal else _blend_hex(bg, elev, 0.095 if is_light else 0.12)};
            }}
            QPushButton#RelicToggleBtn:pressed, QPushButton#RelicSmallBtn:pressed {{
                background-color: {card_pressed}; border-color: {accent};
            }}
            QPushButton#RelicToggleBtn:checked {{
                background-color: {accent if is_brutal else "rgba(245, 197, 66, 0.20)"};
                border-color: {"#181818" if is_brutal else "rgba(245, 197, 66, 0.55)"}; color: {"#FFFFFF" if is_brutal else ("#B45309" if is_light else "#F5C542")}; font-weight: bold;
            }}
            QComboBox#RelicSortCombo {{
                background-color: {input_bg};
                color: {text}; {brutal_input_css}
                padding: 4px 10px; font-size: {f11}px;
            }}
            QComboBox#RelicSortCombo:hover {{
                border-color: {hover_border}; background-color: {card_hover};
            }}
            QComboBox#RelicSortCombo QAbstractItemView {{
                background-color: {card_bg}; color: {text};
                border: 1px solid {hover_border};
                border-radius: {"2px" if is_brutal else "6px"};
                selection-background-color: {_rgba_str(accent, 0.22)};
                selection-color: {text};
            }}
            QPushButton#RelicChipBtn {{
                background-color: {chip_bg}; color: {chip_fg};
                border: 1px solid {card_border};
                border-radius: {chip_rad}; padding: 3px 9px; font-size: {f11}px;
            }}
            QPushButton#RelicChipBtn:hover {{
                background-color: {card_hover}; color: {text}; border-color: {hover_border};
            }}
            QPushButton#RelicChipBtn:pressed {{
                background-color: {card_pressed};
            }}
            QPushButton#RelicChipBtn:checked {{
                background-color: {chip_chk_bg};
                color: {chip_chk_fg}; border-color: {chip_chk_bd}; font-weight: bold;
            }}
            QLabel#RelicTitle {{
                color: {text}; font-size: {f13}px; font-weight: bold; background: transparent; border: none;
            }}
            QLabel#RelicMeta {{
                color: {sub_text}; font-size: {f11}px; background: transparent; border: none;
            }}
            QLabel#RelicNum {{
                color: {sub_text}; font-size: {f11}px; background: transparent; border: none;
                font-family: "Consolas", "Cascadia Mono", "Courier New", "Segoe UI", monospace;
            }}
            QLabel#RelicSubHeader {{
                color: {accent}; font-size: {f12}px; font-weight: bold; background: transparent; border: none;
            }}
            """
        )

    # ------------------------------------------------------------------
    # Lifecycle, Theme, Language & External Integration APIs
    # ------------------------------------------------------------------

    def _on_wishlist_changed_lazy(self) -> None:
        if not self._rendered_once:
            return
        if self._wishlist_only:
            self.refresh_view(preserve_scroll=True)
        else:
            self._update_wishlist_states_in_place()

    def _restore_scroll_value(self, saved_scroll: int) -> None:
        def _apply(v: int = saved_scroll) -> None:
            try:
                sb = self._scroll.verticalScrollBar()
                sb.setValue(min(max(0, v), sb.maximum()))
            except RuntimeError:
                pass

        QTimer.singleShot(0, _apply)

    @staticmethod
    def _apply_heart_btn_style(btn: QPushButton, tracked: bool, *, bold: bool = False) -> None:
        btn.setText("♥" if tracked else "♡")
        if tracked:
            weight = " font-weight: bold;" if bold else ""
            btn.setStyleSheet(
                f"QPushButton {{ background-color: rgba(251, 113, 133, 0.14); padding: 0px; color: #FB7185; border: 1px solid rgba(251, 113, 133, 0.65); border-radius: 6px; font-size: 16px;{weight} }}"
                "QPushButton:hover { background-color: rgba(251, 113, 133, 0.24); border-color: #FB7185; }"
            )
        else:
            btn.setStyleSheet(
                "QPushButton { background-color: transparent; padding: 0px; color: #94A3B8; border: 1px solid rgba(148, 163, 184, 0.40); border-radius: 6px; font-size: 16px; }"
                "QPushButton:hover { background-color: rgba(251, 113, 133, 0.12); color: #FB7185; border-color: rgba(251, 113, 133, 0.65); }"
            )

    def _apply_relic_wl_badge(
        self,
        card: QFrame,
        wl_badge: QLabel,
        wl_hits: List[RelicDrop],
    ) -> None:
        lang = self._lang
        if len(wl_hits) >= 2:
            card.setStyleSheet(
                "QFrame#RelicCard { border: 1.5px solid #FFD700; background-color: rgba(255, 215, 0, 0.08); border-radius: 8px; }"
            )
            wl_badge.setText(_t(lang, f"★ 愿望单交集 ×{len(wl_hits)}", f"★ Wishlist ×{len(wl_hits)}"))
            wl_badge.setStyleSheet(
                f"QLabel {{ background-color: {_rgba_str('#FFD700', 0.18)}; "
                f"color: #FFD700; border: 1px solid {_rgba_str('#FFD700', 0.55)}; "
                f"border-radius: 4px; padding: 1px 6px; font-size: {self._fpx(10)}px; font-weight: bold; }}"
            )
            wl_badge.setVisible(True)
        elif len(wl_hits) == 1:
            card.setStyleSheet("")
            wl_badge.setText(_t(lang, "★ 含缺件", "★ Needed"))
            wl_badge.setStyleSheet(
                f"QLabel {{ background-color: {_rgba_str('#F5C542', 0.18)}; "
                f"color: #F5C542; border: 1px solid {_rgba_str('#F5C542', 0.55)}; "
                f"border-radius: 4px; padding: 1px 6px; font-size: {self._fpx(10)}px; font-weight: bold; }}"
            )
            wl_badge.setVisible(True)
        else:
            card.setStyleSheet("")
            wl_badge.setVisible(False)

    @staticmethod
    def _apply_drop_missing_style(row_frame: QFrame, missing_badge: QLabel, is_missing: bool) -> None:
        if is_missing:
            row_frame.setStyleSheet(
                "QFrame { background-color: rgba(255, 215, 0, 0.12); border: 1px solid rgba(255, 215, 0, 0.55); border-radius: 5px; }"
            )
            missing_badge.setVisible(True)
        else:
            row_frame.setStyleSheet("QFrame { background: transparent; border: none; }")
            missing_badge.setVisible(False)

    def _update_wishlist_states_in_place(self) -> None:
        """Update ♡/♥ buttons, missing-part highlights, and wishlist badges in-place without rebuilding."""
        saved_scroll = self._scroll.verticalScrollBar().value()
        missing_keys = self._collect_missing_wishlist_part_keys()
        for meta in list(self._rendered_cards):
            rec: RelicRecord = meta["rec"]
            card: QFrame = meta["card"]
            btn_wl: QPushButton = meta["btn_wl"]
            wl_badge: QLabel = meta["wl_badge"]
            try:
                in_wl = self._store.find_item(item_type="relic", slug=rec.slug, name_en=rec.name_en) is not None
                self._apply_heart_btn_style(btn_wl, in_wl, bold=True)

                wl_hits = self._repo.count_wishlist_missing_hits(rec, missing_keys) if missing_keys else []
                self._apply_relic_wl_badge(card, wl_badge, wl_hits)

                for dm in meta.get("drop_rows") or []:
                    d: RelicDrop = dm["drop"]
                    is_wl_missing = bool(
                        missing_keys
                        and (
                            (d.slug and d.slug.lower() in missing_keys)
                            or (normalize_match_key(d.item_name_en) in missing_keys)
                            or (d.item_name_zh and normalize_match_key(d.item_name_zh) in missing_keys)
                        )
                    )
                    self._apply_drop_missing_style(dm["row_frame"], dm["missing_badge"], is_wl_missing)
                    b_heart: Optional[QPushButton] = dm.get("btn_heart")
                    if b_heart is not None:
                        d_tracked = (
                            self._store.find_item(
                                item_type="market_item",
                                slug=d.slug,
                                name_en=d.item_name_en,
                            )
                            is not None
                        )
                        self._apply_heart_btn_style(b_heart, d_tracked, bold=False)
            except RuntimeError:
                continue
        self._restore_scroll_value(saved_scroll)

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._rendered_once:
            self.refresh_view()

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        IconManager.instance().hide_preview()
        super().hideEvent(event)

    def activate_tab(self) -> None:
        if not self._rendered_once:
            self.refresh_view()
        if not self._auto_loaded_once:
            self._auto_loaded_once = True
            if self._repo.is_cache_stale():
                self.start_background_refresh()

    def shutdown(self) -> None:
        if self._search_timer.isActive():
            self._search_timer.stop()
        if self._hot_reset_timer.isActive():
            self._hot_reset_timer.stop()
        for sig, slot in (
            (self._store.wishlist_changed, self._on_wishlist_changed_lazy),
            (self._hot_mgr.hot_update_state_changed, self._on_hot_update_state_changed),
            (self._hot_mgr.hot_update_finished, self._on_hot_update_finished),
            (self._hot_mgr.data_hot_reloaded, self._on_data_hot_reloaded),
        ):
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._retainer.wait_all(timeout_ms=1500)

    def _on_hot_update_clicked(self) -> None:
        self._hot_mgr.start_hot_update(["relics", "market"])

    def _on_hot_update_state_changed(self, running: bool, _modules: list) -> None:
        if running:
            self._hot_reset_timer.stop()
            self._btn_refresh.setEnabled(False)
            self._btn_refresh.setText(_t(self._lang, "⏳ 更新中...", "⏳ Updating..."))
        else:
            self._btn_refresh.setEnabled(True)
            self._refresh_hot_update_tooltip()

    def _on_hot_update_finished(self, res: dict) -> None:
        status = str(res.get("status") or "")
        self._btn_refresh.setEnabled(True)
        self._refresh_hot_update_tooltip()
        if status in ("ok", "partial"):
            self._btn_refresh.setText(_t(self._lang, "✓ 已更新", "✓ Updated"))
            self._hot_reset_timer.start(2500)
        elif status == "failed":
            self._btn_refresh.setText(_t(self._lang, "⚠ 更新失败", "⚠ Failed"))
            self._hot_reset_timer.start(3000)

    def _on_data_hot_reloaded(self, updated_modules: list) -> None:
        mods_set = {str(m).lower() for m in (updated_modules or [])}
        if "relics" in mods_set or "market" in mods_set:
            self._repo.reload()
            self.refresh_view(preserve_scroll=True)
            self.catalog_updated.emit()
        self._refresh_hot_update_tooltip()

    def _reset_hot_update_btn(self) -> None:
        if not self._hot_mgr.is_updating():
            self._btn_refresh.setText(_t(self._lang, "🔄 更新数据", "🔄 Update Data"))
            self._refresh_hot_update_tooltip()

    def _refresh_hot_update_tooltip(self) -> None:
        self._btn_refresh.setToolTip(
            format_last_updated_tooltip(("relics", "market"), lang=self._lang)
        )

    def set_language(self, lang: str) -> None:
        self._lang = str(lang or "zh_CN")
        self._retranslate_static()
        self.refresh_view()

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        self._theme_colors = dict(colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._apply_styles()
        self.refresh_view()

    def set_font_size(self, px: int) -> None:
        self._font_px = clamp_overlay_font_size(px)
        self._apply_styles()
        self.refresh_view()

    def set_worldstate_snapshot(self, snapshot: Any) -> None:
        self._repo.apply_worldstate_overlay(snapshot)
        self.refresh_view()
        self.catalog_updated.emit()

    def start_background_refresh(self) -> None:
        if QThreadRetainer.is_running(self._fetch_worker):
            return
        self._btn_refresh.setEnabled(False)
        self._lbl_status.setText(_t(self._lang, "正在同步遗物数据库...", "Syncing relic database..."))
        w = _RelicFetchWorker(self._repo, parent=None)
        self._fetch_worker = w
        self._retainer.track(w, on_finished=lambda: setattr(self, "_fetch_worker", None))
        w.progress.connect(self._on_fetch_progress)
        w.finished_ok.connect(self._on_fetch_ok)
        w.failed.connect(self._on_fetch_failed)
        w.start()

    def _on_fetch_progress(self, msg: str) -> None:
        try:
            self._lbl_status.setText(msg)
        except RuntimeError:
            pass

    def _on_fetch_ok(self, count: int) -> None:
        self._fetch_worker = None
        self._btn_refresh.setEnabled(True)
        self._lbl_status.setText(
            _t(self._lang, f"已同步 {count} 颗遗物", f"Synced {count} relics")
        )
        self.refresh_view()
        self.catalog_updated.emit()

    def _on_fetch_failed(self, err: str) -> None:
        self._fetch_worker = None
        self._btn_refresh.setEnabled(True)
        self._lbl_status.setText(
            _t(self._lang, f"同步失败（使用本地缓存）: {err[:40]}", f"Sync failed (using cache): {err[:40]}")
        )

    def focus_relic(self, relic_name: str) -> bool:
        """Locate, expand, and scroll to a specific relic (called by cross-tab jumps from Wishlist)."""
        rec = self._repo.get_relic(relic_name)
        target_query = rec.display_name(self._lang) if rec is not None else str(relic_name or "").strip()
        if not target_query:
            return False

        # Clear restrictive filters so the target relic is guaranteed visible
        self._status_filter = "all"
        self._tier_filter = "all"
        self._wishlist_only = False
        self._vaulted_expanded = True
        for k, btn in self._status_btns.items():
            btn.setChecked(k == "all")
        for k, btn in self._tier_btns.items():
            btn.setChecked(k == "all")
        self._btn_wl_only.blockSignals(True)
        self._btn_wl_only.setChecked(False)
        self._btn_wl_only.blockSignals(False)

        if rec is not None:
            self._expanded_slugs.add(rec.slug)

        self._inp_search.blockSignals(True)
        self._inp_search.setText(target_query)
        self._inp_search.blockSignals(False)
        self._display_limit = _PAGE_BATCH_SIZE
        self.refresh_view(preserve_scroll=False)
        self._scroll.verticalScrollBar().setValue(0)
        return rec is not None

    # ------------------------------------------------------------------
    # Filter & Rendering Logic
    # ------------------------------------------------------------------

    def _set_status_filter(self, key: str) -> None:
        self._status_filter = key
        self._update_filter_toggle_btn()
        for k, btn in self._status_btns.items():
            btn.setChecked(k == key)
        self._reset_and_render()
        if getattr(self, "_habits_settings", None) is not None:
            self._habits_settings.relic_status_filter = key
            try:
                from src.settings_manager import update_ui_habit_fields

                update_ui_habit_fields(relic_status_filter=key)
            except Exception:
                pass

    def _set_tier_filter(self, key: str) -> None:
        self._tier_filter = key
        self._update_filter_toggle_btn()
        for k, btn in self._tier_btns.items():
            btn.setChecked(k == key)
        self._reset_and_render()
        if getattr(self, "_habits_settings", None) is not None:
            self._habits_settings.relic_tier_filter = key
            try:
                from src.settings_manager import update_ui_habit_fields

                update_ui_habit_fields(relic_tier_filter=key)
            except Exception:
                pass

    def _reset_all_filters(self) -> None:
        self._status_filter = "all"
        self._tier_filter = "all"
        self._wishlist_only = False
        self._btn_wl_only.setChecked(False)
        for k, btn in self._status_btns.items():
            btn.setChecked(k == "all")
        for k, btn in self._tier_btns.items():
            btn.setChecked(k == "all")
        if self._inp_search.text():
            self._inp_search.clear()
        else:
            self._reset_and_render()

    def _on_toggle_wishlist_only(self, checked: bool) -> None:
        self._wishlist_only = bool(checked)
        self._update_filter_toggle_btn()
        self._reset_and_render()

    def _reset_and_render(self) -> None:
        self._display_limit = _PAGE_BATCH_SIZE
        self.refresh_view(preserve_scroll=False)
        self._scroll.verticalScrollBar().setValue(0)

    def _collect_missing_wishlist_part_keys(self) -> Set[str]:
        keys: Set[str] = set()
        for it in self._store.list_items(include_archived=False):
            if it.item_type == "prime_set":
                for p in it.parts:
                    if not p.owned:
                        if p.slug:
                            keys.add(p.slug.lower())
                        if p.name_en:
                            keys.add(normalize_match_key(p.name_en))
                        if p.name_zh:
                            keys.add(normalize_match_key(p.name_zh))
            elif it.item_type == "market_item" and "prime" in (it.name_en + " " + it.slug).lower():
                if it.slug:
                    keys.add(it.slug.lower())
                if it.name_en:
                    keys.add(normalize_match_key(it.name_en))
                if it.name_zh:
                    keys.add(normalize_match_key(it.name_zh))
        return keys

    def _make_badge(self, text: str, color_hex: str, parent: Optional[QWidget] = None) -> QLabel:
        lbl = QLabel(text, parent)
        if is_paper_brutal_theme(getattr(self, "_theme_colors", None)):
            lbl.setStyleSheet(
                f"QLabel {{ background-color: {_rgba_str(color_hex, 0.18)}; "
                f"color: #181818; border: 1px solid #181818; "
                f"border-radius: 2px; padding: 1px 6px; font-size: {self._fpx(10)}px; font-weight: bold; }}"
            )
        else:
            lbl.setStyleSheet(
                f"QLabel {{ background-color: {_rgba_str(color_hex, 0.18)}; "
                f"color: {color_hex}; border: 1px solid {_rgba_str(color_hex, 0.55)}; "
                f"border-radius: 4px; padding: 1px 6px; font-size: {self._fpx(10)}px; font-weight: bold; }}"
            )
        lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        return lbl

    def _on_toggle_ducanator(self, checked: bool) -> None:
        self._ducanator_mode = bool(checked)
        self._relic_filters_wrap.setVisible(not self._ducanator_mode)
        self._update_filter_toggle_btn()
        if self._ducanator_mode:
            self._inp_search.setPlaceholderText(
                _t(
                    self._lang,
                    "筛选杜卡德性价比榜 Prime 部件（中 / 英文）...",
                    "Filter Ducanator Prime parts (CN / EN)...",
                )
            )
        else:
            self._retranslate_static()
        self._display_limit = _PAGE_BATCH_SIZE
        self.refresh_view(preserve_scroll=False)
        if getattr(self, "_habits_settings", None) is not None:
            sv = "ducanator" if self._ducanator_mode else "relics"
            self._habits_settings.last_subview_keys["relics"] = sv
            try:
                from src.settings_manager import update_ui_habit_fields

                update_ui_habit_fields(subview_pair=("relics", sv))
            except Exception:
                pass

    def _on_sort_changed(self, _index: int) -> None:
        self._sort_mode = str(self._cmb_sort.currentData() or "default")
        self._display_limit = _PAGE_BATCH_SIZE
        self.refresh_view(preserve_scroll=False)
        if getattr(self, "_habits_settings", None) is not None:
            self._habits_settings.relic_sort_mode = self._sort_mode
            try:
                from src.settings_manager import update_ui_habit_fields

                update_ui_habit_fields(relic_sort_mode=self._sort_mode)
            except Exception:
                pass

    def get_active_search_input(self) -> Optional[QLineEdit]:
        return getattr(self, "_inp_search", None)

    def apply_saved_habits(self, settings: Any) -> None:
        self._habits_settings = settings
        st = str(getattr(settings, "relic_status_filter", "all") or "all")
        if st in self._status_btns and st != self._status_filter:
            self._status_filter = st
            for k, btn in self._status_btns.items():
                btn.setChecked(k == st)
        tr = str(getattr(settings, "relic_tier_filter", "all") or "all")
        if tr in self._tier_btns and tr != self._tier_filter:
            self._tier_filter = tr
            for k, btn in self._tier_btns.items():
                btn.setChecked(k == tr)
        sm = str(getattr(settings, "relic_sort_mode", "default") or "default")
        idx = self._cmb_sort.findData(sm)
        if idx >= 0:
            self._cmb_sort.blockSignals(True)
            self._cmb_sort.setCurrentIndex(idx)
            self._cmb_sort.blockSignals(False)
            self._sort_mode = sm
        saved_sv = (getattr(settings, "last_subview_keys", None) or {}).get("relics", "")
        if saved_sv == "ducanator" and not self._ducanator_mode:
            self._btn_ducanator.blockSignals(True)
            self._btn_ducanator.setChecked(True)
            self._btn_ducanator.blockSignals(False)
            self._on_toggle_ducanator(True)
        else:
            self.refresh_view(preserve_scroll=False)

    def _copy_ducanator_name(self, text: str) -> None:
        val = (text or "").strip()
        if not val:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(val)
        prev = self._lbl_status.text()
        copied_msg = _t(self._lang, f"已复制：{val}", f"Copied: {val}")
        self._lbl_status.setText(copied_msg)

        def _restore() -> None:
            if self._lbl_status.text() == copied_msg:
                self._lbl_status.setText(prev)

        QTimer.singleShot(1800, _restore)

    def build_ducanator_context_menu(self, zh_name: str, en_name: str, slug: str = "") -> QMenu:
        """Build themed right-click context menu for a Ducanator row (copy CN/EN name + open Market)."""
        lang = self._lang
        is_zh = lang in ("zh_CN", "zh_TW")
        from src.settings_manager import build_themed_menu_qss

        menu = QMenu(self)
        colors = getattr(self, "_theme_colors", None) or resolve_theme_colors(DEFAULT_THEME_PRESET)
        sm_px = scale_ui_font_px(12, getattr(self, "_font_px", DEFAULT_OVERLAY_FONT_PX))
        menu.setStyleSheet(build_themed_menu_qss(colors, sm_px))

        primary = (zh_name if is_zh else en_name) or zh_name or en_name
        secondary = (en_name if is_zh else zh_name) or ""
        if primary:
            act_pri = menu.addAction(_t(lang, f"复制名称：{primary}", f"Copy Name: {primary}"))
            act_pri.triggered.connect(lambda _c=False, t=primary: self._copy_ducanator_name(t))
        if secondary and secondary != primary:
            act_sec = menu.addAction(_t(lang, f"复制英文名：{secondary}", f"Copy Chinese Name: {secondary}"))
            act_sec.triggered.connect(lambda _c=False, t=secondary: self._copy_ducanator_name(t))
        if slug:
            menu.addSeparator()
            act_mkt = menu.addAction(_t(lang, "打开市场查价", "Open Market Price"))
            act_mkt.triggered.connect(lambda _c=False, sl=slug: self.open_market_item_requested.emit(sl))
        return menu

    def _show_ducanator_context_menu(
        self,
        anchor: QWidget,
        pos: QPoint,
        zh_name: str,
        en_name: str,
        slug: str = "",
    ) -> None:
        menu = self.build_ducanator_context_menu(zh_name, en_name, slug)
        try:
            menu.exec(anchor.mapToGlobal(pos))
        finally:
            menu.deleteLater()

    def _render_ducanator_view(self, query: str) -> None:
        """Render instant Top 40 Ducats-per-Platinum ranking from local `PRIME_PRICE_STORE`."""
        lang = self._lang
        q_low = (query or "").strip().lower()
        rows: List[Tuple[float, Any]] = []
        for it in list(PRIME_PRICE_STORE.items):
            if it.ducats <= 0 or it.plat_price is None or it.plat_price <= 0:
                continue
            if q_low and (q_low not in (it.zh_name or "").lower() and q_low not in (it.en_name or "").lower()):
                continue
            ratio = float(it.ducats) / float(it.plat_price)
            rows.append((ratio, it))
        rows.sort(key=lambda pair: (-pair[0], -pair[1].ducats, pair[1].plat_price))
        top_rows = rows[:40]

        self._lbl_status.setText(
            _t(
                lang,
                f"杜卡德性价比 Top {len(top_rows)}（共 {len(rows)} 件）",
                f"Ducanator Top {len(top_rows)} / {len(rows)}",
            )
        )

        ducat_pm = IconManager.instance().get_text_icon("ducats", size=16)
        plat_pm = IconManager.instance().get_text_icon("platinum", size=16)

        self._list_container.setUpdatesEnabled(False)
        try:
            self._rendered_cards.clear()
            _clear_layout(self._list_lay)
            if not top_rows:
                empty = QLabel(
                    _t(lang, "暂无匹配的 Prime 部件价格数据。", "No matching Prime part price data."),
                    self._list_container,
                )
                empty.setObjectName("RelicMeta")
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                empty.setContentsMargins(12, 32, 12, 32)
                self._list_lay.addWidget(empty)
                if self._inp_search.text().strip():
                    btn_clr = QPushButton(_t(lang, "✕ 清空筛选", "✕ Clear Filters"), self._list_container)
                    btn_clr.setObjectName("RelicChipBtn")
                    btn_clr.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_clr.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_clr.clicked.connect(self._reset_all_filters)
                    self._list_lay.addWidget(btn_clr, 0, Qt.AlignmentFlag.AlignHCenter)
                self._list_lay.addStretch(1)
                return

            for idx, (ratio, it) in enumerate(top_rows, start=1):
                card = QFrame(self._list_container)
                card.setObjectName("RelicCard")
                card.setCursor(Qt.CursorShape.PointingHandCursor)
                card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                card.customContextMenuRequested.connect(
                    lambda pos, w=card, zh=(it.zh_name or ""), en=(it.en_name or ""), sl=(it.slug or ""): (
                        self._show_ducanator_context_menu(w, pos, zh, en, sl)
                    )
                )
                rl = QHBoxLayout(card)
                rl.setContentsMargins(10, 6, 10, 6)
                rl.setSpacing(8)

                is_narrow_duc = self._compact_toolbar or (self.width() > 0 and self.width() < 680)
                meta_widgets: List[QWidget] = []

                rk = QLabel(f"#{idx}", card)
                rk.setObjectName("RelicNum")
                rk.setMinimumWidth(26)
                rk.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                rk.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

                disp = it.zh_name if lang in ("zh_CN", "zh_TW") else (it.en_name or it.zh_name)
                nm = QLabel(disp, card)
                nm.setObjectName("RelicTitle")
                nm.setWordWrap(is_narrow_duc)
                nm.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                nm.setToolTip(_t(lang, "右键可复制物品名称", "Right-click to copy item name"))

                if is_evergreen_prime_junk(it.en_name, it.zh_name, it.slug):
                    jk = self._make_badge(_t(lang, "常驻垃圾", "Evergreen Junk"), "#94A3B8", card)
                    jk.setToolTip(
                        _t(
                            lang,
                            "永不入库常驻武器，放心直接换杜卡德",
                            "Never-vaulted evergreen weapon — safe to convert to Ducats",
                        )
                    )
                    meta_widgets.append(jk)

                ratio_col = "#F59E0B" if ratio >= 10.0 else "#38BDF8"
                ratio_lbl = self._make_badge(
                    _t(lang, f"{ratio:.1f} 杜/白", f"{ratio:.1f} D/P"),
                    ratio_col,
                    card,
                )
                meta_widgets.append(ratio_lbl)

                duc_wrap = QWidget(card)
                duc_wrap.setStyleSheet("background: transparent; border: none;")
                duc_l = QHBoxLayout(duc_wrap)
                duc_l.setContentsMargins(0, 0, 0, 0)
                duc_l.setSpacing(2)
                d_lbl = QLabel(f"{it.ducats}", duc_wrap)
                d_lbl.setObjectName("RelicNum")
                d_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                duc_l.addWidget(d_lbl)
                if not ducat_pm.isNull():
                    di = QLabel(duc_wrap)
                    di.setPixmap(ducat_pm)
                    di.setFixedSize(16, 16)
                    duc_l.addWidget(di)
                meta_widgets.append(duc_wrap)

                plat_wrap = QWidget(card)
                plat_wrap.setStyleSheet("background: transparent; border: none;")
                plat_l = QHBoxLayout(plat_wrap)
                plat_l.setContentsMargins(0, 0, 0, 0)
                plat_l.setSpacing(2)
                p_lbl = QLabel(f"{int(round(it.plat_price))}", plat_wrap)
                p_lbl.setObjectName("RelicNum")
                p_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                plat_l.addWidget(p_lbl)
                if not plat_pm.isNull():
                    pi = QLabel(plat_wrap)
                    pi.setPixmap(plat_pm)
                    pi.setFixedSize(16, 16)
                    plat_l.addWidget(pi)
                meta_widgets.append(plat_wrap)

                if is_narrow_duc:
                    info_col = QVBoxLayout()
                    info_col.setContentsMargins(0, 0, 0, 0)
                    info_col.setSpacing(3)
                    name_row = QHBoxLayout()
                    name_row.setContentsMargins(0, 0, 0, 0)
                    name_row.setSpacing(6)
                    name_row.addWidget(rk)
                    name_row.addWidget(nm, stretch=1)
                    info_col.addLayout(name_row)
                    meta_flow = _FlowLayout(h_spacing=6, v_spacing=3)
                    for mw in meta_widgets:
                        meta_flow.addWidget(mw)
                    info_col.addLayout(meta_flow)
                    rl.addLayout(info_col, stretch=1)
                else:
                    rl.addWidget(rk)
                    rl.addWidget(nm, stretch=1)
                    for mw in meta_widgets:
                        rl.addWidget(mw)

                btn_mkt = QPushButton(_t(lang, "查价", "Market"), card)
                btn_mkt.setObjectName("RelicSmallBtn")
                btn_mkt.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_mkt.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                btn_mkt.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_mkt.clicked.connect(
                    lambda _c=False, sl=it.slug: self.open_market_item_requested.emit(sl)
                )
                rl.addWidget(btn_mkt, 0, Qt.AlignmentFlag.AlignVCenter)

                self._list_lay.addWidget(card)
            self._list_lay.addStretch(1)
        finally:
            self._list_container.setUpdatesEnabled(True)

    def refresh_view(self, *, preserve_scroll: bool = True) -> None:
        self._rendered_once = True
        saved_scroll = self._scroll.verticalScrollBar().value() if hasattr(self, "_scroll") else 0
        lang = self._lang
        q = self._inp_search.text().strip()
        if self._ducanator_mode:
            self._render_ducanator_view(q)
            return
        all_matches = self._repo.search_relics(
            q,
            status_filter=self._status_filter,
            tier_filter=self._tier_filter,
        )
        missing_keys = self._collect_missing_wishlist_part_keys()

        scored: List[Tuple[RelicRecord, List[RelicDrop]]] = []
        for r in all_matches:
            wl_hits = self._repo.count_wishlist_missing_hits(r, missing_keys) if missing_keys else []
            if self._wishlist_only and not wl_hits:
                continue
            scored.append((r, wl_hits))

        if self._sort_mode == "ev_rad":
            scored.sort(key=lambda pair: (-pair[0].ev_radiant_plat, pair[0].status_priority()))
        elif self._sort_mode == "ev_intact":
            scored.sort(key=lambda pair: (-pair[0].ev_intact_plat, pair[0].status_priority()))
        elif self._sort_mode == "ev_gain":
            scored.sort(key=lambda pair: (-pair[0].ev_gain_per_100_traces, -pair[0].ev_radiant_plat))
        elif self._sort_mode == "ev_ducats":
            scored.sort(key=lambda pair: (-pair[0].ev_radiant_ducats, -pair[0].ev_intact_ducats))
        elif self._wishlist_only:
            scored.sort(key=lambda pair: (-len(pair[1]), pair[0].status_priority(), -pair[0].ev_radiant_plat))

        total_count = len(self._repo.list_relics())
        if total_count > 0:
            src_name, fetched_ts = self._repo.get_sync_metadata()
            ts_str = (
                datetime.fromtimestamp(fetched_ts).strftime("%H:%M")
                if fetched_ts > 0
                else "--:--"
            )
            self._lbl_status.setText(
                _t(
                    lang,
                    f"匹配 {len(scored)}/{total_count} · 源: {src_name} ({ts_str})",
                    f"{len(scored)}/{total_count} · {src_name} ({ts_str})",
                )
            )

        self._list_container.setUpdatesEnabled(False)
        try:
            self._rendered_cards.clear()
            _clear_layout(self._list_lay)

            if not scored:
                msg = (
                    _t(
                        lang,
                        "遗物库尚未加载，请点击右上角「🔄 刷新」同步官方数据。",
                        "Relic catalog not loaded yet. Click '🔄 Refresh' above to sync.",
                    )
                    if total_count == 0
                    else _t(lang, "没有匹配的遗物或 Prime 掉落物。", "No matching relics or Prime drops.")
                )
                empty = QLabel(msg, self._list_container)
                empty.setObjectName("RelicMeta")
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                empty.setWordWrap(True)
                self._list_lay.addStretch(1)
                self._list_lay.addWidget(empty)
                btn_guide = QPushButton(
                    _t(lang, "🔄 立即重试", "🔄 Retry Now")
                    if total_count == 0
                    else _t(lang, "✕ 清空筛选", "✕ Clear Filters"),
                    self._list_container,
                )
                btn_guide.setObjectName("RelicChipBtn")
                btn_guide.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_guide.setCursor(Qt.CursorShape.PointingHandCursor)
                if total_count == 0:
                    btn_guide.clicked.connect(self._on_refresh_clicked)
                else:
                    btn_guide.clicked.connect(self._reset_all_filters)
                self._list_lay.addWidget(btn_guide, 0, Qt.AlignmentFlag.AlignHCenter)
                self._list_lay.addStretch(1)
                return

            # When filtering "all" statuses with a search query (e.g. searching a Prime part),
            # place obtainable relics on top and collapse vaulted relics at the bottom unless expanded.
            separate_vaulted = (self._status_filter == "all") and bool(q)
            if separate_vaulted:
                obtainable = [(r, h) for r, h in scored if r.status != "vaulted"]
                vaulted = [(r, h) for r, h in scored if r.status == "vaulted"]
                for r, hits in obtainable[: self._display_limit]:
                    self._list_lay.addWidget(self._build_relic_card(r, hits, missing_keys))
                if vaulted:
                    toggle_txt = (
                        _t(lang, f"▼ 收起已入库遗物 ({len(vaulted)})", f"▼ Hide Vaulted Relics ({len(vaulted)})")
                        if self._vaulted_expanded
                        else _t(lang, f"▶ 展开已入库遗物 ({len(vaulted)})", f"▶ Show Vaulted Relics ({len(vaulted)})")
                    )
                    btn_v = QPushButton(toggle_txt, self._list_container)
                    btn_v.setObjectName("RelicSmallBtn")
                    btn_v.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_v.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_v.clicked.connect(self._toggle_vaulted_group)
                    self._list_lay.addWidget(btn_v)
                    if self._vaulted_expanded:
                        for r, hits in vaulted[: self._display_limit]:
                            self._list_lay.addWidget(self._build_relic_card(r, hits, missing_keys))
                has_more_sep = (len(obtainable) > self._display_limit) or (
                    self._vaulted_expanded and len(vaulted) > self._display_limit
                )
                if has_more_sep:
                    btn_more = QPushButton(
                        _t(lang, "加载更多遗物", "Load more relics"),
                        self._list_container,
                    )
                    btn_more.setObjectName("RelicSmallBtn")
                    btn_more.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_more.clicked.connect(self._load_more)
                    self._list_lay.addWidget(btn_more)
            else:
                shown = scored[: self._display_limit]
                for r, hits in shown:
                    self._list_lay.addWidget(self._build_relic_card(r, hits, missing_keys))
                if len(scored) > self._display_limit:
                    rem = len(scored) - self._display_limit
                    btn_more = QPushButton(
                        _t(lang, f"加载更多（还有 {rem} 颗遗物）", f"Load more ({rem} remaining)"),
                        self._list_container,
                    )
                    btn_more.setObjectName("RelicSmallBtn")
                    btn_more.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_more.clicked.connect(self._load_more)
                    self._list_lay.addWidget(btn_more)

            self._list_lay.addStretch(1)
        finally:
            self._list_container.setUpdatesEnabled(True)
        if preserve_scroll:
            self._restore_scroll_value(saved_scroll)

    def _toggle_vaulted_group(self) -> None:
        self._vaulted_expanded = not self._vaulted_expanded
        self.refresh_view()

    def _load_more(self) -> None:
        self._display_limit += _PAGE_BATCH_SIZE
        self.refresh_view()

    def _toggle_relic_expand(self, slug: str) -> None:
        if slug in self._expanded_slugs:
            self._expanded_slugs.remove(slug)
            self._just_expanded_slug = ""
        else:
            self._expanded_slugs.add(slug)
            self._just_expanded_slug = slug
        self.refresh_view()

    def _toggle_relic_wishlist(self, rec: RelicRecord) -> None:
        existing = self._store.find_item(item_type="relic", slug=rec.slug, name_en=rec.name_en)
        if existing is not None:
            self._store.remove_item(existing.id)
        else:
            self._store.add_relic(
                rec.name_en,
                rec.name_zh,
                slug=rec.slug,
                relic_era=rec.tier.lower(),
            )

    def _toggle_drop_wishlist(self, drop: RelicDrop) -> None:
        existing = self._store.find_item(item_type="market_item", slug=drop.slug, name_en=drop.item_name_en)
        if existing is not None:
            self._store.remove_item(existing.id)
        else:
            self._store.add_market_item(
                drop.slug,
                drop.item_name_en,
                drop.item_name_zh,
                last_sell_price=int(round(drop.plat_price)) if drop.plat_price else None,
                thumb_url=drop.thumb,
                icon_category=drop.icon_category,
            )

    def _copy_radshare(self, btn: QPushButton, text: str) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        orig = btn.property("_orig_text")
        if not orig:
            orig = btn.text()
            btn.setProperty("_orig_text", orig)
        btn.setText(_t(self._lang, "✓ 已复制", "✓ Copied"))

        def _restore() -> None:
            try:
                btn.setText(str(orig))
            except RuntimeError:
                pass

        QTimer.singleShot(1200, _restore)

    def _build_relic_card(
        self,
        rec: RelicRecord,
        wl_hits: List[RelicDrop],
        missing_keys: Set[str],
    ) -> QFrame:
        lang = self._lang
        is_exp = rec.slug in self._expanded_slugs
        card = QFrame(self._list_container)
        card.setObjectName("RelicCard")
        outer = QVBoxLayout(card)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Header row (clickable to expand/collapse)
        hdr = QFrame(card)
        hdr.setCursor(Qt.CursorShape.PointingHandCursor)
        hdr.setStyleSheet("QFrame { background: transparent; border: none; }")
        h_lay = QHBoxLayout(hdr)
        h_lay.setContentsMargins(10, 7, 10, 7)
        h_lay.setSpacing(7)

        arrow = QLabel("▼" if is_exp else "▶", hdr)
        arrow.setObjectName("RelicMeta")
        arrow.setFixedWidth(12)
        h_lay.addWidget(arrow)

        ic = IconManager.instance().create_clickable_icon(
            rec.icon_category(),
            rec.display_name(lang),
            wiki_name=rec.name_en,
            en_name=rec.name_en,
            zh_name=rec.name_zh,
            size=20,
            lang=lang,
            theme_colors=self._theme_colors,
            parent=hdr,
        )
        h_lay.addWidget(ic, 0, Qt.AlignmentFlag.AlignVCenter)

        title_lbl = QLabel(rec.display_name(lang), hdr)
        title_lbl.setObjectName("RelicTitle")
        if _is_zh(lang) and rec.name_en and rec.name_en != title_lbl.text():
            title_lbl.setToolTip(rec.name_en)
        h_lay.addWidget(title_lbl)

        st_txt, st_col = rec.status_label(lang)
        h_lay.addWidget(self._make_badge(st_txt, st_col, parent=hdr))

        wl_badge = self._make_badge("", "#F5C542", parent=hdr)
        h_lay.addWidget(wl_badge)
        self._apply_relic_wl_badge(card, wl_badge, wl_hits)

        # Live fissure indicator on collapsed row if any farm source has an active fissure
        eff_sources = rec.effective_sources()
        if any(s.fissure_active for s in eff_sources):
            h_lay.addWidget(self._make_badge(_t(lang, "🔥 有裂缝", "🔥 Fissure"), "#FB923C", parent=hdr))

        h_lay.addStretch(1)

        # EV compact summary + refinement recommendation badge (no redundant `p` suffix)
        if rec.ev_intact_plat > 0 or rec.ev_radiant_plat > 0:
            if rec.ev_gain_per_100_traces >= 10.0:
                ref_pill = self._make_badge(_t(lang, "✨ 建议光辉", "✨ Radiant"), "#F59E0B", hdr)
                ref_pill.setToolTip(
                    _t(
                        lang,
                        f"精炼至光辉每 100 虚空光体期望增值 +{rec.ev_gain_per_100_traces:.1f} 白金",
                        f"Refining to Radiant adds +{rec.ev_gain_per_100_traces:.1f} Plat EV per 100 traces",
                    )
                )
                h_lay.addWidget(ref_pill)
            elif rec.ev_radiant_plat > 0 and rec.ev_gain_per_100_traces < 4.0:
                ref_pill = self._make_badge(_t(lang, "完整即可", "Intact OK"), "#64748B", hdr)
                h_lay.addWidget(ref_pill)

            gain_s = f"+{rec.ev_gain_per_100_traces:.1f}" if rec.ev_gain_per_100_traces >= 0 else f"{rec.ev_gain_per_100_traces:.1f}"
            ev_txt = _t(
                lang,
                f"完 {rec.ev_intact_plat:.1f} | 光 {rec.ev_radiant_plat:.1f} ({gain_s})",
                f"Int {rec.ev_intact_plat:.1f} | Rad {rec.ev_radiant_plat:.1f} ({gain_s})",
            )
            ev_lbl = QLabel(ev_txt, hdr)
            ev_lbl.setObjectName("RelicMeta")
            h_lay.addWidget(ev_lbl)

        in_wl = self._store.find_item(item_type="relic", slug=rec.slug, name_en=rec.name_en) is not None
        btn_wl = QPushButton(hdr)
        btn_wl.setObjectName("RelicSmallBtn")
        btn_wl.setFixedSize(28, 26)
        btn_wl.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_wl.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_wl.setToolTip(_t(lang, "加入/移出愿望单", "Toggle Wishlist"))
        self._apply_heart_btn_style(btn_wl, in_wl, bold=True)
        btn_wl.clicked.connect(lambda _c=False, r=rec: self._toggle_relic_wishlist(r))
        h_lay.addWidget(btn_wl)

        def _hdr_mouse_press(ev: Any, slug: str = rec.slug) -> None:
            if ev.button() == Qt.MouseButton.LeftButton:
                self._toggle_relic_expand(slug)

        hdr.mousePressEvent = _hdr_mouse_press  # type: ignore[method-assign]
        outer.addWidget(hdr)

        drop_rows_meta: List[Dict[str, Any]] = []
        if is_exp:
            detail_panel, drop_rows_meta = self._build_detail_panel(rec, missing_keys, card)
            outer.addWidget(detail_panel)
            if getattr(self, "_just_expanded_slug", "") == rec.slug:
                self._just_expanded_slug = ""
                from src.ui_animations import animate_widget_reveal

                animate_widget_reveal(detail_panel)

        self._rendered_cards.append(
            {
                "rec": rec,
                "card": card,
                "btn_wl": btn_wl,
                "wl_badge": wl_badge,
                "drop_rows": drop_rows_meta,
            }
        )

        return card

    def _build_detail_panel(
        self,
        rec: RelicRecord,
        missing_keys: Set[str],
        parent: QWidget,
    ) -> Tuple[QFrame, List[Dict[str, Any]]]:
        lang = self._lang
        panel = QFrame(parent)
        panel.setObjectName("RelicDetailPanel")
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(12, 8, 12, 10)
        lay.setSpacing(8)
        drop_rows_meta: List[Dict[str, Any]] = []

        # 1. EV & Radshare Action Bar
        ev_bar = QHBoxLayout()
        ev_bar.setSpacing(8)
        ev_summary = QLabel(
            _t(
                lang,
                f"精炼期望：完整 {rec.ev_intact_plat:.1f} / 光辉 {rec.ev_radiant_plat:.1f}（每100光体增值 {rec.ev_gain_per_100_traces:+.1f}）· 杜卡德 {rec.ev_intact_ducats:.0f}→{rec.ev_radiant_ducats:.0f}",
                f"EV: Intact {rec.ev_intact_plat:.1f} / Radiant {rec.ev_radiant_plat:.1f} ({rec.ev_gain_per_100_traces:+.1f} / 100 traces) · Ducats {rec.ev_intact_ducats:.0f}→{rec.ev_radiant_ducats:.0f}",
            ),
            panel,
        )
        ev_summary.setObjectName("RelicMeta")
        ev_summary.setWordWrap(True)
        ev_bar.addWidget(ev_summary, stretch=1)

        btn_rad_zh = QPushButton(_t(lang, "📋 光辉招人(中)", "📋 Radshare (CN)"), panel)
        btn_rad_zh.setObjectName("RelicSmallBtn")
        btn_rad_zh.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_rad_zh.setCursor(Qt.CursorShape.PointingHandCursor)
        rad_zh_txt = format_radshare_chat(rec, refinement="radiant", lang="zh_CN")
        btn_rad_zh.setToolTip(rad_zh_txt)
        btn_rad_zh.clicked.connect(lambda _c=False, b=btn_rad_zh, t=rad_zh_txt: self._copy_radshare(b, t))
        ev_bar.addWidget(btn_rad_zh)

        btn_rad_en = QPushButton(_t(lang, "📋 Radshare(英)", "📋 Radshare (EN)"), panel)
        btn_rad_en.setObjectName("RelicSmallBtn")
        btn_rad_en.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_rad_en.setCursor(Qt.CursorShape.PointingHandCursor)
        rad_en_txt = format_radshare_chat(rec, refinement="radiant", lang="en_US")
        btn_rad_en.setToolTip(rad_en_txt)
        btn_rad_en.clicked.connect(lambda _c=False, b=btn_rad_en, t=rad_en_txt: self._copy_radshare(b, t))
        ev_bar.addWidget(btn_rad_en)
        lay.addLayout(ev_bar)

        # 2. Drop Table (6 rewards)
        lbl_drops = QLabel(_t(lang, "📦 掉落物明细", "📦 Drop Table"), panel)
        lbl_drops.setObjectName("RelicSubHeader")
        lay.addWidget(lbl_drops)

        ducat_pm = IconManager.instance().get_text_icon("ducats", size=16)
        plat_pm = IconManager.instance().get_text_icon("platinum", size=16)

        for d in rec.drops:
            is_wl_missing = bool(
                missing_keys
                and (
                    (d.slug and d.slug.lower() in missing_keys)
                    or (normalize_match_key(d.item_name_en) in missing_keys)
                    or (d.item_name_zh and normalize_match_key(d.item_name_zh) in missing_keys)
                )
            )
            d_row_w = QFrame(panel)
            dl = QHBoxLayout(d_row_w)
            dl.setContentsMargins(4, 2, 4, 2)
            dl.setSpacing(6)

            d_ic = IconManager.instance().create_clickable_icon(
                d.icon_category,
                d.display_name(lang),
                thumb_url=d.thumb,
                wiki_name=d.item_name_en,
                en_name=d.item_name_en,
                zh_name=d.item_name_zh,
                size=18,
                lang=lang,
                theme_colors=self._theme_colors,
                parent=d_row_w,
            )
            dl.addWidget(d_ic)

            r_col = RARITY_COLORS.get(d.rarity, "#CBD5E1")
            r_lbl = RARITY_ZH.get(d.rarity, d.rarity) if _is_zh(lang) else (d.rarity[0] if d.rarity else "?")
            dl.addWidget(self._make_badge(r_lbl, r_col, parent=d_row_w))

            name_lbl = QLabel(d.display_name(lang), d_row_w)
            name_lbl.setStyleSheet(f"color: {r_col if d.rarity == 'Rare' else self._theme_colors['text']}; font-size: {self._fpx(12)}px; background: transparent;")
            dl.addWidget(name_lbl, stretch=1)

            missing_badge = self._make_badge(_t(lang, "★ 愿望单缺件", "★ Needed"), "#FFD700", parent=d_row_w)
            dl.addWidget(missing_badge)
            self._apply_drop_missing_style(d_row_w, missing_badge, is_wl_missing)

            # Ducats column: number first, static Ducats icon after (aligned across rows)
            duc_box = QWidget(d_row_w)
            duc_box.setFixedWidth(56)
            duc_lay = QHBoxLayout(duc_box)
            duc_lay.setContentsMargins(0, 0, 0, 0)
            duc_lay.setSpacing(3)
            duc_lay.addStretch(1)
            if d.ducats > 0:
                duc_num = QLabel(f"{d.ducats}", duc_box)
                duc_num.setStyleSheet(
                    f'color: #F5C542; font-size: {self._fpx(11)}px; font-weight: bold; '
                    f'font-family: "Consolas", "Cascadia Mono", "Courier New", "Segoe UI", monospace; background: transparent;'
                )
                duc_lay.addWidget(duc_num)
                duc_ic = QLabel(duc_box)
                duc_ic.setPixmap(ducat_pm)
                duc_ic.setFixedSize(16, 16)
                duc_ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
                duc_ic.setStyleSheet("background: transparent;")
                duc_lay.addWidget(duc_ic)
            dl.addWidget(duc_box)

            # 7-day average trade price column: number first, static Platinum icon after (no trailing 'p')
            avg_p = d.effective_avg_price
            price_box = QWidget(d_row_w)
            price_box.setFixedWidth(116)
            price_lay = QHBoxLayout(price_box)
            price_lay.setContentsMargins(0, 0, 0, 0)
            price_lay.setSpacing(3)
            price_lay.addStretch(1)
            if avg_p is not None and avg_p > 0:
                price_txt = _t(lang, f"7天均价 {avg_p:.1f}", f"7d Avg {avg_p:.1f}")
                plat_num = QLabel(price_txt, price_box)
                plat_num.setStyleSheet(
                    f'color: #38BDF8; font-size: {self._fpx(11)}px; font-weight: bold; '
                    f'font-family: "Consolas", "Cascadia Mono", "Courier New", "Segoe UI", monospace; background: transparent;'
                )
                plat_num.setToolTip(_t(lang, "Warframe.market 7天交易平均价", "Warframe.market 7-day average price"))
                price_lay.addWidget(plat_num)
                plat_ic = QLabel(price_box)
                plat_ic.setPixmap(plat_pm)
                plat_ic.setFixedSize(16, 16)
                plat_ic.setAlignment(Qt.AlignmentFlag.AlignCenter)
                plat_ic.setStyleSheet("background: transparent;")
                price_lay.addWidget(plat_ic)
            else:
                dash_lbl = QLabel("—", price_box)
                dash_lbl.setObjectName("RelicMeta")
                price_lay.addWidget(dash_lbl)
            dl.addWidget(price_box)

            b_heart: Optional[QPushButton] = None
            if d.slug and d.slug != "forma_blueprint":
                d_tracked = self._store.find_item(item_type="market_item", slug=d.slug, name_en=d.item_name_en) is not None
                b_heart = QPushButton(d_row_w)
                b_heart.setObjectName("RelicSmallBtn")
                b_heart.setFixedSize(28, 26)
                b_heart.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b_heart.setCursor(Qt.CursorShape.PointingHandCursor)
                b_heart.setToolTip(_t(lang, "加入/移出愿望单盯盘", "Toggle Wishlist"))
                self._apply_heart_btn_style(b_heart, d_tracked, bold=False)
                b_heart.clicked.connect(lambda _c=False, dr=d: self._toggle_drop_wishlist(dr))
                dl.addWidget(b_heart)

            drop_rows_meta.append(
                {
                    "drop": d,
                    "row_frame": d_row_w,
                    "missing_badge": missing_badge,
                    "btn_heart": b_heart,
                }
            )
            lay.addWidget(d_row_w)

        # 3. Fastest Farm Sources
        eff_sources = rec.effective_sources()
        rem_txt = _format_expiry_remaining(rec.resurgence_expiry_iso, lang)
        src_hdr_txt = _t(lang, "⚡ 最快获取途径（按期望耗时排序）", "⚡ Fastest Farming Sources (by Expected Time)")
        if rec.status == "resurgence" and rem_txt:
            src_hdr_txt += _t(lang, f" · 瓦奇娅剩余 {rem_txt}", f" · Varzia ends in {rem_txt}")
        lbl_src = QLabel(src_hdr_txt, panel)
        lbl_src.setObjectName("RelicSubHeader")
        lay.addWidget(lbl_src)

        if not eff_sources:
            no_src = QLabel(
                _t(
                    lang,
                    "当前已入库，暂无常规掉落节点（可等待 Prime 重生瓦奇娅返场或在市场交易获取）。",
                    "Currently Vaulted — no active drop nodes (wait for Prime Resurgence or trade).",
                ),
                panel,
            )
            no_src.setObjectName("RelicMeta")
            no_src.setWordWrap(True)
            lay.addWidget(no_src)
        else:
            for idx, s in enumerate(eff_sources[:8], start=1):
                s_row = QHBoxLayout()
                s_row.setContentsMargins(4, 1, 4, 1)
                s_row.setSpacing(6)

                rank_lbl = QLabel(f"#{idx}", panel)
                rank_lbl.setObjectName("RelicMeta")
                rank_lbl.setFixedWidth(22)
                s_row.addWidget(rank_lbl)

                loc_lbl = QLabel(s.display_location(lang), panel)
                loc_lbl.setStyleSheet(f"color: {self._theme_colors['text']}; font-size: {self._fpx(11)}px; font-weight: bold; background: transparent;")
                s_row.addWidget(loc_lbl)

                m_lbl = QLabel(s.display_mission(lang), panel)
                m_lbl.setObjectName("RelicMeta")
                s_row.addWidget(m_lbl)

                if s.controllable_bc:
                    s_row.addWidget(self._make_badge(_t(lang, "可定向控轮 B/C", "Target B/C"), "#38BDF8", parent=panel))

                if s.fissure_active:
                    s_row.addWidget(
                        self._make_badge(
                            s.fissure_label_zh if _is_zh(lang) else s.fissure_label_en,
                            "#FB923C",
                            parent=panel,
                        )
                    )

                s_row.addStretch(1)

                eta_txt = (
                    _t(lang, f"{s.drop_chance:.1f}% · 约 {s.expected_min_per_relic:.1f} 分钟/个", f"{s.drop_chance:.1f}% · ~{s.expected_min_per_relic:.1f}m/relic")
                    if s.expected_min_per_relic < 900
                    else f"{s.drop_chance:.1f}%"
                )
                eta_lbl = QLabel(eta_txt, panel)
                eta_lbl.setStyleSheet(f"color: #34D399; font-size: {self._fpx(11)}px; background: transparent;")
                s_row.addWidget(eta_lbl)
                lay.addLayout(s_row)

                note = s.note_zh if _is_zh(lang) else s.note_en
                if note:
                    n_lbl = QLabel(f"    ↳ {note}", panel)
                    n_lbl.setObjectName("RelicMeta")
                    n_lbl.setWordWrap(True)
                    lay.addWidget(n_lbl)

        return panel, drop_rows_meta
