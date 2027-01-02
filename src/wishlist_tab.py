"""Global Wishlist ("💝 我想要") Hub Tab for `RivenControlPanel`.

Features:
  - Top "⚡ 当前可行动 (Actionable Now)" pinned section aggregating live opportunities
    (Baro in stock, Duviri Circuit this week, Coda/Tenet valence threshold met,
    Market price <= target, and completed Prime sets ready to archive).
  - Category filter chips (All / Prime Sets / Market Watch / Rotation / Relics / Resources)
    + real-time search + archived toggle.
  - Clickable 20x20 Wiki Text Icons on every card (click opens `ItemImagePreviewPopup`).
  - Inline Prime part checkboxes with progress (`2/4`) and 1-click Archive on completion.
  - Baro "已获得" action automatically syncs `baro_owned_items` in `user_settings.json`.
  - Clean price display without redundant `p` suffix.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from PyQt6.QtCore import QEvent, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from src.data_updater import get_data_dir, resolve_data_file
from src.icon_manager import IconManager, infer_item_category_key
from src.mod_drop_data import MOD_GROUP_META, MOD_GROUP_ORDER, ModDropRepository, ModRecord
from src.ocr_worker import QThreadRetainer
from src.relic_data import RARITY_COLORS, RARITY_ZH, RelicRepository
from src.resource_wiki_tab import ResourceEntry, load_resources_wiki
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    clamp_overlay_font_size,
    resolve_theme_colors,
    scale_ui_font_px,
)
from src.wishlist_store import (
    VALENCE_ELEMENTS,
    ActionableStatus,
    WishlistItem,
    WishlistStore,
    build_prime_parts_for_set,
    load_prime_sets_catalog,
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
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


def _load_wm_items_light() -> List[Tuple[str, str, str, str, str]]:
    """Load `(slug, en_name, zh_name, thumb, icon_cat)` tuples from `data/wm_items_dict.json`."""
    path = resolve_data_file("wm_items_dict.json")
    if path is None:
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        rows = raw.get("items", raw) if isinstance(raw, dict) else raw
        out: List[Tuple[str, str, str, str, str]] = []
        if isinstance(rows, list):
            for r in rows:
                if isinstance(r, list) and len(r) >= 4:
                    slug = str(r[1] or "").strip().lower()
                    en = str(r[2] or "").strip()
                    zh = str(r[3] or "").strip()
                    thumb = str(r[5] or "").strip() if len(r) > 5 else ""
                    cat = str(r[6] or "").strip().lower() if len(r) > 6 else ""
                    if slug and en:
                        out.append((slug, en, zh, thumb, cat))
        return out
    except Exception:
        return []


def _element_label(el_key: str, lang: str) -> str:
    k = str(el_key or "").strip().lower()
    for code, zh, en in VALENCE_ELEMENTS:
        if code == k:
            return zh if _is_zh(lang) else en
    return k.capitalize()


def _load_baro_catalog_light() -> List[Tuple[str, str, str]]:
    """Load `(raw_key, en_name, zh_name)` tuples from `data/baro_catalog.json`."""
    path = resolve_data_file("baro_catalog.json")
    if path is None:
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        zh_map = raw.get("zh_overrides") if isinstance(raw, dict) else {}
        en_map = raw.get("en_overrides") if isinstance(raw, dict) else {}
        out: List[Tuple[str, str, str]] = []
        if isinstance(zh_map, dict):
            for raw_k, zh_v in zh_map.items():
                en_v = str((en_map or {}).get(raw_k) or raw_k).strip()
                zh_s = str(zh_v or "").strip()
                if en_v and zh_s:
                    if en_v == en_v.lower():
                        en_v = en_v.title()
                    out.append((str(raw_k), en_v, zh_s))
        return out
    except Exception:
        return []


def _is_standalone_prime_part(name_en: str, slug: str = "") -> bool:
    low = f"{name_en} {slug}".lower()
    if "prime" not in low:
        return False
    if low.strip().endswith(" set") or slug.lower().endswith("_set"):
        return False
    if "relic" in low or "primed " in low:
        return False
    part_tokens = (
        "blueprint", "chassis", "neuroptics", "systems", "barrel", "receiver",
        "stock", "blade", "handle", "hilt", "guard", "grip", "string", "limb",
        "link", "head", "gauntlet", "boot", "pouch", "stars", "disc", "chain",
        "ornament", "subcortex", "cerebrum", "carapace", "harness", "wings",
        "band", "buckle", "collar", "casing", "core", "engine", "pod",
    )
    return any(tok in low for tok in part_tokens)


# ---------------------------------------------------------------------------
# Unified Global Fuzzy Search & Auto-Classification Engine
# ---------------------------------------------------------------------------

@dataclass
class WishlistSearchCandidate:
    """One auto-classified candidate returned by the global Wishlist search."""

    item_type: str  # prime_set | market_item | rotation_item | relic | resource
    name_en: str
    name_zh: str
    slug: str = ""
    icon_category: str = "default"
    badge_zh: str = ""
    badge_en: str = ""
    badge_color: str = "#94A3B8"
    rotation_source: str = ""  # baro | circuit_frame | circuit_incarnon | coda | tenet
    is_prime_part: bool = False
    is_mod: bool = False
    tradable: bool = True
    thumb_url: str = ""
    relic_era: str = ""
    resource_entry: Optional[ResourceEntry] = None
    mod_record: Optional[ModRecord] = None
    search_blob: str = ""
    priority_rank: int = 50

    def display_title(self, lang: str = "zh_CN") -> str:
        is_zh = _is_zh(lang)
        if is_zh:
            if self.name_zh and self.name_zh.lower() != self.name_en.lower():
                return f"{self.name_zh}"
            return self.name_en or self.name_zh
        return self.name_en or self.name_zh


_GLOBAL_WISHLIST_INDEX_CACHE: Optional[List[WishlistSearchCandidate]] = None


def build_global_wishlist_index(force_rebuild: bool = False) -> List[WishlistSearchCandidate]:
    """Build unified search index across Prime Sets, Relics, Resources, Rotations, and Market items."""
    global _GLOBAL_WISHLIST_INDEX_CACHE
    if _GLOBAL_WISHLIST_INDEX_CACHE is not None and not force_rebuild:
        return _GLOBAL_WISHLIST_INDEX_CACHE

    out: List[WishlistSearchCandidate] = []
    seen_prime_slugs: Set[str] = set()
    seen_relic_slugs: Set[str] = set()
    seen_mod_slugs: Set[str] = set()
    seen_rot_keys: Set[Tuple[str, str]] = set()

    # 1. Prime Sets
    prime_catalog = load_prime_sets_catalog()
    for slug, info in prime_catalog.items():
        s = str(slug or "").strip().lower()
        en = str(info.get("name_en") or "").strip()
        zh = str(info.get("name_zh") or en).strip()
        if not s or not en:
            continue
        seen_prime_slugs.add(s)
        cat = infer_item_category_key(en_name=en, zh_name=zh, slug=s)
        out.append(
            WishlistSearchCandidate(
                item_type="prime_set",
                name_en=en,
                name_zh=zh,
                slug=s,
                icon_category=cat,
                badge_zh="Prime 整套",
                badge_en="Prime Set",
                badge_color="#F5C542",
                thumb_url=str(info.get("thumb") or ""),
                search_blob=f"{zh} {en} {s}".lower(),
                priority_rank=10,
            )
        )

    # 2. Resources (Materials Wiki)
    for res in load_resources_wiki():
        aliases = " ".join(res.aliases or [])
        out.append(
            WishlistSearchCandidate(
                item_type="resource",
                name_en=res.name_en,
                name_zh=res.name_zh,
                slug=res.id,
                icon_category="loot",
                badge_zh="材料",
                badge_en="Resource",
                badge_color="#81C784",
                resource_entry=res,
                search_blob=f"{res.name_zh} {res.name_en} {aliases} {res.id}".lower(),
                priority_rank=15,
            )
        )

    # 3. Relics
    repo = RelicRepository.instance()
    for r in repo.list_relics():
        seen_relic_slugs.add(r.slug)
        out.append(
            WishlistSearchCandidate(
                item_type="relic",
                name_en=r.name_en,
                name_zh=r.name_zh,
                slug=r.slug,
                icon_category=r.icon_category(),
                badge_zh="遗物",
                badge_en="Relic",
                badge_color="#FBBF24",
                relic_era=r.tier.lower(),
                search_blob=f"{r.name_zh} {r.name_en} {r.tier} {r.code} {r.slug}".lower(),
                priority_rank=20,
            )
        )

    # 4. Rotation items (Coda / Tenet / Duviri Circuit / Baro)
    try:
        from src.weekly_vendors import (
            CIRCUIT_INCARNON_ZH,
            CODA_BATCH_A,
            CODA_BATCH_B,
            TENET_GLAST_WEAPONS,
            VALENCE_WEAPON_ZH,
            WARFRAME_ZH,
        )
    except Exception:
        CIRCUIT_INCARNON_ZH, CODA_BATCH_A, CODA_BATCH_B, TENET_GLAST_WEAPONS, VALENCE_WEAPON_ZH, WARFRAME_ZH = (
            {}, (), (), (), {}, {},
        )

    coda_set = set(CODA_BATCH_A) | set(CODA_BATCH_B)
    tenet_set = set(TENET_GLAST_WEAPONS)
    for en, zh in VALENCE_WEAPON_ZH.items():
        if en in coda_set or "coda" in en.lower():
            rsrc, bzh, ben = "coda", "终幕轮换", "Coda"
        elif en in tenet_set or "tenet" in en.lower():
            rsrc, bzh, ben = "tenet", "信条轮换", "Tenet"
        else:
            continue
        key = (rsrc, en.lower())
        if key in seen_rot_keys:
            continue
        seen_rot_keys.add(key)
        cat = infer_item_category_key(en_name=en, zh_name=zh)
        if cat == "default":
            cat = "rifle"
        out.append(
            WishlistSearchCandidate(
                item_type="rotation_item",
                name_en=en,
                name_zh=zh,
                icon_category=cat,
                badge_zh=bzh,
                badge_en=ben,
                badge_color="#A78BFA",
                rotation_source=rsrc,
                search_blob=f"{zh} {en}".lower(),
                priority_rank=25,
            )
        )

    for en, zh_val in CIRCUIT_INCARNON_ZH.items():
        zh = zh_val[0] if isinstance(zh_val, (tuple, list)) and zh_val else str(zh_val or en)
        en_disp = (
            str(zh_val[1]).strip()
            if isinstance(zh_val, (tuple, list)) and len(zh_val) > 1 and zh_val[1]
            else en
        )
        key = ("circuit_incarnon", en_disp.lower())
        if key in seen_rot_keys:
            continue
        seen_rot_keys.add(key)
        cat = infer_item_category_key(en_name=en_disp, zh_name=zh)
        if cat == "default":
            cat = "rifle"
        out.append(
            WishlistSearchCandidate(
                item_type="rotation_item",
                name_en=en_disp,
                name_zh=f"{zh} (灵化之源)" if "灵化" not in zh else zh,
                icon_category=cat,
                badge_zh="钢铁灵化",
                badge_en="Incarnon",
                badge_color="#FB7185",
                rotation_source="circuit_incarnon",
                search_blob=f"{zh} {en_disp} {en} 灵化 incarnon".lower(),
                priority_rank=28,
            )
        )

    for en, zh in WARFRAME_ZH.items():
        key = ("circuit_frame", en.lower())
        if key in seen_rot_keys:
            continue
        seen_rot_keys.add(key)
        out.append(
            WishlistSearchCandidate(
                item_type="rotation_item",
                name_en=en,
                name_zh=zh,
                icon_category="warframe",
                badge_zh="普通回廊",
                badge_en="Circuit",
                badge_color="#38BDF8",
                rotation_source="circuit_frame",
                search_blob=f"{zh} {en} 回廊 circuit".lower(),
                priority_rank=32,
            )
        )

    for raw_k, en, zh in _load_baro_catalog_light():
        key = ("baro", en.lower())
        if key in seen_rot_keys:
            continue
        seen_rot_keys.add(key)
        cat = infer_item_category_key(en_name=en, zh_name=zh)
        out.append(
            WishlistSearchCandidate(
                item_type="rotation_item",
                name_en=en,
                name_zh=zh,
                icon_category=cat,
                badge_zh="虚空商人",
                badge_en="Baro",
                badge_color="#F5C542",
                rotation_source="baro",
                search_blob=f"{zh} {en} {raw_k} 奸商 baro".lower(),
                priority_rank=30,
            )
        )

    # 4.5 Mods (from ModDropRepository — includes BOTH tradable & non-tradable Mods)
    mod_repo = ModDropRepository.instance()
    for m_rec in mod_repo.list_mods():
        if m_rec.wm_slug:
            seen_mod_slugs.add(m_rec.wm_slug.lower())
        out.append(
            WishlistSearchCandidate(
                item_type="market_item",
                name_en=m_rec.name_en,
                name_zh=m_rec.name_zh or m_rec.name_en,
                slug=m_rec.wm_slug,
                icon_category="mod",
                badge_zh="Mod" if m_rec.tradable else "Mod (不可交易)",
                badge_en="Mod" if m_rec.tradable else "Mod (Untradable)",
                badge_color="#60A5FA",
                is_mod=True,
                tradable=m_rec.tradable,
                thumb_url=m_rec.thumb,
                mod_record=m_rec,
                search_blob=f"{m_rec.name_zh} {m_rec.name_en} {m_rec.slug} mod".lower(),
                priority_rank=24,
            )
        )

    # 5. WM Market items (auto-distinguish Prime Parts vs Relics vs general Market items)
    for slug, en, zh, thumb, cat in _load_wm_items_light():
        if slug in seen_prime_slugs or slug in seen_relic_slugs or slug in seen_mod_slugs:
            continue
        if "relic" in slug or cat.startswith("relic"):
            seen_relic_slugs.add(slug)
            out.append(
                WishlistSearchCandidate(
                    item_type="relic",
                    name_en=en,
                    name_zh=zh or en,
                    slug=slug,
                    icon_category=cat or infer_item_category_key(en_name=en, zh_name=zh, slug=slug),
                    badge_zh="遗物",
                    badge_en="Relic",
                    badge_color="#FBBF24",
                    search_blob=f"{zh} {en} {slug}".lower(),
                    priority_rank=22,
                )
            )
            continue

        is_pp = _is_standalone_prime_part(en, slug)
        out.append(
            WishlistSearchCandidate(
                item_type="market_item",
                name_en=en,
                name_zh=zh or en,
                slug=slug,
                icon_category=cat or infer_item_category_key(en_name=en, zh_name=zh, slug=slug),
                badge_zh="Prime 部件" if is_pp else "市场盯盘",
                badge_en="Prime Part" if is_pp else "Market",
                badge_color="#FBBF24" if is_pp else "#38BDF8",
                is_prime_part=is_pp,
                thumb_url=thumb,
                search_blob=f"{zh} {en} {slug}".lower(),
                priority_rank=35 if is_pp else 40,
            )
        )

    _GLOBAL_WISHLIST_INDEX_CACHE = out
    return out


def search_global_wishlist_candidates(
    query: str,
    *,
    index: Optional[List[WishlistSearchCandidate]] = None,
    limit: int = 25,
) -> List[WishlistSearchCandidate]:
    """Fuzzy search across all wishlist categories with smart prefix/exact ranking."""
    q = str(query or "").strip().lower()
    pool = index if index is not None else build_global_wishlist_index()
    if not q:
        return sorted(pool, key=lambda c: (c.priority_rank, c.name_en.lower()))[:limit]

    tokens = [tok for tok in q.split() if tok]
    scored: List[Tuple[int, int, str, WishlistSearchCandidate]] = []
    for cand in pool:
        blob = cand.search_blob
        if not all(tok in blob for tok in tokens):
            continue
        en_l = cand.name_en.lower()
        zh_l = cand.name_zh.lower()
        if en_l == q or zh_l == q:
            match_score = 0
        elif en_l.startswith(q) or zh_l.startswith(q):
            match_score = 1
        elif q in en_l or q in zh_l:
            match_score = 2
        else:
            match_score = 3
        scored.append((match_score, cand.priority_rank, en_l, cand))

    scored.sort(key=lambda x: (x[0], x[1], x[2]))
    return [x[3] for x in scored[:limit]]


# ---------------------------------------------------------------------------
# Omnibox Helpers & Floating Suggestion Popup
# ---------------------------------------------------------------------------

def find_existing_wishlist_item_for_candidate(
    store: WishlistStore,
    cand: WishlistSearchCandidate,
) -> Optional[WishlistItem]:
    """Return the active WishlistItem matching `cand`, or None if not yet wishlisted."""
    if cand.item_type == "resource":
        rid = cand.resource_entry.id if cand.resource_entry is not None else cand.slug
        return store.find_item(
            item_type="resource",
            resource_id=rid,
            name_en=cand.name_en,
            name_zh=cand.name_zh,
        )
    if cand.item_type == "rotation_item":
        found = store.find_item(
            item_type="rotation_item",
            rotation_source=cand.rotation_source,
            baro_key=cand.name_en if cand.rotation_source == "baro" else "",
            name_en=cand.name_en,
            name_zh=cand.name_zh,
        )
        if found is not None:
            return found
        if cand.rotation_source == "baro":
            return store.find_item(name_en=cand.name_en, name_zh=cand.name_zh)
        return None
    if cand.item_type == "relic":
        return store.find_item(
            item_type="relic",
            slug=cand.slug,
            name_en=cand.name_en,
            name_zh=cand.name_zh,
        )
    if cand.item_type == "prime_set":
        return store.find_item(
            item_type="prime_set",
            slug=cand.slug,
            name_en=cand.name_en,
            name_zh=cand.name_zh,
        )
    return store.find_item(
        item_type="market_item",
        slug=cand.slug,
        name_en=cand.name_en,
        name_zh=cand.name_zh,
    )


def add_wishlist_candidate_to_store(
    store: WishlistStore,
    cand: WishlistSearchCandidate,
) -> Optional[WishlistItem]:
    """One-click add a global search candidate into `WishlistStore`."""
    if cand.item_type == "prime_set":
        return store.add_prime_set(
            cand.slug or cand.name_en,
            name_en=cand.name_en,
            name_zh=cand.name_zh,
            thumb_url=cand.thumb_url,
        )
    if cand.item_type == "market_item":
        return store.add_market_item(
            cand.slug if cand.tradable else "",
            cand.name_en,
            cand.name_zh,
            target_price=None,
            thumb_url=cand.thumb_url,
            icon_category=cand.icon_category,
        )
    if cand.item_type == "rotation_item":
        src = cand.rotation_source or "baro"
        return store.add_rotation_item(
            src,
            cand.name_en,
            cand.name_zh,
            baro_key=cand.name_en if src == "baro" else "",
            target_element="",
            min_bonus_pct=None,
            icon_category=cand.icon_category,
        )
    if cand.item_type == "relic":
        return store.add_relic(
            cand.name_en,
            cand.name_zh,
            slug=cand.slug,
            relic_era=cand.relic_era,
        )
    if cand.item_type == "resource":
        res = cand.resource_entry
        if res is not None:
            m1 = res.top_methods[0] if res.top_methods else None
            return store.add_resource(
                res.id,
                res.name_en,
                res.name_zh,
                wiki_url=res.wiki_url,
                image_url=res.image_url,
                top1_title=m1.title if m1 else "",
                top1_location=m1.location if m1 else "",
                top1_tips=m1.tips if m1 else "",
            )
        return store.add_resource(cand.slug, cand.name_en, cand.name_zh)
    return None


class _OmniboxPopup(QFrame):
    """In-window floating suggestion dropdown for the unified Wishlist Omnibox.

    Parented to `WishlistTabWidget` (not a top-level window) so it never steals
    typing focus from the search `QLineEdit` and never leaves orphan white windows.
    """

    candidate_activated = pyqtSignal(object)  # WishlistSearchCandidate

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("WishlistOmniboxPopup")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._candidates: List[WishlistSearchCandidate] = []
        self._row_height: int = 36

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(0)

        self._list = QListWidget(self)
        self._list.setObjectName("WishlistOmniboxList")
        self._list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._list.setFrameShape(QFrame.Shape.NoFrame)
        self._list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self._list.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self._list.itemClicked.connect(self._on_item_clicked)
        lay.addWidget(self._list)

        self.hide()

    def apply_theme(self, theme_colors: Dict[str, str], font_px: int) -> None:
        bg = theme_colors["bg"]
        accent = theme_colors["accent"]
        text = theme_colors["text"]
        c_bg = QColor(bg)
        is_light = (0.299 * c_bg.red() + 0.587 * c_bg.green() + 0.114 * c_bg.blue()) / 255.0 >= 0.55
        elev = "#000000" if is_light else "#FFFFFF"
        popup_bg = _blend_hex(bg, elev, 0.035 if is_light else 0.055)
        hover_bg = _rgba_str(accent, 0.14)
        sel_bg = _rgba_str(accent, 0.24)
        hover_border = _rgba_str(accent, 0.45)
        accent_fg = _contrast_text_hex(accent)
        accent_hover = _blend_hex(accent, "#FFFFFF" if accent_fg == "#0B0F19" else "#000000", 0.12)
        accent_pressed = _blend_hex(accent, "#000000", 0.14)
        f11 = scale_ui_font_px(11, font_px)
        f12 = scale_ui_font_px(12, font_px)
        self._row_height = max(34, scale_ui_font_px(36, font_px))

        self.setStyleSheet(
            f"""
            QFrame#WishlistOmniboxPopup {{
                background-color: {popup_bg};
                border: 1px solid {hover_border};
                border-radius: 8px;
            }}
            QListWidget#WishlistOmniboxList {{
                background: transparent;
                border: none;
                outline: none;
                color: {text};
                font-size: {f12}px;
            }}
            QListWidget#WishlistOmniboxList::item {{
                border-radius: 6px;
                padding: 0px;
                margin: 1px 0px;
            }}
            QListWidget#WishlistOmniboxList::item:hover {{
                background-color: {hover_bg};
            }}
            QListWidget#WishlistOmniboxList::item:selected {{
                background-color: {sel_bg};
            }}
            QPushButton#OmniboxAddBtn {{
                background-color: {accent};
                color: {accent_fg};
                border: none;
                border-radius: 6px;
                padding: 2px 9px;
                font-size: {f11}px;
                font-weight: bold;
            }}
            QPushButton#OmniboxAddBtn:hover {{
                background-color: {accent_hover};
            }}
            QPushButton#OmniboxAddBtn:pressed {{
                background-color: {accent_pressed};
            }}
            """
        )

    def set_results(
        self,
        candidates: List[WishlistSearchCandidate],
        existing_ids: Dict[int, Optional[WishlistItem]],
        *,
        lang: str,
        theme_colors: Dict[str, str],
        font_px: int,
    ) -> int:
        """Populate popup rows and return the recommended popup height."""
        self._candidates = list(candidates)
        self._list.setUpdatesEnabled(False)
        try:
            self._list.clear()
            text = theme_colors["text"]
            bg = theme_colors["bg"]
            sub_text = _blend_hex(text, bg, 0.36)
            f10 = scale_ui_font_px(10, font_px)
            f11 = scale_ui_font_px(11, font_px)
            f12 = scale_ui_font_px(12, font_px)

            if not self._candidates:
                item = QListWidgetItem(self._list)
                item.setFlags(Qt.ItemFlag.NoItemFlags)
                item.setSizeHint(QSize(0, self._row_height))
                empty_lbl = QLabel(
                    _t(lang, "未找到可添加的词库物品", "No matching catalog items found"),
                    self._list,
                )
                empty_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                empty_lbl.setStyleSheet(f"color: {sub_text}; font-size: {f11}px; background: transparent;")
                self._list.addItem(item)
                self._list.setItemWidget(item, empty_lbl)
                return self._row_height + 12

            for idx, cand in enumerate(self._candidates):
                item = QListWidgetItem(self._list)
                item.setData(Qt.ItemDataRole.UserRole, idx)
                item.setSizeHint(QSize(0, self._row_height))

                row_w = QWidget(self._list)
                row_w.setStyleSheet("background: transparent;")
                rl = QHBoxLayout(row_w)
                rl.setContentsMargins(8, 3, 8, 3)
                rl.setSpacing(7)

                pm = IconManager.instance().get_text_icon(cand.icon_category, size=20)
                ic_lbl = QLabel(row_w)
                ic_lbl.setPixmap(pm)
                ic_lbl.setFixedSize(20, 20)
                ic_lbl.setStyleSheet("background: transparent;")
                rl.addWidget(ic_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

                title_lbl = QLabel(cand.display_title(lang), row_w)
                title_lbl.setStyleSheet(
                    f"color: {text}; font-size: {f12}px; font-weight: bold; background: transparent;"
                )
                rl.addWidget(title_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

                if _is_zh(lang) and cand.name_en and cand.name_en.lower() != cand.name_zh.lower():
                    en_lbl = QLabel(cand.name_en, row_w)
                    en_lbl.setStyleSheet(f"color: {sub_text}; font-size: {f11}px; background: transparent;")
                    en_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    en_lbl.setMinimumWidth(0)
                    rl.addWidget(en_lbl, 1, Qt.AlignmentFlag.AlignVCenter)
                else:
                    rl.addStretch(1)

                b_txt = cand.badge_zh if _is_zh(lang) else cand.badge_en
                if b_txt:
                    b_lbl = QLabel(b_txt, row_w)
                    b_lbl.setStyleSheet(
                        f"QLabel {{ background-color: {_rgba_str(cand.badge_color, 0.18)}; "
                        f"color: {cand.badge_color}; border: 1px solid {_rgba_str(cand.badge_color, 0.55)}; "
                        f"border-radius: 4px; padding: 1px 6px; font-size: {f10}px; font-weight: bold; }}"
                    )
                    b_lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                    rl.addWidget(b_lbl, 0, Qt.AlignmentFlag.AlignVCenter)

                existing = existing_ids.get(idx)
                if existing is not None:
                    st_lbl = QLabel(_t(lang, "✓ 已在愿望单", "✓ In Wishlist"), row_w)
                    st_lbl.setStyleSheet(
                        f"color: #34D399; font-size: {f11}px; font-weight: bold; background: transparent;"
                    )
                    rl.addWidget(st_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
                else:
                    btn_add = QPushButton(_t(lang, "+ 添加", "+ Add"), row_w)
                    btn_add.setObjectName("OmniboxAddBtn")
                    btn_add.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_add.clicked.connect(lambda _c=False, c=cand: self.candidate_activated.emit(c))
                    rl.addWidget(btn_add, 0, Qt.AlignmentFlag.AlignVCenter)

                self._list.addItem(item)
                self._list.setItemWidget(item, row_w)

            self._list.setCurrentRow(0)
        finally:
            self._list.setUpdatesEnabled(True)

        visible_rows = min(len(self._candidates), 8)
        return visible_rows * (self._row_height + 2) + 12

    def _on_item_clicked(self, item: QListWidgetItem) -> None:
        idx = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(idx, int) and 0 <= idx < len(self._candidates):
            self.candidate_activated.emit(self._candidates[idx])

    def move_selection(self, delta: int) -> None:
        if not self._candidates:
            return
        cur = self._list.currentRow()
        if cur < 0:
            nxt = 0
        else:
            nxt = (cur + delta) % len(self._candidates)
        self._list.setCurrentRow(nxt)

    def selected_candidate(self) -> Optional[WishlistSearchCandidate]:
        if not self._candidates:
            return None
        cur = self._list.currentRow()
        if 0 <= cur < len(self._candidates):
            return self._candidates[cur]
        return self._candidates[0]

    def candidate_count(self) -> int:
        return len(self._candidates)


class _ModDropsFetchWorker(QThread):
    """Background worker syncing `data/mod_drops_cache.json` without blocking UI."""

    finished_ok = pyqtSignal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)

    def run(self) -> None:
        try:
            recs = ModDropRepository.instance().refresh_from_network()
            self.finished_ok.emit(len(recs))
        except Exception:
            pass


# ---------------------------------------------------------------------------
# WishlistTabWidget
# ---------------------------------------------------------------------------

class WishlistTabWidget(QWidget):
    """Top-level `💝 我想要` tab with Actionable Now section, 5-type tracking, and live cross-module sync."""

    open_market_item_requested = pyqtSignal(str)  # slug
    open_relic_requested = pyqtSignal(str)        # relic name/slug -> jumps to Relic tab
    open_url_requested = pyqtSignal(str)          # url

    def __init__(
        self,
        *,
        store: Optional[WishlistStore] = None,
        initial_lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._store = store if store is not None else WishlistStore.instance()
        self._lang = initial_lang
        self._theme_colors = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._font_px = clamp_overlay_font_size(font_px)
        self._active_filter: str = "all"
        self._show_archived: bool = False
        self._compact_toolbar: bool = False
        self._worldstate_snapshot: Any = None
        self._expanded_part_keys: Set[str] = set()
        self._editing_target_id: Optional[str] = None
        self._highlighted_item_id: Optional[str] = None
        self._card_widgets_by_id: Dict[str, QFrame] = {}
        self._global_index: Optional[List[WishlistSearchCandidate]] = None
        self._app_filter_installed: bool = False
        self._retainer = QThreadRetainer()
        self._mod_worker: Optional[_ModDropsFetchWorker] = None
        self._mod_sync_started: bool = False
        _res_entries = load_resources_wiki()
        self._resources_by_id: Dict[str, ResourceEntry] = {
            r.id: r for r in _res_entries
        }
        self._resources_by_en: Dict[str, ResourceEntry] = {
            r.name_en.strip().lower(): r for r in _res_entries if r.name_en
        }
        ModDropRepository.instance().load_cache()

        self._build_ui()
        self._apply_styles()
        self._store.wishlist_changed.connect(self._on_store_changed)
        self.refresh_view()

    def _fpx(self, base_px: int) -> int:
        return scale_ui_font_px(base_px, self._font_px)

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        # 1. Top Search & Controls Card
        self._top_card = QFrame(self)
        self._top_card.setObjectName("WishlistTopCard")
        self._top_card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Maximum)
        top_lay = QVBoxLayout(self._top_card)
        top_lay.setContentsMargins(10, 8, 10, 8)
        top_lay.setSpacing(7)

        ctrl_row = QHBoxLayout()
        ctrl_row.setSpacing(6)
        self._inp_search = QLineEdit(self._top_card)
        self._inp_search.setObjectName("WishlistSearchInput")
        self._inp_search.setClearButtonEnabled(True)
        self._inp_search.installEventFilter(self)
        self._omnibox_timer = QTimer(self)
        self._omnibox_timer.setSingleShot(True)
        self._omnibox_timer.setInterval(75)
        self._omnibox_timer.timeout.connect(self._refresh_omnibox_popup)
        self._inp_search.textChanged.connect(self._on_search_text_changed)
        ctrl_row.addWidget(self._inp_search, stretch=1)

        self._btn_archived = QPushButton(self._top_card)
        self._btn_archived.setObjectName("WishlistToggleBtn")
        self._btn_archived.setCheckable(True)
        self._btn_archived.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_archived.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_archived.toggled.connect(self._on_toggle_archived)
        ctrl_row.addWidget(self._btn_archived)
        top_lay.addLayout(ctrl_row)

        # Filter chips row
        chip_row = QHBoxLayout()
        chip_row.setSpacing(5)
        self._filter_btns: Dict[str, QPushButton] = {}
        for key in ("all", "prime_set", "market_item", "rotation_item", "relic", "resource"):
            btn = QPushButton(self._top_card)
            btn.setObjectName("WishlistChipBtn")
            btn.setCheckable(True)
            btn.setChecked(key == "all")
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _chk=False, k=key: self._set_filter(k))
            chip_row.addWidget(btn)
            self._filter_btns[key] = btn
        chip_row.addStretch(1)
        self._lbl_copy_toast = QLabel("", self._top_card)
        self._lbl_copy_toast.setObjectName("WishlistMeta")
        self._lbl_copy_toast.hide()
        chip_row.addWidget(self._lbl_copy_toast)
        self._copy_toast_timer = QTimer(self)
        self._copy_toast_timer.setSingleShot(True)
        self._copy_toast_timer.timeout.connect(self._lbl_copy_toast.hide)
        top_lay.addLayout(chip_row)
        root.addWidget(self._top_card)

        # 2. Pinned "Actionable Now" Card (auto-hidden when empty)
        self._action_frame = QFrame(self)
        self._action_frame.setObjectName("WishlistActionCard")
        self._action_frame.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Maximum)
        act_outer = QVBoxLayout(self._action_frame)
        act_outer.setContentsMargins(10, 8, 10, 8)
        act_outer.setSpacing(6)

        self._lbl_action_title = QLabel(self._action_frame)
        self._lbl_action_title.setObjectName("WishlistActionTitle")
        act_outer.addWidget(self._lbl_action_title)

        self._action_list_lay = QVBoxLayout()
        self._action_list_lay.setContentsMargins(0, 0, 0, 0)
        self._action_list_lay.setSpacing(4)
        act_outer.addLayout(self._action_list_lay)
        root.addWidget(self._action_frame)

        # 3. Main Scrollable List
        self._scroll = QScrollArea(self)
        self._scroll.setObjectName("WishlistScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._list_container = QWidget(self._scroll)
        self._list_container.setObjectName("WishlistListContainer")
        self._list_lay = QVBoxLayout(self._list_container)
        self._list_lay.setContentsMargins(0, 0, 4, 8)
        self._list_lay.setSpacing(6)
        self._list_lay.addStretch(1)
        self._scroll.setWidget(self._list_container)
        root.addWidget(self._scroll, stretch=1)

        # 4. Floating Omnibox Suggestion Popup (in-window overlay child)
        self._omnibox_popup = _OmniboxPopup(self)
        self._omnibox_popup.candidate_activated.connect(self._on_omnibox_candidate_activated)

        self._retranslate_static()

    def _retranslate_static(self) -> None:
        lang = self._lang
        self._inp_search.setPlaceholderText(
            _t(
                lang,
                "搜索已有愿望，或直接输入中英文查找并添加（Prime / Mod / 遗物 / 轮换 / 材料）...",
                "Search wishlist or type CN/EN to add (Prime / Mod / Relic / Rotation / Resource)...",
            )
        )
        self._btn_archived.setText("" if self._compact_toolbar else _t(lang, "已归档", "Archived"))
        self._btn_archived.setIconSize(QSize(14, 14))
        arch_col = self._theme_colors.get("accent", "#D62828") if self._btn_archived.isChecked() else self._theme_colors.get("text", "#181818")
        self._btn_archived.setIcon(IconManager.instance().get_mono_glyph_icon("box", size=14, color_hex=arch_col))
        self._btn_archived.setToolTip(_t(lang, "切换查看已归档愿望", "Toggle archived wishlist items"))

    def get_active_search_input(self) -> Optional[QLineEdit]:
        return getattr(self, "_inp_search", None)

    def close_active_popup(self) -> bool:
        if hasattr(self, "_omnibox_popup") and self._omnibox_popup.isVisible():
            self._hide_omnibox_popup()
            return True
        return False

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

    def showEvent(self, event: Any) -> None:  # noqa: N802
        super().showEvent(event)
        if not self._mod_sync_started:
            self._mod_sync_started = True
            if ModDropRepository.instance().is_cache_stale():
                self._start_mod_drops_sync()

    def hideEvent(self, event: Any) -> None:  # noqa: N802
        self._hide_omnibox_popup()
        IconManager.instance().hide_preview()
        super().hideEvent(event)

    def resizeEvent(self, event: Any) -> None:  # noqa: N802
        super().resizeEvent(event)
        w = self.width()
        if w > 0:
            want_compact = w < 680
            if want_compact != self._compact_toolbar:
                self._compact_toolbar = want_compact
                self._retranslate_static()
                self.refresh_view()
        if hasattr(self, "_omnibox_popup") and self._omnibox_popup.isVisible():
            self._position_omnibox_popup()

    def closeEvent(self, event: Any) -> None:  # noqa: N802
        self._remove_app_event_filter()
        super().closeEvent(event)

    def _install_app_event_filter(self) -> None:
        if not self._app_filter_installed:
            app = QApplication.instance()
            if app is not None:
                try:
                    app.installEventFilter(self)
                    self._app_filter_installed = True
                except RuntimeError:
                    pass

    def _remove_app_event_filter(self) -> None:
        if self._app_filter_installed:
            app = QApplication.instance()
            if app is not None:
                try:
                    app.removeEventFilter(self)
                except RuntimeError:
                    pass
            self._app_filter_installed = False

    def eventFilter(self, obj: Any, event: Any) -> bool:  # noqa: N802
        try:
            etype = event.type()
            if obj is self._inp_search:
                if etype == QEvent.Type.KeyPress:
                    key = event.key()
                    if key == Qt.Key.Key_Down:
                        if not self._omnibox_popup.isVisible() and self._inp_search.text().strip():
                            self._refresh_omnibox_popup()
                        else:
                            self._omnibox_popup.move_selection(1)
                        return True
                    if key == Qt.Key.Key_Up:
                        if self._omnibox_popup.isVisible():
                            self._omnibox_popup.move_selection(-1)
                            return True
                    if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                        if self._omnibox_popup.isVisible():
                            cand = self._omnibox_popup.selected_candidate()
                            if cand is not None:
                                self._on_omnibox_candidate_activated(cand)
                                return True
                        elif self._inp_search.text().strip():
                            self._refresh_omnibox_popup()
                            cand = self._omnibox_popup.selected_candidate()
                            if cand is not None:
                                self._on_omnibox_candidate_activated(cand)
                                return True
                    if key == Qt.Key.Key_Escape:
                        if self._omnibox_popup.isVisible():
                            self._hide_omnibox_popup()
                            return True
                elif etype == QEvent.Type.FocusIn:
                    if self._inp_search.text().strip():
                        self._omnibox_timer.start()
            elif etype == QEvent.Type.MouseButtonPress:
                if hasattr(self, "_omnibox_popup") and self._omnibox_popup.isVisible():
                    gpos = event.globalPosition().toPoint() if hasattr(event, "globalPosition") else event.globalPos()
                    in_popup = self._omnibox_popup.rect().contains(self._omnibox_popup.mapFromGlobal(gpos))
                    in_search = self._inp_search.rect().contains(self._inp_search.mapFromGlobal(gpos))
                    if not in_popup and not in_search:
                        self._hide_omnibox_popup()
        except RuntimeError:
            return False
        return super().eventFilter(obj, event)

    def _on_search_text_changed(self, text: str) -> None:
        self.refresh_view()
        if text.strip():
            self._omnibox_timer.start()
        else:
            self._omnibox_timer.stop()
            self._hide_omnibox_popup()

    def _on_store_changed(self) -> None:
        self.refresh_view()
        if hasattr(self, "_omnibox_popup") and self._omnibox_popup.isVisible() and self._inp_search.text().strip():
            self._refresh_omnibox_popup()

    def _ensure_global_index(self) -> List[WishlistSearchCandidate]:
        if self._global_index is None:
            self._global_index = build_global_wishlist_index()
        return self._global_index

    def _refresh_omnibox_popup(self) -> None:
        q = self._inp_search.text().strip()
        if not q:
            self._hide_omnibox_popup()
            return
        cands = search_global_wishlist_candidates(q, index=self._ensure_global_index(), limit=18)
        existing_map: Dict[int, Optional[WishlistItem]] = {
            idx: find_existing_wishlist_item_for_candidate(self._store, c)
            for idx, c in enumerate(cands)
        }
        rec_h = self._omnibox_popup.set_results(
            cands,
            existing_map,
            lang=self._lang,
            theme_colors=self._theme_colors,
            font_px=self._font_px,
        )
        self._position_omnibox_popup(rec_h)
        self._omnibox_popup.show()
        self._omnibox_popup.raise_()
        self._install_app_event_filter()

    def _position_omnibox_popup(self, preferred_h: Optional[int] = None) -> None:
        pos = self._inp_search.mapTo(self, self._inp_search.rect().bottomLeft())
        x = max(8, pos.x())
        y = pos.y() + 3
        avail_w = max(320, self.width() - x - 10)
        w = min(avail_w, max(self._inp_search.width(), 440))
        avail_h = max(140, self.height() - y - 12)
        h = min(avail_h, preferred_h if preferred_h is not None else max(180, self._omnibox_popup.height()))
        self._omnibox_popup.setGeometry(x, y, w, h)

    def _hide_omnibox_popup(self) -> None:
        self._remove_app_event_filter()
        if hasattr(self, "_omnibox_timer"):
            self._omnibox_timer.stop()
        if hasattr(self, "_omnibox_popup") and self._omnibox_popup.isVisible():
            self._omnibox_popup.hide()

    def _on_omnibox_candidate_activated(self, cand: WishlistSearchCandidate) -> None:
        existing = find_existing_wishlist_item_for_candidate(self._store, cand)
        self._hide_omnibox_popup()
        if existing is not None:
            target_item = existing
        else:
            target_item = add_wishlist_candidate_to_store(self._store, cand)
        # Clear search so the full wishlist (including newly added / located card) is visible
        if self._inp_search.text():
            self._inp_search.blockSignals(True)
            self._inp_search.clear()
            self._inp_search.blockSignals(False)
        if target_item is not None:
            if self._active_filter != "all":
                matches_filter = (
                    (self._active_filter == "rotation_item" and (target_item.item_type == "rotation_item" or target_item.is_baro_trackable()))
                    or target_item.item_type == self._active_filter
                )
                if not matches_filter:
                    self._active_filter = "all"
                    for k, btn in self._filter_btns.items():
                        btn.setChecked(k == "all")
            self._highlighted_item_id = target_item.id
        self.refresh_view()
        if target_item is not None:
            QTimer.singleShot(0, lambda iid=target_item.id: self._focus_wishlist_card(iid))

    def _focus_wishlist_card(self, item_id: str) -> None:
        card = self._card_widgets_by_id.get(item_id)
        if card is not None:
            try:
                self._scroll.ensureWidgetVisible(card, 0, 40)
            except RuntimeError:
                pass
        QTimer.singleShot(1800, lambda iid=item_id: self._clear_card_highlight(iid))

    def _clear_card_highlight(self, item_id: str) -> None:
        if self._highlighted_item_id == item_id:
            self._highlighted_item_id = None
            card = self._card_widgets_by_id.get(item_id)
            if card is not None:
                try:
                    card.setStyleSheet("")
                except RuntimeError:
                    pass

    def _start_mod_drops_sync(self) -> None:
        if QThreadRetainer.is_running(self._mod_worker):
            return
        w = _ModDropsFetchWorker(parent=None)
        self._mod_worker = w
        self._retainer.track(w, on_finished=lambda: setattr(self, "_mod_worker", None))
        w.finished_ok.connect(self._on_mod_drops_synced)
        w.start()

    def _on_mod_drops_synced(self, _count: int) -> None:
        global _GLOBAL_WISHLIST_INDEX_CACHE
        _GLOBAL_WISHLIST_INDEX_CACHE = None
        self._global_index = None
        self.refresh_view()

    def shutdown(self) -> None:
        try:
            self._store.wishlist_changed.disconnect(self._on_store_changed)
        except (TypeError, RuntimeError):
            pass
        self._hide_omnibox_popup()
        self._remove_app_event_filter()
        self._retainer.wait_all(timeout_ms=1500)

    def set_worldstate_snapshot(self, snapshot: Any) -> None:
        self._worldstate_snapshot = snapshot
        ModDropRepository.instance().apply_worldstate_overlay(snapshot)
        self.refresh_view()

    def _apply_styles(self) -> None:
        bg = self._theme_colors["bg"]
        accent = self._theme_colors["accent"]
        text = self._theme_colors["text"]
        c_bg = QColor(bg)
        is_light = (0.299 * c_bg.red() + 0.587 * c_bg.green() + 0.114 * c_bg.blue()) / 255.0 >= 0.55
        elev = "#000000" if is_light else "#FFFFFF"
        card_bg = _blend_hex(bg, elev, 0.045 if is_light else 0.075)
        card_hover = _blend_hex(bg, elev, 0.075 if is_light else 0.115)
        card_pressed = _blend_hex(bg, elev, 0.025 if is_light else 0.03)
        input_bg = _blend_hex(bg, "#FFFFFF" if is_light else "#000000", 0.35 if is_light else 0.22)
        card_border = "rgba(0, 0, 0, 0.14)" if is_light else "rgba(255, 255, 255, 0.14)"
        hover_border = _rgba_str(accent, 0.65)
        sub_text = _rgba_str(text, 0.58)
        accent_fg = _contrast_text_hex(accent)
        accent_hover = _blend_hex(accent, "#FFFFFF" if accent_fg == "#0B0F19" else "#000000", 0.12)
        accent_pressed = _blend_hex(accent, "#000000", 0.14)
        f11 = self._fpx(11)
        f12 = self._fpx(12)
        f13 = self._fpx(13)

        self.setStyleSheet(
            f"""
            QWidget#WishlistListContainer {{ background: transparent; }}
            QScrollArea#WishlistScroll {{ background: transparent; border: none; }}
            QFrame#WishlistTopCard {{
                background-color: {card_bg};
                border: 1px solid {card_border};
                border-radius: 8px;
            }}
            QFrame#WishlistActionCard {{
                background-color: rgba(16, 185, 129, 0.10);
                border: 1px solid rgba(52, 211, 153, 0.48);
                border-radius: 8px;
            }}
            QLabel#WishlistActionTitle {{
                color: {"#047857" if is_light else "#6EE7B7"}; font-size: {f13}px; font-weight: bold; background: transparent;
            }}
            QFrame#WishlistItemCard {{
                background-color: {card_bg};
                border: 1px solid {card_border};
                border-radius: 8px;
            }}
            QFrame#WishlistItemCard:hover {{
                background-color: {card_hover};
                border-color: {hover_border};
            }}
            QLineEdit#WishlistSearchInput {{
                background-color: {input_bg};
                color: {text}; border: 1px solid {card_border};
                border-radius: 6px; padding: 6px 10px; font-size: {f12}px;
            }}
            QLineEdit#WishlistSearchInput:focus {{
                border-color: {hover_border};
            }}
            QSpinBox, QComboBox {{
                background-color: {input_bg};
                color: {text}; border: 1px solid {card_border};
                border-radius: 6px; padding: 3px 8px; font-size: {f11}px;
            }}
            QSpinBox:focus, QComboBox:focus, QComboBox:hover {{
                border-color: {hover_border};
            }}
            QComboBox QAbstractItemView {{
                background-color: {card_bg};
                color: {text}; selection-background-color: {_rgba_str(accent, 0.24)};
                border: 1px solid {hover_border};
                border-radius: 6px;
            }}
            QPushButton#WishlistPrimaryBtn {{
                background-color: {accent}; color: {accent_fg};
                border: none; border-radius: 6px; padding: 5px 12px;
                font-size: {f12}px; font-weight: bold;
            }}
            QPushButton#WishlistPrimaryBtn:hover {{ background-color: {accent_hover}; }}
            QPushButton#WishlistPrimaryBtn:pressed {{ background-color: {accent_pressed}; }}
            QPushButton#WishlistToggleBtn, QPushButton#WishlistSmallBtn {{
                background-color: {card_hover};
                color: {text}; border: 1px solid {card_border};
                border-radius: 6px; padding: 5px 10px; font-size: {f11}px; font-weight: 600;
            }}
            QPushButton#WishlistToggleBtn:hover, QPushButton#WishlistSmallBtn:hover {{
                border-color: {hover_border}; background-color: {_blend_hex(bg, elev, 0.095 if is_light else 0.12)};
            }}
            QPushButton#WishlistToggleBtn:pressed, QPushButton#WishlistSmallBtn:pressed {{
                background-color: {card_pressed}; border-color: {accent};
            }}
            QPushButton#WishlistToggleBtn:checked {{
                background-color: {_rgba_str(accent, 0.18)};
                border-color: {hover_border}; color: {accent}; font-weight: bold;
            }}
            QPushButton#WishlistChipBtn {{
                background-color: transparent; color: {sub_text};
                border: 1px solid {card_border};
                border-radius: 10px; padding: 3px 9px; font-size: {f11}px;
            }}
            QPushButton#WishlistChipBtn:hover {{
                background-color: {card_hover}; color: {text}; border-color: {hover_border};
            }}
            QPushButton#WishlistChipBtn:pressed {{
                background-color: {card_pressed};
            }}
            QPushButton#WishlistChipBtn:checked {{
                background-color: {_rgba_str(accent, 0.18)};
                color: {accent}; border-color: {hover_border}; font-weight: bold;
            }}
            QLabel#WishlistItemTitle {{
                color: {text}; font-size: {f13}px; font-weight: bold; background: transparent;
            }}
            QLabel#WishlistMeta {{
                color: {sub_text}; font-size: {f11}px; background: transparent;
            }}
            QCheckBox#WishlistPartCheck {{
                color: {text}; font-size: {f11}px; spacing: 4px; background: transparent;
            }}
            """
        )
        if hasattr(self, "_omnibox_popup"):
            self._omnibox_popup.apply_theme(self._theme_colors, self._font_px)

    def _set_filter(self, key: str) -> None:
        self._active_filter = key
        for k, btn in self._filter_btns.items():
            btn.setChecked(k == key)
        self.refresh_view()

    def _reset_filters(self) -> None:
        self._active_filter = "all"
        self._show_archived = False
        self._btn_archived.setChecked(False)
        for k, btn in self._filter_btns.items():
            btn.setChecked(k == "all")
        self.refresh_view()

    def _copy_wishlist_text(self, text: str) -> None:
        val = str(text or "").strip()
        if not val:
            return
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(val)
        self._lbl_copy_toast.setText(_t(self._lang, f"✓ 已复制：{val}", f"✓ Copied: {val}"))
        self._lbl_copy_toast.show()
        self._copy_toast_timer.start(1600)

    def _on_wishlist_card_context_menu(self, card: QWidget, pos, it: WishlistItem) -> None:
        from src.settings_manager import build_themed_menu_qss

        lang = self._lang
        menu = QMenu(card)
        menu.setStyleSheet(build_themed_menu_qss(self._theme_colors, self._fpx(12)))
        if it.name_zh:
            act_zh = menu.addAction(_t(lang, f"📋 复制中文名：{it.name_zh}", f"📋 Copy ZH: {it.name_zh}"))
            act_zh.triggered.connect(lambda _c=False, t=it.name_zh: self._copy_wishlist_text(t))
        if it.name_en:
            act_en = menu.addAction(_t(lang, f"📋 复制英文名：{it.name_en}", f"📋 Copy EN: {it.name_en}"))
            act_en.triggered.connect(lambda _c=False, t=it.name_en: self._copy_wishlist_text(t))
        if it.slug:
            menu.addSeparator()
            act_mk = menu.addAction(_t(lang, "💰 立即市场查价", "💰 Check Market Price"))
            act_mk.triggered.connect(lambda _c=False, s=it.slug: self.open_market_item_requested.emit(s))
        menu.exec(card.mapToGlobal(pos))
        menu.deleteLater()

    def _on_toggle_archived(self, checked: bool) -> None:
        self._show_archived = bool(checked)
        self.refresh_view()

    def _toggle_inline_target_editor(self, item_id: str) -> None:
        self._editing_target_id = None if self._editing_target_id == item_id else item_id
        self.refresh_view()

    def _make_badge(self, text: str, color_hex: str, parent: Optional[QWidget] = None) -> QLabel:
        lbl = QLabel(text, parent)
        lbl.setStyleSheet(
            f"QLabel {{ background-color: {_rgba_str(color_hex, 0.18)}; "
            f"color: {color_hex}; border: 1px solid {_rgba_str(color_hex, 0.55)}; "
            f"border-radius: 4px; padding: 1px 6px; font-size: {self._fpx(10)}px; font-weight: bold; }}"
        )
        lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        return lbl

    def refresh_view(self) -> None:
        saved_scroll = self._scroll.verticalScrollBar().value() if hasattr(self, "_scroll") else 0
        lang = self._lang
        all_items = self._store.list_items(include_archived=self._show_archived)
        active_only = [it for it in all_items if not it.archived]

        # Update chip counts (rotation_item chip also includes Baro-trackable market/mod items)
        counts = {"all": len(all_items)}
        for t_key in ("prime_set", "market_item", "relic", "resource"):
            counts[t_key] = sum(1 for it in all_items if it.item_type == t_key)
        counts["rotation_item"] = sum(
            1 for it in all_items if it.item_type == "rotation_item" or it.is_baro_trackable()
        )

        chip_labels = {
            "all": (_t(lang, "全部", "All"), counts["all"]),
            "prime_set": (_t(lang, "Prime 进度", "Prime Sets"), counts["prime_set"]),
            "market_item": (_t(lang, "市场盯盘", "Market"), counts["market_item"]),
            "rotation_item": (_t(lang, "轮换等待", "Rotation"), counts["rotation_item"]),
            "relic": (_t(lang, "遗物", "Relics"), counts["relic"]),
            "resource": (_t(lang, "材料", "Resources"), counts["resource"]),
        }
        filter_glyphs = {
            "all": "sparkle",
            "prime_set": "crown",
            "market_item": "chart",
            "rotation_item": "refresh",
            "relic": "gem",
            "resource": "flask",
        }
        im = IconManager.instance()
        accent_hex = str(self._theme_colors.get("accent", "#D62828"))
        text_hex = str(self._theme_colors.get("text", "#181818"))
        self._btn_archived.setIconSize(QSize(14, 14))
        self._btn_archived.setIcon(
            im.get_mono_glyph_icon("box", size=14, color_hex=accent_hex if self._btn_archived.isChecked() else text_hex)
        )
        for k, (lbl, cnt) in chip_labels.items():
            btn = self._filter_btns.get(k)
            if btn is not None:
                btn.setToolTip(f"{lbl} ({cnt})")
                ic_color = accent_hex if btn.isChecked() else text_hex
                btn.setIconSize(QSize(15, 15))
                btn.setIcon(im.get_mono_glyph_icon(filter_glyphs.get(k, "sparkle"), size=15, color_hex=ic_color))
                if self._compact_toolbar:
                    btn.setText(f"{cnt}" if cnt > 0 else "")
                else:
                    btn.setText(f"{lbl} ({cnt})")

        # 1. Actionable Now section
        actionable = self._store.evaluate_actionable_items(self._worldstate_snapshot)
        self._action_frame.setUpdatesEnabled(False)
        try:
            _clear_layout(self._action_list_lay)
            if actionable:
                self._action_frame.setVisible(True)
                self._lbl_action_title.setText(
                    _t(
                        lang,
                        f"⚡ 当前可行动 ({len(actionable)})",
                        f"⚡ Actionable Now ({len(actionable)})",
                    )
                )
                for act in actionable:
                    self._action_list_lay.addWidget(self._build_actionable_row(act))
            else:
                self._action_frame.setVisible(False)
        finally:
            self._action_frame.setUpdatesEnabled(True)

        # 2. Filtered Card List
        q = self._inp_search.text().strip().lower()
        filtered: List[WishlistItem] = []
        for it in all_items:
            if self._active_filter != "all":
                if self._active_filter == "rotation_item":
                    if it.item_type != "rotation_item" and not it.is_baro_trackable():
                        continue
                elif it.item_type != self._active_filter:
                    continue
            if q:
                hay = f"{it.name_zh} {it.name_en} {it.slug} {it.notes}".lower()
                if q not in hay:
                    continue
            filtered.append(it)

        self._card_widgets_by_id = {}
        self._list_container.setUpdatesEnabled(False)
        try:
            _clear_layout(self._list_lay)
            if not filtered:
                empty = QLabel(
                    _t(
                        lang,
                        "愿望单暂无匹配目标。\n可直接在顶部搜索框输入中英文查找并一键添加，或在市场查价 / 虚空商人 / 材料图鉴中点击 ♡ 收藏。",
                        "No matching wishlist targets.\nType directly in the top search bar to find & add, or press ♡ in Market / Baro / Resources.",
                    ),
                    self._list_container,
                )
                empty.setObjectName("WishlistMeta")
                empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
                empty.setWordWrap(True)
                self._list_lay.addStretch(1)
                self._list_lay.addWidget(empty)
                if self._active_filter != "all" or self._show_archived:
                    btn_reset = QPushButton(
                        _t(lang, "✕ 清空筛选", "✕ Clear Filters"),
                        self._list_container,
                    )
                    btn_reset.setObjectName("WishlistSmallBtn")
                    btn_reset.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_reset.clicked.connect(self._reset_filters)
                    self._list_lay.addWidget(btn_reset, 0, Qt.AlignmentFlag.AlignHCenter)
                self._list_lay.addStretch(1)
                return

            actionable_ids: Dict[str, ActionableStatus] = {}
            for a in actionable:
                actionable_ids.setdefault(a.item.id, a)
            for it in filtered:
                card = self._build_item_card(it, actionable_ids.get(it.id))
                self._card_widgets_by_id[it.id] = card
                if it.id == self._highlighted_item_id:
                    card.setStyleSheet(
                        f"QFrame#WishlistItemCard {{ border: 1.5px solid {self._theme_colors['accent']}; "
                        f"background-color: {_rgba_str(self._theme_colors['accent'], 0.14)}; }}"
                    )
                self._list_lay.addWidget(card)
            self._list_lay.addStretch(1)
        finally:
            self._list_container.setUpdatesEnabled(True)

        def _restore_scroll(v: int = saved_scroll) -> None:
            try:
                sb = self._scroll.verticalScrollBar()
                sb.setValue(min(max(0, v), sb.maximum()))
            except RuntimeError:
                pass

        QTimer.singleShot(0, _restore_scroll)

    def _build_actionable_row(self, act: ActionableStatus) -> QWidget:
        lang = self._lang
        it = act.item
        row_w = QFrame(self._action_frame)
        row_w.setStyleSheet(
            "QFrame { background-color: rgba(0, 0, 0, 0.18); border-radius: 6px; }"
        )
        lay = QHBoxLayout(row_w)
        lay.setContentsMargins(8, 5, 8, 5)
        lay.setSpacing(8)

        ic = IconManager.instance().create_clickable_icon(
            it.effective_icon_category(),
            it.display_name(lang),
            thumb_url=it.thumb_url,
            image_url=it.image_url,
            wiki_name=it.wiki_name or it.name_en,
            en_name=it.name_en,
            zh_name=it.name_zh,
            size=20,
            lang=lang,
            theme_colors=self._theme_colors,
            parent=row_w,
        )
        lay.addWidget(ic, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addWidget(self._make_badge(act.badge_zh if _is_zh(lang) else act.badge_en, act.accent_color, parent=row_w))

        ttl = QLabel(it.display_name(lang), row_w)
        ttl.setObjectName("WishlistItemTitle")
        lay.addWidget(ttl)

        reason = QLabel(act.reason_zh if _is_zh(lang) else act.reason_en, row_w)
        reason.setObjectName("WishlistMeta")
        lay.addWidget(reason, stretch=1)

        if it.item_type == "market_item" and it.slug:
            btn_go = QPushButton(_t(lang, "去查价", "Check Price"), row_w)
            btn_go.setObjectName("WishlistSmallBtn")
            btn_go.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_go.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_go.clicked.connect(lambda _c=False, s=it.slug: self.open_market_item_requested.emit(s))
            lay.addWidget(btn_go)
        if it.item_type == "prime_set" and it.is_prime_complete:
            btn_arch = QPushButton(_t(lang, "✓ 一键归档", "✓ Archive"), row_w)
            btn_arch.setObjectName("WishlistSmallBtn")
            btn_arch.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_arch.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_arch.clicked.connect(lambda _c=False, iid=it.id: self._store.archive_item(iid, True))
            lay.addWidget(btn_arch)
        elif it.item_type == "rotation_item" or act.source_kind == "baro":
            btn_got = QPushButton(_t(lang, "✓ 已获得", "✓ Obtained"), row_w)
            btn_got.setObjectName("WishlistSmallBtn")
            btn_got.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_got.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_got.clicked.connect(lambda _c=False, iid=it.id: self._store.mark_obtained(iid, True))
            lay.addWidget(btn_got)

        return row_w

    def _build_item_card(self, it: WishlistItem, act: Optional[ActionableStatus]) -> QFrame:
        lang = self._lang
        card = QFrame(self._list_container)
        card.setObjectName("WishlistItemCard")
        outer = QVBoxLayout(card)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(6)
        card.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        card.customContextMenuRequested.connect(
            lambda pos, c=card, item=it: self._on_wishlist_card_context_menu(c, pos, item)
        )

        # Top row: Icon + Name + Type Badge + Status + Quick Actions
        top = QHBoxLayout()
        top.setSpacing(8)

        ic = IconManager.instance().create_clickable_icon(
            it.effective_icon_category(),
            it.display_name(lang),
            thumb_url=it.thumb_url,
            image_url=it.image_url,
            wiki_name=it.wiki_name or it.name_en,
            en_name=it.name_en,
            zh_name=it.name_zh,
            size=20,
            lang=lang,
            theme_colors=self._theme_colors,
            parent=card,
        )
        top.addWidget(ic, 0, Qt.AlignmentFlag.AlignVCenter)

        title = QLabel(it.display_name(lang), card)
        title.setObjectName("WishlistItemTitle")
        top.addWidget(title)

        type_badge_map = {
            "prime_set": (_t(lang, "Prime 套装", "Prime Set"), "#F5C542"),
            "market_item": (_t(lang, "市场盯盘", "Market"), "#38BDF8"),
            "rotation_item": (self._rotation_source_label(it.rotation_source), "#A78BFA"),
            "relic": (_t(lang, "遗物", "Relic"), "#FBBF24"),
            "resource": (_t(lang, "材料", "Resource"), "#81C784"),
        }
        tb_txt, tb_col = type_badge_map.get(it.item_type, (it.item_type, "#94A3B8"))
        top.addWidget(self._make_badge(tb_txt, tb_col, parent=card))

        is_baro_trk = it.is_baro_trackable()
        baro_live_entry = self._store.find_live_baro_entry(it, self._worldstate_snapshot) if is_baro_trk else None
        if is_baro_trk and it.item_type != "rotation_item":
            if baro_live_entry is not None:
                top.addWidget(self._make_badge(_t(lang, "🔥 奸商本期在售", "🔥 Baro Live"), "#F5C542", parent=card))
            else:
                b_lbl = (
                    _t(lang, "🔔 奸商轮换", "🔔 Baro Alert")
                    if it.baro_notify_enabled
                    else _t(lang, "🔕 奸商轮换", "🔕 Baro Muted")
                )
                b_col = "#F5C542" if it.baro_notify_enabled else "#94A3B8"
                top.addWidget(self._make_badge(b_lbl, b_col, parent=card))

        if it.item_type == "prime_set" and it.parts:
            prog_col = "#34D399" if it.is_prime_complete else "#F5C542"
            top.addWidget(self._make_badge(it.progress_text, prog_col, parent=card))

        if act is not None and not (is_baro_trk and it.item_type != "rotation_item" and act.source_kind == "baro"):
            top.addWidget(self._make_badge(act.badge_zh if _is_zh(lang) else act.badge_en, act.accent_color, parent=card))

        if it.archived:
            top.addWidget(self._make_badge(_t(lang, "已归档", "Archived"), "#64748B", parent=card))

        top.addStretch(1)

        # Contextual status & action buttons
        if is_baro_trk and not it.archived:
            btn_bn = QPushButton(
                _t(lang, "🔔 商人提醒", "🔔 Baro On") if it.baro_notify_enabled else _t(lang, "🔕 已静音", "🔕 Muted"),
                card,
            )
            btn_bn.setObjectName("WishlistSmallBtn")
            btn_bn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_bn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_bn.setToolTip(
                _t(
                    lang,
                    "虚空商人到货提醒已开启（点击关闭）" if it.baro_notify_enabled else "虚空商人到货提醒已关闭（点击开启）",
                    "Baro arrival alert ON (click to mute)" if it.baro_notify_enabled else "Baro arrival alert OFF (click to enable)",
                )
            )
            btn_bn.clicked.connect(
                lambda _c=False, iid=it.id, nxt=not it.baro_notify_enabled: self._store.set_baro_notify_enabled(iid, nxt)
            )
            top.addWidget(btn_bn)

        if it.item_type == "market_item":
            if it.last_sell_price is not None:
                st = QLabel(_t(lang, f"当前 {it.last_sell_price}", f"Now {it.last_sell_price}"), card)
                st.setObjectName("WishlistMeta")
                top.addWidget(st)
            if it.slug and not it.archived:
                if it.target_price is not None:
                    sym = "≥" if it.target_direction == "sell_above" else "≤"
                    tp_txt = _t(lang, f"目标 {sym}{it.target_price} ✎", f"Target {sym}{it.target_price} ✎")
                else:
                    tp_txt = _t(lang, "+ 目标价", "+ Target")
                btn_tp = QPushButton(tp_txt, card)
                btn_tp.setObjectName("WishlistSmallBtn")
                btn_tp.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_tp.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_tp.setToolTip(_t(lang, "点击编辑目标买入价（0 为清除）", "Click to edit target buy price (0 to clear)"))
                btn_tp.clicked.connect(lambda _c=False, iid=it.id: self._toggle_inline_target_editor(iid))
                top.addWidget(btn_tp)
            elif it.target_price is not None:
                sym = "≥" if it.target_direction == "sell_above" else "≤"
                st_tp = QLabel(_t(lang, f"目标 {sym}{it.target_price}", f"Target {sym}{it.target_price}"), card)
                st_tp.setObjectName("WishlistMeta")
                top.addWidget(st_tp)
            if it.slug:
                btn_m = QPushButton(_t(lang, "查价", "Price"), card)
                btn_m.setObjectName("WishlistSmallBtn")
                btn_m.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_m.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_m.clicked.connect(lambda _c=False, s=it.slug: self.open_market_item_requested.emit(s))
                top.addWidget(btn_m)
            if is_baro_trk and not it.archived:
                btn_got = QPushButton(_t(lang, "✓ 已获得", "✓ Obtained"), card)
                btn_got.setObjectName("WishlistSmallBtn")
                btn_got.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_got.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_got.setToolTip(
                    _t(lang, "标记已获得并自动同步到虚空商人已拥有列表", "Mark obtained & sync to Baro Owned list")
                )
                btn_got.clicked.connect(lambda _c=False, iid=it.id: self._store.mark_obtained(iid, True))
                top.addWidget(btn_got)

        elif it.item_type == "rotation_item":
            is_valence = it.rotation_source in ("coda", "tenet")
            if is_valence and not it.archived:
                v_parts: List[str] = []
                if it.target_element:
                    v_parts.append(_element_label(it.target_element, lang))
                if it.min_bonus_pct:
                    v_parts.append(f"≥{it.min_bonus_pct:.0f}%")
                v_txt = (" · ".join(v_parts) + " ✎") if v_parts else _t(lang, "+ 期望加成", "+ Valence")
                btn_v = QPushButton(v_txt, card)
                btn_v.setObjectName("WishlistSmallBtn")
                btn_v.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_v.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_v.setToolTip(_t(lang, "点击编辑期望元素与最低加成%", "Click to edit target element & min bonus %"))
                btn_v.clicked.connect(lambda _c=False, iid=it.id: self._toggle_inline_target_editor(iid))
                top.addWidget(btn_v)
            else:
                conds: List[str] = []
                if it.target_element:
                    conds.append(_element_label(it.target_element, lang))
                if it.min_bonus_pct:
                    conds.append(f"≥{it.min_bonus_pct:.0f}%")
                if it.ducats > 0:
                    conds.append(f"{it.ducats:,} " + _t(lang, "杜卡德", "Ducats"))
                if conds:
                    st = QLabel(" · ".join(conds), card)
                    st.setObjectName("WishlistMeta")
                    top.addWidget(st)
            if not it.archived:
                btn_got = QPushButton(_t(lang, "✓ 已获得", "✓ Obtained"), card)
                btn_got.setObjectName("WishlistSmallBtn")
                btn_got.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_got.setCursor(Qt.CursorShape.PointingHandCursor)
                if it.rotation_source == "baro":
                    btn_got.setToolTip(
                        _t(lang, "标记已获得并自动同步到虚空商人已拥有列表", "Mark obtained & sync to Baro Owned list")
                    )
                btn_got.clicked.connect(lambda _c=False, iid=it.id: self._store.mark_obtained(iid, True))
                top.addWidget(btn_got)

        elif it.item_type == "prime_set" and it.is_prime_complete and not it.archived:
            btn_arch = QPushButton(_t(lang, "✓ 一键归档", "✓ Archive"), card)
            btn_arch.setObjectName("WishlistSmallBtn")
            btn_arch.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_arch.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_arch.clicked.connect(lambda _c=False, iid=it.id: self._store.archive_item(iid, True))
            top.addWidget(btn_arch)

        elif it.item_type == "relic":
            btn_rel = QPushButton(_t(lang, "查看遗物", "View Relic"), card)
            btn_rel.setObjectName("WishlistSmallBtn")
            btn_rel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_rel.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_rel.clicked.connect(lambda _c=False, rn=it.name_en: self.open_relic_requested.emit(rn))
            top.addWidget(btn_rel)

        elif it.item_type == "resource":
            res_entry = self._resources_by_id.get(it.resource_id)
            w_url = it.wiki_url or (res_entry.wiki_url if res_entry else "")
            if w_url:
                btn_w = QPushButton("🔗 Wiki", card)
                btn_w.setObjectName("WishlistSmallBtn")
                btn_w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_w.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_w.clicked.connect(lambda _c=False, u=w_url: self.open_url_requested.emit(u))
                top.addWidget(btn_w)

        if it.archived:
            btn_rest = QPushButton(_t(lang, "恢复", "Restore"), card)
            btn_rest.setObjectName("WishlistSmallBtn")
            btn_rest.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_rest.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_rest.clicked.connect(lambda _c=False, iid=it.id: self._store.archive_item(iid, False))
            top.addWidget(btn_rest)

        btn_del = QPushButton("✕", card)
        btn_del.setObjectName("WishlistSmallBtn")
        btn_del.setFixedWidth(26)
        btn_del.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_del.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_del.setToolTip(_t(lang, "从愿望单移除", "Remove from wishlist"))
        btn_del.clicked.connect(lambda _c=False, iid=it.id: self._store.remove_item(iid))
        top.addWidget(btn_del)

        outer.addLayout(top)

        # Inline target editor strip (replaces pre-add dialog options)
        if self._editing_target_id == it.id and not it.archived:
            if it.item_type == "market_item" and it.slug:
                ed_row = QHBoxLayout()
                ed_row.setContentsMargins(24, 2, 0, 2)
                ed_row.setSpacing(6)
                ed_lbl = QLabel(_t(lang, "目标买入价 (≤，0=清除)：", "Target Buy Price (≤, 0=clear):"), card)
                ed_lbl.setObjectName("WishlistMeta")
                ed_row.addWidget(ed_lbl)
                spn = QSpinBox(card)
                spn.setRange(0, 99999)
                spn.setValue(int(it.target_price or 0))
                spn.setFixedWidth(90)
                ed_row.addWidget(spn)

                def _save_tp(iid: str = it.id, spin: QSpinBox = spn, tdir: str = it.target_direction) -> None:
                    val = spin.value()
                    self._editing_target_id = None
                    self._store.update_market_target(iid, val if val > 0 else None, target_direction=tdir)

                btn_ok = QPushButton(_t(lang, "保存", "Save"), card)
                btn_ok.setObjectName("WishlistSmallBtn")
                btn_ok.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_ok.clicked.connect(_save_tp)
                ed_row.addWidget(btn_ok)

                btn_cancel = QPushButton(_t(lang, "取消", "Cancel"), card)
                btn_cancel.setObjectName("WishlistSmallBtn")
                btn_cancel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_cancel.clicked.connect(lambda _c=False, iid=it.id: self._toggle_inline_target_editor(iid))
                ed_row.addWidget(btn_cancel)
                ed_row.addStretch(1)
                outer.addLayout(ed_row)
            elif it.item_type == "rotation_item" and it.rotation_source in ("coda", "tenet"):
                ed_row = QHBoxLayout()
                ed_row.setContentsMargins(24, 2, 0, 2)
                ed_row.setSpacing(6)
                lbl_el = QLabel(_t(lang, "元素：", "Element:"), card)
                lbl_el.setObjectName("WishlistMeta")
                ed_row.addWidget(lbl_el)
                cmb = QComboBox(card)
                for code, zh, en in VALENCE_ELEMENTS:
                    cmb.addItem(zh if _is_zh(lang) else en, code)
                cur_idx = cmb.findData(it.target_element or "")
                if cur_idx >= 0:
                    cmb.setCurrentIndex(cur_idx)
                ed_row.addWidget(cmb)

                lbl_pct = QLabel(_t(lang, "最低加成%：", "Min %:"), card)
                lbl_pct.setObjectName("WishlistMeta")
                ed_row.addWidget(lbl_pct)
                spn_p = QSpinBox(card)
                spn_p.setRange(0, 60)
                spn_p.setSingleStep(5)
                spn_p.setSuffix("%")
                spn_p.setValue(int(round(it.min_bonus_pct or 0)))
                spn_p.setFixedWidth(74)
                ed_row.addWidget(spn_p)

                def _save_val(iid: str = it.id, cbox: QComboBox = cmb, spin: QSpinBox = spn_p) -> None:
                    el = str(cbox.currentData() or "")
                    pct = float(spin.value()) if spin.value() > 0 else None
                    self._editing_target_id = None
                    self._store.update_rotation_target(iid, target_element=el, min_bonus_pct=pct)

                btn_ok = QPushButton(_t(lang, "保存", "Save"), card)
                btn_ok.setObjectName("WishlistSmallBtn")
                btn_ok.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_ok.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_ok.clicked.connect(_save_val)
                ed_row.addWidget(btn_ok)

                btn_cancel = QPushButton(_t(lang, "取消", "Cancel"), card)
                btn_cancel.setObjectName("WishlistSmallBtn")
                btn_cancel.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_cancel.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_cancel.clicked.connect(lambda _c=False, iid=it.id: self._toggle_inline_target_editor(iid))
                ed_row.addWidget(btn_cancel)
                ed_row.addStretch(1)
                outer.addLayout(ed_row)

        # Secondary row: Prime part checkboxes + expandable Relic drop lists
        if it.item_type == "prime_set" and it.parts:
            parts_wrap = QVBoxLayout()
            parts_wrap.setContentsMargins(24, 2, 0, 0)
            parts_wrap.setSpacing(4)
            for p in it.parts:
                pkey = f"{it.id}:{p.slug}"
                is_exp = pkey in self._expanded_part_keys
                p_row = QHBoxLayout()
                p_row.setSpacing(6)
                cb = QCheckBox(
                    p.short_part_label(it.name_en, it.name_zh, lang),
                    card,
                )
                cb.setObjectName("WishlistPartCheck")
                cb.setChecked(bool(p.owned))
                cb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                cb.setCursor(Qt.CursorShape.PointingHandCursor)
                if p.plat_price:
                    cb.setToolTip(
                        _t(lang, f"{p.display_name(lang)} · 均价 {p.plat_price:g}", f"{p.display_name(lang)} · Avg {p.plat_price:g}")
                    )
                cb.toggled.connect(
                    lambda chk, iid=it.id, ps=p.slug: self._store.toggle_prime_part(iid, ps, bool(chk))
                )
                p_row.addWidget(cb)

                btn_exp = QPushButton(
                    _t(lang, "▼ 收起遗物" if is_exp else "▶ 掉落遗物", "▼ Hide Relics" if is_exp else "▶ Drop Relics"),
                    card,
                )
                btn_exp.setObjectName("WishlistSmallBtn")
                btn_exp.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_exp.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_exp.clicked.connect(lambda _c=False, k=pkey: self._toggle_part_relics(k))
                p_row.addWidget(btn_exp)
                p_row.addStretch(1)
                parts_wrap.addLayout(p_row)

                if is_exp:
                    parts_wrap.addWidget(
                        self._build_part_relics_panel(
                            slug=p.slug,
                            name_en=p.name_en,
                            name_zh=p.name_zh,
                            parent=card,
                        )
                    )
            outer.addLayout(parts_wrap)

        elif it.item_type == "market_item" and _is_standalone_prime_part(it.name_en, it.slug):
            pkey = f"part:{it.id}"
            is_exp = pkey in self._expanded_part_keys
            p_row = QHBoxLayout()
            p_row.setContentsMargins(24, 2, 0, 0)
            btn_exp = QPushButton(
                _t(lang, "▼ 收起掉落遗物" if is_exp else "▶ 查看掉落遗物", "▼ Hide Drop Relics" if is_exp else "▶ View Drop Relics"),
                card,
            )
            btn_exp.setObjectName("WishlistSmallBtn")
            btn_exp.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_exp.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_exp.clicked.connect(lambda _c=False, k=pkey: self._toggle_part_relics(k))
            p_row.addWidget(btn_exp)
            p_row.addStretch(1)
            outer.addLayout(p_row)
            if is_exp:
                outer.addWidget(
                    self._build_part_relics_panel(
                        slug=it.slug,
                        name_en=it.name_en,
                        name_zh=it.name_zh,
                        parent=card,
                    )
                )

        elif it.item_type in ("market_item", "rotation_item") and (
            it.effective_icon_category() == "mod"
            or ModDropRepository.instance().get_mod(it.name_en) is not None
        ):
            mod_info = ModDropRepository.instance().get_mod_sources(it.name_en or it.slug)
            mkey = f"mod:{it.id}"
            is_exp = mkey in self._expanded_part_keys
            m_row = QHBoxLayout()
            m_row.setContentsMargins(24, 2, 0, 0)
            m_row.setSpacing(6)
            btn_exp = QPushButton(
                _t(lang, "▼ 收起获取途径" if is_exp else "▶ 获取途径", "▼ Hide Sources" if is_exp else "▶ Drop Sources"),
                card,
            )
            btn_exp.setObjectName("WishlistSmallBtn")
            btn_exp.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_exp.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_exp.clicked.connect(lambda _c=False, k=mkey: self._toggle_part_relics(k))
            m_row.addWidget(btn_exp)
            if mod_info and mod_info.get("baro_live"):
                m_row.addWidget(self._make_badge(_t(lang, "🔥 奸商本期在售", "🔥 Baro Live"), "#F5C542", parent=card))
            m_row.addStretch(1)
            outer.addLayout(m_row)
            if is_exp:
                outer.addWidget(self._build_mod_sources_panel(it, mod_info, parent=card))

        elif it.item_type == "resource":
            res_e = self._resources_by_id.get(it.resource_id) or self._resources_by_en.get(
                (it.name_en or "").strip().lower()
            )
            if _is_zh(lang):
                t1_title = it.top1_title
                t1_loc = it.top1_location
                if not t1_title and res_e is not None and res_e.top_methods:
                    t1_title = res_e.top_methods[0].title
                    t1_loc = res_e.top_methods[0].location
            else:
                if res_e is not None and res_e.top_methods:
                    t1_title = res_e.top_methods[0].title_en or res_e.top_methods[0].title
                    t1_loc = res_e.top_methods[0].location_en or res_e.top_methods[0].location
                else:
                    t1_title = it.top1_title
                    t1_loc = it.top1_location
            if t1_title or t1_loc:
                tip_txt = f"Top 1: {t1_title}" + (f" · {t1_loc}" if t1_loc else "")
                lbl_tip = QLabel(tip_txt, card)
                lbl_tip.setObjectName("WishlistMeta")
                lbl_tip.setWordWrap(True)
                lbl_tip.setContentsMargins(26, 0, 0, 0)
                outer.addWidget(lbl_tip)

        return card

    def _toggle_part_relics(self, part_key: str) -> None:
        if part_key in self._expanded_part_keys:
            self._expanded_part_keys.remove(part_key)
        else:
            self._expanded_part_keys.add(part_key)
        self.refresh_view()

    def _build_part_relics_panel(
        self,
        *,
        slug: str,
        name_en: str,
        name_zh: str,
        parent: QWidget,
    ) -> QFrame:
        """Render accordion list of relics dropping a Prime part; clicking any jumps to Relic tab."""
        lang = self._lang
        panel = QFrame(parent)
        panel.setStyleSheet(
            "QFrame { background-color: rgba(0, 0, 0, 0.22); border: 1px solid rgba(255, 255, 255, 0.12); border-radius: 6px; }"
        )
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)

        hits = RelicRepository.instance().find_relics_for_part(
            slug=slug,
            name_en=name_en,
            name_zh=name_zh,
        )
        if not hits:
            empty = QLabel(
                _t(
                    lang,
                    "暂无遗物掉落记录（可先前往「遗物」标签页同步最新遗物库）。",
                    "No relic drops found (open 'Relics' tab to sync the relic catalog).",
                ),
                panel,
            )
            empty.setObjectName("WishlistMeta")
            empty.setWordWrap(True)
            lay.addWidget(empty)
            return panel

        for rec, drop in hits[:10]:
            row = QFrame(panel)
            row.setCursor(Qt.CursorShape.PointingHandCursor)
            row.setStyleSheet(
                "QFrame { background: transparent; border-radius: 4px; } "
                "QFrame:hover { background-color: rgba(255, 255, 255, 0.08); }"
            )
            rl = QHBoxLayout(row)
            rl.setContentsMargins(4, 2, 4, 2)
            rl.setSpacing(6)

            pm = IconManager.instance().get_text_icon(rec.icon_category(), size=16)
            ic_lbl = QLabel(row)
            ic_lbl.setPixmap(pm)
            ic_lbl.setFixedSize(16, 16)
            rl.addWidget(ic_lbl)

            r_name = QLabel(rec.display_name(lang), row)
            r_name.setStyleSheet(f"color: {self._theme_colors['text']}; font-size: {self._fpx(11)}px; font-weight: bold; background: transparent;")
            rl.addWidget(r_name)

            rar_col = RARITY_COLORS.get(drop.rarity, "#CBD5E1")
            rar_txt = RARITY_ZH.get(drop.rarity, drop.rarity) if _is_zh(lang) else drop.rarity
            rl.addWidget(self._make_badge(rar_txt, rar_col, parent=row))

            st_txt, st_col = rec.status_label(lang)
            rl.addWidget(self._make_badge(st_txt, st_col, parent=row))

            rl.addStretch(1)
            jump_lbl = QLabel(_t(lang, "→ 详情", "→ Open"), row)
            jump_lbl.setObjectName("WishlistMeta")
            rl.addWidget(jump_lbl)

            def _jump(ev: Any, rn: str = rec.name_en) -> None:
                if ev.button() == Qt.MouseButton.LeftButton:
                    self.open_relic_requested.emit(rn)

            row.setCursor(Qt.CursorShape.PointingHandCursor)
            row.mousePressEvent = _jump  # type: ignore[method-assign]
            lay.addWidget(row)

        return panel

    def _build_mod_sources_panel(
        self,
        it: WishlistItem,
        mod_info: Optional[Dict[str, Any]],
        *,
        parent: QWidget,
    ) -> QFrame:
        """Render grouped Mod acquisition sources + Market Price jump + Wiki link."""
        lang = self._lang
        panel = QFrame(parent)
        panel.setStyleSheet(
            "QFrame { background-color: rgba(0, 0, 0, 0.22); border: 1px solid rgba(255, 255, 255, 0.12); border-radius: 6px; }"
        )
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(5)

        if not mod_info:
            empty = QLabel(
                _t(
                    lang,
                    "暂无本地 Mod 掉落数据（后台正在同步或请点击下方 Wiki 查看）。",
                    "No local Mod drop data yet (syncing in background or check Wiki below).",
                ),
                panel,
            )
            empty.setObjectName("WishlistMeta")
            empty.setWordWrap(True)
            lay.addWidget(empty)
        else:
            grouped = mod_info.get("grouped_sources") or {}
            any_rows = False
            for g in MOD_GROUP_ORDER:
                items_g = grouped.get(g) or []
                if not items_g:
                    continue
                any_rows = True
                g_zh, g_en, g_col = MOD_GROUP_META.get(g, (g, g, "#94A3B8"))
                hdr = QLabel(g_zh if _is_zh(lang) else g_en, panel)
                hdr.setStyleSheet(
                    f"color: {g_col}; font-size: {self._fpx(11)}px; font-weight: bold; background: transparent;"
                )
                lay.addWidget(hdr)
                for src in items_g:
                    row = QHBoxLayout()
                    row.setContentsMargins(8, 0, 4, 0)
                    row.setSpacing(6)
                    if src.baro_live:
                        row.addWidget(self._make_badge(_t(lang, "🔥 奸商本期在售", "🔥 Baro Live"), "#F5C542", parent=panel))
                    loc_lbl = QLabel(src.display_location(lang), panel)
                    loc_lbl.setStyleSheet(
                        f"color: {self._theme_colors['text']}; font-size: {self._fpx(11)}px; background: transparent;"
                    )
                    loc_lbl.setWordWrap(True)
                    row.addWidget(loc_lbl, stretch=1)
                    if src.chance is not None and 0 < src.chance < 100.0:
                        ch_lbl = QLabel(f"{src.chance:.2g}%", panel)
                        ch_lbl.setStyleSheet(
                            f"color: #34D399; font-size: {self._fpx(11)}px; font-weight: bold; background: transparent;"
                        )
                        row.addWidget(ch_lbl)
                    lay.addLayout(row)
            if not any_rows:
                empty = QLabel(
                    _t(lang, "暂无已知常规掉落（可能为剧情/登录奖励或绝版活动 Mod）。", "No standard drops (quest/login/event Mod)."),
                    panel,
                )
                empty.setObjectName("WishlistMeta")
                lay.addWidget(empty)

        # Action footer: Market reference price + Jump to Market + Wiki link
        footer = QHBoxLayout()
        footer.setSpacing(6)
        wm_slug = (mod_info.get("wm_slug") if mod_info else "") or it.slug
        tradable = bool(mod_info.get("tradable", bool(wm_slug))) if mod_info else bool(wm_slug)
        if tradable and wm_slug:
            if it.last_sell_price is not None:
                p_lbl = QLabel(_t(lang, f"参考价 {it.last_sell_price}", f"Ref {it.last_sell_price}"), panel)
                p_lbl.setStyleSheet(
                    f"color: #38BDF8; font-size: {self._fpx(11)}px; font-weight: bold; background: transparent;"
                )
                footer.addWidget(p_lbl)
            btn_mk = QPushButton(_t(lang, "🔍 去市场查价", "🔍 Check Market Price"), panel)
            btn_mk.setObjectName("WishlistSmallBtn")
            btn_mk.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_mk.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_mk.clicked.connect(lambda _c=False, s=wm_slug: self.open_market_item_requested.emit(s))
            footer.addWidget(btn_mk)

        wiki_url = (mod_info.get("wiki_url") if mod_info else "") or (
            f"https://wiki.warframe.com/w/{(it.wiki_name or it.name_en).replace(' ', '_')}"
        )
        btn_wiki = QPushButton("🔗 Wiki", panel)
        btn_wiki.setObjectName("WishlistSmallBtn")
        btn_wiki.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_wiki.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_wiki.clicked.connect(lambda _c=False, u=wiki_url: self.open_url_requested.emit(u))
        footer.addWidget(btn_wiki)
        footer.addStretch(1)
        lay.addLayout(footer)
        return panel

    def _rotation_source_label(self, source: str) -> str:
        lang = self._lang
        return {
            "baro": _t(lang, "虚空商人", "Baro"),
            "circuit_frame": _t(lang, "普通回廊", "Circuit Frame"),
            "circuit_incarnon": _t(lang, "钢铁灵化", "Circuit Incarnon"),
            "coda": _t(lang, "终幕武器", "Coda"),
            "tenet": _t(lang, "信条武器", "Tenet"),
        }.get(source, _t(lang, "轮换", "Rotation"))
