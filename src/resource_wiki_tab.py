"""Local Warframe Resource Wiki & Top-3 Farming Guide Tab (`📖 材料图鉴`) for `RivenControlPanel`.

Strict Design Guarantees:
  - 100% offline local static knowledge base (`data/resources_wiki.json`); zero network calls
    and zero new third-party dependencies.
  - Real-time fuzzy search across Chinese name, English name, and common aliases combined
    with category filter chips (`全部` + 7 categories).
  - Click-to-expand accordion cards with lazy detail construction and visibility toggling
    for instant filtering, zero widget churn, and zero overlapping/leak issues.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QMouseEvent
from PyQt6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from src.data_updater import HotDataManager, format_last_updated_tooltip, get_data_dir
from src.icon_manager import IconManager
from src.wishlist_store import WishlistStore
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    clamp_overlay_font_size,
    resolve_theme_colors,
    scale_ui_font_px,
)

RESOURCE_CATEGORIES: Tuple[str, ...] = (
    "星图基础",
    "稀有掉落",
    "开放世界",
    "航道星舰",
    "扎里曼与双衍王境",
    "解剖圣所与1999",
    "特殊/活动",
)

CATEGORY_EN_MAP: Dict[str, str] = {
    "星图基础": "Star Chart",
    "稀有掉落": "Rare Drops",
    "开放世界": "Open World",
    "航道星舰": "Railjack",
    "扎里曼与双衍王境": "Zariman & Duviri",
    "解剖圣所与1999": "Sanctum & 1999",
    "特殊/活动": "Special / Event",
}

CATEGORY_ACCENT_HEX: Dict[str, str] = {
    "星图基础": "#64B5F6",
    "稀有掉落": "#FFD54F",
    "开放世界": "#81C784",
    "航道星舰": "#4DD0E1",
    "扎里曼与双衍王境": "#B39DDB",
    "解剖圣所与1999": "#FF8A65",
    "特殊/活动": "#F06292",
}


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


@dataclass(frozen=True)
class ResourceMethod:
    rank: int
    title: str
    location: str
    tips: str
    title_en: str = ""
    location_en: str = ""
    tips_en: str = ""


@dataclass(frozen=True)
class ResourceEntry:
    id: str
    name_zh: str
    name_en: str
    aliases: Tuple[str, ...]
    category: str
    wiki_url: str
    top_methods: Tuple[ResourceMethod, ...]
    image_url: str = ""


def resolve_resources_wiki_path(custom_path: Optional[Path] = None) -> Optional[Path]:
    """Locate static `data/resources_wiki.json` across source tree and frozen PyInstaller builds."""
    candidates: List[Path] = []
    if custom_path is not None:
        candidates.append(Path(custom_path))
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "data" / "resources_wiki.json")
    candidates.append(Path(__file__).resolve().parent.parent / "data" / "resources_wiki.json")
    candidates.append(get_data_dir() / "resources_wiki.json")

    for path in candidates:
        try:
            if path.is_file():
                return path
        except OSError:
            continue
    return None


def load_resources_wiki(path: Optional[Path] = None) -> List[ResourceEntry]:
    """Load and parse local static `data/resources_wiki.json` safely."""
    resolved = resolve_resources_wiki_path(path)
    if resolved is None:
        return []
    try:
        raw = json.loads(resolved.read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(raw, list):
        return []

    entries: List[ResourceEntry] = []
    seen_ids: set[str] = set()
    for item in raw:
        if not isinstance(item, dict):
            continue
        rid = str(item.get("id") or "").strip()
        name_zh = str(item.get("name_zh") or "").strip()
        name_en = str(item.get("name_en") or "").strip()
        category = str(item.get("category") or "").strip()
        wiki_url = str(item.get("wiki_url") or "").strip()
        image_url = str(item.get("image_url") or "").strip()
        if not rid or rid in seen_ids or not name_zh or not name_en or not category:
            continue

        raw_aliases = item.get("aliases") or []
        aliases: Tuple[str, ...] = tuple(
            str(a).strip() for a in raw_aliases if isinstance(a, str) and str(a).strip()
        )

        methods_raw = item.get("top_methods") or []
        methods: List[ResourceMethod] = []
        if isinstance(methods_raw, list):
            for idx, m in enumerate(methods_raw, start=1):
                if not isinstance(m, dict):
                    continue
                try:
                    rank = int(m.get("rank") or idx)
                except Exception:
                    rank = idx
                title = str(m.get("title") or "").strip()
                location = str(m.get("location") or "").strip()
                tips = str(m.get("tips") or "").strip()
                title_en = str(m.get("title_en") or "").strip()
                location_en = str(m.get("location_en") or "").strip()
                tips_en = str(m.get("tips_en") or "").strip()
                if title:
                    methods.append(
                        ResourceMethod(
                            rank=rank,
                            title=title,
                            location=location,
                            tips=tips,
                            title_en=title_en,
                            location_en=location_en,
                            tips_en=tips_en,
                        )
                    )
        methods.sort(key=lambda x: x.rank)
        seen_ids.add(rid)
        entries.append(
            ResourceEntry(
                id=rid,
                name_zh=name_zh,
                name_en=name_en,
                aliases=aliases,
                category=category,
                wiki_url=wiki_url,
                top_methods=tuple(methods),
                image_url=image_url,
            )
        )
    return entries


def _is_subsequence(needle: str, haystack: str) -> bool:
    if not needle:
        return True
    it = iter(haystack)
    return all(ch in it for ch in needle)


def _match_score(entry: ResourceEntry, query_tokens: Sequence[str]) -> Optional[int]:
    """Return lower-is-better relevance score if all tokens match, else None."""
    if not query_tokens:
        return 0

    fields = [
        entry.name_zh.lower(),
        entry.name_en.lower(),
        entry.id.lower(),
        *(a.lower() for a in entry.aliases),
        entry.category.lower(),
        CATEGORY_EN_MAP.get(entry.category, "").lower(),
    ]

    total_score = 0
    for tok in query_tokens:
        best_tok: Optional[int] = None
        for idx, field in enumerate(fields):
            if not field:
                continue
            weight = 0 if idx < 2 else (1 if idx < 2 + len(entry.aliases) + 1 else 2)
            if tok == field:
                cand = 0 + weight
            elif field.startswith(tok):
                cand = 10 + weight
            elif tok in field:
                cand = 20 + weight
            elif len(tok) >= 2 and _is_subsequence(tok, field):
                cand = 40 + weight
            else:
                continue
            if best_tok is None or cand < best_tok:
                best_tok = cand
        if best_tok is None:
            return None
        total_score += best_tok
    return total_score


def filter_resources(
    entries: Sequence[ResourceEntry],
    query: str = "",
    category: str = "",
) -> List[ResourceEntry]:
    """Filter resources by category and fuzzy query across zh/en/aliases."""
    cat = str(category or "").strip()
    if cat in ("全部", "All", "all"):
        cat = ""
    tokens = [tok for tok in str(query or "").strip().lower().split() if tok]

    scored: List[Tuple[int, int, ResourceEntry]] = []
    for idx, entry in enumerate(entries):
        if cat and entry.category != cat:
            continue
        score = _match_score(entry, tokens)
        if score is None:
            continue
        scored.append((score, idx, entry))

    if tokens:
        scored.sort(key=lambda x: (x[0], x[1]))
    return [entry for _, _, entry in scored]


class _ClickableHeaderFrame(QFrame):
    """Header row that toggles expansion on left-click (excluding child button clicks)."""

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


class ResourceAccordionCard(QFrame):
    """Single collapsible resource row displaying header + lazy Top-3 farming details."""

    wiki_clicked = pyqtSignal(str)
    expanded_changed = pyqtSignal(str, bool)

    def __init__(
        self,
        entry: ResourceEntry,
        *,
        lang: str = "zh_CN",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.entry = entry
        self._lang = lang
        self._expanded = False
        self._details_built = False
        self._method_label_refs: List[Tuple[ResourceMethod, QLabel, Optional[QLabel], Optional[QLabel]]] = []

        self.setObjectName("ResourceCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Header row
        self._header = _ClickableHeaderFrame(self)
        self._header.setObjectName("ResourceCardHeader")
        self._header.clicked.connect(self.toggle_expanded)

        h_lay = QHBoxLayout(self._header)
        h_lay.setContentsMargins(10, 7, 10, 7)
        h_lay.setSpacing(8)

        self._lbl_arrow = QLabel("▶", self._header)
        self._lbl_arrow.setObjectName("ResourceArrow")
        self._lbl_arrow.setFixedWidth(14)
        self._lbl_arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h_lay.addWidget(self._lbl_arrow)

        self._lbl_icon = IconManager.instance().create_clickable_icon(
            "loot",
            entry.name_zh if _is_zh(lang) else entry.name_en,
            image_url=entry.image_url,
            wiki_name=entry.name_en,
            en_name=entry.name_en,
            zh_name=entry.name_zh,
            size=20,
            lang=lang,
            parent=self._header,
        )
        h_lay.addWidget(self._lbl_icon, 0, Qt.AlignmentFlag.AlignVCenter)

        self._lbl_name_zh = QLabel(entry.name_zh, self._header)
        self._lbl_name_zh.setObjectName("ResourceNameZh")
        h_lay.addWidget(self._lbl_name_zh)

        self._lbl_name_en = QLabel(entry.name_en, self._header)
        self._lbl_name_en.setObjectName("ResourceNameEn")
        h_lay.addWidget(self._lbl_name_en)

        h_lay.addStretch(1)

        self._lbl_category = QLabel("", self._header)
        self._lbl_category.setObjectName("ResourceCatBadge")
        self._lbl_category.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h_lay.addWidget(self._lbl_category)

        self._btn_wishlist = QPushButton("♡", self._header)
        self._btn_wishlist.setObjectName("ResourceWishlistBtn")
        self._btn_wishlist.setFixedWidth(28)
        self._btn_wishlist.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_wishlist.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_wishlist.clicked.connect(self._on_wishlist_clicked)
        h_lay.addWidget(self._btn_wishlist)

        self._btn_wiki = QPushButton("🌐 Wiki", self._header)
        self._btn_wiki.setObjectName("ResourceWikiBtn")
        self._btn_wiki.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_wiki.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_wiki.setToolTip(entry.wiki_url)
        self._btn_wiki.setEnabled(bool(entry.wiki_url))
        self._btn_wiki.clicked.connect(self._on_wiki_clicked)
        h_lay.addWidget(self._btn_wiki)

        self.sync_wishlist_state()

        outer.addWidget(self._header)

        # Detail panel (lazy-constructed on first expand)
        self._detail_box = QFrame(self)
        self._detail_box.setObjectName("ResourceDetailBox")
        self._detail_box.setVisible(False)
        self._detail_lay = QVBoxLayout(self._detail_box)
        self._detail_lay.setContentsMargins(12, 8, 12, 10)
        self._detail_lay.setSpacing(6)
        outer.addWidget(self._detail_box)

        self.set_language(lang)

    @property
    def resource_id(self) -> str:
        return self.entry.id

    def is_expanded(self) -> bool:
        return self._expanded

    def toggle_expanded(self) -> None:
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded: bool) -> None:
        target = bool(expanded)
        if target and not self._details_built:
            self._build_details()
        if self._expanded == target:
            return
        self._expanded = target
        self._lbl_arrow.setText("▼" if self._expanded else "▶")
        self._detail_box.setVisible(self._expanded)
        self.expanded_changed.emit(self.entry.id, self._expanded)

    def _on_wiki_clicked(self) -> None:
        if self.entry.wiki_url:
            self.wiki_clicked.emit(self.entry.wiki_url)

    def _on_wishlist_clicked(self) -> None:
        store = WishlistStore.instance()
        existing = store.find_item(item_type="resource", resource_id=self.entry.id, name_en=self.entry.name_en)
        if existing is not None:
            store.remove_item(existing.id)
        else:
            m1 = self.entry.top_methods[0] if self.entry.top_methods else None
            store.add_resource(
                self.entry.id,
                self.entry.name_en,
                self.entry.name_zh,
                wiki_url=self.entry.wiki_url,
                image_url=self.entry.image_url,
                top1_title=m1.title if m1 else "",
                top1_location=m1.location if m1 else "",
                top1_tips=m1.tips if m1 else "",
            )
        self.sync_wishlist_state()

    def sync_wishlist_state(self) -> None:
        in_wl = WishlistStore.instance().is_wishlisted(
            item_type="resource", resource_id=self.entry.id, name_en=self.entry.name_en
        )
        self._btn_wishlist.setText("♥" if in_wl else "♡")
        self._btn_wishlist.setStyleSheet(
            "QPushButton#ResourceWishlistBtn { color: #FB7185; border: 1px solid #FB7185; border-radius: 5px; padding: 2px 4px; font-weight: bold; }"
            if in_wl
            else "QPushButton#ResourceWishlistBtn { color: #94A3B8; border: 1px solid rgba(148,163,184,0.4); border-radius: 5px; padding: 2px 4px; }"
        )
        self._btn_wishlist.setToolTip(
            _t(self._lang, "已加入愿望单（点击移除）", "In Wishlist (click to remove)")
            if in_wl
            else _t(self._lang, "加入愿望单", "Add to Wishlist")
        )

    def set_language(self, lang: str) -> None:
        self._lang = str(lang or "zh_CN")
        if _is_zh(self._lang):
            self._lbl_name_zh.setText(self.entry.name_zh)
            self._lbl_name_en.setText(self.entry.name_en)
            self._lbl_name_en.setVisible(self.entry.name_en.lower() != self.entry.name_zh.lower())
            self._lbl_category.setText(self.entry.category)
        else:
            self._lbl_name_zh.setText(self.entry.name_en)
            self._lbl_name_en.setText("")
            self._lbl_name_en.setVisible(False)
            self._lbl_category.setText(CATEGORY_EN_MAP.get(self.entry.category, self.entry.category))
        cat_hex = CATEGORY_ACCENT_HEX.get(self.entry.category, "#8FA4C8")
        self._lbl_category.setStyleSheet(
            f"background: {_rgba_str(cat_hex, 0.16)}; color: {cat_hex}; "
            f"border: 1px solid {_rgba_str(cat_hex, 0.42)}; border-radius: 9px; "
            f"padding: 1px 7px; font-weight: 600;"
        )
        self._refresh_detail_texts()

    def _method_text(self, m: ResourceMethod) -> Tuple[str, str, str]:
        if _is_zh(self._lang):
            return m.title, m.location, m.tips
        return (
            m.title_en or m.title,
            m.location_en or m.location,
            m.tips_en or m.tips,
        )

    def _refresh_detail_texts(self) -> None:
        if not self._details_built:
            return
        for m, lbl_title, lbl_loc, lbl_tips in self._method_label_refs:
            title_txt, loc_txt, tips_txt = self._method_text(m)
            lbl_title.setText(title_txt)
            if lbl_loc is not None:
                lbl_loc.setText(f"📍 {loc_txt}" if loc_txt else "")
            if lbl_tips is not None:
                lbl_tips.setText(f"💡 {tips_txt}" if tips_txt else "")

    def _build_details(self) -> None:
        if self._details_built:
            return
        self._details_built = True

        rank_colors = {
            1: ("#FFD54F", "rgba(255, 213, 79, 0.18)", "rgba(255, 213, 79, 0.48)"),
            2: ("#4DD0E1", "rgba(77, 208, 225, 0.16)", "rgba(77, 208, 225, 0.44)"),
            3: ("#B0BEC5", "rgba(176, 190, 197, 0.14)", "rgba(176, 190, 197, 0.38)"),
        }

        for m in self.entry.top_methods:
            row_frame = QFrame(self._detail_box)
            row_frame.setObjectName("ResourceMethodCard")
            m_lay = QVBoxLayout(row_frame)
            m_lay.setContentsMargins(9, 7, 9, 7)
            m_lay.setSpacing(4)

            title_txt, loc_txt, tips_txt = self._method_text(m)

            title_row = QHBoxLayout()
            title_row.setSpacing(6)
            fg, bg, bd = rank_colors.get(m.rank, rank_colors[3])
            badge = QLabel(f"Top {m.rank}", row_frame)
            badge.setObjectName("ResourceRankBadge")
            badge.setFixedWidth(48)
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setStyleSheet(
                f"background: {bg}; color: {fg}; border: 1px solid {bd}; "
                f"border-radius: 5px; padding: 1px 4px; font-weight: 700;"
            )
            title_row.addWidget(badge)

            lbl_title = QLabel(title_txt, row_frame)
            lbl_title.setObjectName("ResourceMethodTitle")
            lbl_title.setWordWrap(True)
            title_row.addWidget(lbl_title, stretch=1)
            m_lay.addLayout(title_row)

            lbl_loc: Optional[QLabel] = None
            if m.location or m.location_en:
                lbl_loc = QLabel(f"📍 {loc_txt}", row_frame)
                lbl_loc.setObjectName("ResourceMethodLoc")
                lbl_loc.setWordWrap(True)
                lbl_loc.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                m_lay.addWidget(lbl_loc)

            lbl_tips: Optional[QLabel] = None
            if m.tips or m.tips_en:
                lbl_tips = QLabel(f"💡 {tips_txt}", row_frame)
                lbl_tips.setObjectName("ResourceMethodTips")
                lbl_tips.setWordWrap(True)
                lbl_tips.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                m_lay.addWidget(lbl_tips)

            self._method_label_refs.append((m, lbl_title, lbl_loc, lbl_tips))
            self._detail_lay.addWidget(row_frame)


class ResourceWikiTabWidget(QWidget):
    """Top-level `📖 资料图鉴` tab with dual subviews: Resources (`材料`) + Mod Drops (`Mod 获取`)."""

    open_url_requested = pyqtSignal(str)
    open_market_item_requested = pyqtSignal(str)

    def __init__(
        self,
        *,
        initial_lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        entries: Optional[Sequence[ResourceEntry]] = None,
        data_path: Optional[Path] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = str(initial_lang or "zh_CN")
        self._theme_colors = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._font_px = clamp_overlay_font_size(font_px)

        self._entries: List[ResourceEntry] = (
            list(entries) if entries is not None else load_resources_wiki(data_path)
        )
        self._selected_category: str = ""
        self._category_buttons: Dict[str, QPushButton] = {}
        self._cards_by_id: Dict[str, ResourceAccordionCard] = {}
        self._card_order: List[ResourceAccordionCard] = []
        self._active_subview: str = "resources"
        self._mod_view: Optional[Any] = None
        self._warframe_view: Optional[Any] = None
        self._weapon_view: Optional[Any] = None
        self._subview_placeholders: Dict[str, QWidget] = {}
        self._latest_worldstate_snapshot: Any = None

        self._hot_update_reset_timer = QTimer(self)
        self._hot_update_reset_timer.setSingleShot(True)
        self._hot_update_reset_timer.timeout.connect(self._reset_hot_update_btn)
        self._hot_mgr = HotDataManager.instance()

        self._build_ui()
        self._populate_cards()
        self._retranslate()
        self._apply_theme()
        self._apply_filter()
        WishlistStore.instance().wishlist_changed.connect(self._sync_all_wishlist_buttons)
        self._hot_mgr.hot_update_state_changed.connect(self._on_hot_update_state_changed)
        self._hot_mgr.hot_update_finished.connect(self._on_hot_update_finished)
        self._hot_mgr.data_hot_reloaded.connect(self._on_data_hot_reloaded)

    def _sync_all_wishlist_buttons(self) -> None:
        for card in list(self._card_order):
            try:
                card.sync_wishlist_state()
            except RuntimeError:
                pass

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # 0. Subview Switcher Bar (材料 / Mod 获取)
        sub_row = QHBoxLayout()
        sub_row.setContentsMargins(0, 0, 0, 0)
        sub_row.setSpacing(6)

        self._btn_sub_resources = QPushButton("", self)
        self._btn_sub_resources.setObjectName("CodexSubviewBtn")
        self._btn_sub_resources.setCheckable(True)
        self._btn_sub_resources.setChecked(True)
        self._btn_sub_resources.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_sub_resources.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_sub_resources.clicked.connect(lambda: self._select_subview("resources"))
        sub_row.addWidget(self._btn_sub_resources)

        self._btn_sub_mods = QPushButton("", self)
        self._btn_sub_mods.setObjectName("CodexSubviewBtn")
        self._btn_sub_mods.setCheckable(True)
        self._btn_sub_mods.setChecked(False)
        self._btn_sub_mods.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_sub_mods.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_sub_mods.clicked.connect(lambda: self._select_subview("mods"))
        sub_row.addWidget(self._btn_sub_mods)

        self._btn_sub_warframes = QPushButton("", self)
        self._btn_sub_warframes.setObjectName("CodexSubviewBtn")
        self._btn_sub_warframes.setCheckable(True)
        self._btn_sub_warframes.setChecked(False)
        self._btn_sub_warframes.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_sub_warframes.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_sub_warframes.clicked.connect(lambda: self._select_subview("warframes"))
        sub_row.addWidget(self._btn_sub_warframes)

        self._btn_sub_weapons = QPushButton("", self)
        self._btn_sub_weapons.setObjectName("CodexSubviewBtn")
        self._btn_sub_weapons.setCheckable(True)
        self._btn_sub_weapons.setChecked(False)
        self._btn_sub_weapons.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_sub_weapons.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_sub_weapons.clicked.connect(lambda: self._select_subview("weapons"))
        sub_row.addWidget(self._btn_sub_weapons)

        sub_row.addStretch(1)

        self._btn_hot_update = QPushButton("", self)
        self._btn_hot_update.setObjectName("ResourceClearBtn")
        self._btn_hot_update.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_hot_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_hot_update.clicked.connect(self._on_hot_update_clicked)
        sub_row.addWidget(self._btn_hot_update)

        root.addLayout(sub_row)

        # Stacked subviews
        self._sub_stack = QStackedWidget(self)
        self._sub_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # Subview 0: Resources (original Material Wiki preserved intact)
        self._resource_page = QWidget(self._sub_stack)
        res_lay = QVBoxLayout(self._resource_page)
        res_lay.setContentsMargins(0, 0, 0, 0)
        res_lay.setSpacing(8)

        # 1. Top Search & Category Filter Card (strict Fixed vertical policy)
        self._top_frame = QFrame(self._resource_page)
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
        self._inp_search.textChanged.connect(self._on_search_changed)
        search_row.addWidget(self._inp_search, stretch=1)

        self._btn_clear = QPushButton("", self._top_frame)
        self._btn_clear.setObjectName("ResourceClearBtn")
        self._btn_clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_clear.clicked.connect(self._on_clear_clicked)
        search_row.addWidget(self._btn_clear)

        self._lbl_count = QLabel("", self._top_frame)
        self._lbl_count.setObjectName("ResourceCountLabel")
        self._lbl_count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        search_row.addWidget(self._lbl_count)

        top_lay.addLayout(search_row)

        # Category chips in a clean 4x2 grid (All + 7 categories = 8 chips)
        cat_grid = QGridLayout()
        cat_grid.setContentsMargins(0, 0, 0, 0)
        cat_grid.setHorizontalSpacing(5)
        cat_grid.setVerticalSpacing(5)

        chip_keys: List[str] = [""] + list(RESOURCE_CATEGORIES)
        for idx, cat_key in enumerate(chip_keys):
            btn = QPushButton("", self._top_frame)
            btn.setObjectName("ResourceCatChip")
            btn.setCheckable(True)
            btn.setChecked(cat_key == "")
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=cat_key: self._select_category(k))
            self._category_buttons[cat_key] = btn
            cat_grid.addWidget(btn, idx // 4, idx % 4)
        top_lay.addLayout(cat_grid)

        res_lay.addWidget(self._top_frame)

        # 2. Main Scrollable Accordion List (stretch=1 so top card never stretches)
        self._scroll = QScrollArea(self._resource_page)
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

        self._lbl_empty = QLabel("", self._list_container)
        self._lbl_empty.setObjectName("ResourceEmptyLabel")
        self._lbl_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_empty.setWordWrap(True)
        self._lbl_empty.setMinimumHeight(140)
        self._lbl_empty.setVisible(False)
        self._list_lay.addWidget(self._lbl_empty)

        self._list_lay.addStretch(1)
        self._scroll.setWidget(self._list_container)
        res_lay.addWidget(self._scroll, stretch=1)
        self._sub_stack.addWidget(self._resource_page)

        # Subviews 1..3 (Mods / Warframes / Weapons) use lightweight placeholders until first visit
        for _sk in ("mods", "warframes", "weapons"):
            _ph = QWidget(self._sub_stack)
            _ph.setObjectName(f"CodexLazyPlaceholder_{_sk}")
            self._subview_placeholders[_sk] = _ph
            self._sub_stack.addWidget(_ph)

        root.addWidget(self._sub_stack, stretch=1)

    def is_subview_loaded(self, key: str) -> bool:
        if key == "resources":
            return True
        if key == "mods":
            return self._mod_view is not None
        if key == "warframes":
            return self._warframe_view is not None
        if key == "weapons":
            return self._weapon_view is not None
        return False

    def _ensure_subview_loaded(self, key: str) -> Optional[QWidget]:
        if key == "resources":
            return self._resource_page
        if key == "mods" and self._mod_view is not None:
            return self._mod_view
        if key == "warframes" and self._warframe_view is not None:
            return self._warframe_view
        if key == "weapons" and self._weapon_view is not None:
            return self._weapon_view

        view: Optional[QWidget] = None
        if key == "mods":
            from src.mod_wiki_view import ModWikiViewWidget

            mv = ModWikiViewWidget(
                initial_lang=self._lang,
                theme_colors=self._theme_colors,
                font_px=self._font_px,
                parent=self._sub_stack,
            )
            mv.open_url_requested.connect(self.open_url_requested.emit)
            mv.open_market_item_requested.connect(self.open_market_item_requested.emit)
            mv.mod_count_changed.connect(lambda _c: self._update_subview_labels())
            if self._latest_worldstate_snapshot is not None:
                mv.set_worldstate_snapshot(self._latest_worldstate_snapshot)
            self._mod_view = mv
            view = mv
        elif key == "warframes":
            from src.gear_wiki_view import GearWikiViewWidget

            wfv = GearWikiViewWidget(
                kind="warframe",
                initial_lang=self._lang,
                theme_colors=self._theme_colors,
                font_px=self._font_px,
                parent=self._sub_stack,
            )
            wfv.open_url_requested.connect(self.open_url_requested.emit)
            wfv.open_market_item_requested.connect(self.open_market_item_requested.emit)
            wfv.gear_count_changed.connect(lambda _c: self._update_subview_labels())
            self._warframe_view = wfv
            view = wfv
        elif key == "weapons":
            from src.gear_wiki_view import GearWikiViewWidget

            wpv = GearWikiViewWidget(
                kind="weapon",
                initial_lang=self._lang,
                theme_colors=self._theme_colors,
                font_px=self._font_px,
                parent=self._sub_stack,
            )
            wpv.open_url_requested.connect(self.open_url_requested.emit)
            wpv.open_market_item_requested.connect(self.open_market_item_requested.emit)
            wpv.gear_count_changed.connect(lambda _c: self._update_subview_labels())
            self._weapon_view = wpv
            view = wpv
        else:
            return None

        old_ph = self._subview_placeholders.pop(key, None)
        if old_ph is not None:
            idx = self._sub_stack.indexOf(old_ph)
            if idx >= 0:
                self._sub_stack.removeWidget(old_ph)
                old_ph.hide()
                old_ph.deleteLater()
                self._sub_stack.insertWidget(idx, view)
            else:
                self._sub_stack.addWidget(view)
        else:
            self._sub_stack.addWidget(view)
        self._update_subview_labels()
        return view

    def _select_subview(self, key: str) -> None:
        IconManager.instance().hide_preview()
        valid = {"resources": 0, "mods": 1, "warframes": 2, "weapons": 3}
        target = key if key in valid else "resources"
        self._active_subview = target
        self._btn_sub_resources.setChecked(target == "resources")
        self._btn_sub_mods.setChecked(target == "mods")
        self._btn_sub_warframes.setChecked(target == "warframes")
        self._btn_sub_weapons.setChecked(target == "weapons")
        if target != "resources":
            self._ensure_subview_loaded(target)
        self._sub_stack.setCurrentIndex(valid[target])

    def _update_subview_labels(self) -> None:
        res_cnt = len(self._entries)
        mod_cnt = self._mod_view.total_mod_count() if self._mod_view is not None else 0
        wf_cnt = self._warframe_view.total_gear_count() if self._warframe_view is not None else 0
        wp_cnt = self._weapon_view.total_gear_count() if self._weapon_view is not None else 0
        self._btn_sub_resources.setText(
            _t(self._lang, f"材料 ({res_cnt})", f"Resources ({res_cnt})")
        )
        self._btn_sub_mods.setText(
            _t(self._lang, f"Mod 获取 ({mod_cnt})", f"Mod Drops ({mod_cnt})")
            if mod_cnt > 0
            else _t(self._lang, "Mod 获取", "Mod Drops")
        )
        self._btn_sub_warframes.setText(
            _t(self._lang, f"战甲 ({wf_cnt})", f"Warframes ({wf_cnt})")
            if wf_cnt > 0
            else _t(self._lang, "战甲", "Warframes")
        )
        self._btn_sub_weapons.setText(
            _t(self._lang, f"武器 ({wp_cnt})", f"Weapons ({wp_cnt})")
            if wp_cnt > 0
            else _t(self._lang, "武器", "Weapons")
        )

    def _populate_cards(self) -> None:
        # Cleanly clear any existing cards before populating
        for card in self._card_order:
            self._list_lay.removeWidget(card)
            card.hide()
            card.setParent(None)
            card.deleteLater()
        self._card_order.clear()
        self._cards_by_id.clear()

        # Insert cards right before the empty label and trailing stretch
        insert_pos = 0
        for entry in self._entries:
            card = ResourceAccordionCard(entry, lang=self._lang, parent=self._list_container)
            card.wiki_clicked.connect(self.open_url_requested.emit)
            self._list_lay.insertWidget(insert_pos, card)
            insert_pos += 1
            self._card_order.append(card)
            self._cards_by_id[entry.id] = card

    # ------------------------------------------------------------------
    # Filtering & Interaction
    # ------------------------------------------------------------------
    def _on_search_changed(self, _text: str) -> None:
        self._apply_filter()

    def _on_clear_clicked(self) -> None:
        if self._inp_search.text():
            self._inp_search.clear()
        if self._selected_category:
            self._select_category("")
        else:
            self._apply_filter()

    def _select_category(self, category_key: str) -> None:
        self._selected_category = str(category_key or "")
        for key, btn in self._category_buttons.items():
            btn.setChecked(key == self._selected_category)
        self._apply_filter()

    def _apply_filter(self) -> None:
        query = self._inp_search.text()
        matched = filter_resources(self._entries, query=query, category=self._selected_category)
        matched_ids = {e.id for e in matched}

        self._list_container.setUpdatesEnabled(False)
        try:
            for pos, entry in enumerate(matched):
                card = self._cards_by_id.get(entry.id)
                if card is not None:
                    self._list_lay.insertWidget(pos, card)
                    card.setVisible(True)
            for card in self._card_order:
                if card.resource_id not in matched_ids:
                    card.setVisible(False)
            has_results = len(matched) > 0
            self._lbl_empty.setVisible(not has_results)
        finally:
            self._list_container.setUpdatesEnabled(True)

        total = len(self._entries)
        shown = len(matched)
        if _is_zh(self._lang):
            self._lbl_count.setText(f"{shown}/{total} 项" if shown != total else f"共 {total} 项")
        else:
            self._lbl_count.setText(f"{shown}/{total}" if shown != total else f"{total} items")

    def visible_resource_ids(self) -> List[str]:
        """Return currently visible resource IDs in rendered layout order."""
        out: List[str] = []
        for idx in range(self._list_lay.count()):
            item = self._list_lay.itemAt(idx)
            w = item.widget() if item is not None else None
            if isinstance(w, ResourceAccordionCard) and not w.isHidden():
                out.append(w.resource_id)
        return out

    def card_for_id(self, resource_id: str) -> Optional[ResourceAccordionCard]:
        return self._cards_by_id.get(resource_id)

    # ------------------------------------------------------------------
    # Public Lifecycle, i18n & Theme Sync
    # ------------------------------------------------------------------
    def activate_tab(self) -> None:
        pass

    def deactivate_tab(self) -> None:
        IconManager.instance().hide_preview()

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        IconManager.instance().hide_preview()
        super().hideEvent(event)

    def shutdown(self) -> None:
        if self._hot_update_reset_timer.isActive():
            self._hot_update_reset_timer.stop()
        for sig, slot in (
            (WishlistStore.instance().wishlist_changed, self._sync_all_wishlist_buttons),
            (self._hot_mgr.hot_update_state_changed, self._on_hot_update_state_changed),
            (self._hot_mgr.hot_update_finished, self._on_hot_update_finished),
            (self._hot_mgr.data_hot_reloaded, self._on_data_hot_reloaded),
        ):
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        if self._mod_view is not None:
            self._mod_view.shutdown()
        if self._warframe_view is not None:
            self._warframe_view.shutdown()
        if self._weapon_view is not None:
            self._weapon_view.shutdown()

    def _on_hot_update_clicked(self) -> None:
        self._hot_mgr.start_hot_update(["market", "mods", "gear"])

    def _on_hot_update_state_changed(self, running: bool, _modules: list) -> None:
        if not hasattr(self, "_btn_hot_update"):
            return
        if running:
            self._hot_update_reset_timer.stop()
            self._btn_hot_update.setEnabled(False)
            self._btn_hot_update.setText(_t(self._lang, "⏳ 更新中...", "⏳ Updating..."))
        else:
            self._btn_hot_update.setEnabled(True)
            if not self._hot_update_reset_timer.isActive():
                self._btn_hot_update.setText(_t(self._lang, "🔄 更新数据", "🔄 Update Data"))
            self._refresh_hot_update_tooltip()

    def _on_hot_update_finished(self, res: dict) -> None:
        if not hasattr(self, "_btn_hot_update"):
            return
        status = str(res.get("status") or "")
        self._btn_hot_update.setEnabled(True)
        self._refresh_hot_update_tooltip()
        if status in ("ok", "partial"):
            self._btn_hot_update.setText(_t(self._lang, "✓ 已更新", "✓ Updated"))
            self._hot_update_reset_timer.start(2500)
        elif status == "failed":
            self._btn_hot_update.setText(_t(self._lang, "⚠ 更新失败", "⚠ Failed"))
            self._hot_update_reset_timer.start(3000)
        else:
            self._btn_hot_update.setText(_t(self._lang, "🔄 更新数据", "🔄 Update Data"))

    def _on_data_hot_reloaded(self, updated_modules: list) -> None:
        mods_set = {str(m).lower() for m in (updated_modules or [])}
        if "mods" in mods_set or "market" in mods_set:
            if self._mod_view is not None:
                self._mod_view.on_hot_reloaded()
        if "gear" in mods_set or "market" in mods_set:
            if self._warframe_view is not None:
                self._warframe_view.on_hot_reloaded()
            if self._weapon_view is not None:
                self._weapon_view.on_hot_reloaded()
        if mods_set & {"mods", "gear", "market"}:
            self._update_subview_labels()
        self._refresh_hot_update_tooltip()

    def _reset_hot_update_btn(self) -> None:
        if not hasattr(self, "_btn_hot_update"):
            return
        if self._hot_mgr.is_updating():
            self._btn_hot_update.setEnabled(False)
            self._btn_hot_update.setText(_t(self._lang, "⏳ 更新中...", "⏳ Updating..."))
        else:
            self._btn_hot_update.setEnabled(True)
            self._btn_hot_update.setText(_t(self._lang, "🔄 更新数据", "🔄 Update Data"))
            self._refresh_hot_update_tooltip()

    def _refresh_hot_update_tooltip(self) -> None:
        if hasattr(self, "_btn_hot_update"):
            self._btn_hot_update.setToolTip(
                format_last_updated_tooltip(("mods", "gear", "market"), lang=self._lang)
            )

    def set_worldstate_snapshot(self, snapshot: Any) -> None:
        self._latest_worldstate_snapshot = snapshot
        if self._mod_view is not None:
            self._mod_view.set_worldstate_snapshot(snapshot)

    def set_language(self, lang: str) -> None:
        self._lang = str(lang or "zh_CN")
        self._retranslate()
        for card in self._card_order:
            card.set_language(self._lang)
        if self._mod_view is not None:
            self._mod_view.set_language(self._lang)
        if self._warframe_view is not None:
            self._warframe_view.set_language(self._lang)
        if self._weapon_view is not None:
            self._weapon_view.set_language(self._lang)
        self._apply_filter()

    def set_font_size(self, font_px: int) -> None:
        self._font_px = clamp_overlay_font_size(font_px)
        if self._mod_view is not None:
            self._mod_view.set_font_size(self._font_px)
        if self._warframe_view is not None:
            self._warframe_view.set_font_size(self._font_px)
        if self._weapon_view is not None:
            self._weapon_view.set_font_size(self._font_px)
        self._apply_theme()

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        if isinstance(colors, dict) and colors:
            self._theme_colors = dict(colors)
            if self._mod_view is not None:
                self._mod_view.set_theme_colors(self._theme_colors)
            if self._warframe_view is not None:
                self._warframe_view.set_theme_colors(self._theme_colors)
            if self._weapon_view is not None:
                self._weapon_view.set_theme_colors(self._theme_colors)
            self._apply_theme()

    def _retranslate(self) -> None:
        self._update_subview_labels()
        self._reset_hot_update_btn()
        self._inp_search.setPlaceholderText(
            _t(
                self._lang,
                "搜索材料中文名、英文名或别名（如：氩结晶、电池、泰卢姆、苦栓、主板）...",
                "Search resource by name or alias (e.g. Argon, Orokin Cell, Tellurium, Stela)...",
            )
        )
        self._btn_clear.setText(_t(self._lang, "重置", "Reset"))
        self._lbl_empty.setText(
            _t(
                self._lang,
                "未找到匹配的材料\n请尝试更换关键词或切换至「全部」分类",
                "No matching resources found.\nTry a different keyword or switch to 'All'.",
            )
        )
        for key, btn in self._category_buttons.items():
            if not key:
                btn.setText(_t(self._lang, "全部", "All"))
            else:
                btn.setText(key if _is_zh(self._lang) else CATEGORY_EN_MAP.get(key, key))

    def _apply_theme(self) -> None:
        bg_hex = self._theme_colors.get("bg", "#141824")
        border_hex = self._theme_colors.get("border", "#2D3954")
        accent_hex = self._theme_colors.get("accent", "#FFD54F")
        text_hex = self._theme_colors.get("text", "#F0F4FC")

        card_bg = _blend_hex(bg_hex, "#FFFFFF", 0.05)
        card_hover = _blend_hex(bg_hex, "#FFFFFF", 0.09)
        detail_bg = _blend_hex(bg_hex, "#000000", 0.16)
        method_bg = _blend_hex(bg_hex, "#FFFFFF", 0.035)
        input_bg = _blend_hex(bg_hex, "#000000", 0.22)
        muted_text = _blend_hex(text_hex, bg_hex, 0.36)
        sub_text = _blend_hex(text_hex, bg_hex, 0.18)
        accent_fg = _contrast_text_hex(accent_hex)

        base_px = scale_ui_font_px(13, self._font_px)
        sm_px = scale_ui_font_px(12, self._font_px)
        xs_px = scale_ui_font_px(11, self._font_px)

        self.setStyleSheet(
            f"""
            QPushButton#CodexSubviewBtn {{
                background: {card_bg};
                color: {sub_text};
                border: 1px solid {border_hex};
                border-radius: 13px;
                padding: 4px 13px;
                font-size: {sm_px}px;
                font-weight: 600;
            }}
            QPushButton#CodexSubviewBtn:hover {{
                border: 1px solid {accent_hex};
                color: {text_hex};
            }}
            QPushButton#CodexSubviewBtn:checked {{
                background: {_rgba_str(accent_hex, 0.22)};
                color: {accent_hex};
                border: 1.5px solid {accent_hex};
                font-weight: 700;
            }}
            QWidget#ResourceListContainer {{
                background: transparent;
            }}
            QScrollArea#ResourceScrollArea {{
                background: transparent;
                border: none;
            }}
            QFrame#ResourceTopCard {{
                background: {card_bg};
                border: 1px solid {border_hex};
                border-radius: 8px;
            }}
            QLineEdit#ResourceSearchInput {{
                background: {input_bg};
                color: {text_hex};
                border: 1px solid {border_hex};
                border-radius: 6px;
                padding: 5px 8px;
                font-size: {base_px}px;
            }}
            QLineEdit#ResourceSearchInput:focus {{
                border: 1px solid {accent_hex};
            }}
            QPushButton#ResourceClearBtn {{
                background: {card_hover};
                color: {text_hex};
                border: 1px solid {border_hex};
                border-radius: 6px;
                padding: 5px 10px;
                font-size: {sm_px}px;
            }}
            QPushButton#ResourceClearBtn:hover {{
                border: 1px solid {accent_hex};
                color: {accent_hex};
            }}
            QLabel#ResourceCountLabel {{
                color: {muted_text};
                font-size: {sm_px}px;
                min-width: 58px;
            }}
            QPushButton#ResourceCatChip {{
                background: {input_bg};
                color: {sub_text};
                border: 1px solid {border_hex};
                border-radius: 6px;
                padding: 4px 6px;
                font-size: {xs_px}px;
                font-weight: 500;
            }}
            QPushButton#ResourceCatChip:hover {{
                border: 1px solid {accent_hex};
                color: {text_hex};
            }}
            QPushButton#ResourceCatChip:checked {{
                background: {accent_hex};
                color: {accent_fg};
                border: 1px solid {accent_hex};
                font-weight: 700;
            }}
            QFrame#ResourceCard {{
                background: {card_bg};
                border: 1px solid {border_hex};
                border-radius: 7px;
            }}
            QFrame#ResourceCardHeader {{
                background: transparent;
                border-radius: 7px;
            }}
            QFrame#ResourceCardHeader:hover {{
                background: {card_hover};
            }}
            QLabel#ResourceArrow {{
                color: {accent_hex};
                font-size: {xs_px}px;
                font-weight: 700;
            }}
            QLabel#ResourceNameZh {{
                color: {text_hex};
                font-size: {base_px}px;
                font-weight: 700;
            }}
            QLabel#ResourceNameEn {{
                color: {muted_text};
                font-size: {sm_px}px;
            }}
            QLabel#ResourceCatBadge {{
                font-size: {xs_px}px;
            }}
            QPushButton#ResourceWikiBtn {{
                background: {_rgba_str(accent_hex, 0.14)};
                color: {accent_hex};
                border: 1px solid {_rgba_str(accent_hex, 0.42)};
                border-radius: 5px;
                padding: 2px 8px;
                font-size: {xs_px}px;
                font-weight: 600;
            }}
            QPushButton#ResourceWikiBtn:hover {{
                background: {accent_hex};
                color: {accent_fg};
            }}
            QFrame#ResourceDetailBox {{
                background: {detail_bg};
                border-top: 1px solid {border_hex};
                border-bottom-left-radius: 7px;
                border-bottom-right-radius: 7px;
            }}
            QFrame#ResourceMethodCard {{
                background: {method_bg};
                border: 1px solid {_rgba_str(border_hex, 0.75)};
                border-radius: 6px;
            }}
            QLabel#ResourceRankBadge {{
                font-size: {xs_px}px;
            }}
            QLabel#ResourceMethodTitle {{
                color: {text_hex};
                font-size: {sm_px}px;
                font-weight: 700;
            }}
            QLabel#ResourceMethodLoc {{
                color: {accent_hex};
                font-size: {xs_px}px;
                font-weight: 500;
            }}
            QLabel#ResourceMethodTips {{
                color: {sub_text};
                font-size: {xs_px}px;
            }}
            QLabel#ResourceEmptyLabel {{
                color: {muted_text};
                font-size: {base_px}px;
                padding: 24px;
            }}
            """
        )
