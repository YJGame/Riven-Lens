"""Mod Acquisition Subview (`Mod 获取`) for the upgraded `📖 资料图鉴` tab.

Design:
  - Reuses `ModDropRepository` (`src/mod_drop_data.py`), `IconManager` (clickable 20x20
    Mod Wiki Text Icon -> `ItemImagePreviewPopup`), and `WishlistStore` (`♡` in-place sync).
  - Debounced (150ms) CN/EN fuzzy search + 7 source category filter chips + paged rendering
    (50 items per page with "Load More") for smooth performance across 1,500+ Mods.
  - Strict PyQt6 anti-white-window hygiene: explicit parents, `w.hide(); w.setParent(None);
    w.deleteLater()`, `setUpdatesEnabled(False)` around rebuilds, `NoFocus` on buttons,
    and `IconManager.instance().hide_preview()` on `hideEvent`.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QMouseEvent
from PyQt6.QtWidgets import (
    QApplication,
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

from src.icon_manager import IconManager, get_polarity_default_color
from src.mod_drop_data import (
    MOD_GROUP_META,
    MOD_GROUP_ORDER,
    ModDropRepository,
    ModRecord,
    dedup_rotation_label,
    fetch_mod_wiki_summary,
)
from src.ocr_worker import QThreadRetainer
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    clamp_overlay_font_size,
    is_paper_brutal_theme,
    resolve_theme_colors,
    scale_ui_font_px,
)
from src.wishlist_store import WishlistStore

MOD_PAGE_SIZE = 50

# (filter_key, zh_label, en_label, accent_hex)
MOD_SOURCE_FILTERS: Tuple[Tuple[str, str, str, str], ...] = (
    ("all", "全部", "All", "#94A3B8"),
    ("baro", "奸商 (Baro)", "Baro", "#F5C542"),
    ("arbitration", "仲裁", "Arbitration", "#38BDF8"),
    ("vault", "龙钥宝库", "Orokin Vault", "#C084FC"),
    ("nightmare", "噩梦", "Nightmare", "#FB7185"),
    ("bounty_syndicate", "赏金", "Bounty", "#34D399"),
    ("mission_enemy", "星图 / 敌人掉落", "Mission / Enemy", "#60A5FA"),
)

_BOUNTY_SYNDICATE_KWS = (
    "bounty",
    "syndicate",
    "赏金",
    "声望",
    "集团",
    "cetus",
    "fortuna",
    "necralisk",
    "zariman",
    "sanctum",
    "höllvania",
    "hollvania",
    "the hex",
    "duviri",
    "simaris",
    "conclave",
    "quills",
    "vox solaris",
    "ventkids",
    "entrati",
    "ostron",
    "solaris",
    "cavia",
    "希图斯",
    "福尔图娜",
    "扎里曼",
    "解剖圣所",
    "霍瓦尼亚",
    "双衍王境",
    "魔胎之境",
    "中枢西马里斯",
    "中枢西玛里斯",
    "钢铁防线",
    "中枢苏达",
    "佩兰数列",
    "血色面纱",
    "新世间",
    "卡尔驻军",
    "奇珀",
    "火卫二 · 儿子",
    "火卫二 · 殁世械灵",
    "steel meridian",
    "cephalon suda",
    "perrin sequence",
    "red veil",
    "new loka",
    "kahl",
    "chipper",
    "deimos · son",
    "acrithis",
    "little duck",
    "nightwave",
    "午夜电波",
    "tau",
    "佩里塔",
)

_BOSS_DROP_KWS = (
    "eidolon",
    "夜灵",
    "ropalolyst",
    "蝠力使",
    "assassination",
    "刺杀",
    "kuva lich",
    "赤毒玄骸",
    "sister of parvos",
    "帕尔沃斯的姐妹",
    "profit-taker",
    "exploiter",
    "archon hunt",
    "执刑官猎杀",
)

_MOD_TYPE_LABELS: Dict[str, Tuple[str, str]] = {
    "primary mod": ("主要武器", "Primary"),
    "primary": ("主要武器", "Primary"),
    "rifle mod": ("步枪", "Rifle"),
    "rifle": ("步枪", "Rifle"),
    "shotgun mod": ("霰弹枪", "Shotgun"),
    "shotgun": ("霰弹枪", "Shotgun"),
    "sniper mod": ("狙击枪", "Sniper"),
    "sniper": ("狙击枪", "Sniper"),
    "bow mod": ("弓箭", "Bow"),
    "bow": ("弓箭", "Bow"),
    "secondary mod": ("次要武器", "Secondary"),
    "secondary": ("次要武器", "Secondary"),
    "pistol mod": ("次要武器", "Secondary"),
    "pistol": ("次要武器", "Secondary"),
    "melee mod": ("近战武器", "Melee"),
    "melee": ("近战武器", "Melee"),
    "stance mod": ("近战架势", "Melee Stance"),
    "stance": ("近战架势", "Melee Stance"),
    "posture mod": ("野兽架势", "Beast Posture"),
    "posture": ("野兽架势", "Beast Posture"),
    "warframe mod": ("战甲", "Warframe"),
    "warframe": ("战甲", "Warframe"),
    "companion mod": ("同伴", "Companion"),
    "companion": ("同伴", "Companion"),
    "sentinel": ("同伴", "Companion"),
    "sentinel mod": ("同伴", "Companion"),
    "beast": ("同伴", "Companion"),
    "beast mod": ("同伴", "Companion"),
    "archwing mod": ("曲翼", "Archwing"),
    "archwing": ("曲翼", "Archwing"),
    "arch-gun mod": ("曲翼枪械", "Archgun"),
    "archgun mod": ("曲翼枪械", "Archgun"),
    "archgun": ("曲翼枪械", "Archgun"),
    "arch-melee mod": ("曲翼近战", "Archmelee"),
    "archmelee mod": ("曲翼近战", "Archmelee"),
    "archmelee": ("曲翼近战", "Archmelee"),
    "necramech mod": ("殁世机甲", "Necramech"),
    "necramech": ("殁世机甲", "Necramech"),
    "parazon mod": ("灭骸之刃", "Parazon"),
    "parazon": ("灭骸之刃", "Parazon"),
    "plexus mod": ("航道星舰", "Railjack Plexus"),
    "plexus": ("航道星舰", "Railjack Plexus"),
    "railjack battle mod": ("航道星舰 · 战斗", "Railjack Battle"),
    "railjack battle": ("航道星舰 · 战斗", "Railjack Battle"),
    "transmute core": ("转换核心", "Transmute Core"),
    "k-drive mod": ("K式悬浮板", "K-Drive"),
    "k-drive": ("K式悬浮板", "K-Drive"),
    "tektolyst artifact mod": ("特克托利斯特遗物", "Tektolyst Artifact"),
    "mod": ("通用", "General"),
}


def format_mod_type_label(mod_type: str, lang: str = "zh_CN") -> str:
    """Map raw Mod equipment type (`Secondary Mod`, `Primary Mod`, etc.) to concise ZH/EN label."""
    raw = str(mod_type or "").strip()
    if not raw:
        return ""
    hit = _MOD_TYPE_LABELS.get(raw.lower())
    if hit:
        return _t(lang, hit[0], hit[1])
    low = raw.lower()
    if "shotgun" in low:
        return _t(lang, "霰弹枪", "Shotgun")
    if "sniper" in low:
        return _t(lang, "狙击枪", "Sniper")
    if "bow" in low:
        return _t(lang, "弓箭", "Bow")
    if "rifle" in low or "primary" in low:
        return _t(lang, "主要武器", "Primary")
    if "pistol" in low or "secondary" in low:
        return _t(lang, "次要武器", "Secondary")
    if "arch-gun" in low or "archgun" in low:
        return _t(lang, "曲翼枪械", "Archgun")
    if "arch-melee" in low or "archmelee" in low:
        return _t(lang, "曲翼近战", "Archmelee")
    if "archwing" in low:
        return _t(lang, "曲翼", "Archwing")
    if "stance" in low:
        return _t(lang, "近战架势", "Melee Stance")
    if "melee" in low:
        return _t(lang, "近战武器", "Melee")
    if "warframe" in low:
        return _t(lang, "战甲", "Warframe")
    if "companion" in low or "sentinel" in low or "beast" in low:
        return _t(lang, "同伴", "Companion")
    return raw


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


def classify_mod_source_tags(rec: ModRecord) -> Set[str]:
    """Return all matching source filter keys for a `ModRecord`."""
    tags: Set[str] = set()
    if rec.baro_candidate:
        tags.add("baro")

    for s in rec.sources:
        hay = f"{s.location_en} {s.location_zh} {s.note_en} {s.note_zh}".lower()
        is_baro_src = "baro" in hay or "虚空商人" in hay or "void trader" in hay
        is_arb_src = "arbitration" in hay or "仲裁" in hay
        if is_baro_src:
            tags.add("baro")
        if is_arb_src:
            tags.add("arbitration")
        if "orokin vault" in hay or "derelict vault" in hay or "龙钥" in hay or "奥罗金宝库" in hay or "4k" in hay:
            tags.add("vault")
        if "nightmare" in hay or "噩梦" in hay:
            tags.add("nightmare")
        if any(kw in hay for kw in _BOUNTY_SYNDICATE_KWS) or (
            ("arbiters of hexis" in hay or "均衡仲裁者" in hay) and not is_arb_src
        ):
            tags.add("bounty_syndicate")
        if any(kw in hay for kw in _BOSS_DROP_KWS):
            tags.add("boss")
        if s.group == "shop" and not is_baro_src and not is_arb_src:
            tags.add("bounty_syndicate")
        if s.group in ("mission", "enemy"):
            tags.add("mission_enemy")
    return tags


def primary_mod_source_badge(rec: ModRecord, lang: str = "zh_CN") -> Tuple[str, str]:
    """Pick a concise primary source badge `(label, color_hex)` for the collapsed Mod row.

    Never falls back to `rec.mod_type` (equipment category belongs in the expanded detail header).
    """
    tags = classify_mod_source_tags(rec)
    priority: Tuple[Tuple[str, str, str, str], ...] = (
        ("baro", "奸商", "Baro", "#F5C542"),
        ("arbitration", "仲裁", "Arbitration", "#38BDF8"),
        ("vault", "龙钥宝库", "Orokin Vault", "#C084FC"),
        ("nightmare", "噩梦", "Nightmare", "#FB7185"),
        ("boss", "Boss 掉落", "Boss Drop", "#F97316"),
        ("bounty_syndicate", "赏金", "Bounty", "#34D399"),
        ("mission_enemy", "星图/敌人", "Mission/Enemy", "#60A5FA"),
    )
    for key, zh, en, color in priority:
        if key in tags:
            return (_t(lang, zh, en), color)
    if rec.sources:
        hay_all = " ".join(
            f"{s.location_zh} {s.location_en} {s.note_zh} {s.note_en}"
            for s in rec.sources
        ).lower()
        if any(kw in hay_all for kw in ("晋升大厅", "挑战密室", "halls of ascension", "lua drift", "drift")):
            return (_t(lang, "月球密室", "Lua Drift"), "#A78BFA")
        if any(kw in hay_all for kw in ("热美亚", "thermia", "裂缝活动")):
            return (_t(lang, "活动/裂缝", "Event/Fractures"), "#F59E0B")
        if any(kw in hay_all for kw in ("自动附赠", "制造", "孵化", "incubat", "crafting", "built")):
            return (_t(lang, "随制造/孵化附赠", "Craft/Incubate"), "#2DD4BF")
        return (_t(lang, "星图/特殊", "Star Chart/Special"), "#60A5FA")
    return (_t(lang, "未知来源", "Unknown Source"), "#94A3B8")


def _tokenize_mod_query(query: str) -> List[str]:
    """Split search query into lowercase tokens, treating half/full-width parens as separators."""
    norm = str(query or "").strip().lower()
    for ch in ("(", ")", "（", "）", "[", "]", "【", "】"):
        norm = norm.replace(ch, " ")
    return [tok for tok in norm.split() if tok]


def filter_mods_for_wiki(
    records: Sequence[ModRecord],
    *,
    query: str = "",
    source_filter: str = "all",
    baro_live_checker: Optional[Callable[[ModRecord], bool]] = None,
) -> List[ModRecord]:
    """Filter and rank `ModRecord` list by source chip and CN/EN fuzzy query."""
    sf = str(source_filter or "all").strip().lower()
    q = str(query or "").strip().lower()
    tokens = _tokenize_mod_query(q)

    scored: List[Tuple[int, int, int, str, ModRecord]] = []
    for rec in records:
        if sf and sf != "all":
            if sf not in classify_mod_source_tags(rec):
                continue
        live = bool(baro_live_checker(rec)) if baro_live_checker is not None else False
        en_l = rec.name_en.lower()
        zh_l = rec.name_zh.lower()
        if tokens:
            hay = f"{zh_l} {en_l} {rec.slug.lower()} {rec.mod_type.lower()}"
            if not all(tok in hay for tok in tokens):
                continue
            if en_l == q or zh_l == q:
                m_rank = 0
            elif en_l.startswith(q) or zh_l.startswith(q):
                m_rank = 1
            elif q in en_l or q in zh_l:
                m_rank = 2
            else:
                m_rank = 3
        else:
            m_rank = 0

        # Prioritize Baro live, then mods with known sources
        live_rank = 0 if live else 1
        src_rank = 0 if rec.sources else 1
        scored.append((m_rank, live_rank, src_rank, en_l, rec))

    scored.sort(key=lambda x: (x[0], x[1], x[2], x[3]))
    return [x[4] for x in scored]


class _ModWikiSyncWorker(QThread):
    """Background worker to sync `data/mod_drops_cache.json` without blocking UI."""

    finished_ok = pyqtSignal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)

    def run(self) -> None:
        try:
            recs = ModDropRepository.instance().refresh_from_network()
            self.finished_ok.emit(len(recs))
        except Exception:
            self.finished_ok.emit(0)


class _ModWikiSummaryWorker(QThread):
    """On-demand background worker fetching a concise Wiki extract for Mods lacking drop tables."""

    summary_ready = pyqtSignal(str)

    def __init__(self, wiki_title: str, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._wiki_title = str(wiki_title or "").strip()

    def run(self) -> None:
        text = fetch_mod_wiki_summary(self._wiki_title, timeout=6) or ""
        self.summary_ready.emit(text)


class _ClickableModHeader(QFrame):
    """Header row that toggles expansion on left-click."""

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


class ModAccordionCard(QFrame):
    """Collapsible Mod acquisition card matching `ResourceAccordionCard` aesthetics."""

    open_market_requested = pyqtSignal(str)
    open_url_requested = pyqtSignal(str)
    expanded_changed = pyqtSignal(str, bool)
    copy_text_requested = pyqtSignal(str)

    def __init__(
        self,
        record: ModRecord,
        *,
        store: WishlistStore,
        retainer: Optional[QThreadRetainer] = None,
        baro_live: bool = False,
        lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.record = record
        self._store = store
        self._baro_live = bool(baro_live)
        self._lang = str(lang or "zh_CN")
        self._theme_colors = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._font_px = clamp_overlay_font_size(font_px)
        self._expanded = False
        self._details_built = False
        self._wiki_worker: Optional[_ModWikiSummaryWorker] = None
        self._wiki_retainer = retainer if retainer is not None else QThreadRetainer()
        self._lbl_wiki_fallback: Optional[QLabel] = None

        self.setObjectName("ResourceCard")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Header row
        self._header = _ClickableModHeader(self)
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
            "mod",
            record.display_name(self._lang),
            thumb_url=record.thumb,
            wiki_name=record.wiki_title or record.name_en,
            en_name=record.name_en,
            zh_name=record.name_zh,
            size=20,
            lang=self._lang,
            theme_colors=self._theme_colors,
            parent=self._header,
        )
        h_lay.addWidget(self._lbl_icon, 0, Qt.AlignmentFlag.AlignVCenter)

        self._lbl_name_zh = QLabel("", self._header)
        self._lbl_name_zh.setObjectName("ResourceNameZh")
        self._lbl_name_zh.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Preferred)
        self._lbl_name_zh.setMinimumWidth(0)
        h_lay.addWidget(self._lbl_name_zh)

        self._lbl_name_en = QLabel("", self._header)
        self._lbl_name_en.setObjectName("ResourceNameEn")
        self._lbl_name_en.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._lbl_name_en.setMinimumWidth(0)
        h_lay.addWidget(self._lbl_name_en, stretch=1)

        if self._baro_live:
            _bg_c = QColor((self._theme_colors or {}).get("bg", "#120C20"))
            _is_light = (0.299 * _bg_c.red() + 0.587 * _bg_c.green() + 0.114 * _bg_c.blue()) / 255.0 >= 0.55
            _is_brutal = is_paper_brutal_theme(self._theme_colors)
            _live_fg = "#B91C1C" if _is_brutal else ("#C2410C" if _is_light else "#FB923C")
            _live_bg = "#FEE2E2" if _is_brutal else ("rgba(234, 88, 12, 0.12)" if _is_light else "rgba(251, 146, 60, 0.20)")
            _live_bd = "#181818" if _is_brutal else ("rgba(234, 88, 12, 0.45)" if _is_light else "rgba(251, 146, 60, 0.60)")
            _live_rad = "2px" if _is_brutal else "9px"
            lbl_live = QLabel(_t(self._lang, "🔥 奸商在售", "🔥 Baro Live"), self._header)
            lbl_live.setObjectName("ResourceCatBadge")
            lbl_live.setStyleSheet(
                f"background: {_live_bg}; color: {_live_fg}; "
                f"border: 1px solid {_live_bd}; border-radius: {_live_rad}; "
                "padding: 1px 7px; font-weight: 700;"
            )
            h_lay.addWidget(lbl_live)

        self._lbl_badge = QLabel("", self._header)
        self._lbl_badge.setObjectName("ResourceCatBadge")
        self._lbl_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        h_lay.addWidget(self._lbl_badge)

        self._btn_wishlist = QPushButton("♡", self._header)
        self._btn_wishlist.setObjectName("ResourceWishlistBtn")
        self._btn_wishlist.setFixedWidth(28)
        self._btn_wishlist.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_wishlist.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_wishlist.clicked.connect(self._on_wishlist_clicked)
        h_lay.addWidget(self._btn_wishlist)

        self._header.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._header.customContextMenuRequested.connect(self._on_header_context_menu)
        outer.addWidget(self._header)

        # Detail panel (lazy-constructed on first expand)
        self._detail_box = QFrame(self)
        self._detail_box.setObjectName("ResourceDetailBox")
        self._detail_box.setVisible(False)
        self._detail_lay = QVBoxLayout(self._detail_box)
        self._detail_lay.setContentsMargins(12, 8, 12, 10)
        self._detail_lay.setSpacing(6)
        outer.addWidget(self._detail_box)

        self._apply_header_text()
        self.sync_wishlist_state()

    @property
    def mod_slug(self) -> str:
        return self.record.slug

    def is_expanded(self) -> bool:
        return self._expanded

    def toggle_expanded(self) -> None:
        self.set_expanded(not self._expanded)

    def _on_header_context_menu(self, pos) -> None:
        from src.settings_manager import build_themed_menu_qss

        menu = QMenu(self._header)
        fpx = scale_ui_font_px(12, getattr(self, "_font_px", DEFAULT_OVERLAY_FONT_PX))
        menu.setStyleSheet(build_themed_menu_qss(self._theme_colors, fpx))
        if self.record.name_zh:
            act_zh = menu.addAction(_t(self._lang, f"📋 复制中文名：{self.record.name_zh}", f"📋 Copy ZH: {self.record.name_zh}"))
            act_zh.triggered.connect(lambda _c=False, t=self.record.name_zh: self.copy_text_requested.emit(t))
        if self.record.name_en:
            act_en = menu.addAction(_t(self._lang, f"📋 复制英文名：{self.record.name_en}", f"📋 Copy EN: {self.record.name_en}"))
            act_en.triggered.connect(lambda _c=False, t=self.record.name_en: self.copy_text_requested.emit(t))
        slug = str(getattr(self.record, "wm_slug", "") or "").strip()
        if slug:
            menu.addSeparator()
            act_mk = menu.addAction(_t(self._lang, "💰 在市场查价", "💰 Check Market Price"))
            act_mk.triggered.connect(lambda _c=False, s=slug: self.open_market_requested.emit(s))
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
        self.expanded_changed.emit(self.record.slug, self._expanded)

    def _apply_header_text(self) -> None:
        h_lay = self._header.layout()
        if _is_zh(self._lang):
            self._lbl_name_zh.setText(self.record.name_zh or self.record.name_en)
            if self.record.name_en and self.record.name_en.lower() != (self.record.name_zh or "").lower():
                self._lbl_name_zh.setToolTip(self.record.name_en)
            else:
                self._lbl_name_zh.setToolTip("")
        else:
            self._lbl_name_zh.setText(self.record.name_en or self.record.name_zh)
            self._lbl_name_zh.setToolTip("")
        self._lbl_name_en.setText("")
        self._lbl_name_en.setVisible(False)
        self._lbl_name_zh.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        if isinstance(h_lay, QHBoxLayout):
            h_lay.setStretchFactor(self._lbl_name_zh, 1)
            h_lay.setStretchFactor(self._lbl_name_en, 0)
        b_txt, b_hex = primary_mod_source_badge(self.record, self._lang)
        self._lbl_badge.setText(b_txt)
        if is_paper_brutal_theme(self._theme_colors):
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
                icon_category="mod",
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

    def _build_details(self) -> None:
        if self._details_built:
            return
        self._details_built = True
        lang = self._lang

        # 0. Max-Rank Mod Stats (aligned with Build Optimizer catalog; zero network I/O)
        try:
            from src.build_optimizer import (
                lookup_mod_compat_weapon,
                lookup_mod_polarity,
                lookup_mod_stats_text,
            )

            stats_text = lookup_mod_stats_text(self.record.name_en, self.record.name_zh, lang=lang)
            pol_key = lookup_mod_polarity(self.record.name_en, self.record.name_zh) or str(
                getattr(self.record, "polarity", "") or ""
            ).strip()
            compat_label = lookup_mod_compat_weapon(self.record.name_en, self.record.name_zh, lang=lang)
        except Exception:
            stats_text = ""
            pol_key = ""
            compat_label = ""
        type_label = format_mod_type_label(self.record.mod_type, lang)
        if stats_text or pol_key or type_label or compat_label:
            _bg_c2 = QColor((self._theme_colors or {}).get("bg", "#120C20"))
            _is_light2 = (0.299 * _bg_c2.red() + 0.587 * _bg_c2.green() + 0.114 * _bg_c2.blue()) / 255.0 >= 0.55
            _is_paper = is_paper_brutal_theme(self._theme_colors)

            st_frame = QFrame(self._detail_box)
            st_frame.setObjectName("ResourceMethodCard")
            st_lay = QVBoxLayout(st_frame)
            st_lay.setContentsMargins(9, 6, 9, 6)
            st_lay.setSpacing(3)

            st_hdr_row = QHBoxLayout()
            st_hdr_row.setContentsMargins(0, 0, 0, 0)
            st_hdr_row.setSpacing(6)
            _hdr_fg = "#181818" if _is_paper else ("#0369A1" if _is_light2 else "#38BDF8")
            st_hdr = QLabel(_t(lang, "属性", "Stats"), st_frame)
            st_hdr.setStyleSheet(f"color: {_hdr_fg}; font-weight: 700; background: transparent; border: none;")
            st_hdr_row.addWidget(st_hdr)

            if pol_key:
                from src.icon_manager import normalize_polarity_key

                canon_pol = normalize_polarity_key(pol_key)
                if canon_pol:
                    pol_color = (
                        "#181818"
                        if _is_paper
                        else ("#1E293B" if _is_light2 else get_polarity_default_color(canon_pol))
                    )
                    pol_pm = IconManager.instance().get_polarity_pixmap(canon_pol, size=18, color_hex=pol_color)
                    if not pol_pm.isNull():
                        pol_lbl = QLabel(st_frame)
                        pol_lbl.setObjectName("ModPolarityIconLabel")
                        pol_lbl.setFixedSize(18, 18)
                        pol_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                        pol_lbl.setStyleSheet("background: transparent; border: none;")
                        pol_lbl.setPixmap(pol_pm)
                        pol_lbl.setToolTip(
                            _t(lang, f"极性：{canon_pol.capitalize()}", f"Polarity: {canon_pol.capitalize()}")
                        )
                        st_hdr_row.addWidget(pol_lbl)
                elif str(pol_key).strip().lower() in ("universal", "ap_universal", "omni"):
                    univ_lbl = QLabel(_t(lang, "✦ 通用极性", "✦ Universal"), st_frame)
                    univ_lbl.setObjectName("ModPolarityIconLabel")
                    univ_lbl.setStyleSheet(
                        "background: rgba(24, 24, 24, 0.08); color: #181818; border: 1px solid #181818; "
                        "border-radius: 2px; padding: 0px 5px; font-weight: 600;"
                        if _is_paper
                        else (
                            "background: rgba(15, 23, 42, 0.06); color: #334155; "
                            "border: 1px solid rgba(15, 23, 42, 0.16); border-radius: 4px; padding: 0px 5px;"
                            if _is_light2
                            else "background: rgba(255, 255, 255, 0.08); color: #E2E8F0; "
                            "border: 1px solid rgba(255, 255, 255, 0.16); border-radius: 4px; padding: 0px 5px;"
                        )
                    )
                    st_hdr_row.addWidget(univ_lbl)

            if type_label:
                type_lbl = QLabel(type_label, st_frame)
                type_lbl.setObjectName("ModTypeLabel")
                if _is_paper:
                    type_lbl.setStyleSheet(
                        "background: rgba(24, 24, 24, 0.08); color: #181818; "
                        "border: 1px solid #181818; border-radius: 2px; "
                        "padding: 1px 7px; font-weight: 700;"
                    )
                elif _is_light2:
                    type_lbl.setStyleSheet(
                        "background: rgba(15, 23, 42, 0.06); color: #334155; "
                        "border: 1px solid rgba(15, 23, 42, 0.16); border-radius: 8px; "
                        "padding: 1px 7px; font-weight: 600;"
                    )
                else:
                    type_lbl.setStyleSheet(
                        "background: rgba(148, 163, 184, 0.14); color: #CBD5E1; "
                        "border: 1px solid rgba(148, 163, 184, 0.30); border-radius: 8px; "
                        "padding: 1px 7px; font-weight: 600;"
                    )
                st_hdr_row.addWidget(type_lbl)

            if compat_label:
                _compat_fg = "#B45309" if (_is_light2 or _is_paper) else "#FCD34D"
                compat_lbl = QLabel(
                    _t(lang, f"（{compat_label} 专属MOD）", f"({compat_label} Exclusive Mod)"),
                    st_frame,
                )
                compat_lbl.setObjectName("ModCompatWeaponLabel")
                compat_lbl.setStyleSheet(f"color: {_compat_fg}; font-weight: 700; background: transparent; border: none;")
                st_hdr_row.addWidget(compat_lbl)

            st_hdr_row.addStretch(1)

            st_lay.addLayout(st_hdr_row)
            if stats_text:
                st_val = QLabel(stats_text, st_frame)
                st_val.setObjectName("ResourceMethodTips")
                st_val.setWordWrap(True)
                st_val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                st_lay.addWidget(st_val)
            self._detail_lay.addWidget(st_frame)

        grouped = self.record.grouped_sources(baro_live=self._baro_live)
        has_any = False

        for g in MOD_GROUP_ORDER:
            entries = grouped.get(g) or []
            if not entries:
                continue
            has_any = True
            zh_hdr, en_hdr, hdr_hex = MOD_GROUP_META[g]

            grp_frame = QFrame(self._detail_box)
            grp_frame.setObjectName("ResourceMethodCard")
            g_lay = QVBoxLayout(grp_frame)
            g_lay.setContentsMargins(9, 7, 9, 7)
            g_lay.setSpacing(4)

            hdr_lbl = QLabel(_t(lang, zh_hdr, en_hdr), grp_frame)
            hdr_lbl.setStyleSheet(f"color: {hdr_hex}; font-weight: 700; background: transparent;")
            g_lay.addWidget(hdr_lbl)

            for s in entries:
                loc = s.display_location(lang)
                if _is_zh(lang):
                    loc = dedup_rotation_label(loc)
                parts: List[str] = [loc]
                if s.rotation:
                    rot_u = s.rotation.upper()
                    already_has_rot = (
                        f"{rot_u} 轮" in loc
                        or f"{rot_u}轮" in loc
                        or f"rotation {rot_u.lower()}" in loc.lower()
                    )
                    if not already_has_rot:
                        parts.append(f"{rot_u} 轮" if _is_zh(lang) else f"[{rot_u}]")
                if s.chance is not None:
                    parts.append(f"{s.chance:.2f}%")
                note = s.note_zh if _is_zh(lang) else s.note_en
                if s.baro_live:
                    parts.append(_t(lang, "🔥 本期在售", "🔥 Live Now"))
                elif note:
                    parts.append(note)

                row_text = "• " + " · ".join(parts)
                if _is_zh(lang):
                    row_text = dedup_rotation_label(row_text)
                row_lbl = QLabel(row_text, grp_frame)
                row_lbl.setObjectName("ResourceMethodTips")
                row_lbl.setWordWrap(True)
                row_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
                if s.baro_live:
                    row_lbl.setStyleSheet("color: #FB923C; font-weight: 700; background: transparent;")
                g_lay.addWidget(row_lbl)

            self._detail_lay.addWidget(grp_frame)

        if not has_any:
            no_lbl = QLabel(
                _t(
                    lang,
                    "本地掉落表暂未收录该 Mod（可能为最新 Tau / 活动 / 任务奖励 Mod），正在尝试从官方 Wiki 拉取简介...",
                    "Not yet in local drop tables (may be a newly released Tau / quest / event Mod); fetching Wiki summary...",
                ),
                self._detail_box,
            )
            no_lbl.setObjectName("ResourceMethodTips")
            no_lbl.setWordWrap(True)
            no_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self._detail_lay.addWidget(no_lbl)
            self._lbl_wiki_fallback = no_lbl
            self._start_wiki_summary_fetch()

        # Action footer: Market Price Jump + Wiki link
        act_row = QHBoxLayout()
        act_row.setContentsMargins(0, 2, 0, 0)
        act_row.setSpacing(8)
        if self.record.tradable and self.record.wm_slug:
            btn_m = QPushButton(_t(lang, "🔍 去市场查价", "🔍 Check Market Price"), self._detail_box)
            btn_m.setObjectName("ResourceWikiBtn")
            btn_m.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_m.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_m.clicked.connect(lambda _c=False, slug=self.record.wm_slug: self.open_market_requested.emit(slug))
            act_row.addWidget(btn_m)
        if self.record.wiki_url:
            btn_w = QPushButton("🔗 Wiki", self._detail_box)
            btn_w.setObjectName("ResourceWikiBtn")
            btn_w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_w.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_w.setToolTip(self.record.wiki_url)
            btn_w.clicked.connect(lambda _c=False, u=self.record.wiki_url: self.open_url_requested.emit(u))
            act_row.addWidget(btn_w)
        act_row.addStretch(1)
        self._detail_lay.addLayout(act_row)

    def _start_wiki_summary_fetch(self) -> None:
        wiki_title = str(self.record.wiki_title or self.record.name_en or "").strip()
        if not wiki_title or QThreadRetainer.is_running(self._wiki_worker):
            return
        w = _ModWikiSummaryWorker(wiki_title, parent=None)
        self._wiki_worker = w
        self._wiki_retainer.track(w, on_finished=lambda: setattr(self, "_wiki_worker", None))
        w.summary_ready.connect(self._on_wiki_summary_ready)
        w.start()

    def _on_wiki_summary_ready(self, text: str) -> None:
        lbl = self._lbl_wiki_fallback
        if lbl is None:
            return
        try:
            if text:
                lbl.setText(_t(self._lang, f"📖 Wiki 简介：{text}", f"📖 Wiki: {text}"))
            else:
                lbl.setText(
                    _t(
                        self._lang,
                        "本地掉落表暂未收录该 Mod（可能为最新 Tau / 活动 / 任务奖励 Mod，可点击下方 🔗 Wiki 查看详情）。",
                        "Not yet in local drop tables (may be a new Tau / quest / event Mod; click 🔗 Wiki below).",
                    )
                )
        except RuntimeError:
            pass


class ModWikiViewWidget(QWidget):
    """`Mod 获取` subview inside `📖 资料图鉴`."""

    open_market_item_requested = pyqtSignal(str)
    open_url_requested = pyqtSignal(str)
    mod_count_changed = pyqtSignal(int)
    filter_drawer_toggled = pyqtSignal(bool)

    def __init__(
        self,
        *,
        repo: Optional[ModDropRepository] = None,
        store: Optional[WishlistStore] = None,
        initial_lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._repo = repo if repo is not None else ModDropRepository.instance()
        self._store = store if store is not None else WishlistStore.instance()
        self._lang = str(initial_lang or "zh_CN")
        self._theme_colors = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._font_px = clamp_overlay_font_size(font_px)

        self._source_filter: str = "all"
        self._render_limit: int = MOD_PAGE_SIZE
        self._expanded_slugs: Set[str] = set()
        self._filter_buttons: Dict[str, QPushButton] = {}
        self._cards_by_slug: Dict[str, ModAccordionCard] = {}
        self._retainer = QThreadRetainer()
        self._sync_worker: Optional[_ModWikiSyncWorker] = None
        self._sync_started: bool = False

        if not self._repo.list_mods():
            self._repo.load_cache()

        self._build_ui()
        self._retranslate()
        self._apply_filter(reset_limit=True, preserve_scroll=False)
        self._store.wishlist_changed.connect(self._sync_wishlist_in_place)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # 1. Top Search & Source Filter Card
        self._top_frame = QFrame(self)
        self._top_frame.setObjectName("ResourceTopCard")
        self._top_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        top_lay = QVBoxLayout(self._top_frame)
        top_lay.setContentsMargins(12, 10, 12, 10)
        top_lay.setSpacing(8)

        search_row = QHBoxLayout()
        search_row.setSpacing(6)

        self._inp_search = QLineEdit(self._top_frame)
        self._inp_search.setObjectName("ResourceSearchInput")
        self._inp_search.setClearButtonEnabled(True)
        self._inp_search.setMinimumWidth(80)
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(lambda: self._apply_filter(reset_limit=True, preserve_scroll=False))
        self._inp_search.textChanged.connect(lambda _t: self._search_timer.start())
        search_row.addWidget(self._inp_search, stretch=1)

        self._btn_clear = QPushButton("", self._top_frame)
        self._btn_clear.setObjectName("ResourceClearBtn")
        self._btn_clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_clear.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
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

        # Source filter chips in a clean 4x2 grid (matches Resource subview, never overflows narrow windows)
        chip_grid = QGridLayout()
        chip_grid.setContentsMargins(0, 0, 0, 0)
        chip_grid.setHorizontalSpacing(5)
        chip_grid.setVerticalSpacing(5)
        for idx, (key, zh, en, _hex) in enumerate(MOD_SOURCE_FILTERS):
            btn = QPushButton("", self._filter_drawer)
            btn.setObjectName("ResourceCatChip")
            btn.setCheckable(True)
            btn.setChecked(key == "all")
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            btn.setMinimumHeight(24)
            btn.setToolTip(_t(self._lang, zh, en))
            btn.clicked.connect(lambda _c=False, k=key: self._select_source_filter(k))
            self._filter_buttons[key] = btn
            chip_grid.addWidget(btn, idx // 4, idx % 4)
        fd_lay.addLayout(chip_grid)

        self._lbl_count = QLabel("", self._filter_drawer)
        self._lbl_count.setObjectName("ResourceCountLabel")
        self._lbl_count.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._lbl_count.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        fd_lay.addWidget(self._lbl_count)
        self._filter_drawer.setVisible(False)
        top_lay.addWidget(self._filter_drawer)

        root.addWidget(self._top_frame)

        # 2. Scrollable Mod Accordion List
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("ResourceScrollArea")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self._list_container = QWidget(self._scroll)
        self._list_container.setObjectName("ResourceListContainer")
        self._list_lay = QVBoxLayout(self._list_container)
        self._list_lay.setContentsMargins(0, 0, 4, 8)
        self._list_lay.setSpacing(8)
        self._list_lay.addStretch(1)
        self._scroll.setWidget(self._list_container)
        root.addWidget(self._scroll, stretch=1)

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._sync_started:
            self._sync_started = True
            if self._repo.is_cache_stale():
                self._start_background_sync()

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        IconManager.instance().hide_preview()
        super().hideEvent(event)

    def _start_background_sync(self) -> None:
        if QThreadRetainer.is_running(self._sync_worker):
            return
        w = _ModWikiSyncWorker(parent=None)
        self._sync_worker = w
        self._retainer.track(w, on_finished=lambda: setattr(self, "_sync_worker", None))
        w.finished_ok.connect(self._on_sync_finished)
        w.start()

    def _on_sync_finished(self, count: int) -> None:
        if count > 0:
            self.mod_count_changed.emit(count)
            self._apply_filter(reset_limit=False, preserve_scroll=True)

    def shutdown(self) -> None:
        self._search_timer.stop()
        try:
            self._store.wishlist_changed.disconnect(self._sync_wishlist_in_place)
        except (TypeError, RuntimeError):
            pass
        self._retainer.wait_all(timeout_ms=1500)

    def total_mod_count(self) -> int:
        return len(self._repo.list_mods())

    def on_hot_reloaded(self) -> None:
        """Reload Mod catalog from disk after a hot update and re-render in-place without restart."""
        count = self._repo.reload()
        self.mod_count_changed.emit(count)
        self._apply_filter(reset_limit=False, preserve_scroll=True)

    def set_worldstate_snapshot(self, snapshot: Any) -> None:
        self._repo.apply_worldstate_overlay(snapshot)
        if self.isVisible():
            self._apply_filter(reset_limit=False, preserve_scroll=True)

    def set_language(self, lang: str) -> None:
        self._lang = str(lang or "zh_CN")
        self._retranslate()
        self._apply_filter(reset_limit=False, preserve_scroll=True)

    def set_font_size(self, font_px: int) -> None:
        self._font_px = clamp_overlay_font_size(font_px)

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        if isinstance(colors, dict) and colors:
            from src.icon_manager import ClickableTextIcon

            self._theme_colors = dict(colors)
            if self.isVisible():
                self._apply_filter(reset_limit=False, preserve_scroll=True)
            else:
                for ic in self.findChildren(ClickableTextIcon):
                    ic.set_theme_colors(self._theme_colors)

    def set_filter_drawer_expanded(self, expanded: bool) -> None:
        exp = bool(expanded)
        self._filter_drawer_expanded = exp
        if hasattr(self, "_filter_drawer"):
            self._filter_drawer.setVisible(exp)
        self._update_filter_toggle_btn()

    def _update_filter_toggle_btn(self) -> None:
        if not hasattr(self, "_btn_toggle_filters"):
            return
        active = self._source_filter != "all"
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

    def _retranslate(self) -> None:
        self._update_filter_toggle_btn()
        self._inp_search.setPlaceholderText(
            _t(
                self._lang,
                "全图鉴搜索联想（Mod / 材料 / 战甲 / 武器，如：翻滚防护、适应、氩结晶、Wisp）...",
                "Search all Codex (Mods / Resources / Warframes / Weapons, e.g. Rolling Guard, Argon)...",
            )
        )
        self._btn_clear.setText(_t(self._lang, "重置", "Reset"))
        for key, zh, en, _hex in MOD_SOURCE_FILTERS:
            btn = self._filter_buttons.get(key)
            if btn is not None:
                lbl = _t(self._lang, zh, en)
                btn.setText(lbl)
                btn.setToolTip(lbl)

    def _on_clear_clicked(self) -> None:
        self._search_timer.stop()
        if self._inp_search.text():
            self._inp_search.blockSignals(True)
            self._inp_search.clear()
            self._inp_search.blockSignals(False)
        self._source_filter = "all"
        for k, btn in self._filter_buttons.items():
            btn.setChecked(k == "all")
        self._apply_filter(reset_limit=True, preserve_scroll=False)

    def _select_source_filter(self, filter_key: str) -> None:
        self._source_filter = str(filter_key or "all")
        for k, btn in self._filter_buttons.items():
            btn.setChecked(k == self._source_filter)
        self._update_filter_toggle_btn()
        self._apply_filter(reset_limit=True, preserve_scroll=False)

    def refresh_view(self, *, preserve_scroll: bool = False) -> None:
        """Immediately apply current search/filter state without waiting for debounce."""
        self._search_timer.stop()
        self._apply_filter(reset_limit=not preserve_scroll, preserve_scroll=preserve_scroll)

    def apply_external_search(self, query: str, *, expand_slug: str = "") -> None:
        """Reset source filter, set search box text silently, and immediately filter."""
        self._search_timer.stop()
        self._source_filter = "all"
        for k, btn in self._filter_buttons.items():
            btn.setChecked(k == "all")
        self._inp_search.blockSignals(True)
        self._inp_search.setText(str(query or "").strip())
        self._inp_search.blockSignals(False)
        self._apply_filter(reset_limit=True, preserve_scroll=False)
        target_slug = str(expand_slug or "").strip().lower()
        if target_slug:
            card = self._cards_by_slug.get(target_slug)
            if card is None:
                for c in self._cards_by_slug.values():
                    if c.record.slug.lower() == target_slug or c.record.name_en.lower() == target_slug:
                        card = c
                        break
            if card is not None:
                card.set_expanded(True)

    def _on_card_expanded(self, slug: str, expanded: bool) -> None:
        if expanded:
            self._expanded_slugs.add(slug)
        else:
            self._expanded_slugs.discard(slug)

    def _sync_wishlist_in_place(self) -> None:
        """Update `♡`/`♥` states on rendered cards in-place without rebuilding or jumping scroll."""
        for card in list(self._cards_by_slug.values()):
            try:
                card.sync_wishlist_state()
            except RuntimeError:
                pass

    def _on_load_more(self) -> None:
        self._render_limit += MOD_PAGE_SIZE
        self._apply_filter(reset_limit=False, preserve_scroll=True)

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

    def _apply_filter(self, *, reset_limit: bool = False, preserve_scroll: bool = True) -> None:
        saved_scroll = self._scroll.verticalScrollBar().value() if preserve_scroll else 0
        if reset_limit:
            self._render_limit = MOD_PAGE_SIZE

        all_mods = self._repo.list_mods()
        matched = filter_mods_for_wiki(
            all_mods,
            query=self._inp_search.text(),
            source_filter=self._source_filter,
            baro_live_checker=self._repo.is_baro_live,
        )
        total = len(all_mods)
        shown_total = len(matched)
        page_items = matched[: self._render_limit]

        if _is_zh(self._lang):
            self._lbl_count.setText(
                f"显示 {len(page_items)} / {shown_total} 项"
                if len(page_items) < shown_total
                else (f"{shown_total}/{total} 项" if shown_total != total else f"共 {total} 项")
            )
        else:
            self._lbl_count.setText(
                f"{len(page_items)}/{shown_total}"
                if len(page_items) < shown_total
                else (f"{shown_total}/{total}" if shown_total != total else f"{total} mods")
            )
        self._last_count_text = self._lbl_count.text()

        self._cards_by_slug = {}
        self._list_container.setUpdatesEnabled(False)
        try:
            _clear_layout(self._list_lay)
            if not page_items:
                empty_txt = (
                    _t(
                        self._lang,
                        "正在后台同步 Mod 掉落数据，请稍候...",
                        "Syncing Mod drop catalog in background...",
                    )
                    if total == 0
                    else _t(
                        self._lang,
                        "未找到匹配的 Mod\n请尝试更换关键词或切换至「全部」来源筛选",
                        "No matching Mods found.\nTry another keyword or switch to 'All'.",
                    )
                )
                empty = QLabel(empty_txt, self._list_container)
                empty.setObjectName("ResourceEmptyLabel")
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                empty.setWordWrap(True)
                empty.setMinimumHeight(140)
                self._list_lay.addWidget(empty)
                if total > 0:
                    btn_clr = QPushButton(
                        _t(self._lang, "✕ 清空筛选", "✕ Clear Filters"),
                        self._list_container,
                    )
                    btn_clr.setObjectName("ResourceClearBtn")
                    btn_clr.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_clr.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_clr.clicked.connect(self._on_clear_clicked)
                    self._list_lay.addWidget(btn_clr, 0, Qt.AlignmentFlag.AlignHCenter)
                self._list_lay.addStretch(1)
                return

            for rec in page_items:
                card = ModAccordionCard(
                    rec,
                    store=self._store,
                    retainer=self._retainer,
                    baro_live=self._repo.is_baro_live(rec),
                    lang=self._lang,
                    theme_colors=self._theme_colors,
                    font_px=self._font_px,
                    parent=self._list_container,
                )
                card.open_market_requested.connect(self.open_market_item_requested.emit)
                card.copy_text_requested.connect(self._copy_with_feedback)
                card.open_url_requested.connect(self.open_url_requested.emit)
                card.expanded_changed.connect(self._on_card_expanded)
                self._list_lay.addWidget(card)
                self._cards_by_slug[rec.slug] = card
                if rec.slug in self._expanded_slugs:
                    card.set_expanded(True)

            rem = shown_total - len(page_items)
            if rem > 0:
                btn_more = QPushButton(
                    _t(
                        self._lang,
                        f"加载更多 Mod（剩余 {rem} 项）",
                        f"Load More Mods ({rem} remaining)",
                    ),
                    self._list_container,
                )
                btn_more.setObjectName("ResourceClearBtn")
                btn_more.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_more.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_more.clicked.connect(self._on_load_more)
                self._list_lay.addWidget(btn_more)

            self._list_lay.addStretch(1)
        finally:
            self._list_container.setUpdatesEnabled(True)

        if preserve_scroll:
            def _restore(v: int = saved_scroll) -> None:
                try:
                    sb = self._scroll.verticalScrollBar()
                    sb.setValue(min(max(0, v), sb.maximum()))
                except RuntimeError:
                    pass

            QTimer.singleShot(0, _restore)
        else:
            self._scroll.verticalScrollBar().setValue(0)

    def visible_mod_slugs(self) -> List[str]:
        return list(self._cards_by_slug.keys())

    def card_for_slug(self, slug: str) -> Optional[ModAccordionCard]:
        return self._cards_by_slug.get(slug)
