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

from PyQt6.QtCore import QEvent, QPoint, QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFontMetrics, QIcon, QMouseEvent, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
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
    is_paper_brutal_theme,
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


def _build_monochrome_update_icon(
    color_hex: str,
    state: str = "idle",
    size: int = 16,
    angle_deg: float = 0.0,
) -> QIcon:
    """Render a crisp antialiased monochrome icon for the Codex Update button in narrow mode (zero disk cache)."""
    dpr = 2
    px = max(12, int(size))
    pm = QPixmap(px * dpr, px * dpr)
    pm.setDevicePixelRatio(dpr)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(QColor(color_hex), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)

    if state == "updated":
        p.drawLine(QPointF(px * 0.22, px * 0.54), QPointF(px * 0.42, px * 0.74))
        p.drawLine(QPointF(px * 0.42, px * 0.74), QPointF(px * 0.80, px * 0.28))
    elif state == "failed":
        p.drawLine(QPointF(px * 0.50, px * 0.22), QPointF(px * 0.50, px * 0.58))
        p.drawPoint(QPointF(px * 0.50, px * 0.76))
        p.drawEllipse(QRectF(px * 0.14, px * 0.14, px * 0.72, px * 0.72))
    elif state == "updating":
        # Animated rotating spinner arc around center
        c = px * 0.5
        p.translate(c, c)
        p.rotate(float(angle_deg) % 360.0)
        p.translate(-c, -c)
        r = QRectF(px * 0.16, px * 0.16, px * 0.68, px * 0.68)
        # Subtle track ring
        track_col = QColor(color_hex)
        track_col.setAlpha(65)
        p.setPen(QPen(track_col, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawEllipse(r)
        # Bright sweeping arc + arrowhead
        p.setPen(QPen(QColor(color_hex), 2.1, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(r, 35 * 16, 220 * 16)
        tip = QPointF(px * 0.79, px * 0.28)
        p.drawLine(tip, QPointF(tip.x() - px * 0.17, tip.y() - px * 0.04))
        p.drawLine(tip, QPointF(tip.x() + px * 0.02, tip.y() + px * 0.17))
    else:
        # Clean circular refresh arrows (idle)
        r = QRectF(px * 0.18, px * 0.18, px * 0.64, px * 0.64)
        p.drawArc(r, 35 * 16, 260 * 16)
        tip = QPointF(px * 0.78, px * 0.28)
        p.drawLine(tip, QPointF(tip.x() - px * 0.18, tip.y() - px * 0.04))
        p.drawLine(tip, QPointF(tip.x() + px * 0.02, tip.y() + px * 0.18))
    p.end()
    return QIcon(pm)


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
    drop_rate_pending: bool = False


def resolve_resources_wiki_path(custom_path: Optional[Path] = None) -> Optional[Path]:
    """Locate static `data/resources_wiki.json` across runtime hot-update dir, source tree, and frozen builds."""
    candidates: List[Path] = []
    if custom_path is not None:
        candidates.append(Path(custom_path))
    candidates.append(get_data_dir() / "resources_wiki.json")
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "data" / "resources_wiki.json")
    candidates.append(Path(__file__).resolve().parent.parent / "data" / "resources_wiki.json")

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
                drop_rate_pending=bool(item.get("drop_rate_pending", False)),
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
    norm = str(query or "").strip().lower()
    for ch in ("(", ")", "（", "）", "[", "]", "【", "】"):
        norm = norm.replace(ch, " ")
    tokens = [tok for tok in norm.split() if tok]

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


def search_codex_all(
    query: str,
    resources: Sequence[ResourceEntry],
    *,
    lang: str = "zh_CN",
    limit: int = 12,
) -> List[Dict[str, str]]:
    """Cross-category Codex autocomplete across Resources, Mods, Warframes, and Weapons."""
    q = str(query or "").strip().lower()
    if not q:
        return []
    is_zh = lang in ("zh_CN", "zh_TW")
    cap = max(1, int(limit))
    scored: List[Tuple[int, int, str, Dict[str, str]]] = []

    def _score_names(zh: str, en: str, aliases: Sequence[str] = ()) -> Optional[int]:
        zh_l = (zh or "").lower()
        en_l = (en or "").lower()
        if q == zh_l or q == en_l:
            return 0
        if zh_l.startswith(q) or en_l.startswith(q):
            return 1
        if q in zh_l or q in en_l:
            return 2
        for a in aliases:
            al = (a or "").lower()
            if al == q:
                return 0
            if al.startswith(q):
                return 1
            if q in al:
                return 2
        return None

    # 1. Resources (材料)
    for r in resources:
        sc = _score_names(r.name_zh, r.name_en, r.aliases)
        if sc is None:
            continue
        disp = r.name_zh if is_zh else r.name_en
        sub = r.name_en if is_zh else r.name_zh
        scored.append(
            (
                sc,
                0,
                disp.lower(),
                {
                    "subview": "resources",
                    "badge": "材料" if is_zh else "Res",
                    "title": disp,
                    "subtitle": sub if sub != disp else "",
                    "query_text": disp,
                    "item_id": r.id,
                },
            )
        )

    # 2. Mods (Mod 获取)
    try:
        from src.mod_drop_data import ModDropRepository

        mod_repo = ModDropRepository.instance()
        if not mod_repo.list_mods():
            mod_repo.load_cache()
        for m in mod_repo.list_mods():
            zh = getattr(m, "name_zh", "") or ""
            en = getattr(m, "name_en", "") or ""
            sc = _score_names(zh, en)
            if sc is None:
                continue
            disp = (zh or en) if is_zh else (en or zh)
            sub = en if (is_zh and en and en != disp) else (zh if (not is_zh and zh and zh != disp) else "")
            scored.append(
                (
                    sc,
                    1,
                    disp.lower(),
                    {
                        "subview": "mods",
                        "badge": "Mod",
                        "title": disp,
                        "subtitle": sub,
                        "query_text": disp,
                        "item_id": getattr(m, "slug", "") or en,
                    },
                )
            )
    except Exception:
        pass

    # 3. Warframes, Weapons & Companions (战甲 / 武器 / 同伴)
    try:
        from src.gear_drop_data import GearDropRepository

        gear_repo = GearDropRepository.instance()
        if not gear_repo.list_gear():
            gear_repo.load_cache()
        for g in gear_repo.list_gear():
            zh = getattr(g, "name_zh", "") or ""
            en = getattr(g, "name_en", "") or ""
            sc = _score_names(zh, en)
            if sc is None:
                continue
            kind = str(getattr(g, "kind", "") or "").lower()
            if kind == "warframe":
                subview = "warframes"
                badge = "战甲" if is_zh else "Frame"
                sort_bucket = 2
            elif kind == "companion":
                subview = "companions"
                badge = "同伴" if is_zh else "Companion"
                sort_bucket = 4
            elif kind == "arcane":
                subview = "arcanes"
                badge = "赋能" if is_zh else "Arcane"
                sort_bucket = 5
            else:
                subview = "weapons"
                badge = "武器" if is_zh else "Weapon"
                sort_bucket = 3
            disp = (zh or en) if is_zh else (en or zh)
            sub = en if (is_zh and en and en != disp) else (zh if (not is_zh and zh and zh != disp) else "")
            scored.append(
                (
                    sc,
                    sort_bucket,
                    disp.lower(),
                    {
                        "subview": subview,
                        "badge": badge,
                        "title": disp,
                        "subtitle": sub,
                        "query_text": disp,
                        "item_id": getattr(g, "slug", "") or en,
                    },
                )
            )
    except Exception:
        pass

    scored.sort(key=lambda item: (item[0], item[1], len(item[2]), item[2]))
    return [item[3] for item in scored[:cap]]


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


_RESOURCE_SPECIFIC_ICON_KEYS: Dict[str, str] = {
    "forma": "forma",
    "endo": "endo",
    "kuva": "kuva",
    "steel_essence": "steel_essence",
    "aya": "aya",
    "void_traces": "void_traces",
    "riven_sliver": "riven_sliver",
    "orokin_ducats": "ducats",
    "pathos_clamp": "pathos_clamp",
    "voidplume": "voidplume_pinion",
    "live_heartcell": "live_heartcell",
    "distilled_lashali": "distilled_lashali",
}


def _resolve_resource_icon_key(entry: ResourceEntry) -> str:
    """Use dedicated existing small icon (Forma, Endo, Kuva, Steel Essence, etc.) if available, else crystal `loot`."""
    rid = str(entry.id or "").strip().lower()
    mapped = _RESOURCE_SPECIFIC_ICON_KEYS.get(rid)
    if mapped and IconManager.instance().get_static_icon_path(mapped) is not None:
        return mapped
    if rid and IconManager.instance().get_static_icon_path(rid) is not None:
        return rid
    return "loot"


class ResourceAccordionCard(QFrame):
    """Single collapsible resource row displaying header + lazy Top-3 farming details."""

    wiki_clicked = pyqtSignal(str)
    expanded_changed = pyqtSignal(str, bool)
    copy_text_requested = pyqtSignal(str)

    def __init__(
        self,
        entry: ResourceEntry,
        *,
        lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.entry = entry
        self._lang = lang
        self._theme_colors: Dict[str, str] = dict(theme_colors or {})
        self._expanded = False
        self._details_built = False
        self._method_label_refs: List[Tuple[ResourceMethod, QLabel, Optional[QLabel], Optional[QLabel]]] = []

        self.setObjectName("ResourceCard")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Header row
        self._header = _ClickableHeaderFrame(self)
        self._header.setObjectName("ResourceCardHeader")
        self._header.clicked.connect(self.toggle_expanded)
        self._header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._header.customContextMenuRequested.connect(self._on_header_context_menu)

        h_lay = QHBoxLayout(self._header)
        h_lay.setContentsMargins(10, 7, 10, 7)
        h_lay.setSpacing(8)

        self._lbl_arrow = QLabel("▶", self._header)
        self._lbl_arrow.setObjectName("ResourceArrow")
        self._lbl_arrow.setFixedWidth(14)
        self._lbl_arrow.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h_lay.addWidget(self._lbl_arrow)

        self._lbl_icon = IconManager.instance().create_clickable_icon(
            _resolve_resource_icon_key(entry),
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
        self._lbl_name_en.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        h_lay.addWidget(self._lbl_name_en, stretch=1)

        self._lbl_category = QLabel("", self._header)
        self._lbl_category.setObjectName("ResourceCatBadge")
        self._lbl_category.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_category.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        h_lay.addWidget(self._lbl_category)

        self._btn_wishlist = QPushButton("♡", self._header)
        self._btn_wishlist.setObjectName("ResourceWishlistBtn")
        self._btn_wishlist.setFixedWidth(28)
        self._btn_wishlist.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_wishlist.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_wishlist.clicked.connect(self._on_wishlist_clicked)
        h_lay.addWidget(self._btn_wishlist)
        self._btn_wiki: Optional[QPushButton] = None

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

    def _on_header_context_menu(self, pos) -> None:
        from src.settings_manager import build_themed_menu_qss

        menu = QMenu(self._header)
        parent_tab = self.parentWidget()
        while parent_tab is not None and not hasattr(parent_tab, "_theme_colors"):
            parent_tab = parent_tab.parentWidget()
        colors = getattr(parent_tab, "_theme_colors", None) if parent_tab is not None else None
        fpx = scale_ui_font_px(12, getattr(parent_tab, "_font_px", DEFAULT_OVERLAY_FONT_PX)) if parent_tab is not None else 12
        menu.setStyleSheet(build_themed_menu_qss(colors, fpx))
        if self.entry.name_zh:
            act_zh = menu.addAction(_t(self._lang, f"📋 复制中文名：{self.entry.name_zh}", f"📋 Copy ZH: {self.entry.name_zh}"))
            act_zh.triggered.connect(lambda _c=False, t=self.entry.name_zh: self.copy_text_requested.emit(t))
        if self.entry.name_en:
            act_en = menu.addAction(_t(self._lang, f"📋 复制英文名：{self.entry.name_en}", f"📋 Copy EN: {self.entry.name_en}"))
            act_en.triggered.connect(lambda _c=False, t=self.entry.name_en: self.copy_text_requested.emit(t))
        menu.exec(self._header.mapToGlobal(pos))
        menu.deleteLater()

    def set_expanded(self, expanded: bool) -> None:
        from src.ui_animations import animate_widget_reveal, stop_widget_reveal

        target = bool(expanded)
        if target and not self._details_built:
            self._build_details()
        if self._expanded == target:
            return
        self._expanded = target
        self._lbl_arrow.setText("▼" if self._expanded else "▶")
        if not self._expanded:
            stop_widget_reveal(self._detail_box)
        self._detail_box.setVisible(self._expanded)
        if self._expanded:
            animate_widget_reveal(self._detail_box)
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

    def set_language(self, lang: str) -> None:
        self._lang = str(lang or "zh_CN")
        if _is_zh(self._lang):
            self._lbl_name_zh.setText(self.entry.name_zh)
            if self.entry.name_en and self.entry.name_en.lower() != self.entry.name_zh.lower():
                self._lbl_name_zh.setToolTip(self.entry.name_en)
            else:
                self._lbl_name_zh.setToolTip("")
            self._lbl_name_en.setText("")
            self._lbl_name_en.setVisible(True)
            self._lbl_category.setText(self.entry.category)
        else:
            self._lbl_name_zh.setText(self.entry.name_en)
            self._lbl_name_zh.setToolTip("")
            self._lbl_name_en.setText("")
            self._lbl_name_en.setVisible(True)
            self._lbl_category.setText(CATEGORY_EN_MAP.get(self.entry.category, self.entry.category))
        cat_hex = CATEGORY_ACCENT_HEX.get(self.entry.category, "#8FA4C8")
        if is_paper_brutal_theme(self._theme_colors):
            self._lbl_category.setStyleSheet(
                f"background: {_rgba_str(cat_hex, 0.18)}; color: #181818; "
                "border: 1px solid #181818; border-radius: 2px; "
                "padding: 1px 7px; font-weight: 700;"
            )
        else:
            self._lbl_category.setStyleSheet(
                f"background: {_rgba_str(cat_hex, 0.16)}; color: {cat_hex}; "
                f"border: 1px solid {_rgba_str(cat_hex, 0.42)}; border-radius: 9px; "
                f"padding: 1px 7px; font-weight: 600;"
            )
        if hasattr(self, "_lbl_icon") and self._lbl_icon is not None:
            self._lbl_icon.update_item(
                category_key=_resolve_resource_icon_key(self.entry),
                item_name=self.entry.name_zh if _is_zh(self._lang) else self.entry.name_en,
                image_url=self.entry.image_url,
                wiki_name=self.entry.name_en,
                en_name=self.entry.name_en,
                zh_name=self.entry.name_zh,
                lang=self._lang,
                theme_colors=self._theme_colors,
            )
        self.sync_wishlist_state()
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
        pending_lbl = getattr(self, "_lbl_pending_note", None)
        if pending_lbl is not None:
            pending_lbl.setText(
                _t(
                    self._lang,
                    "ℹ 掉率待上游补全：以下为已核实的任务节点、兑换商店与联动途径",
                    "ℹ Drop rate pending upstream data: verified nodes, vendors & synergies below",
                )
            )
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

        self._lbl_pending_note: Optional[QLabel] = None
        if self.entry.drop_rate_pending:
            lbl_pend = QLabel(
                _t(
                    self._lang,
                    "ℹ 掉率待上游补全：以下为已核实的任务节点、兑换商店与联动途径",
                    "ℹ Drop rate pending upstream data: verified nodes, vendors & synergies below",
                ),
                self._detail_box,
            )
            lbl_pend.setObjectName("ResourcePendingDropRateNote")
            lbl_pend.setWordWrap(True)
            lbl_pend.setStyleSheet(
                "background: rgba(245, 158, 11, 0.14); color: #FBBF24; "
                "border: 1px solid rgba(245, 158, 11, 0.42); border-radius: 6px; "
                "padding: 4px 8px; font-weight: 600;"
            )
            self._detail_lay.addWidget(lbl_pend)
            self._lbl_pending_note = lbl_pend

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

        # Bottom action row inside dropdown (consistent with Mod / Warframe / Weapon cards)
        if self.entry.wiki_url:
            act_row = QHBoxLayout()
            act_row.setSpacing(6)
            act_row.addStretch(1)
            btn_wiki = QPushButton("🔗 Wiki", self._detail_box)
            btn_wiki.setObjectName("ResourceWikiBtn")
            btn_wiki.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_wiki.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_wiki.setToolTip(f"Wiki: {self.entry.wiki_url}")
            btn_wiki.clicked.connect(self._on_wiki_clicked)
            act_row.addWidget(btn_wiki)
            self._btn_wiki = btn_wiki
            self._detail_lay.addLayout(act_row)


class ResourceWikiTabWidget(QWidget):
    """Top-level `📖 资料图鉴` tab with dual subviews: Resources (`材料`) + Mod Drops (`Mod 获取`)."""

    open_url_requested = pyqtSignal(str)
    open_market_item_requested = pyqtSignal(str)
    open_build_requested = pyqtSignal(str, str)  # (name_en, name_zh) — weapon
    open_warframe_build_requested = pyqtSignal(str, str)  # (name_en, name_zh) — warframe
    open_companion_build_requested = pyqtSignal(str, str)  # (name_en, name_zh) — companion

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
        self._companion_view: Optional[Any] = None
        self._arcane_view: Optional[Any] = None
        self._subview_placeholders: Dict[str, QWidget] = {}
        self._latest_worldstate_snapshot: Any = None

        self._hot_update_reset_timer = QTimer(self)
        self._hot_update_reset_timer.setSingleShot(True)
        self._hot_update_reset_timer.timeout.connect(self._reset_hot_update_btn)
        self._hot_spin_angle: int = 0
        self._hot_spin_timer = QTimer(self)
        self._hot_spin_timer.setInterval(80)
        self._hot_spin_timer.timeout.connect(self._on_hot_spin_tick)
        self._hot_mgr = HotDataManager.instance()

        # Shared cross-category Codex Omnibox suggestion popup (in-window child, never steals focus)
        self._omni_anchor: Optional[QLineEdit] = None
        self._omni_timer = QTimer(self)
        self._omni_timer.setSingleShot(True)
        self._omni_timer.setInterval(80)
        self._omni_timer.timeout.connect(self._update_codex_omnibox)
        self._omni_list = QListWidget(self)
        self._omni_list.setObjectName("CodexOmniPopup")
        self._omni_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._omni_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._omni_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self._omni_list.itemClicked.connect(self._on_codex_omni_item_activated)
        self._omni_list.hide()

        self._build_ui()
        self._attach_codex_omnibox(self._inp_search)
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

        # 0. Collapsible Subview Switcher Drawer (3x2 grid + right hot-update button, default collapsed)
        self._filters_expanded: bool = False
        self._subview_drawer = QWidget(self)
        self._subview_drawer.setObjectName("CodexSubviewDrawer")
        self._subview_drawer.setStyleSheet("QWidget#CodexSubviewDrawer { background: transparent; border: none; }")
        sub_grid = QGridLayout(self._subview_drawer)
        sub_grid.setContentsMargins(0, 0, 0, 0)
        sub_grid.setHorizontalSpacing(6)
        sub_grid.setVerticalSpacing(5)

        self._btn_sub_resources = QPushButton("", self._subview_drawer)
        self._btn_sub_resources.setObjectName("CodexSubviewBtn")
        self._btn_sub_resources.setCheckable(True)
        self._btn_sub_resources.setChecked(True)
        self._btn_sub_resources.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_sub_resources.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_sub_resources.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._btn_sub_resources.clicked.connect(lambda: self._select_subview("resources"))
        sub_grid.addWidget(self._btn_sub_resources, 0, 0)

        self._btn_sub_mods = QPushButton("", self)
        self._btn_sub_mods.setObjectName("CodexSubviewBtn")
        self._btn_sub_mods.setCheckable(True)
        self._btn_sub_mods.setChecked(False)
        self._btn_sub_mods.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_sub_mods.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_sub_mods.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._btn_sub_mods.clicked.connect(lambda: self._select_subview("mods"))
        sub_grid.addWidget(self._btn_sub_mods, 0, 1)

        self._btn_sub_warframes = QPushButton("", self)
        self._btn_sub_warframes.setObjectName("CodexSubviewBtn")
        self._btn_sub_warframes.setCheckable(True)
        self._btn_sub_warframes.setChecked(False)
        self._btn_sub_warframes.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_sub_warframes.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_sub_warframes.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._btn_sub_warframes.clicked.connect(lambda: self._select_subview("warframes"))
        sub_grid.addWidget(self._btn_sub_warframes, 0, 2)

        self._btn_sub_weapons = QPushButton("", self)
        self._btn_sub_weapons.setObjectName("CodexSubviewBtn")
        self._btn_sub_weapons.setCheckable(True)
        self._btn_sub_weapons.setChecked(False)
        self._btn_sub_weapons.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_sub_weapons.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_sub_weapons.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._btn_sub_weapons.clicked.connect(lambda: self._select_subview("weapons"))
        sub_grid.addWidget(self._btn_sub_weapons, 1, 0)

        self._btn_sub_companions = QPushButton("", self)
        self._btn_sub_companions.setObjectName("CodexSubviewBtn")
        self._btn_sub_companions.setCheckable(True)
        self._btn_sub_companions.setChecked(False)
        self._btn_sub_companions.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_sub_companions.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_sub_companions.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._btn_sub_companions.clicked.connect(lambda: self._select_subview("companions"))
        sub_grid.addWidget(self._btn_sub_companions, 1, 1)

        self._btn_sub_arcanes = QPushButton("", self)
        self._btn_sub_arcanes.setObjectName("CodexSubviewBtn")
        self._btn_sub_arcanes.setCheckable(True)
        self._btn_sub_arcanes.setChecked(False)
        self._btn_sub_arcanes.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_sub_arcanes.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_sub_arcanes.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._btn_sub_arcanes.clicked.connect(lambda: self._select_subview("arcanes"))
        sub_grid.addWidget(self._btn_sub_arcanes, 1, 2)

        self._btn_hot_update = QPushButton("", self)
        self._btn_hot_update.setObjectName("ResourceClearBtn")
        self._btn_hot_update.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_hot_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_hot_update.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_hot_update.clicked.connect(self._on_hot_update_clicked)
        sub_grid.addWidget(self._btn_hot_update, 0, 3, 2, 1, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        sub_grid.setColumnStretch(0, 1)
        sub_grid.setColumnStretch(1, 1)
        sub_grid.setColumnStretch(2, 1)

        self._subview_drawer.setVisible(False)
        root.addWidget(self._subview_drawer, stretch=0)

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
        self._top_frame.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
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
        self._btn_clear.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_clear.clicked.connect(self._on_clear_clicked)
        search_row.addWidget(self._btn_clear)

        self._btn_toggle_filters = QPushButton("", self._top_frame)
        self._btn_toggle_filters.setObjectName("ResourceClearBtn")
        self._btn_toggle_filters.setCheckable(True)
        self._btn_toggle_filters.setChecked(False)
        self._btn_toggle_filters.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_toggle_filters.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._btn_toggle_filters.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_filters.clicked.connect(lambda _c=False: self.set_filters_expanded(not self._filters_expanded))
        search_row.addWidget(self._btn_toggle_filters)

        top_lay.addLayout(search_row)

        # Collapsible category filter drawer (default collapsed)
        self._filter_drawer = QWidget(self._top_frame)
        self._filter_drawer.setObjectName("ResourceFilterDrawer")
        self._filter_drawer.setStyleSheet("QWidget#ResourceFilterDrawer { background: transparent; border: none; }")
        fd_lay = QVBoxLayout(self._filter_drawer)
        fd_lay.setContentsMargins(0, 0, 0, 0)
        fd_lay.setSpacing(5)

        # Category chips in a clean 4x2 grid (All + 7 categories = 8 chips)
        cat_grid = QGridLayout()
        cat_grid.setContentsMargins(0, 0, 0, 0)
        cat_grid.setHorizontalSpacing(5)
        cat_grid.setVerticalSpacing(5)

        chip_keys: List[str] = [""] + list(RESOURCE_CATEGORIES)
        for idx, cat_key in enumerate(chip_keys):
            btn = QPushButton("", self._filter_drawer)
            btn.setObjectName("ResourceCatChip")
            btn.setCheckable(True)
            btn.setChecked(cat_key == "")
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _checked=False, k=cat_key: self._select_category(k))
            self._category_buttons[cat_key] = btn
            cat_grid.addWidget(btn, idx // 4, idx % 4)
        fd_lay.addLayout(cat_grid)

        self._lbl_count = QLabel("", self._filter_drawer)
        self._lbl_count.setObjectName("ResourceCountLabel")
        self._lbl_count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        fd_lay.addWidget(self._lbl_count)
        self._filter_drawer.setVisible(False)
        top_lay.addWidget(self._filter_drawer)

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
        self._lbl_empty.setMinimumHeight(80)
        self._lbl_empty.setVisible(False)
        self._list_lay.addWidget(self._lbl_empty)

        self._btn_empty_clear = QPushButton("", self._list_container)
        self._btn_empty_clear.setObjectName("ResourceClearBtn")
        self._btn_empty_clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_empty_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_empty_clear.clicked.connect(self._on_clear_clicked)
        self._btn_empty_clear.setVisible(False)
        self._list_lay.addWidget(self._btn_empty_clear, 0, Qt.AlignmentFlag.AlignHCenter)

        self._cross_match_box = QWidget(self._list_container)
        self._cross_match_lay = QVBoxLayout(self._cross_match_box)
        self._cross_match_lay.setContentsMargins(16, 4, 16, 12)
        self._cross_match_lay.setSpacing(6)
        self._cross_match_box.setVisible(False)
        self._list_lay.addWidget(self._cross_match_box)

        self._list_lay.addStretch(1)
        self._scroll.setWidget(self._list_container)
        res_lay.addWidget(self._scroll, stretch=1)
        self._sub_stack.addWidget(self._resource_page)

        # Subviews 1..5 (Mods / Warframes / Weapons / Companions / Arcanes) use lightweight placeholders until first visit
        for _sk in ("mods", "warframes", "weapons", "companions", "arcanes"):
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
        if key == "companions":
            return self._companion_view is not None
        if key == "arcanes":
            return self._arcane_view is not None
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
        if key == "companions" and self._companion_view is not None:
            return self._companion_view
        if key == "arcanes" and self._arcane_view is not None:
            return self._arcane_view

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
            mv.set_filter_drawer_expanded(self._filters_expanded)
            mv.filter_drawer_toggled.connect(self.set_filters_expanded)
            if self._latest_worldstate_snapshot is not None:
                mv.set_worldstate_snapshot(self._latest_worldstate_snapshot)
            self._mod_view = mv
            self._attach_codex_omnibox(mv._inp_search)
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
            wfv.open_build_requested.connect(self.open_warframe_build_requested.emit)
            wfv.gear_count_changed.connect(lambda _c: self._update_subview_labels())
            wfv.set_filter_drawer_expanded(self._filters_expanded)
            wfv.filter_drawer_toggled.connect(self.set_filters_expanded)
            self._warframe_view = wfv
            self._attach_codex_omnibox(wfv._inp_search)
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
            wpv.open_build_requested.connect(self.open_build_requested.emit)
            wpv.gear_count_changed.connect(lambda _c: self._update_subview_labels())
            wpv.set_filter_drawer_expanded(self._filters_expanded)
            wpv.filter_drawer_toggled.connect(self.set_filters_expanded)
            self._weapon_view = wpv
            self._attach_codex_omnibox(wpv._inp_search)
            view = wpv
        elif key == "companions":
            from src.gear_wiki_view import GearWikiViewWidget

            cpv = GearWikiViewWidget(
                kind="companion",
                initial_lang=self._lang,
                theme_colors=self._theme_colors,
                font_px=self._font_px,
                parent=self._sub_stack,
            )
            cpv.open_url_requested.connect(self.open_url_requested.emit)
            cpv.open_market_item_requested.connect(self.open_market_item_requested.emit)
            cpv.open_build_requested.connect(self.open_companion_build_requested.emit)
            cpv.gear_count_changed.connect(lambda _c: self._update_subview_labels())
            cpv.set_filter_drawer_expanded(self._filters_expanded)
            cpv.filter_drawer_toggled.connect(self.set_filters_expanded)
            self._companion_view = cpv
            self._attach_codex_omnibox(cpv._inp_search)
            view = cpv
        elif key == "arcanes":
            from src.gear_wiki_view import GearWikiViewWidget

            acv = GearWikiViewWidget(
                kind="arcane",
                initial_lang=self._lang,
                theme_colors=self._theme_colors,
                font_px=self._font_px,
                parent=self._sub_stack,
            )
            acv.open_url_requested.connect(self.open_url_requested.emit)
            acv.open_market_item_requested.connect(self.open_market_item_requested.emit)
            acv.gear_count_changed.connect(lambda _c: self._update_subview_labels())
            acv.set_filter_drawer_expanded(self._filters_expanded)
            acv.filter_drawer_toggled.connect(self.set_filters_expanded)
            self._arcane_view = acv
            self._attach_codex_omnibox(acv._inp_search)
            view = acv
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

    def _attach_codex_omnibox(self, line_edit: Optional[QLineEdit]) -> None:
        if line_edit is None:
            return
        line_edit.textChanged.connect(lambda _txt, le=line_edit: self._schedule_codex_omnibox(le))
        line_edit.installEventFilter(self)

    def _schedule_codex_omnibox(self, anchor: QLineEdit) -> None:
        self._omni_anchor = anchor
        if not anchor.text().strip():
            self._omni_timer.stop()
            self._omni_list.hide()
            return
        self._omni_timer.start()

    def _update_codex_omnibox(self) -> None:
        anchor = self._omni_anchor
        if anchor is None or not self.isVisible() or not anchor.isVisible():
            self._omni_list.hide()
            return
        q = anchor.text().strip()
        if not q:
            self._omni_list.hide()
            return
        results = search_codex_all(q, self._entries, lang=self._lang, limit=12)
        self._omni_list.clear()
        if not results:
            self._omni_list.hide()
            return
        for row in results:
            sub_txt = f"  ({row['subtitle']})" if row.get("subtitle") else ""
            item = QListWidgetItem(f"[{row['badge']}]  {row['title']}{sub_txt}")
            item.setData(Qt.ItemDataRole.UserRole, row)
            self._omni_list.addItem(item)
        self._omni_list.setCurrentRow(0)
        row_h = max(26, scale_ui_font_px(28, self._font_px))
        pos = anchor.mapTo(self, QPoint(0, anchor.height() + 2))
        avail_h = max(120, self.height() - pos.y() - 10)
        h = min(row_h * len(results) + 10, min(300, avail_h))
        w = min(max(260, anchor.width()), max(260, self.width() - pos.x() - 10))
        self._omni_list.setGeometry(pos.x(), pos.y(), w, h)
        self._omni_list.show()
        self._omni_list.raise_()

    def _hide_omni_if_unfocused(self) -> None:
        if self._omni_list.underMouse():
            return
        if self._omni_anchor is not None and self._omni_anchor.hasFocus():
            return
        self._omni_list.hide()

    def _activate_codex_row(self, row: Dict[str, str]) -> None:
        self._omni_timer.stop()
        self._omni_list.hide()
        subview = str(row.get("subview") or "resources")
        q_text = str(row.get("query_text") or row.get("title") or "").strip()
        item_id = str(row.get("item_id") or "").strip()
        self._select_subview(subview)

        if subview == "resources":
            if self._selected_category:
                self._selected_category = ""
                for key, btn in self._category_buttons.items():
                    btn.setChecked(key == "")
            self._inp_search.blockSignals(True)
            self._inp_search.setText(q_text)
            self._inp_search.blockSignals(False)
            self._apply_filter()
            card = self._cards_by_id.get(item_id)
            if card is not None and hasattr(card, "set_expanded"):
                card.set_expanded(True)
        else:
            target_view = {
                "mods": self._mod_view,
                "warframes": self._warframe_view,
                "weapons": self._weapon_view,
                "companions": self._companion_view,
                "arcanes": self._arcane_view,
            }.get(subview)
            if target_view is not None:
                if hasattr(target_view, "apply_external_search"):
                    target_view.apply_external_search(q_text, expand_slug=item_id)
                elif hasattr(target_view, "refresh_view"):
                    target_view._inp_search.blockSignals(True)
                    target_view._inp_search.setText(q_text)
                    target_view._inp_search.blockSignals(False)
                    target_view.refresh_view(preserve_scroll=False)

    def _on_codex_omni_item_activated(self, item: Optional[QListWidgetItem]) -> None:
        if item is None:
            return
        row = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(row, dict):
            self._omni_list.hide()
            return
        self._activate_codex_row(row)

    def _flush_active_subview_filter(self) -> None:
        """Immediately apply filter on the currently active subview (bypassing debounce)."""
        if self._active_subview == "resources":
            self._apply_filter()
            return
        active_view = {
            "mods": self._mod_view,
            "warframes": self._warframe_view,
            "weapons": self._weapon_view,
            "companions": self._companion_view,
            "arcanes": self._arcane_view,
        }.get(self._active_subview)
        if active_view is not None and hasattr(active_view, "refresh_view"):
            active_view.refresh_view(preserve_scroll=False)

    def eventFilter(self, watched: Any, event: QEvent) -> bool:  # noqa: N802
        if isinstance(watched, QLineEdit):
            et = event.type()
            if et == QEvent.Type.KeyPress:
                key = event.key()  # type: ignore[attr-defined]
                if self._omni_list.isVisible():
                    if key == Qt.Key.Key_Down:
                        cur = self._omni_list.currentRow()
                        self._omni_list.setCurrentRow((cur + 1) % max(1, self._omni_list.count()))
                        return True
                    if key == Qt.Key.Key_Up:
                        cur = self._omni_list.currentRow()
                        cnt = max(1, self._omni_list.count())
                        self._omni_list.setCurrentRow((cur - 1) % cnt)
                        return True
                    if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                        self._on_codex_omni_item_activated(self._omni_list.currentItem())
                        return True
                    if key == Qt.Key.Key_Escape:
                        self._omni_list.hide()
                        return True
                elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                    self._omni_timer.stop()
                    self._omni_list.hide()
                    q = watched.text().strip()
                    if q:
                        hits = search_codex_all(q, self._entries, lang=self._lang, limit=4)
                        if hits and hits[0].get("subview") != self._active_subview:
                            self._activate_codex_row(hits[0])
                            return True
                    self._flush_active_subview_filter()
                    return True
            elif et == QEvent.Type.FocusIn:
                if watched.text().strip():
                    self._schedule_codex_omnibox(watched)
            elif et == QEvent.Type.FocusOut:
                QTimer.singleShot(140, self._hide_omni_if_unfocused)
        return super().eventFilter(watched, event)

    def apply_saved_habits(self, settings: Any) -> None:
        self._habits_settings = settings
        saved = (getattr(settings, "last_subview_keys", None) or {}).get("resources", "")
        if saved in ("resources", "mods", "warframes", "weapons", "companions", "arcanes") and saved != self._active_subview:
            self._select_subview(saved)

    def _select_subview(self, key: str) -> None:
        self._omni_timer.stop()
        self._omni_list.hide()
        IconManager.instance().hide_preview()
        valid = {"resources": 0, "mods": 1, "warframes": 2, "weapons": 3, "companions": 4, "arcanes": 5}
        target = key if key in valid else "resources"
        self._active_subview = target
        if getattr(self, "_habits_settings", None) is not None:
            self._habits_settings.last_subview_keys["resources"] = target
            try:
                from src.settings_manager import update_ui_habit_fields

                update_ui_habit_fields(subview_pair=("resources", target))
            except Exception:
                pass
        self._btn_sub_resources.setChecked(target == "resources")
        self._btn_sub_mods.setChecked(target == "mods")
        self._btn_sub_warframes.setChecked(target == "warframes")
        self._btn_sub_weapons.setChecked(target == "weapons")
        self._btn_sub_companions.setChecked(target == "companions")
        self._btn_sub_arcanes.setChecked(target == "arcanes")
        if target != "resources":
            self._ensure_subview_loaded(target)
        self._sub_stack.setCurrentIndex(valid[target])
        self._sync_subnav_compact_mode()

    def _subnav_button_specs(self) -> Tuple[Tuple[str, QPushButton, str], ...]:
        return (
            ("resources", self._btn_sub_resources, "loot"),
            ("mods", self._btn_sub_mods, "mod"),
            ("warframes", self._btn_sub_warframes, "warframe"),
            ("weapons", self._btn_sub_weapons, "rifle"),
            ("companions", self._btn_sub_companions, "sentinel"),
            ("arcanes", self._btn_sub_arcanes, "arcane"),
        )

    def _sync_subnav_compact_mode(self) -> None:
        """Adapt 3x2 Codex subnav pills + Update button across wide / narrow / ultra-narrow widths without clipping."""
        if not hasattr(self, "_btn_sub_resources") or not hasattr(self, "_btn_hot_update"):
            return
        full_texts: Dict[str, str] = getattr(self, "_subnav_full_texts", {}) or {}
        short_texts: Dict[str, str] = getattr(self, "_subnav_short_texts", {}) or {}
        upd_text = str(getattr(self, "_hot_update_full_text", "") or _t(self._lang, "🔄 更新数据", "🔄 Update Data"))
        upd_state = str(getattr(self, "_hot_update_state", "idle") or "idle")

        fm = QFontMetrics(self._btn_sub_resources.font())
        min_btn_h = max(28, fm.height() + 12)
        specs = self._subnav_button_specs()
        for _k, btn, _ik in specs:
            btn.setMinimumHeight(min_btn_h)
        self._btn_hot_update.setMinimumHeight(min_btn_h)

        # Measure real 3-column grid width (max of top/bottom row per column) + right update button
        col_pairs = (("resources", "weapons"), ("mods", "companions"), ("warframes", "arcanes"))
        fm_u = QFontMetrics(self._btn_hot_update.font())
        upd_full_w = fm_u.horizontalAdvance(upd_text) + 28 + 8
        upd_icon_w = 34 + 8

        full_3col_w = 24 + sum(
            max(fm.horizontalAdvance(full_texts.get(a, "")), fm.horizontalAdvance(full_texts.get(b, ""))) + 24 + 6
            for a, b in col_pairs
        )
        short_3col_w = 24 + sum(
            max(fm.horizontalAdvance(short_texts.get(a, "")), fm.horizontalAdvance(short_texts.get(b, ""))) + 16 + 6
            for a, b in col_pairs
        )

        avail_w = self.width()
        use_upd_icon = bool(self.isVisible() and avail_w > 0 and avail_w < (full_3col_w + upd_full_w))
        upd_need = upd_icon_w if use_upd_icon else upd_full_w

        if self.isVisible() and avail_w > 0 and avail_w < (short_3col_w + upd_icon_w):
            nav_mode = "icon"
            use_upd_icon = True
        elif self.isVisible() and avail_w > 0 and avail_w < (full_3col_w + upd_need):
            nav_mode = "short"
        else:
            nav_mode = "full"

        self._subnav_compact = nav_mode == "icon"

        accent_hex = self._theme_colors.get("accent", "#FFD54F")
        text_hex = self._theme_colors.get("text", "#F0F4FC")
        bg_hex = self._theme_colors.get("bg", "#141824")
        is_brutal = is_paper_brutal_theme(self._theme_colors)
        sub_text = "#181818" if is_brutal else _blend_hex(text_hex, bg_hex, 0.15)
        active_tint = "#FFFFFF" if is_brutal else accent_hex
        theme_k = f"codex_{bg_hex}_{accent_hex}"
        mgr = IconManager.instance()

        if nav_mode == "icon":
            for key, btn, icon_key in specs:
                is_active = key == self._active_subview
                tint = active_tint if is_active else sub_text
                ico = mgr.get_tinted_qicon(icon_key, size=16, color_hex=tint, theme_key=theme_k, active=is_active)
                btn.setText("")
                btn.setIcon(ico)
                btn.setIconSize(QSize(16, 16))
                btn.setToolTip(full_texts.get(key, short_texts.get(key, "")))
                btn.setProperty("compactIcon", True)
                btn.setProperty("compactText", False)
                btn.style().unpolish(btn)
                btn.style().polish(btn)
        elif nav_mode == "short":
            for key, btn, _icon_key in specs:
                btn.setIcon(QIcon())
                btn.setText(short_texts.get(key, full_texts.get(key, "")))
                btn.setToolTip(full_texts.get(key, ""))
                btn.setProperty("compactIcon", False)
                btn.setProperty("compactText", True)
                btn.style().unpolish(btn)
                btn.style().polish(btn)
        else:
            for key, btn, _icon_key in specs:
                btn.setIcon(QIcon())
                btn.setText(full_texts.get(key, ""))
                btn.setToolTip(full_texts.get(key, ""))
                btn.setProperty("compactIcon", False)
                btn.setProperty("compactText", False)
                btn.style().unpolish(btn)
                btn.style().polish(btn)

        if use_upd_icon:
            u_col = (
                accent_hex
                if upd_state == "updating"
                else ("#4ADE80" if upd_state == "updated" else ("#F87171" if upd_state == "failed" else sub_text))
            )
            self._btn_hot_update.setText("")
            self._btn_hot_update.setIcon(
                _build_monochrome_update_icon(
                    u_col,
                    state=upd_state,
                    size=16,
                    angle_deg=float(getattr(self, "_hot_spin_angle", 0)),
                )
            )
            self._btn_hot_update.setIconSize(QSize(16, 16))
            self._btn_hot_update.setProperty("compactIcon", True)
            self._btn_hot_update.style().unpolish(self._btn_hot_update)
            self._btn_hot_update.style().polish(self._btn_hot_update)
            if upd_state == "updating":
                if not self._hot_spin_timer.isActive():
                    self._hot_spin_timer.start()
            elif self._hot_spin_timer.isActive():
                self._hot_spin_timer.stop()
        else:
            if self._hot_spin_timer.isActive():
                self._hot_spin_timer.stop()
            self._btn_hot_update.setIcon(QIcon())
            self._btn_hot_update.setText(upd_text)
            self._btn_hot_update.setProperty("compactIcon", False)
            self._btn_hot_update.style().unpolish(self._btn_hot_update)
            self._btn_hot_update.style().polish(self._btn_hot_update)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_subnav_compact_mode()

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        self._sync_subnav_compact_mode()

    def _update_subview_labels(self) -> None:
        res_cnt = len(self._entries)
        mod_cnt = self._mod_view.total_mod_count() if self._mod_view is not None else 0
        wf_cnt = self._warframe_view.total_gear_count() if self._warframe_view is not None else 0
        wp_cnt = self._weapon_view.total_gear_count() if self._weapon_view is not None else 0
        cp_cnt = self._companion_view.total_gear_count() if self._companion_view is not None else 0
        ac_cnt = self._arcane_view.total_gear_count() if self._arcane_view is not None else 0
        self._subnav_full_texts = {
            "resources": _t(self._lang, f"材料 ({res_cnt})", f"Resources ({res_cnt})"),
            "mods": _t(self._lang, f"Mod ({mod_cnt})", f"Mods ({mod_cnt})") if mod_cnt > 0 else _t(self._lang, "Mod", "Mods"),
            "warframes": _t(self._lang, f"战甲 ({wf_cnt})", f"Warframes ({wf_cnt})") if wf_cnt > 0 else _t(self._lang, "战甲", "Warframes"),
            "weapons": _t(self._lang, f"武器 ({wp_cnt})", f"Weapons ({wp_cnt})") if wp_cnt > 0 else _t(self._lang, "武器", "Weapons"),
            "companions": _t(self._lang, f"同伴 ({cp_cnt})", f"Companions ({cp_cnt})") if cp_cnt > 0 else _t(self._lang, "同伴", "Companions"),
            "arcanes": _t(self._lang, f"赋能 ({ac_cnt})", f"Arcanes ({ac_cnt})") if ac_cnt > 0 else _t(self._lang, "赋能", "Arcanes"),
        }
        self._subnav_short_texts = {
            "resources": _t(self._lang, "材料", "Res."),
            "mods": _t(self._lang, "Mod", "Mods"),
            "warframes": _t(self._lang, "战甲", "Frames"),
            "weapons": _t(self._lang, "武器", "Weapons"),
            "companions": _t(self._lang, "同伴", "Comp."),
            "arcanes": _t(self._lang, "赋能", "Arcanes"),
        }
        self._sync_subnav_compact_mode()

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
            card = ResourceAccordionCard(
                entry,
                lang=self._lang,
                theme_colors=self._theme_colors,
                parent=self._list_container,
            )
            card.wiki_clicked.connect(self.open_url_requested.emit)
            card.copy_text_requested.connect(self._copy_with_feedback)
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

    def set_filters_expanded(self, expanded: bool) -> None:
        exp = bool(expanded)
        self._filters_expanded = exp
        if hasattr(self, "_subview_drawer"):
            self._subview_drawer.setVisible(exp)
        if hasattr(self, "_filter_drawer"):
            self._filter_drawer.setVisible(exp)
        self._update_filter_toggle_btn()
        for view in (self._mod_view, self._warframe_view, self._weapon_view, self._companion_view, self._arcane_view):
            if view is not None and hasattr(view, "set_filter_drawer_expanded"):
                view.set_filter_drawer_expanded(exp)

    def _update_filter_toggle_btn(self) -> None:
        if not hasattr(self, "_btn_toggle_filters"):
            return
        active = bool(self._selected_category)
        if self._filters_expanded:
            txt = "收起 ▴" if self._lang in ("zh_CN", "zh_TW") else "Hide ▴"
        elif active:
            txt = "筛选 • ▾" if self._lang in ("zh_CN", "zh_TW") else "Filters • ▾"
        else:
            txt = "筛选 ▾" if self._lang in ("zh_CN", "zh_TW") else "Filters ▾"
        self._btn_toggle_filters.setText(txt)
        self._btn_toggle_filters.blockSignals(True)
        self._btn_toggle_filters.setChecked(self._filters_expanded)
        self._btn_toggle_filters.blockSignals(False)
        if not self._filters_expanded and active:
            accent = self._theme_colors.get("accent", "#D62828")
            self._btn_toggle_filters.setStyleSheet(f"border-color: {accent}; color: {accent}; font-weight: bold;")
        else:
            self._btn_toggle_filters.setStyleSheet("")

    def _select_category(self, category_key: str) -> None:
        self._selected_category = str(category_key or "")
        for key, btn in self._category_buttons.items():
            btn.setChecked(key == self._selected_category)
        self._update_filter_toggle_btn()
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
            self._btn_empty_clear.setText(_t(self._lang, "✕ 清空筛选", "✕ Clear Filters"))
            self._btn_empty_clear.setVisible(
                (not has_results) and (bool(query.strip()) or self._selected_category != "all")
            )
            self._rebuild_cross_matches(query.strip() if not has_results else "")
        finally:
            self._list_container.setUpdatesEnabled(True)

        total = len(self._entries)
        shown = len(matched)
        if _is_zh(self._lang):
            self._lbl_count.setText(f"{shown}/{total} 项" if shown != total else f"共 {total} 项")
        else:
            self._lbl_count.setText(f"{shown}/{total}" if shown != total else f"{total} items")
        self._last_count_text = self._lbl_count.text()

    def _copy_with_feedback(self, text: str) -> None:
        val = str(text or "").strip()
        if not val:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(val)
        self._lbl_count.setText(_t(self._lang, f"✓ 已复制：{val}", f"✓ Copied: {val}"))
        if not hasattr(self, "_copy_count_timer"):
            self._copy_count_timer = QTimer(self)
            self._copy_count_timer.setSingleShot(True)
            self._copy_count_timer.timeout.connect(self._restore_count_text)
        self._copy_count_timer.start(1600)

    def _restore_count_text(self) -> None:
        if hasattr(self, "_last_count_text"):
            self._lbl_count.setText(self._last_count_text)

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

    def _rebuild_cross_matches(self, query: str) -> None:
        while self._cross_match_lay.count():
            it = self._cross_match_lay.takeAt(0)
            w = it.widget() if it is not None else None
            if w is not None:
                w.hide()
                w.deleteLater()
        if not query:
            self._cross_match_box.setVisible(False)
            return
        hits = [
            r for r in search_codex_all(query, self._entries, lang=self._lang, limit=8)
            if r.get("subview") != "resources"
        ]
        if not hits:
            self._cross_match_box.setVisible(False)
            return
        hdr = QLabel(
            _t(
                self._lang,
                f"在其他图鉴分类中找到 {len(hits)} 项匹配（点击跳转）：",
                f"Found {len(hits)} match(es) in other Codex tabs (click to open):",
            ),
            self._cross_match_box,
        )
        hdr.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hdr.setObjectName("ResourceEmptyLabel")
        self._cross_match_lay.addWidget(hdr)
        for row in hits[:6]:
            sub_txt = f"  ({row['subtitle']})" if row.get("subtitle") else ""
            btn = QPushButton(f"[{row['badge']}]  {row['title']}{sub_txt}  →", self._cross_match_box)
            btn.setObjectName("ResourceClearBtn")
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, r=dict(row): self._activate_codex_row(r))
            self._cross_match_lay.addWidget(btn)
        self._cross_match_box.setVisible(True)

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        self._omni_timer.stop()
        self._omni_list.hide()
        IconManager.instance().hide_preview()
        super().hideEvent(event)

    def shutdown(self) -> None:
        self._omni_timer.stop()
        self._omni_list.hide()
        if self._hot_update_reset_timer.isActive():
            self._hot_update_reset_timer.stop()
        if self._hot_spin_timer.isActive():
            self._hot_spin_timer.stop()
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
        if self._companion_view is not None:
            self._companion_view.shutdown()
        if self._arcane_view is not None:
            self._arcane_view.shutdown()

    def _on_hot_spin_tick(self) -> None:
        if not hasattr(self, "_btn_hot_update"):
            self._hot_spin_timer.stop()
            return
        upd_state = str(getattr(self, "_hot_update_state", "idle") or "idle")
        if upd_state != "updating" or not getattr(self, "_subnav_compact", False):
            self._hot_spin_timer.stop()
            return
        self._hot_spin_angle = (int(getattr(self, "_hot_spin_angle", 0)) + 30) % 360
        accent_hex = self._theme_colors.get("accent", "#FFD54F")
        self._btn_hot_update.setIcon(
            _build_monochrome_update_icon(accent_hex, state="updating", size=16, angle_deg=float(self._hot_spin_angle))
        )

    def _on_hot_update_clicked(self) -> None:
        self._hot_update_reset_timer.stop()
        self._btn_hot_update.setEnabled(False)
        self._btn_hot_update.setToolTip(_t(self._lang, "正在更新图鉴数据...", "Updating Codex data..."))
        self._set_hot_update_visual(_t(self._lang, "⏳ 更新中...", "⏳ Updating..."), "updating")
        self._hot_mgr.start_hot_update(["market", "mods", "gear"])

    def _set_hot_update_visual(self, text: str, state: str) -> None:
        self._hot_update_full_text = text
        self._hot_update_state = state
        self._sync_subnav_compact_mode()

    def _on_hot_update_state_changed(self, running: bool, _modules: list) -> None:
        if not hasattr(self, "_btn_hot_update"):
            return
        if running:
            self._hot_update_reset_timer.stop()
            self._btn_hot_update.setEnabled(False)
            self._set_hot_update_visual(_t(self._lang, "⏳ 更新中...", "⏳ Updating..."), "updating")
        else:
            self._btn_hot_update.setEnabled(True)
            if not self._hot_update_reset_timer.isActive():
                self._set_hot_update_visual(_t(self._lang, "🔄 更新数据", "🔄 Update Data"), "idle")
            self._refresh_hot_update_tooltip()

    def _on_hot_update_finished(self, res: dict) -> None:
        if not hasattr(self, "_btn_hot_update"):
            return
        status = str(res.get("status") or "")
        self._btn_hot_update.setEnabled(True)
        self._refresh_hot_update_tooltip()
        if status in ("ok", "partial"):
            self._set_hot_update_visual(_t(self._lang, "✓ 已更新", "✓ Updated"), "updated")
            self._hot_update_reset_timer.start(2500)
        elif status == "failed":
            self._set_hot_update_visual(_t(self._lang, "⚠ 更新失败", "⚠ Failed"), "failed")
            self._hot_update_reset_timer.start(3000)
        else:
            self._set_hot_update_visual(_t(self._lang, "🔄 更新数据", "🔄 Update Data"), "idle")

    def _on_data_hot_reloaded(self, updated_modules: list) -> None:
        mods_set = {str(m).lower() for m in (updated_modules or [])}
        if "static_catalogs" in mods_set:
            self._entries = load_resources_wiki(self._data_path)
            self._rebuild_cards()
        if "mods" in mods_set or "market" in mods_set or "static_catalogs" in mods_set:
            if self._mod_view is not None:
                self._mod_view.on_hot_reloaded()
        if "gear" in mods_set or "market" in mods_set or "static_catalogs" in mods_set:
            if self._warframe_view is not None:
                self._warframe_view.on_hot_reloaded()
            if self._weapon_view is not None:
                self._weapon_view.on_hot_reloaded()
            if self._companion_view is not None:
                self._companion_view.on_hot_reloaded()
            if self._arcane_view is not None:
                self._arcane_view.on_hot_reloaded()
        if mods_set & {"mods", "gear", "market", "static_catalogs"}:
            self._update_subview_labels()
        self._refresh_hot_update_tooltip()

    def _reset_hot_update_btn(self) -> None:
        if not hasattr(self, "_btn_hot_update"):
            return
        if self._hot_mgr.is_updating():
            self._btn_hot_update.setEnabled(False)
            self._set_hot_update_visual(_t(self._lang, "⏳ 更新中...", "⏳ Updating..."), "updating")
        else:
            self._btn_hot_update.setEnabled(True)
            self._set_hot_update_visual(_t(self._lang, "🔄 更新数据", "🔄 Update Data"), "idle")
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

    def get_active_search_input(self) -> Optional[QLineEdit]:
        cur = self._sub_stack.currentWidget() if hasattr(self, "_sub_stack") else None
        if cur is self._resource_page or cur is None:
            return getattr(self, "_inp_search", None)
        return getattr(cur, "_inp_search", None) or getattr(self, "_inp_search", None)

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
        if self._companion_view is not None:
            self._companion_view.set_language(self._lang)
        if self._arcane_view is not None:
            self._arcane_view.set_language(self._lang)
        self._apply_filter()

    def set_font_size(self, font_px: int) -> None:
        self._font_px = clamp_overlay_font_size(font_px)
        if self._mod_view is not None:
            self._mod_view.set_font_size(self._font_px)
        if self._warframe_view is not None:
            self._warframe_view.set_font_size(self._font_px)
        if self._weapon_view is not None:
            self._weapon_view.set_font_size(self._font_px)
        if self._companion_view is not None:
            self._companion_view.set_font_size(self._font_px)
        if self._arcane_view is not None:
            self._arcane_view.set_font_size(self._font_px)
        self._apply_theme()

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        if isinstance(colors, dict) and colors:
            from src.icon_manager import ClickableTextIcon

            self._theme_colors = dict(colors)
            for card in getattr(self, "_card_order", ()):
                card._theme_colors = dict(self._theme_colors)
                card.set_language(self._lang)
                for ic in card.findChildren(ClickableTextIcon):
                    ic.set_theme_colors(self._theme_colors)
            if self._mod_view is not None:
                self._mod_view.set_theme_colors(self._theme_colors)
            if self._warframe_view is not None:
                self._warframe_view.set_theme_colors(self._theme_colors)
            if self._weapon_view is not None:
                self._weapon_view.set_theme_colors(self._theme_colors)
            if self._companion_view is not None:
                self._companion_view.set_theme_colors(self._theme_colors)
            if self._arcane_view is not None:
                self._arcane_view.set_theme_colors(self._theme_colors)
            self._apply_theme()

    def _retranslate(self) -> None:
        self._update_subview_labels()
        self._update_filter_toggle_btn()
        self._reset_hot_update_btn()
        self._inp_search.setPlaceholderText(
            _t(
                self._lang,
                "全图鉴搜索联想（材料 / Mod / 战甲 / 武器 / 同伴 / 赋能，如：氩结晶、充沛、铁甲狐帕菲拉）...",
                "Search all Codex (Resources / Mods / Warframes / Weapons / Companions / Arcanes)...",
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

        c_bg = QColor(bg_hex)
        is_light = (0.299 * c_bg.red() + 0.587 * c_bg.green() + 0.114 * c_bg.blue()) / 255.0 >= 0.55
        is_brutal = is_paper_brutal_theme(self._theme_colors)
        elev = "#000000" if is_light else "#FFFFFF"
        card_bg = "#FFFFFF" if is_brutal else _blend_hex(bg_hex, elev, 0.045 if is_light else 0.075)
        card_hover = "#FBF8F3" if is_brutal else _blend_hex(bg_hex, elev, 0.075 if is_light else 0.115)
        card_pressed = "#EDE6DA" if is_brutal else _blend_hex(bg_hex, elev, 0.025 if is_light else 0.03)
        detail_bg = "#F7F3EC" if is_brutal else _blend_hex(bg_hex, "#000000" if not is_light else "#000000", 0.04 if is_light else 0.14)
        method_bg = "#FFFFFF" if is_brutal else _blend_hex(bg_hex, elev, 0.025 if is_light else 0.035)
        input_bg = "#FFFFFF" if is_brutal else _blend_hex(bg_hex, "#FFFFFF" if is_light else "#000000", 0.35 if is_light else 0.22)
        card_border = "#181818" if is_brutal else ("rgba(0, 0, 0, 0.12)" if is_light else "rgba(255, 255, 255, 0.14)")
        subtle_border = "rgba(24, 24, 24, 0.25)" if is_brutal else ("rgba(0, 0, 0, 0.10)" if is_light else "rgba(255, 255, 255, 0.10)")
        hover_border = accent_hex if is_brutal else _rgba_str(accent_hex, 0.65)
        muted_text = "rgba(24, 24, 24, 0.58)" if is_brutal else _rgba_str(text_hex, 0.58)
        sub_text = "#181818" if is_brutal else _blend_hex(text_hex, bg_hex, 0.18)
        disabled_fg = _rgba_str(text_hex, 0.38)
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
        brutal_sub_css = (
            "border: 2px solid #181818; border-right: 4px solid #181818; "
            "border-bottom: 4px solid #181818; border-radius: 2px;"
            if is_brutal
            else f"border: 1px solid {card_border}; border-radius: 10px;"
        )
        chip_rad = "2px" if is_brutal else "10px"
        badge_rad = "2px" if is_brutal else "10px"
        sub_chk_bg = accent_hex if is_brutal else _rgba_str(accent_hex, 0.16)
        sub_chk_fg = "#FFFFFF" if is_brutal else accent_hex
        sub_chk_bd = "#181818" if is_brutal else hover_border

        base_px = scale_ui_font_px(13, self._font_px)
        sm_px = scale_ui_font_px(12, self._font_px)
        xs_px = scale_ui_font_px(11, self._font_px)

        self.setStyleSheet(
            f"""
            QPushButton#CodexSubviewBtn {{
                background: {card_bg};
                color: {sub_text};
                {brutal_sub_css}
                padding: 5px 10px;
                font-size: {sm_px}px;
                font-weight: 600;
            }}
            QPushButton#CodexSubviewBtn[compactText="true"] {{
                padding: 4px 6px;
            }}
            QPushButton#CodexSubviewBtn[compactIcon="true"] {{
                padding: 4px 6px;
                min-width: 30px;
            }}
            QPushButton#ResourceClearBtn[compactIcon="true"] {{
                padding: 4px 8px;
                min-width: 30px;
            }}
            QPushButton#CodexSubviewBtn:hover {{
                background: {card_hover};
                border-color: {"#181818" if is_brutal else hover_border};
                color: {accent_hex if is_brutal else text_hex};
            }}
            QPushButton#CodexSubviewBtn:pressed {{
                background: {card_pressed};
                border-color: {accent_hex};
            }}
            QPushButton#CodexSubviewBtn:checked {{
                background: {sub_chk_bg};
                color: {sub_chk_fg};
                border-color: {sub_chk_bd};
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
                {brutal_card_css}
            }}
            QLineEdit#ResourceSearchInput {{
                background: {input_bg};
                color: {text_hex};
                border: {"2px solid #181818" if is_brutal else f"1px solid {card_border}"};
                border-radius: {"2px" if is_brutal else "6px"};
                padding: 6px 10px;
                font-size: {base_px}px;
            }}
            QLineEdit#ResourceSearchInput:focus {{
                border: {"2px solid " + accent_hex if is_brutal else "1px solid " + hover_border};
            }}
            QPushButton#ResourceClearBtn {{
                background: {"#FFFFFF" if is_brutal else card_hover};
                color: {text_hex};
                {brutal_btn_css}
                padding: 5px 12px;
                font-size: {sm_px}px;
                font-weight: 600;
            }}
            QPushButton#ResourceClearBtn:hover {{
                border: 1px solid {hover_border};
                color: {accent_hex};
            }}
            QPushButton#ResourceClearBtn:pressed {{
                background: {card_pressed};
                border-color: {accent_hex};
            }}
            QPushButton#ResourceClearBtn:disabled {{
                color: {disabled_fg};
                border-color: {subtle_border};
            }}
            QLabel#ResourceCountLabel {{
                background: transparent;
                border: none;
                color: {muted_text};
                font-size: {sm_px}px;
                min-width: 58px;
            }}
            QPushButton#ResourceCatChip {{
                background: {input_bg};
                color: {sub_text};
                border: 1px solid {card_border};
                border-radius: {chip_rad};
                padding: 4px 8px;
                font-size: {xs_px}px;
                font-weight: 500;
            }}
            QPushButton#ResourceCatChip:hover {{
                background: {card_hover};
                border: 1px solid {hover_border};
                color: {text_hex};
            }}
            QPushButton#ResourceCatChip:pressed {{
                background: {card_pressed};
            }}
            QPushButton#ResourceCatChip:checked {{
                background: {accent_hex};
                color: {accent_fg};
                border: 1px solid {"#181818" if is_brutal else accent_hex};
                font-weight: 700;
            }}
            QFrame#ResourceCard {{
                background: {card_bg};
                {brutal_card_css}
            }}
            QFrame#ResourceCard:hover {{
                border-color: {"#181818" if is_brutal else hover_border};
            }}
            QFrame#ResourceCardHeader {{
                background: transparent;
                border-radius: {"2px" if is_brutal else "8px"};
            }}
            QFrame#ResourceCardHeader:hover {{
                background: {card_hover};
            }}
            QLabel#ResourceArrow {{
                background: transparent;
                border: none;
                color: {accent_hex};
                font-size: {xs_px}px;
                font-weight: 700;
            }}
            QLabel#ResourceNameZh {{
                background: transparent;
                border: none;
                color: {text_hex};
                font-size: {base_px}px;
                font-weight: 700;
            }}
            QLabel#ResourceNameEn {{
                background: transparent;
                border: none;
                color: {muted_text};
                font-size: {sm_px}px;
            }}
            QLabel#ResourceCatBadge {{
                font-size: {xs_px}px;
                border-radius: {badge_rad};
            }}
            QPushButton#ResourceWikiBtn {{
                background: {_rgba_str(accent_hex, 0.14)};
                color: {accent_hex};
                border: 1px solid {_rgba_str(accent_hex, 0.42)};
                border-radius: 6px;
                padding: 3px 10px;
                font-size: {xs_px}px;
                font-weight: 600;
            }}
            QPushButton#ResourceWikiBtn:hover {{
                background: {accent_hex};
                color: {accent_fg};
            }}
            QPushButton#ResourceWikiBtn:pressed {{
                background: {_rgba_str(accent_hex, 0.78)};
            }}
            QFrame#ResourceDetailBox {{
                background: {detail_bg};
                border-top: 1px solid {subtle_border};
                border-bottom-left-radius: 8px;
                border-bottom-right-radius: 8px;
            }}
            QFrame#ResourceMethodCard {{
                background: {method_bg};
                border: 1px solid {subtle_border};
                border-radius: 8px;
            }}
            QLabel#ResourceRankBadge {{
                font-size: {xs_px}px;
            }}
            QLabel#ResourceMethodTitle {{
                background: transparent;
                border: none;
                color: {text_hex};
                font-size: {sm_px}px;
                font-weight: 700;
            }}
            QLabel#ResourceMethodLoc {{
                background: transparent;
                border: none;
                color: {accent_hex};
                font-size: {xs_px}px;
                font-weight: 500;
            }}
            QLabel#ResourceMethodTips {{
                background: transparent;
                border: none;
                color: {muted_text};
                font-size: {xs_px}px;
            }}
            QLabel#ResourceEmptyLabel {{
                background: transparent;
                border: none;
                color: {muted_text};
                font-size: {base_px}px;
                padding: 24px;
            }}
            """
        )
        self._omni_list.setStyleSheet(
            f"""
            QListWidget#CodexOmniPopup {{
                background: {card_bg};
                color: {text_hex};
                border: 1px solid {hover_border};
                border-radius: 8px;
                padding: 4px;
                font-size: {sm_px}px;
            }}
            QListWidget#CodexOmniPopup::item {{
                padding: 5px 8px;
                border-radius: 6px;
            }}
            QListWidget#CodexOmniPopup::item:selected,
            QListWidget#CodexOmniPopup::item:hover {{
                background: {_rgba_str(accent_hex, 0.20)};
                color: {text_hex};
            }}
            """
        )
        self._sync_subnav_compact_mode()
