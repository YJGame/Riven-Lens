"""Warframe & Weapon Acquisition Subview (`战甲` / `武器`) for `📖 资料图鉴`.

Design:
  - Reuses `GearDropRepository` (`src/gear_drop_data.py`), `IconManager` (clickable 20x20
    Wiki Text Icon -> `ItemImagePreviewPopup`), and `WishlistStore` (`♡` in-place sync).
  - Debounced (150ms) CN/EN fuzzy search + category filter chips + paged rendering
    (50 items per page with "Load More") for smooth performance.
  - Strict PyQt6 anti-white-window hygiene: explicit parents, `w.hide(); w.setParent(None);
    w.deleteLater()`, `setUpdatesEnabled(False)` around rebuilds, `NoFocus` on buttons,
    and `IconManager.instance().hide_preview()` on `hideEvent`.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QGuiApplication, QMouseEvent
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.data_updater import HotDataManager
from src.gear_drop_data import GearDropRepository, GearRecord
from src.icon_manager import IconManager
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    clamp_overlay_font_size,
    is_paper_brutal_theme,
    resolve_theme_colors,
    scale_ui_font_px,
)
from src.wishlist_store import WishlistStore

GEAR_PAGE_SIZE = 50

# (filter_key, zh_label, en_label, accent_hex)
WARFRAME_FILTERS: Tuple[Tuple[str, str, str, str], ...] = (
    ("all", "全部", "All", "#94A3B8"),
    ("shop_dojo", "商店/道场", "Market / Dojo", "#38BDF8"),
    ("boss", "刺杀 Boss", "Boss Drop", "#FB7185"),
    ("quest", "系列任务", "Quest", "#C084FC"),
    ("bounty_syndicate", "赏金", "Bounty", "#34D399"),
    ("circuit_special", "回廊/特殊", "Circuit / Special", "#F5C542"),
)

WEAPON_FILTERS: Tuple[Tuple[str, str, str, str], ...] = (
    ("all", "全部", "All", "#94A3B8"),
    ("primary", "主武器", "Primary", "#60A5FA"),
    ("secondary", "副武器", "Secondary", "#38BDF8"),
    ("melee", "近战", "Melee", "#F97316"),
    ("archgun", "空战武器", "Archgun", "#22D3EE"),
    ("dojo", "道场实验室", "Dojo Lab", "#34D399"),
    ("nemesis", "玄骸/姐妹/终幕", "Kuva / Tenet / Coda", "#C084FC"),
    ("baro_invasion_syndicate", "奸商/入侵/集团", "Baro / Invasion / Syndicate", "#F5C542"),
)

COMPANION_FILTERS: Tuple[Tuple[str, str, str, str], ...] = (
    ("all", "全部", "All", "#94A3B8"),
    ("sentinel", "守护", "Sentinel", "#38BDF8"),
    ("moa", "恐鸟", "MOA", "#A78BFA"),
    ("hound", "猎犬", "Hound", "#F472B6"),
    ("kubrow", "库伯", "Kubrow", "#F59E0B"),
    ("kavat", "库娃", "Kavat", "#FB923C"),
    ("vulpaphyla", "狐帕菲拉", "Vulpaphyla", "#4ADE80"),
    ("predasite", "扑猎达赛", "Predasite", "#34D399"),
)

ARCANE_FILTERS: Tuple[Tuple[str, str, str, str], ...] = (
    ("all", "全部", "All", "#94A3B8"),
    ("warframe", "战甲赋能", "Warframe", "#A78BFA"),
    ("primary", "主武器", "Primary", "#60A5FA"),
    ("secondary", "副武器", "Secondary", "#38BDF8"),
    ("melee", "近战", "Melee", "#F97316"),
    ("operator_amp", "指挥官/增幅器", "Operator / Amp", "#F5C542"),
    ("kitgun_zaw", "组合枪/Zaw", "Kitgun / Zaw", "#34D399"),
)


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
        w = item.widget() if item is not None else None
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item is not None and item.layout() is not None:
            _clear_layout(item.layout())


def _tokenize_search_query(query: str) -> List[str]:
    """Split search query into lowercase tokens, treating half/full-width parens as separators."""
    norm = str(query or "").strip().lower()
    for ch in ("(", ")", "（", "）", "[", "]", "【", "】"):
        norm = norm.replace(ch, " ")
    return [tok for tok in norm.split() if tok]


def filter_gear_for_wiki(
    records: Sequence[GearRecord],
    *,
    query: str = "",
    source_filter: str = "all",
) -> List[GearRecord]:
    """Filter and rank `GearRecord` list by category chip and CN/EN fuzzy query."""
    sf = str(source_filter or "all").strip().lower()
    q = str(query or "").strip().lower()
    tokens = _tokenize_search_query(q)

    scored: List[Tuple[int, str, GearRecord]] = []
    for rec in records:
        if sf and sf != "all":
            if sf not in rec.source_tags:
                continue
        en_l = rec.name_en.lower()
        zh_l = rec.name_zh.lower()
        if tokens:
            blob = f"{zh_l} {en_l} {rec.slug} {rec.primary_source_zh.lower()} {rec.primary_source_en.lower()}"
            if not all(tok in blob for tok in tokens):
                continue
            if en_l == q or zh_l == q:
                q_score = 0
            elif en_l.startswith(q) or zh_l.startswith(q):
                q_score = 1
            else:
                q_score = 2
        else:
            q_score = 0
        scored.append((q_score, en_l, rec))

    scored.sort(key=lambda x: (x[0], x[1]))
    return [x[2] for x in scored]


class _ClickableGearHeader(QFrame):
    """Header row that toggles accordion expansion on left-click."""

    clicked = pyqtSignal()

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
            event.accept()
            return
        super().mousePressEvent(event)


class GearAccordionCard(QFrame):
    """Collapsible Warframe/Weapon acquisition card matching `ModAccordionCard` aesthetics."""

    open_market_requested = pyqtSignal(str)
    open_build_requested = pyqtSignal(str, str)  # (name_en, name_zh)
    open_url_requested = pyqtSignal(str)
    expanded_changed = pyqtSignal(str, bool)

    def __init__(
        self,
        record: GearRecord,
        *,
        store: WishlistStore,
        lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.record = record
        self._store = store
        self._lang = str(lang or "zh_CN")
        self._theme_colors = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._font_px = clamp_overlay_font_size(font_px)
        self._expanded = False
        self._details_built = False

        self.setObjectName("ResourceCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---- Collapsed Header ----
        self._header = _ClickableGearHeader(self)
        self._header.setObjectName("ResourceCardHeader")
        self._header.clicked.connect(self.toggle_expanded)

        h_lay = QHBoxLayout(self._header)
        h_lay.setContentsMargins(10, 7, 10, 7)
        h_lay.setSpacing(8)

        self._lbl_arrow = QLabel("▸", self._header)
        self._lbl_arrow.setObjectName("ResourceArrow")
        self._lbl_arrow.setFixedWidth(12)
        h_lay.addWidget(self._lbl_arrow)

        self._icon_widget = IconManager.instance().create_clickable_icon(
            record.icon_category,
            record.display_name(self._lang),
            thumb_url=record.thumb or None,
            wiki_name=record.wiki_title or record.name_en,
            slug=record.wm_slug or record.slug,
            en_name=record.name_en,
            zh_name=record.name_zh,
            size=20,
            lang=self._lang,
            theme_colors=self._theme_colors,
            parent=self._header,
        )
        h_lay.addWidget(self._icon_widget)

        # Name block
        name_box = QVBoxLayout()
        name_box.setContentsMargins(0, 0, 0, 0)
        name_box.setSpacing(1)
        self._lbl_name_primary = QLabel("", self._header)
        self._lbl_name_primary.setObjectName("ResourceNameZh")
        self._lbl_name_primary.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._lbl_name_primary.setMinimumWidth(0)
        self._lbl_name_sub = QLabel("", self._header)
        self._lbl_name_sub.setObjectName("ResourceNameEn")
        self._lbl_name_sub.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._lbl_name_sub.setMinimumWidth(0)
        name_box.addWidget(self._lbl_name_primary)
        name_box.addWidget(self._lbl_name_sub)
        h_lay.addLayout(name_box, stretch=1)

        # MR badge lives inside the expanded Dropdown (created lazily in `_build_details`)
        self._lbl_mr: Optional[QLabel] = None

        # Primary source badge
        self._lbl_badge = QLabel("", self._header)
        self._lbl_badge.setObjectName("ResourceCatBadge")
        h_lay.addWidget(self._lbl_badge)

        # Wishlist `♡` toggle
        self._btn_wishlist = QPushButton("♡", self._header)
        self._btn_wishlist.setObjectName("ResourceWishlistBtn")
        self._btn_wishlist.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_wishlist.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_wishlist.setFixedWidth(28)
        self._btn_wishlist.clicked.connect(self._on_wishlist_clicked)
        h_lay.addWidget(self._btn_wishlist)

        outer.addWidget(self._header)

        # ---- Expanded Detail Container (lazy built) ----
        self._detail_frame = QFrame(self)
        self._detail_frame.setObjectName("ResourceDetailBox")
        self._detail_frame.setVisible(False)
        self._detail_lay = QVBoxLayout(self._detail_frame)
        self._detail_lay.setContentsMargins(12, 8, 12, 10)
        self._detail_lay.setSpacing(6)
        outer.addWidget(self._detail_frame)

        self._refresh_header_texts()
        self.sync_wishlist_state()

    def _refresh_header_texts(self) -> None:
        if _is_zh(self._lang):
            self._lbl_name_primary.setText(self.record.name_zh or self.record.name_en)
            if self.record.name_en and self.record.name_en.lower() not in (self.record.name_zh or "").lower():
                self._lbl_name_primary.setToolTip(self.record.name_en)
            else:
                self._lbl_name_primary.setToolTip("")
        else:
            self._lbl_name_primary.setText(self.record.name_en or self.record.name_zh)
            self._lbl_name_primary.setToolTip("")
        self._lbl_name_sub.setText("")
        self._lbl_name_sub.setVisible(False)

        b_txt = (
            self.record.primary_source_zh if _is_zh(self._lang) else self.record.primary_source_en
        ) or self.record.primary_source_zh or self.record.primary_source_en
        self._lbl_badge.setText(b_txt)
        self._apply_badge_styles()

    def _apply_badge_styles(self) -> None:
        _bg_c = QColor((self._theme_colors or {}).get("bg", "#120C20"))
        _is_light = (0.299 * _bg_c.red() + 0.587 * _bg_c.green() + 0.114 * _bg_c.blue()) / 255.0 >= 0.55
        _is_brutal = is_paper_brutal_theme(self._theme_colors)

        if self._lbl_mr is not None:
            if _is_brutal:
                self._lbl_mr.setStyleSheet(
                    "background: #FFFFFF; color: #181818; "
                    "border: 1px solid #181818; border-radius: 2px; "
                    "padding: 1px 6px; font-weight: 700;"
                )
            elif _is_light:
                self._lbl_mr.setStyleSheet(
                    "background: rgba(0, 0, 0, 0.05); color: #181818; "
                    "border: 1px solid rgba(24, 24, 24, 0.24); border-radius: 8px; "
                    "padding: 1px 6px; font-weight: 600;"
                )
            else:
                self._lbl_mr.setStyleSheet(
                    "background: rgba(255, 255, 255, 0.08); color: rgba(255, 255, 255, 0.88); "
                    "border: 1px solid rgba(255, 255, 255, 0.14); border-radius: 8px; "
                    "padding: 1px 6px; font-weight: 600;"
                )

        b_hex = self.record.primary_source_color or "#94A3B8"
        if _is_brutal:
            self._lbl_badge.setStyleSheet(
                f"background: {_rgba_str(b_hex, 0.18)}; color: #181818; "
                "border: 1px solid #181818; border-radius: 2px; "
                "padding: 1px 7px; font-weight: 700;"
            )
        else:
            self._lbl_badge.setStyleSheet(
                f"background: {_rgba_str(b_hex, 0.16)}; color: {b_hex}; "
                f"border: 1px solid {_rgba_str(b_hex, 0.45)}; border-radius: 9px; "
                f"padding: 1px 7px; font-weight: 600;"
            )

    def apply_theme_colors(self, colors: Dict[str, str]) -> None:
        if isinstance(colors, dict) and colors:
            self._theme_colors = dict(colors)
            self._apply_badge_styles()
            if hasattr(self, "_icon_widget") and self._icon_widget is not None:
                self._icon_widget.set_theme_colors(self._theme_colors)

    def _find_in_wishlist(self) -> Any:
        slug = self.record.wm_slug if (self.record.tradable and self.record.wm_slug) else ""
        return self._store.find_item(
            slug=slug,
            name_en=self.record.name_en,
            name_zh=self.record.name_zh,
        )

    def _on_wishlist_clicked(self) -> None:
        existing = self._find_in_wishlist()
        if existing is not None:
            self._store.remove_item(existing.id)
        else:
            self._store.add_market_item(
                self.record.wm_slug if (self.record.tradable and self.record.wm_slug) else "",
                self.record.name_en,
                self.record.name_zh,
                thumb_url=self.record.thumb,
                icon_category=self.record.icon_category,
            )
        self.sync_wishlist_state()

    def sync_wishlist_state(self) -> None:
        in_wl = self._find_in_wishlist() is not None
        self._btn_wishlist.setText("♥" if in_wl else "♡")
        self._btn_wishlist.setStyleSheet(
            "QPushButton#ResourceWishlistBtn { background-color: rgba(251, 113, 133, 0.14); color: #FB7185; border: 1px solid rgba(251, 113, 133, 0.65); border-radius: 6px; padding: 0px; font-size: 16px; font-weight: bold; }"
            "QPushButton#ResourceWishlistBtn:hover { background-color: rgba(251, 113, 133, 0.24); border-color: #FB7185; }"
            if in_wl
            else "QPushButton#ResourceWishlistBtn { background-color: transparent; color: #94A3B8; border: 1px solid rgba(148, 163, 184, 0.40); border-radius: 6px; padding: 0px; font-size: 16px; }"
            "QPushButton#ResourceWishlistBtn:hover { background-color: rgba(251, 113, 133, 0.12); color: #FB7185; border-color: rgba(251, 113, 133, 0.65); }"
        )
        self._btn_wishlist.setToolTip(
            _t(self._lang, "已加入愿望单（点击移除）", "In Wishlist (click to remove)")
            if in_wl
            else _t(self._lang, "加入愿望单", "Add to Wishlist")
        )

    def toggle_expanded(self) -> None:
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded: bool) -> None:
        from src.ui_animations import animate_widget_reveal, stop_widget_reveal

        target = bool(expanded)
        if target and not self._details_built:
            self._build_details()
        changed = self._expanded != target
        self._expanded = target
        self._lbl_arrow.setText("▾" if self._expanded else "▸")
        if not self._expanded:
            stop_widget_reveal(self._detail_frame)
        self._detail_frame.setVisible(self._expanded)
        if self._expanded and changed:
            animate_widget_reveal(self._detail_frame)
        self.expanded_changed.emit(self.record.slug, self._expanded)

    def _build_details(self) -> None:
        self._details_built = True
        self._lbl_mr = None
        _clear_layout(self._detail_lay)

        # Mastery Rank metadata row (shown at top of Dropdown ONLY for weapons with MR > 0)
        _mr_val = int(self.record.mastery_req or 0)
        if self.record.kind == "weapon" and _mr_val > 0:
            mr_row = QWidget(self._detail_frame)
            mr_row.setStyleSheet("background: transparent; border: none;")
            mr_lay = QHBoxLayout(mr_row)
            mr_lay.setContentsMargins(2, 0, 2, 2)
            mr_lay.setSpacing(6)
            lbl_mr_prefix = QLabel(_t(self._lang, "段位要求：", "Mastery Rank:"), mr_row)
            lbl_mr_prefix.setObjectName("ResourceMethodTips")
            lbl_mr_prefix.setStyleSheet("background: transparent; border: none; font-weight: 600;")
            mr_lay.addWidget(lbl_mr_prefix)
            self._lbl_mr = QLabel(f"MR {_mr_val}", mr_row)
            self._lbl_mr.setObjectName("ResourceMrBadge")
            mr_lay.addWidget(self._lbl_mr)
            mr_lay.addStretch(1)
            self._detail_lay.addWidget(mr_row)
            self._apply_badge_styles()

        if not self.record.components:
            lbl_none = QLabel(
                _t(
                    self._lang,
                    "暂无详细掉落数据，可点击下方 Wiki 按钮查看最新获取攻略。",
                    "No detailed drop table available yet. Click Wiki below for full acquisition details.",
                ),
                self._detail_frame,
            )
            lbl_none.setObjectName("ResourceMethodTips")
            lbl_none.setWordWrap(True)
            self._detail_lay.addWidget(lbl_none)
        else:
            for comp in self.record.components:
                comp_card = QFrame(self._detail_frame)
                comp_card.setObjectName("ResourceMethodCard")
                c_lay = QVBoxLayout(comp_card)
                c_lay.setContentsMargins(8, 6, 8, 6)
                c_lay.setSpacing(4)

                # Component header with `modular` static icon
                c_head = QHBoxLayout()
                c_head.setContentsMargins(0, 0, 0, 0)
                c_head.setSpacing(6)
                ic_lbl = IconManager.instance().create_static_icon_label("modular", size=16, parent=comp_card)
                c_head.addWidget(ic_lbl)
                lbl_cname = QLabel(comp.display_name(self._lang), comp_card)
                lbl_cname.setObjectName("ResourceMethodTitle")
                c_head.addWidget(lbl_cname)
                c_head.addStretch(1)
                c_lay.addLayout(c_head)

                if not comp.sources:
                    lbl_no_src = QLabel(
                        _t(self._lang, "• 暂无明确掉落记录（详见 Wiki）", "• See Wiki for acquisition details"),
                        comp_card,
                    )
                    lbl_no_src.setObjectName("ResourceMethodTips")
                    c_lay.addWidget(lbl_no_src)
                else:
                    for src in comp.sources:
                        row = QHBoxLayout()
                        row.setContentsMargins(20, 0, 0, 0)
                        row.setSpacing(6)
                        loc_txt = src.display_location(self._lang)
                        lbl_loc = QLabel(f"• {loc_txt}", comp_card)
                        lbl_loc.setObjectName("ResourceMethodTips")
                        lbl_loc.setWordWrap(True)
                        row.addWidget(lbl_loc, stretch=1)

                        if src.chance is not None and 0 < src.chance < 100.0:
                            lbl_ch = QLabel(f"{src.chance:.2f}%", comp_card)
                            lbl_ch.setObjectName("ResourceMethodLoc")
                            row.addWidget(lbl_ch)
                        c_lay.addLayout(row)

                self._detail_lay.addWidget(comp_card)

        # Action bar: Market Check (if tradable) + Wiki link
        act_row = QHBoxLayout()
        act_row.setContentsMargins(0, 2, 0, 0)
        act_row.setSpacing(6)
        act_row.addStretch(1)

        if self.record.tradable and self.record.wm_slug:
            btn_market = QPushButton(
                _t(self._lang, "🔍 去市场查价", "🔍 Check Market"),
                self._detail_frame,
            )
            btn_market.setObjectName("ResourceWikiBtn")
            btn_market.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_market.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_market.clicked.connect(lambda: self.open_market_requested.emit(self.record.wm_slug))
            act_row.addWidget(btn_market)

        if self.record.kind in ("weapon", "warframe", "companion"):
            btn_build = QPushButton(_t(self._lang, "配装", "Build"), self._detail_frame)
            btn_build.setObjectName("ResourceWikiBtn")
            btn_build.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_build.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_build.clicked.connect(
                lambda _c=False, en=self.record.name_en, zh=self.record.name_zh: self.open_build_requested.emit(en, zh)
            )
            act_row.addWidget(btn_build)

        if self.record.wiki_url:
            btn_wiki = QPushButton("🔗 Wiki", self._detail_frame)
            btn_wiki.setObjectName("ResourceWikiBtn")
            btn_wiki.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_wiki.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_wiki.clicked.connect(lambda: self.open_url_requested.emit(self.record.wiki_url))
            act_row.addWidget(btn_wiki)

        self._detail_lay.addLayout(act_row)


class GearWikiViewWidget(QWidget):
    """Independent Warframe or Weapon acquisition view mounted inside `📖 资料图鉴`."""

    open_url_requested = pyqtSignal(str)
    open_market_item_requested = pyqtSignal(str)
    open_build_requested = pyqtSignal(str, str)  # (name_en, name_zh)
    gear_count_changed = pyqtSignal(int)
    filter_drawer_toggled = pyqtSignal(bool)

    def __init__(
        self,
        *,
        kind: str = "warframe",  # "warframe" | "weapon" | "companion" | "arcane"
        repo: Optional[GearDropRepository] = None,
        store: Optional[WishlistStore] = None,
        initial_lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._kind = kind if kind in ("warframe", "weapon", "companion", "arcane") else "weapon"
        self._repo = repo if repo is not None else GearDropRepository.instance()
        self._store = store if store is not None else WishlistStore.instance()
        self._lang = str(initial_lang or "zh_CN")
        self._theme_colors = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._font_px = clamp_overlay_font_size(font_px)

        self._selected_filter: str = "all"
        self._page_limit: int = GEAR_PAGE_SIZE
        self._filtered_records: List[GearRecord] = []
        self._rendered_cards: List[GearAccordionCard] = []
        self._expanded_slugs: set[str] = set()
        self._filter_buttons: Dict[str, QPushButton] = {}
        self._selected_weapon_subcat: str = ""
        self._fetch_started: bool = False

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(self._on_debounced_search)

        self._pending_scroll_val: Optional[int] = None
        self._scroll_restore_timer = QTimer(self)
        self._scroll_restore_timer.setSingleShot(True)
        self._scroll_restore_timer.setInterval(0)
        self._scroll_restore_timer.timeout.connect(self._apply_pending_scroll)

        self._build_ui()
        self._retranslate()
        self._apply_theme()

        self._store.wishlist_changed.connect(self._sync_wishlist_in_place)
        self._reload_from_repo(auto_fetch=False)

    def _filters_spec(self) -> Tuple[Tuple[str, str, str, str], ...]:
        if self._kind == "warframe":
            return WARFRAME_FILTERS
        if self._kind == "companion":
            return COMPANION_FILTERS
        if self._kind == "arcane":
            return ARCANE_FILTERS
        return WEAPON_FILTERS

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # 1. Top Search & Category Filter Card
        self._top_frame = QFrame(self)
        self._top_frame.setObjectName("ResourceTopCard")
        self._top_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        top_lay = QVBoxLayout(self._top_frame)
        top_lay.setContentsMargins(10, 8, 10, 8)
        top_lay.setSpacing(7)

        search_row = QHBoxLayout()
        search_row.setSpacing(6)

        self._inp_search = QLineEdit(self._top_frame)
        self._inp_search.setObjectName("ResourceSearchInput")
        self._inp_search.setClearButtonEnabled(True)
        self._inp_search.textChanged.connect(self._on_search_text_changed)
        search_row.addWidget(self._inp_search, stretch=1)

        self._btn_clear = QPushButton("", self._top_frame)
        self._btn_clear.setObjectName("ResourceClearBtn")
        self._btn_clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_clear.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_clear.clicked.connect(self._on_clear_clicked)
        search_row.addWidget(self._btn_clear)

        self._filter_drawer_expanded = False
        self._btn_toggle_filters = QPushButton("", self._top_frame)
        self._btn_toggle_filters.setObjectName("ResourceClearBtn")
        self._btn_toggle_filters.setCheckable(True)
        self._btn_toggle_filters.setChecked(False)
        self._btn_toggle_filters.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_toggle_filters.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_toggle_filters.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_filters.clicked.connect(lambda _c=False: self.filter_drawer_toggled.emit(not self._filter_drawer_expanded))
        search_row.addWidget(self._btn_toggle_filters)
        top_lay.addLayout(search_row)

        # Collapsible filter drawer (default collapsed)
        self._filter_drawer = QWidget(self._top_frame)
        self._filter_drawer.setObjectName("ResourceFilterDrawer")
        self._filter_drawer.setStyleSheet("QWidget#ResourceFilterDrawer { background: transparent; border: none; }")
        fd_lay = QVBoxLayout(self._filter_drawer)
        fd_lay.setContentsMargins(0, 0, 0, 0)
        fd_lay.setSpacing(5)

        # Category Filter Chips
        chip_grid = QGridLayout()
        chip_grid.setContentsMargins(0, 0, 0, 0)
        chip_grid.setHorizontalSpacing(5)
        chip_grid.setVerticalSpacing(5)
        filters = self._filters_spec()
        cols = 3 if self._kind == "warframe" else 4
        for idx, (fkey, _zh, _en, _hex) in enumerate(filters):
            btn = QPushButton("", self._filter_drawer)
            btn.setObjectName("ResourceCatChip")
            btn.setCheckable(True)
            btn.setChecked(fkey == "all")
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=fkey: self._select_filter(k))
            self._filter_buttons[fkey] = btn
            chip_grid.addWidget(btn, idx // cols, idx % cols)
        fd_lay.addLayout(chip_grid)

        self._lbl_count = QLabel("", self._filter_drawer)
        self._lbl_count.setObjectName("ResourceCountLabel")
        self._lbl_count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        fd_lay.addWidget(self._lbl_count)
        self._filter_drawer.setVisible(False)
        top_lay.addWidget(self._filter_drawer)
        root.addWidget(self._top_frame)

        # 2. Scrollable Accordion List
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("ResourceScrollArea")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._list_container = QWidget(self._scroll)
        self._list_container.setObjectName("ResourceListContainer")
        self._list_lay = QVBoxLayout(self._list_container)
        self._list_lay.setContentsMargins(0, 0, 4, 0)
        self._list_lay.setSpacing(6)
        self._scroll.setWidget(self._list_container)
        root.addWidget(self._scroll, stretch=1)

    def _reload_from_repo(self, *, auto_fetch: bool = False) -> None:
        all_recs = self._repo.list_gear(kind=self._kind)
        self.gear_count_changed.emit(len(all_recs))
        if auto_fetch and not all_recs and not self._fetch_started:
            self._fetch_started = True
            HotDataManager.instance().start_hot_update(["gear"])
        self._apply_filter_and_render(reset_page=True)

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._fetch_started and not self._repo.list_gear(kind=self._kind):
            self._fetch_started = True
            HotDataManager.instance().start_hot_update(["gear"])

    def on_hot_reloaded(self) -> None:
        """Zero-restart reload triggered by `HotDataManager.data_hot_reloaded`."""
        self._repo.reload()
        self._reload_from_repo(auto_fetch=False)

    def total_gear_count(self) -> int:
        return len(self._repo.list_gear(kind=self._kind))

    def _on_search_text_changed(self, _text: str) -> None:
        self._search_timer.start()

    def _on_debounced_search(self) -> None:
        self._apply_filter_and_render(reset_page=True)

    def refresh_view(self, *, preserve_scroll: bool = False) -> None:
        """Immediately apply current search/filter state without waiting for debounce."""
        self._search_timer.stop()
        self._apply_filter_and_render(reset_page=not preserve_scroll)

    def apply_external_search(self, query: str, *, expand_slug: str = "") -> None:
        """Reset category filters, set search box text silently, and immediately filter."""
        self._search_timer.stop()
        self._selected_filter = "all"
        self._selected_weapon_subcat = ""
        for k, btn in self._filter_buttons.items():
            btn.setChecked(k == "all")
        self._refresh_filter_button_texts()
        self._inp_search.blockSignals(True)
        self._inp_search.setText(str(query or "").strip())
        self._inp_search.blockSignals(False)
        self._apply_filter_and_render(reset_page=True)
        target_slug = str(expand_slug or "").strip().lower()
        if target_slug:
            for card in self._rendered_cards:
                if card.record.slug.lower() == target_slug or card.record.name_en.lower() == target_slug:
                    card.set_expanded(True)
                    break

    def visible_gear_slugs(self) -> List[str]:
        """Return currently rendered gear slugs in display order."""
        return [card.record.slug for card in self._rendered_cards]

    def _on_clear_clicked(self) -> None:
        self._search_timer.stop()
        if self._inp_search.text():
            self._inp_search.clear()
        self._selected_filter = "all"
        self._selected_weapon_subcat = ""
        for k, btn in self._filter_buttons.items():
            btn.setChecked(k == "all")
        self._refresh_filter_button_texts()
        self._apply_filter_and_render(reset_page=True)

    def _classify_weapon_record_subcat(self, rec: GearRecord, slot_hint: str = "") -> Tuple[str, str]:
        from src.build_optimizer import classify_weapon_menu_bucket

        tags = rec.source_tags or ()
        slot = slot_hint or (
            "secondary" if "secondary" in tags else ("melee" if "melee" in tags else "primary")
        )
        w_cls = "pistol" if slot == "secondary" else ("melee" if slot == "melee" else "rifle")
        return classify_weapon_menu_bucket(rec.slug, rec.name_en, w_cls)

    def build_weapon_slot_menu(self, slot_key: str) -> QMenu:
        """Build subcategory dropdown menu for Primary / Secondary / Melee weapon filter chip."""
        from src.build_optimizer import WEAPON_MENU_GROUPS

        is_zh = _is_zh(self._lang)
        menu = QMenu(self)
        bg = self._theme_colors.get("bg", "#141824")
        border = self._theme_colors.get("border", "#2D3954")
        accent = self._theme_colors.get("accent", "#FFD54F")
        text = self._theme_colors.get("text", "#F0F4FC")
        menu_bg = _blend_hex(bg, "#000000", 0.18)
        sm_px = scale_ui_font_px(12, self._font_px)
        menu.setStyleSheet(
            f"QMenu {{ background-color: {menu_bg}; color: {text}; border: 1px solid {border}; "
            f"border-radius: 6px; padding: 4px; font-size: {sm_px}px; }}"
            f"QMenu::item {{ padding: 5px 18px 5px 10px; border-radius: 4px; }}"
            f"QMenu::item:selected {{ background-color: {accent}; color: {_contrast_text_hex(accent)}; }}"
            f"QMenu::separator {{ height: 1px; background: {border}; margin: 4px 8px; }}"
        )

        slot_recs = filter_gear_for_wiki(self._repo.list_gear(kind="weapon"), source_filter=slot_key)
        counts: Dict[str, int] = {}
        for r in slot_recs:
            _tk, sk = self._classify_weapon_record_subcat(r, slot_hint=slot_key)
            counts[sk] = counts.get(sk, 0) + 1

        all_lbl_map = {
            "primary": ("全部主武器", "All Primary"),
            "secondary": ("全部副武器", "All Secondary"),
            "melee": ("全部近战", "All Melee"),
        }
        azh, aen = all_lbl_map.get(slot_key, ("全部", "All"))
        is_all_cur = (self._selected_filter == slot_key and not self._selected_weapon_subcat)
        act_all = menu.addAction(f"{'✓ ' if is_all_cur else '   '}{azh if is_zh else aen} ({len(slot_recs)})")
        act_all.triggered.connect(lambda _c=False, k=slot_key: self._apply_weapon_slot_filter(k, ""))

        sub_specs = next((subs for gk, _gz, _ge, subs in WEAPON_MENU_GROUPS if gk == slot_key), ())
        if sub_specs:
            menu.addSeparator()
            for sk, szh, sen in sub_specs:
                cnt = counts.get(sk, 0)
                if cnt <= 0:
                    continue
                cur_mark = "✓ " if (self._selected_filter == slot_key and self._selected_weapon_subcat == sk) else "   "
                act = menu.addAction(f"{cur_mark}{szh if is_zh else sen} ({cnt})")
                act.triggered.connect(lambda _c=False, k=slot_key, s=sk: self._apply_weapon_slot_filter(k, s))
        return menu

    def _apply_weapon_slot_filter(self, slot_key: str, subcat: str) -> None:
        self._selected_filter = str(slot_key or "all")
        self._selected_weapon_subcat = str(subcat or "")
        for k, btn in self._filter_buttons.items():
            btn.setChecked(k == self._selected_filter)
        self._refresh_filter_button_texts()
        self._apply_filter_and_render(reset_page=True)

    def set_filter_drawer_expanded(self, expanded: bool) -> None:
        exp = bool(expanded)
        self._filter_drawer_expanded = exp
        if hasattr(self, "_filter_drawer"):
            self._filter_drawer.setVisible(exp)
        self._update_filter_toggle_btn()

    def _update_filter_toggle_btn(self) -> None:
        if not hasattr(self, "_btn_toggle_filters"):
            return
        active = self._selected_filter != "all"
        is_zh = self._lang in ("zh_CN", "zh_TW")
        if self._filter_drawer_expanded:
            txt = "收起 ▴" if is_zh else "Hide ▴"
        elif active:
            txt = "筛选 • ▾" if is_zh else "Filters • ▾"
        else:
            txt = "筛选 ▾" if is_zh else "Filters ▾"
        self._btn_toggle_filters.setText(txt)
        self._btn_toggle_filters.blockSignals(True)
        self._btn_toggle_filters.setChecked(self._filter_drawer_expanded)
        self._btn_toggle_filters.blockSignals(False)
        if not self._filter_drawer_expanded and active:
            accent = self._theme_colors.get("accent", "#D62828")
            self._btn_toggle_filters.setStyleSheet(f"border-color: {accent}; color: {accent}; font-weight: bold;")
        else:
            self._btn_toggle_filters.setStyleSheet("")

    def _select_filter(self, key: str) -> None:
        k_str = str(key or "all")
        self._update_filter_toggle_btn()
        if self._kind == "weapon" and k_str in ("primary", "secondary", "melee"):
            btn = self._filter_buttons.get(k_str)
            if btn is not None and btn.isVisible():
                # Keep current checked visual until user picks from menu
                for fk, b in self._filter_buttons.items():
                    b.setChecked(fk == self._selected_filter)
                menu = self.build_weapon_slot_menu(k_str)
                pos = btn.mapToGlobal(QPoint(0, btn.height() + 2))
                menu_sz = menu.sizeHint()
                screen = QGuiApplication.screenAt(pos) or QGuiApplication.primaryScreen()
                if screen is not None:
                    avail = screen.availableGeometry()
                    x = max(avail.left() + 4, min(pos.x(), avail.right() - menu_sz.width() - 4))
                    y = pos.y()
                    if y + menu_sz.height() > avail.bottom() - 4:
                        y = max(avail.top() + 4, btn.mapToGlobal(QPoint(0, 0)).y() - menu_sz.height() - 2)
                    pos = QPoint(x, y)
                menu.exec(pos)
                return
            self._apply_weapon_slot_filter(k_str, "")
            return
        self._selected_filter = k_str
        self._selected_weapon_subcat = ""
        for k, btn in self._filter_buttons.items():
            btn.setChecked(k == self._selected_filter)
        self._refresh_filter_button_texts()
        self._apply_filter_and_render(reset_page=True)

    def _on_load_more_clicked(self) -> None:
        self._page_limit += GEAR_PAGE_SIZE
        self._render_current_page(preserve_scroll=True)

    def _on_card_expanded_changed(self, slug: str, expanded: bool) -> None:
        if expanded:
            self._expanded_slugs.add(slug)
        else:
            self._expanded_slugs.discard(slug)

    def _update_count_label(self) -> None:
        total = len(self._repo.list_gear(kind=self._kind))
        shown = len(self._filtered_records)
        if _is_zh(self._lang):
            self._lbl_count.setText(f"{shown}/{total} 项" if shown != total else f"共 {total} 项")
        else:
            self._lbl_count.setText(f"{shown}/{total}" if shown != total else f"{total} items")

    def _apply_filter_and_render(self, *, reset_page: bool = True) -> None:
        if reset_page:
            self._page_limit = GEAR_PAGE_SIZE
        all_recs = self._repo.list_gear(kind=self._kind)
        filtered = filter_gear_for_wiki(
            all_recs,
            query=self._inp_search.text(),
            source_filter=self._selected_filter,
        )
        if self._kind == "weapon" and self._selected_weapon_subcat and self._selected_filter in ("primary", "secondary", "melee"):
            filtered = [
                r for r in filtered
                if self._classify_weapon_record_subcat(r, slot_hint=self._selected_filter)[1] == self._selected_weapon_subcat
            ]
        self._filtered_records = filtered
        self._update_count_label()
        self._render_current_page(preserve_scroll=False)

    def _render_current_page(self, *, preserve_scroll: bool = False) -> None:
        saved_scroll = self._scroll.verticalScrollBar().value() if preserve_scroll else 0
        self._list_container.setUpdatesEnabled(False)
        try:
            _clear_layout(self._list_lay)
            self._rendered_cards.clear()

            if not self._filtered_records:
                all_cnt = len(self._repo.list_gear(kind=self._kind))
                msg = (
                    _t(self._lang, "正在后台拉取最新装备图鉴数据，请稍候...", "Fetching Warframe & Weapon data...")
                    if all_cnt == 0
                    else _t(
                        self._lang,
                        "未找到匹配的装备\n请尝试更换关键词或切换至「全部」分类",
                        "No matching gear found.\nTry a different keyword or switch to 'All'.",
                    )
                )
                lbl_empty = QLabel(msg, self._list_container)
                lbl_empty.setObjectName("ResourceEmptyLabel")
                lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lbl_empty.setWordWrap(True)
                lbl_empty.setMinimumHeight(140)
                self._list_lay.addWidget(lbl_empty)
                self._list_lay.addStretch(1)
                return

            page_recs = self._filtered_records[: self._page_limit]
            for rec in page_recs:
                card = GearAccordionCard(
                    rec,
                    store=self._store,
                    lang=self._lang,
                    theme_colors=self._theme_colors,
                    font_px=self._font_px,
                    parent=self._list_container,
                )
                card.open_market_requested.connect(self.open_market_item_requested.emit)
                card.open_build_requested.connect(self.open_build_requested.emit)
                card.open_url_requested.connect(self.open_url_requested.emit)
                card.expanded_changed.connect(self._on_card_expanded_changed)
                if rec.slug in self._expanded_slugs:
                    card.set_expanded(True)
                self._list_lay.addWidget(card)
                self._rendered_cards.append(card)

            remaining = len(self._filtered_records) - len(page_recs)
            if remaining > 0:
                btn_more = QPushButton(
                    _t(
                        self._lang,
                        f"加载更多（还有 {remaining} 项）",
                        f"Load More ({remaining} remaining)",
                    ),
                    self._list_container,
                )
                btn_more.setObjectName("ResourceClearBtn")
                btn_more.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_more.clicked.connect(self._on_load_more_clicked)
                self._list_lay.addWidget(btn_more)

            self._list_lay.addStretch(1)
        finally:
            self._list_container.setUpdatesEnabled(True)

        self._pending_scroll_val = saved_scroll if preserve_scroll else 0
        self._scroll_restore_timer.start()

    def _apply_pending_scroll(self) -> None:
        val = self._pending_scroll_val
        self._pending_scroll_val = None
        if val is None:
            return
        try:
            self._scroll.verticalScrollBar().setValue(val)
        except RuntimeError:
            pass

    def _sync_wishlist_in_place(self) -> None:
        for card in list(self._rendered_cards):
            try:
                card.sync_wishlist_state()
            except RuntimeError:
                pass

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        IconManager.instance().hide_preview()
        super().hideEvent(event)

    def shutdown(self) -> None:
        if self._search_timer.isActive():
            self._search_timer.stop()
        if self._scroll_restore_timer.isActive():
            self._scroll_restore_timer.stop()
        try:
            self._store.wishlist_changed.disconnect(self._sync_wishlist_in_place)
        except (TypeError, RuntimeError):
            pass

    def set_language(self, lang: str) -> None:
        self._lang = str(lang or "zh_CN")
        self._retranslate()
        self._update_count_label()
        self._render_current_page(preserve_scroll=True)

    def set_font_size(self, font_px: int) -> None:
        self._font_px = clamp_overlay_font_size(font_px)
        self._apply_theme()

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        if isinstance(colors, dict) and colors:
            from src.icon_manager import ClickableTextIcon

            self._theme_colors = dict(colors)
            self._apply_theme()
            for card in self.findChildren(GearAccordionCard):
                card.apply_theme_colors(self._theme_colors)
            for ic in self.findChildren(ClickableTextIcon):
                ic.set_theme_colors(self._theme_colors)

    def _retranslate(self) -> None:
        self._update_filter_toggle_btn()
        if self._kind == "warframe":
            self._inp_search.setPlaceholderText(
                _t(
                    self._lang,
                    "全图鉴搜索联想（战甲 / 武器 / 同伴 / Mod / 材料，如：Wisp、铁甲狐帕菲拉、氩结晶）...",
                    "Search all Codex (Warframes / Weapons / Companions / Mods / Resources)...",
                )
            )
        elif self._kind == "companion":
            self._inp_search.setPlaceholderText(
                _t(
                    self._lang,
                    "全图鉴搜索联想（同伴 / 赋能 / 战甲 / 武器 / Mod / 材料，如：铁甲狐帕菲拉、充沛）...",
                    "Search all Codex (Companions / Arcanes / Warframes / Weapons / Mods / Resources)...",
                )
            )
        elif self._kind == "arcane":
            self._inp_search.setPlaceholderText(
                _t(
                    self._lang,
                    "全图鉴搜索联想（赋能 / 战甲 / 武器 / 同伴 / Mod / 材料，如：赋能·充沛、近战·侵染）...",
                    "Search all Codex (Arcanes / Warframes / Weapons / Companions / Mods, e.g. Energize, Influence)...",
                )
            )
        else:
            self._inp_search.setPlaceholderText(
                _t(
                    self._lang,
                    "全图鉴搜索联想（武器 / 战甲 / 同伴 / Mod / 材料，如：托里德、迅发电浆炮、氩结晶）...",
                    "Search all Codex (Weapons / Warframes / Companions / Mods / Resources, e.g. Torid, Acceltra)...",
                )
            )
        self._btn_clear.setText(_t(self._lang, "重置", "Reset"))
        self._refresh_filter_button_texts()

    def _refresh_filter_button_texts(self) -> None:
        from src.build_optimizer import WEAPON_MENU_GROUPS

        is_zh = _is_zh(self._lang)
        for fkey, zh, en, _hex in self._filters_spec():
            btn = self._filter_buttons.get(fkey)
            if btn is None:
                continue
            base_lbl = _t(self._lang, zh, en)
            if self._kind == "weapon" and fkey in ("primary", "secondary", "melee"):
                if self._selected_filter == fkey and self._selected_weapon_subcat:
                    sub_lbl = ""
                    for gk, _gz, _ge, subs in WEAPON_MENU_GROUPS:
                        if gk == fkey:
                            for sk, szh, sen in subs:
                                if sk == self._selected_weapon_subcat:
                                    sub_lbl = szh if is_zh else sen
                                    break
                    btn.setText(f"{base_lbl}·{sub_lbl} ▾" if sub_lbl else f"{base_lbl} ▾")
                else:
                    btn.setText(f"{base_lbl} ▾")
            else:
                btn.setText(base_lbl)

    def _apply_theme(self) -> None:
        bg_hex = self._theme_colors.get("bg", "#141824")
        accent_hex = self._theme_colors.get("accent", "#FFD54F")
        text_hex = self._theme_colors.get("text", "#F0F4FC")

        c_bg = QColor(bg_hex)
        is_light = (0.299 * c_bg.red() + 0.587 * c_bg.green() + 0.114 * c_bg.blue()) / 255.0 >= 0.55
        is_brutal = is_paper_brutal_theme(self._theme_colors)
        elev = "#000000" if is_light else "#FFFFFF"
        card_bg = "#FFFFFF" if is_brutal else _blend_hex(bg_hex, elev, 0.045 if is_light else 0.075)
        card_hover = "#FBF8F3" if is_brutal else _blend_hex(bg_hex, elev, 0.075 if is_light else 0.115)
        card_pressed = "#EDE6DA" if is_brutal else _blend_hex(bg_hex, elev, 0.025 if is_light else 0.03)
        detail_bg = "#F7F3EC" if is_brutal else _blend_hex(bg_hex, "#000000", 0.04 if is_light else 0.14)
        method_bg = "#FFFFFF" if is_brutal else _blend_hex(bg_hex, elev, 0.025 if is_light else 0.035)
        input_bg = "#FFFFFF" if is_brutal else _blend_hex(bg_hex, "#FFFFFF" if is_light else "#000000", 0.35 if is_light else 0.22)
        card_border = "#181818" if is_brutal else ("rgba(0, 0, 0, 0.12)" if is_light else "rgba(255, 255, 255, 0.14)")
        subtle_border = "rgba(24, 24, 24, 0.25)" if is_brutal else ("rgba(0, 0, 0, 0.10)" if is_light else "rgba(255, 255, 255, 0.10)")
        hover_border = accent_hex if is_brutal else _rgba_str(accent_hex, 0.65)
        muted_text = "rgba(24, 24, 24, 0.58)" if is_brutal else _rgba_str(text_hex, 0.58)
        sub_text = "#181818" if is_brutal else _blend_hex(text_hex, bg_hex, 0.18)
        accent_fg = "#FFFFFF" if is_brutal else _contrast_text_hex(accent_hex)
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
        chip_rad = "2px" if is_brutal else "10px"
        badge_rad = "2px" if is_brutal else "10px"

        base_px = scale_ui_font_px(13, self._font_px)
        sm_px = scale_ui_font_px(12, self._font_px)
        xs_px = scale_ui_font_px(11, self._font_px)

        self.setStyleSheet(
            f"""
            QWidget#ResourceListContainer {{ background: transparent; }}
            QScrollArea#ResourceScrollArea {{ background: transparent; border: none; }}
            QFrame#ResourceTopCard {{ background: {card_bg}; {brutal_card_css} }}
            QLineEdit#ResourceSearchInput {{
                background: {input_bg}; color: {text_hex}; border: {"2px solid #181818" if is_brutal else f"1px solid {card_border}"};
                border-radius: {"2px" if is_brutal else "6px"}; padding: 6px 10px; font-size: {base_px}px;
            }}
            QLineEdit#ResourceSearchInput:focus {{ border: {"2px solid " + accent_hex if is_brutal else "1px solid " + hover_border}; }}
            QPushButton#ResourceClearBtn {{
                background: {"#FFFFFF" if is_brutal else card_hover}; color: {text_hex}; {brutal_btn_css}
                padding: 5px 12px; font-size: {sm_px}px; font-weight: 600;
            }}
            QPushButton#ResourceClearBtn:hover {{ border-color: {"#181818" if is_brutal else hover_border}; color: {accent_hex}; }}
            QPushButton#ResourceClearBtn:pressed {{ background: {card_pressed}; border-color: {accent_hex}; }}
            QLabel#ResourceCountLabel {{ background: transparent; border: none; color: {muted_text}; font-size: {sm_px}px; min-width: 58px; }}
            QPushButton#ResourceCatChip {{
                background: {input_bg}; color: {sub_text}; border: 1px solid {card_border};
                border-radius: {chip_rad}; padding: 4px 8px; font-size: {xs_px}px; font-weight: 500;
            }}
            QPushButton#ResourceCatChip:hover {{ background: {card_hover}; border: 1px solid {hover_border}; color: {text_hex}; }}
            QPushButton#ResourceCatChip:pressed {{ background: {card_pressed}; }}
            QPushButton#ResourceCatChip:checked {{
                background: {accent_hex}; color: {accent_fg}; border: 1px solid {"#181818" if is_brutal else accent_hex}; font-weight: 700;
            }}
            QFrame#ResourceCard {{ background: {card_bg}; {brutal_card_css} }}
            QFrame#ResourceCard:hover {{ border-color: {"#181818" if is_brutal else hover_border}; }}
            QFrame#ResourceCardHeader {{ background: transparent; border-radius: {"2px" if is_brutal else "8px"}; }}
            QFrame#ResourceCardHeader:hover {{ background: {card_hover}; }}
            QLabel#ResourceArrow {{ background: transparent; border: none; color: {accent_hex}; font-size: {xs_px}px; font-weight: 700; }}
            QLabel#ResourceNameZh {{ background: transparent; border: none; color: {text_hex}; font-size: {base_px}px; font-weight: 700; }}
            QLabel#ResourceNameEn {{ background: transparent; border: none; color: {muted_text}; font-size: {sm_px}px; }}
            QLabel#ResourceCatBadge, QLabel#ResourceMrBadge {{ font-size: {xs_px}px; border-radius: {badge_rad}; }}
            QPushButton#ResourceWikiBtn {{
                background: {_rgba_str(accent_hex, 0.14)}; color: {accent_hex};
                border: 1px solid {_rgba_str(accent_hex, 0.42)}; border-radius: 6px;
                padding: 3px 10px; font-size: {xs_px}px; font-weight: 600;
            }}
            QPushButton#ResourceWikiBtn:hover {{ background: {accent_hex}; color: {accent_fg}; }}
            QPushButton#ResourceWikiBtn:pressed {{ background: {_rgba_str(accent_hex, 0.78)}; }}
            QFrame#ResourceDetailBox {{
                background: {detail_bg}; border-top: 1px solid {subtle_border};
                border-bottom-left-radius: 8px; border-bottom-right-radius: 8px;
            }}
            QFrame#ResourceMethodCard {{
                background: {method_bg}; border: 1px solid {subtle_border}; border-radius: 8px;
            }}
            QLabel#ResourceMethodTitle {{ background: transparent; border: none; color: {text_hex}; font-size: {sm_px}px; font-weight: 700; }}
            QLabel#ResourceMethodLoc {{ background: transparent; border: none; color: {accent_hex}; font-size: {xs_px}px; font-weight: 500; font-family: "Consolas", "Cascadia Mono", "Courier New", "Segoe UI", monospace; }}
            QLabel#ResourceMethodTips {{ background: transparent; border: none; color: {muted_text}; font-size: {xs_px}px; }}
            QLabel#ResourceEmptyLabel {{ background: transparent; border: none; color: {muted_text}; font-size: {base_px}px; padding: 24px; }}
            """
        )
