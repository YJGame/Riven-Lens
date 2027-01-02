"""Lightweight Wiki Text Icons + Click-to-Preview HD Popup manager (zero disk cache).

Architecture (strictly read-only, no login required, ZERO disk cache writes):
  1. Static Text Icons (`data/icons/*.png`, 32x32, rendered at 20x20 by default):
     - Returned instantaneously from bundled files + tiny static in-memory map.
     - Zero network requests, keeps list rows compact and crisp.
  2. Click-to-Preview HD Popup (`ItemImagePreviewPopup`):
     - Pure click-triggered (NO hover popup!) via `ClickableTextIcon`.
     - Pure in-memory LRU cache (max 30 HD preview images, freed automatically on exit).
     - On cache miss, fetches HD image asynchronously in a `QThread` managed by
       `QThreadRetainer` with generation anti-staleness, strictly in priority order:
         1) Warframe.market CDN (`https://warframe.market/static/assets/{thumb}`)
         2) WFCD / Warframestat CDN (`https://cdn.warframestat.us/img/{imageName}`)
         3) Direct pre-resolved URL (e.g. `image_url` in `resources_wiki.json`)
         4) Official Warframe Wiki API (`prop=pageimages&piprop=thumbnail&pithumbsize=300`)
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
import threading
import urllib.parse
import urllib.request
from collections import OrderedDict
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence

from PyQt6.QtCore import (
    QCoreApplication,
    QObject,
    QPoint,
    Qt,
    QThread,
    pyqtSignal,
)
from PyQt6.QtGui import QColor, QGuiApplication, QIcon, QImage, QKeyEvent, QMouseEvent, QPainter, QPainterPath, QPen, QPixmap
from PyQt6.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget

from src.data_updater import get_data_dir, resolve_icon_category as _base_resolve_icon_category
from src.ocr_worker import QThreadRetainer
from src.settings_manager import DEFAULT_THEME_PRESET, is_paper_brutal_theme, resolve_theme_colors

WM_ASSET_BASE_URL = "https://warframe.market/static/assets/"
WFCD_CDN_BASE_URL = "https://cdn.warframestat.us/img/"
WIKI_API_BASE_URL = "https://wiki.warframe.com/api.php"

DEFAULT_TEXT_ICON_SIZE = 20
DEFAULT_PREVIEW_IMAGE_SIZE = 200
DEFAULT_MEMORY_LRU_CAPACITY = 30
DEFAULT_HTTP_TIMEOUT_SEC = 10
_USER_AGENT = "WarframeRivenOverlay/3.0 (https://github.com/YJGame/Riven-Lens)"
_WIKI_API_SCHEME = "wiki_api://"

# Canonical static Text Icon keys -> aliases
_TEXT_ICON_ALIASES: Dict[str, str] = {
    # Currencies & consumables
    "plat": "platinum",
    "platinum": "platinum",
    "ducat": "ducats",
    "ducats": "ducats",
    "credit": "credits",
    "credits": "credits",
    "aya": "aya",
    "steel": "steel_essence",
    "steel_essence": "steel_essence",
    "forma": "forma",
    "catalyst": "orokin_catalyst",
    "orokin_catalyst": "orokin_catalyst",
    "reactor": "orokin_reactor",
    "orokin_reactor": "orokin_reactor",
    # Relic eras (unified Fissure <PROJECTION_*> icon family)
    "lith": "relic_lith",
    "lith_relic": "relic_lith",
    "relic_lith": "relic_lith",
    "meso": "relic_meso",
    "meso_relic": "relic_meso",
    "relic_meso": "relic_meso",
    "neo": "relic_neo",
    "neo_relic": "relic_neo",
    "relic_neo": "relic_neo",
    "axi": "relic_axi",
    "axi_relic": "relic_axi",
    "relic_axi": "relic_axi",
    "requiem": "relic_requiem",
    "requiem_relic": "relic_requiem",
    "relic_requiem": "relic_requiem",
    "omnia": "relic_axi",
    "omnia_relic": "relic_axi",
    "vanguard": "relic_axi",
    "vanguard_relic": "relic_axi",
    "relic": "relic_axi",
    "relics": "relic_axi",
    # Navigation / UI monochrome icons (zero disk cache, theme-tintable)
    "void_fissure": "void_fissure",
    "fissure": "void_fissure",
    "fissures": "void_fissure",
    "void": "void_fissure",
    "dt_radiant": "void_fissure",
    "world_time": "world_time",
    "world_cycles": "world_time",
    "hourglass": "world_time",
    "khra": "world_time",
    "nav_worldstate": "nav_worldstate",
    "worldstate": "nav_worldstate",
    "timer": "nav_worldstate",
    "nav_relic": "nav_relic",
    "relic_tab": "nav_relic",
    "nav_search": "nav_search",
    "spectate": "nav_search",
    "market_price": "nav_search",
    "nav_codex": "nav_codex",
    "warsalvag": "nav_codex",
    "raw_salvage": "nav_codex",
    "resource_wiki": "nav_codex",
    "nav_arbitration": "nav_arbitration",
    "hexissigil": "nav_arbitration",
    "arbitration": "nav_arbitration",
    "nav_orders": "nav_orders",
    "bundle": "nav_orders",
    "my_orders": "nav_orders",
    "nav_wishlist": "nav_wishlist",
    "wishlist_heart": "nav_wishlist",
    "wishlist": "nav_wishlist",
    "nav_settings": "nav_settings",
    "settings": "nav_settings",
    "gear": "nav_settings",
    "ws_invasions": "ws_invasions",
    "invasions": "ws_invasions",
    "alert_marker": "ws_invasions",
    "ws_weekly": "ws_weekly",
    "weekly": "ws_weekly",
    "sortie": "ws_weekly",
    "vendor_news": "vendor_news",
    "baro_news": "vendor_news",
    "broadcast": "vendor_news",
    "fass": "fass",
    "vome": "vome",
    # Mod polarity icons (data/icons/polarities/pol_*.png, pure white transparent PNGs for in-memory tint)
    "pol_madurai": "polarities/pol_madurai",
    "madurai": "polarities/pol_madurai",
    "ap_attack": "polarities/pol_madurai",
    "pol_naramon": "polarities/pol_naramon",
    "naramon": "polarities/pol_naramon",
    "ap_tactic": "polarities/pol_naramon",
    "pol_vazarin": "polarities/pol_vazarin",
    "vazarin": "polarities/pol_vazarin",
    "ap_defense": "polarities/pol_vazarin",
    "pol_zenurik": "polarities/pol_zenurik",
    "zenurik": "polarities/pol_zenurik",
    "ap_power": "polarities/pol_zenurik",
    "pol_unairu": "polarities/pol_unairu",
    "unairu": "polarities/pol_unairu",
    "ap_ward": "polarities/pol_unairu",
    "pol_penjaga": "polarities/pol_penjaga",
    "penjaga": "polarities/pol_penjaga",
    "ap_precept": "polarities/pol_penjaga",
    "pol_umbra": "polarities/pol_umbra",
    "umbra": "polarities/pol_umbra",
    "ap_umbra": "polarities/pol_umbra",
    # Item categories (17 exact Wiki Text_Icons <TAG> entries + general)
    "warframe": "warframe",
    "rifle": "rifle",
    "shotgun": "shotgun",
    "bow": "bow",
    "pistol": "pistol",
    "melee": "melee",
    "modular": "modular",
    "amp": "amp",
    "operator": "operator",
    "weapon": "rifle",
    "weapons": "rifle",
    "primary": "rifle",
    "secondary": "pistol",
    "mod": "mod",
    "mods": "mod",
    "arcane": "arcane",
    "arcanes": "arcane",
    "sentinel": "sentinel",
    "companion": "sentinel",
    "archwing": "archwing",
    "necramech": "archwing",
    "cosmetic": "cosmetic",
    "cosmetics": "cosmetic",
    "appearance": "cosmetic",
    "resource": "loot",
    "resources": "loot",
    "loot": "loot",
    "default": "default",
    "blueprint": "modular",
}

# Canonical polarity lookup (supports DE AP_* internal names, English/Chinese names, and symbol shorthands)
_POLARITY_ALIAS_MAP: Dict[str, str] = {
    "madurai": "madurai",
    "pol_madurai": "madurai",
    "ap_attack": "madurai",
    "attack": "madurai",
    "v": "madurai",
    "攻击": "madurai",
    "马杜莱": "madurai",
    "naramon": "naramon",
    "pol_naramon": "naramon",
    "ap_tactic": "naramon",
    "tactic": "naramon",
    "dash": "naramon",
    "bar": "naramon",
    "-": "naramon",
    "—": "naramon",
    "–": "naramon",
    "−": "naramon",
    "战术": "naramon",
    "纳拉蒙": "naramon",
    "vazarin": "vazarin",
    "pol_vazarin": "vazarin",
    "ap_defense": "vazarin",
    "defense": "vazarin",
    "d": "vazarin",
    "防御": "vazarin",
    "瓦扎林": "vazarin",
    "zenurik": "zenurik",
    "pol_zenurik": "zenurik",
    "ap_power": "zenurik",
    "power": "zenurik",
    "=": "zenurik",
    "技能": "zenurik",
    "泽努里克": "zenurik",
    "unairu": "unairu",
    "pol_unairu": "unairu",
    "ap_ward": "unairu",
    "ward": "unairu",
    "r": "unairu",
    "尤奈鲁": "unairu",
    "penjaga": "penjaga",
    "pol_penjaga": "penjaga",
    "ap_precept": "penjaga",
    "precept": "penjaga",
    "y": "penjaga",
    "指令": "penjaga",
    "守护": "penjaga",
    "umbra": "umbra",
    "pol_umbra": "umbra",
    "ap_umbra": "umbra",
    "u": "umbra",
    "暗影": "umbra",
}

POLARITY_DEFAULT_COLOR = "#E6EAF0"
POLARITY_UMBRA_COLOR = "#F0D58C"


def normalize_polarity_key(raw: Optional[str]) -> Optional[str]:
    """Normalize a Warframe polarity identifier (AP_*, name, symbol, ZH) to one of the 7 canonical keys, or None."""
    s = str(raw or "").strip().lower()
    if not s or s in ("universal", "ap_universal", "omni", "any", "o", "·", "none", "unknown"):
        return None
    return _POLARITY_ALIAS_MAP.get(s)


def get_polarity_default_color(raw: Optional[str], *, is_light: bool = False) -> str:
    """Return the default tint HEX for a polarity, adapting contrast for light/dark surfaces."""
    is_umbra = normalize_polarity_key(raw) == "umbra"
    if is_light:
        return "#92400E" if is_umbra else "#1E293B"
    return POLARITY_UMBRA_COLOR if is_umbra else POLARITY_DEFAULT_COLOR


def _norm_lookup_key(text: str) -> str:
    return re.sub(r"[\s·•\-_:：|（）()\[\]【】'\"]+", "", (text or "").strip().lower())


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_BRACKET_TAG_RE = re.compile(r"(?:\[[^\]]*\]|【[^】]*】)")
_LEADING_QTY_X_RE = re.compile(r"^\s*\d[\d,]*\s*[x×]\s*", re.IGNORECASE)
_LEADING_COMMA_QTY_RE = re.compile(r"^\s*\d{1,3}(?:,\d{3})+\s+")
_EN_BEFORE_CJK_PAREN_RE = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9\s'\-&.:]+?)\s*[（(][^()（）]*[\u4e00-\u9fff][^()（）]*[）)]\s*$"
)
_CJK_BEFORE_EN_PAREN_RE = re.compile(
    r"[\u4e00-\u9fff].*?[（(]\s*([A-Za-z0-9][A-Za-z0-9\s'\-&.:]+?)\s*[）)]"
)
_TRAILING_META_PAREN_RE = re.compile(
    r"\s*[（(]\s*(?:装饰|完整|满级|表情|R\d+|Max(?:\s*R\d+)?)\s*[）)]\s*$",
    re.IGNORECASE,
)
_TRAILING_SET_ZH_RE = re.compile(r"\s*(?:一套|整套)\s*$")
_TRAILING_SET_EN_RE = re.compile(r"\s+Set\s*$", re.IGNORECASE)
_TRAILING_BP_EN_RE = re.compile(r"\s+Blueprint\s*$", re.IGNORECASE)
_TRAILING_BP_ZH_RE = re.compile(r"\s*蓝图\s*$")
_TRAILING_RANK_RE = re.compile(r"\s+R\d+\s*$", re.IGNORECASE)


def _strip_display_noise(raw: str, *, strip_blueprint: bool = True) -> str:
    """Clean display suffixes/prefixes and extract English from bilingual formats."""
    s = str(raw or "").strip()
    if not s:
        return ""
    # Strip bracketed rank / tags: [满级 R10], [R0], 【...】
    s = _BRACKET_TAG_RE.sub("", s).strip()
    # Strip leading quantity prefixes: '3x ', '3× ', '25,000 '
    s = _LEADING_QTY_X_RE.sub("", s).strip()
    s = _LEADING_COMMA_QTY_RE.sub("", s).strip()
    # Take first item if combined reward string: 'Orokin Catalyst Blueprint + 25,000 Credits'
    if " + " in s:
        s = s.split(" + ", 1)[0].strip()
    # Bilingual extraction:
    # 1) 'Mag (磁力)' / 'Loki (洛基)' / 'Baro Treasure Box (虚空盈余)' -> 'Mag' / 'Loki' / 'Baro Treasure Box'
    m_en_pre = _EN_BEFORE_CJK_PAREN_RE.match(s)
    if m_en_pre:
        s = m_en_pre.group(1).strip()
    else:
        # 2) '托里德 (Torid)' -> 'Torid'
        m_en_par = _CJK_BEFORE_EN_PAREN_RE.search(s)
        if m_en_par:
            s = m_en_par.group(1).strip()
    # Strip trailing metadata parens like '(装饰)', '（完整）', '(R0)'
    s = _TRAILING_META_PAREN_RE.sub("", s).strip()
    # Strip trailing rank/set/blueprint suffixes
    s = _TRAILING_RANK_RE.sub("", s).strip()
    s = _TRAILING_SET_ZH_RE.sub("", s).strip()
    s = _TRAILING_SET_EN_RE.sub("", s).strip()
    if strip_blueprint:
        s = _TRAILING_BP_EN_RE.sub("", s).strip()
        s = _TRAILING_BP_ZH_RE.sub("", s).strip()
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _smart_title_en(en_key: str) -> str:
    """Title-case a lowercase English dictionary key while preserving apostrophes/acronyms."""
    raw = str(en_key or "").strip()
    if not raw:
        return ""
    if any(ch.isupper() for ch in raw):
        return raw
    small = {"of", "the", "and", "in", "on", "to", "for", "a", "an", "de"}
    parts = raw.split()
    out: List[str] = []
    for i, w in enumerate(parts):
        if i > 0 and w.lower() in small:
            out.append(w.lower())
        elif "'" in w:
            sub = w.split("'")
            out.append("'".join(p.capitalize() if idx == 0 or len(p) > 1 else p.lower() for idx, p in enumerate(sub)))
        else:
            out.append(w.capitalize())
    return " ".join(out)


def _blend_hex(c1_hex: str, c2_hex: str, ratio: float) -> str:
    a = QColor(c1_hex)
    b = QColor(c2_hex)
    r = max(0, min(255, int(round(a.red() * (1.0 - ratio) + b.red() * ratio))))
    g = max(0, min(255, int(round(a.green() * (1.0 - ratio) + b.green() * ratio))))
    bl = max(0, min(255, int(round(a.blue() * (1.0 - ratio) + b.blue() * ratio))))
    return f"#{r:02X}{g:02X}{bl:02X}"


def _resolve_static_icons_dir() -> Path:
    """Locate bundled `data/icons` directory in both source and PyInstaller frozen builds."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        cand = Path(meipass) / "data" / "icons"
        if cand.is_dir():
            return cand
    repo_cand = Path(__file__).resolve().parent.parent / "data" / "icons"
    if repo_cand.is_dir():
        return repo_cand
    return get_data_dir() / "icons"


def _resolve_static_data_file(filename: str) -> Optional[Path]:
    """Locate a static JSON dictionary in writable data dir, frozen bundle, or source tree."""
    candidates: List[Path] = [get_data_dir() / filename]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "data" / filename)
    candidates.append(Path(__file__).resolve().parent.parent / "data" / filename)
    for p in candidates:
        if p.is_file():
            return p
    return None


def _default_http_fetch_bytes(url: str, timeout: int = DEFAULT_HTTP_TIMEOUT_SEC) -> Optional[bytes]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": _USER_AGENT,
            "Accept": "image/png,image/webp,image/jpeg,image/*,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _query_wiki_pageimage_url(
    title: str,
    *,
    thumb_size: int = 300,
    timeout: int = DEFAULT_HTTP_TIMEOUT_SEC,
    fetch_fn: Callable[[str, int], Optional[bytes]],
) -> str:
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "prop": "pageimages",
            "piprop": "thumbnail",
            "pithumbsize": str(max(128, int(thumb_size))),
            "redirects": "1",
            "format": "json",
            "titles": title,
        }
    )
    api_url = f"{WIKI_API_BASE_URL}?{params}"
    raw = fetch_fn(api_url, timeout)
    if not raw:
        return ""
    try:
        payload = json.loads(raw.decode("utf-8"))
        pages = (payload.get("query") or {}).get("pages") or {}
        if isinstance(pages, dict):
            for page in pages.values():
                if not isinstance(page, dict):
                    continue
                thumb = page.get("thumbnail")
                if isinstance(thumb, dict):
                    src = str(thumb.get("source") or "").strip()
                    if src.startswith("http"):
                        return src
    except Exception:
        return ""
    return ""


def _resolve_wiki_api_image_url(
    wiki_title: str,
    *,
    thumb_size: int = 300,
    timeout: int = DEFAULT_HTTP_TIMEOUT_SEC,
    fetcher: Optional[Callable[[str, int], Optional[bytes]]] = None,
) -> str:
    """Query `wiki.warframe.com/api.php` pageimages endpoint (with redirects=1 + search fallback)."""
    title = str(wiki_title or "").strip().replace("_", " ")
    if not title:
        return ""
    fetch_fn = fetcher or _default_http_fetch_bytes
    src = _query_wiki_pageimage_url(title, thumb_size=thumb_size, timeout=timeout, fetch_fn=fetch_fn)
    if src:
        return src

    # Fallback: search exact page title via list=search, then query pageimages once more
    search_params = urllib.parse.urlencode(
        {
            "action": "query",
            "list": "search",
            "srsearch": title,
            "srlimit": "1",
            "format": "json",
        }
    )
    search_url = f"{WIKI_API_BASE_URL}?{search_params}"
    try:
        raw_search = fetch_fn(search_url, timeout)
        if not raw_search:
            return ""
        spayload = json.loads(raw_search.decode("utf-8"))
        hits = (spayload.get("query") or {}).get("search") or []
        if isinstance(hits, list) and hits and isinstance(hits[0], dict):
            matched_title = str(hits[0].get("title") or "").strip()
            if matched_title and matched_title.lower() != title.lower():
                return _query_wiki_pageimage_url(
                    matched_title,
                    thumb_size=thumb_size,
                    timeout=timeout,
                    fetch_fn=fetch_fn,
                )
    except Exception:
        return ""
    return ""


_REQUIEM_MOD_KEYS = frozenset({"lohk", "xata", "jahu", "vome", "ris", "fass", "netra", "khra", "oull"})
_PURE_KUVA_RE = re.compile(r"^\s*(?:\d[\d,]*\s*[xX×]?\s*)?(?:kuva|赤毒)\s*$", re.IGNORECASE)


def resolve_icon_category(
    tags: Optional[Sequence[str]],
    item_name: str = "",
    mod_rank: Optional[int] = None,
) -> str:
    """Resolve canonical Wiki Text_Icons category key with Requiem/Loot/Modular overrides."""
    name_raw = str(item_name or "").strip()
    name_low = name_raw.lower()

    if name_raw:
        # Riven Sliver -> loot (must NEVER be misclassified as mod due to 'riven' keyword)
        if "riven sliver" in name_low or "riven_sliver" in name_low or "裂罅碎银" in name_raw:
            return "loot"
        # Pure Kuva / Ayatan / Requiem Ultimatum -> loot
        if (
            _PURE_KUVA_RE.match(name_raw)
            or "ayatan" in name_low
            or "阿耶檀识" in name_raw
            or "requiem ultimatum" in name_low
            or "安魂通牒" in name_raw
        ):
            return "loot"
        # Exilus Weapon Adapter Blueprint -> modular
        if "exilus weapon adapter blueprint" in name_low or "武器特殊功能槽连接器" in name_raw:
            return "modular"
        # Requiem Mods (Lohk / Xata / Jahu / Vome / Ris / Fass / Netra / Khra / Oull) -> mod
        base_tok = re.split(r"[\s（(]", name_low, maxsplit=1)[0].strip()
        if base_tok in _REQUIEM_MOD_KEYS:
            return "mod"

    resolved = _base_resolve_icon_category(tags, item_name=item_name, mod_rank=mod_rank)
    if resolved == "resource":
        return "loot"
    return resolved


def infer_item_category_key(
    *,
    slug: str = "",
    en_name: str = "",
    zh_name: str = "",
    baro_category: str = "",
    max_rank: Optional[int] = None,
    tags: Optional[Sequence[str]] = None,
    icon_category: str = "",
    mod_rank: Optional[int] = None,
) -> str:
    """Resolve Text Icon category key prioritizing official WM `tags` / `icon_category` over name fallback."""
    # 1. Explicit pre-resolved category from WM official tags
    if icon_category:
        canon = _TEXT_ICON_ALIASES.get(icon_category.strip().lower(), icon_category.strip().lower())
        if canon and canon != "default":
            return canon

    # 2. Explicit official tags passed by caller
    if tags:
        resolved = resolve_icon_category(tags, item_name=en_name or zh_name, mod_rank=mod_rank if mod_rank is not None else max_rank)
        if resolved and resolved != "default":
            return resolved

    # 3. Lookup official tags-derived category from bundled `wm_items_dict.json`
    if slug or en_name or zh_name:
        wm_cat = IconManager.instance().lookup_wm_category(slug=slug, en_name=en_name, zh_name=zh_name)
        if wm_cat and wm_cat != "default":
            return _TEXT_ICON_ALIASES.get(wm_cat, wm_cat)

    # 4. Baro catalog explicit group (`mods`, `weapons`, `relics`, `cosmetics`)
    if baro_category:
        if baro_category.strip().lower() == "relics":
            return resolve_icon_category(["relic"], item_name=en_name or zh_name)
        mapped = _TEXT_ICON_ALIASES.get(baro_category.strip().lower(), "")
        if mapped:
            return mapped

    # 5. Safe fallback using `resolve_icon_category` (NEVER defaults unknown items to weapon)
    eff_rank = mod_rank if mod_rank is not None else max_rank
    return resolve_icon_category(None, item_name=en_name or zh_name, mod_rank=eff_rank)


class _PreviewImageWorker(QThread):
    """Single-flight background QThread that fetches one HD preview image purely in memory."""

    loaded = pyqtSignal(int, str, QImage, bool)  # (generation, cache_key, qimage, success)

    def __init__(
        self,
        generation: int,
        cache_key: str,
        candidate_urls: Sequence[str],
        *,
        timeout: int = DEFAULT_HTTP_TIMEOUT_SEC,
        fetcher: Optional[Callable[[str, int], Optional[bytes]]] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._generation = int(generation)
        self._cache_key = cache_key
        self._candidate_urls = list(candidate_urls)
        self._timeout = max(2, int(timeout))
        self._fetcher = fetcher or _default_http_fetch_bytes
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:  # noqa: N802
        for raw_url in self._candidate_urls:
            if self._cancel_event.is_set():
                return
            url = str(raw_url or "").strip()
            if not url:
                continue
            try:
                if url.startswith(_WIKI_API_SCHEME):
                    title = url[len(_WIKI_API_SCHEME) :].strip()
                    resolved = _resolve_wiki_api_image_url(
                        title,
                        thumb_size=300,
                        timeout=self._timeout,
                        fetcher=self._fetcher,
                    )
                    if not resolved or self._cancel_event.is_set():
                        continue
                    url = resolved

                raw_bytes = self._fetcher(url, self._timeout)
                if not raw_bytes or self._cancel_event.is_set():
                    continue

                img = QImage()
                if img.loadFromData(raw_bytes) and not img.isNull():
                    if not self._cancel_event.is_set():
                        self.loaded.emit(self._generation, self._cache_key, img, True)
                    return
            except Exception:
                continue

        if not self._cancel_event.is_set():
            self.loaded.emit(self._generation, self._cache_key, QImage(), False)


class ItemImagePreviewPopup(QFrame):
    """Frameless rounded Qt.Popup card displaying a 200x200 HD item preview on click."""

    def __init__(
        self,
        *,
        preview_size: int = DEFAULT_PREVIEW_IMAGE_SIZE,
        theme_colors: Optional[Dict[str, str]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(
            parent,
            Qt.WindowType.Popup
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.NoDropShadowWindowHint,
        )
        self.setObjectName("ItemImagePreviewPopup")
        self._preview_size = max(180, min(220, int(preview_size)))
        self._theme_colors: Dict[str, str] = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 10)
        lay.setSpacing(8)

        self._lbl_img = QLabel(self)
        self._lbl_img.setObjectName("ItemPreviewCanvas")
        self._lbl_img.setFixedSize(self._preview_size, self._preview_size)
        self._lbl_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_img.setWordWrap(True)
        lay.addWidget(self._lbl_img, 0, Qt.AlignmentFlag.AlignHCenter)

        self._lbl_title = QLabel("", self)
        self._lbl_title.setObjectName("ItemPreviewTitle")
        self._lbl_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_title.setWordWrap(True)
        self._lbl_title.setMaximumWidth(self._preview_size + 16)
        lay.addWidget(self._lbl_title)

        self.apply_theme(self._theme_colors)

    def apply_theme(self, theme_colors: Optional[Dict[str, str]] = None) -> None:
        colors = dict(theme_colors or self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._theme_colors = colors
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        text = colors.get("text", "#F3ECFF")
        card_bg = _blend_hex(bg, "#FFFFFF", 0.05)
        canvas_bg = "rgba(255, 255, 255, 0.05)"
        self.setStyleSheet(
            f"QFrame#ItemImagePreviewPopup {{"
            f" background-color: {card_bg};"
            f" border: 1px solid {border};"
            f" border-radius: 10px;"
            f"}}"
            f"QLabel#ItemPreviewCanvas {{"
            f" background-color: {canvas_bg};"
            f" border: 1px solid rgba(255, 255, 255, 0.08);"
            f" border-radius: 8px;"
            f" color: {text};"
            f" font-size: 12px;"
            f"}}"
            f"QLabel#ItemPreviewTitle {{"
            f" background: transparent;"
            f" color: {text};"
            f" font-size: 13px;"
            f" font-weight: 600;"
            f"}}"
        )

    def show_loading(self, item_name: str, *, lang: str = "zh_CN") -> None:
        self._lbl_title.setText(item_name or "")
        self._lbl_img.setPixmap(QPixmap())
        self._lbl_img.setText("加载中..." if lang in ("zh_CN", "zh_TW") else "Loading...")
        self.adjustSize()

    def show_pixmap(self, item_name: str, pixmap: QPixmap) -> None:
        self._lbl_title.setText(item_name or "")
        self._lbl_img.setText("")
        target = self._preview_size - 12
        scaled = pixmap.scaled(
            target,
            target,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._lbl_img.setPixmap(scaled)
        self.adjustSize()

    def show_failed(self, item_name: str, *, lang: str = "zh_CN") -> None:
        self._lbl_title.setText(item_name or "")
        self._lbl_img.setPixmap(QPixmap())
        self._lbl_img.setText("暂无高清图" if lang in ("zh_CN", "zh_TW") else "Image unavailable")
        self.adjustSize()

    def position_near(self, anchor: Optional[QWidget]) -> None:
        self.adjustSize()
        if anchor is None:
            return
        try:
            top_right = anchor.mapToGlobal(QPoint(anchor.width() + 6, 0))
        except RuntimeError:
            return
        screen = QGuiApplication.screenAt(top_right) or QGuiApplication.primaryScreen()
        x, y = top_right.x(), top_right.y()
        if screen is not None:
            geo = screen.availableGeometry()
            w, h = self.width(), self.height()
            if x + w > geo.right() - 8:
                # Flip to left side of anchor
                try:
                    top_left = anchor.mapToGlobal(QPoint(-w - 6, 0))
                    x = max(geo.left() + 8, top_left.x())
                except RuntimeError:
                    x = max(geo.left() + 8, geo.right() - w - 8)
            if y + h > geo.bottom() - 8:
                y = max(geo.top() + 8, geo.bottom() - h - 8)
            if y < geo.top() + 8:
                y = geo.top() + 8
        self.move(x, y)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # type: ignore[override]
        if event.key() == Qt.Key.Key_Escape:
            self.hide()
            event.accept()
            return
        super().keyPressEvent(event)


_LIGHT_THEME_MONO_ICONS = frozenset(
    {
        "amp",
        "arcane",
        "archwing",
        "blueprint",
        "bow",
        "companion",
        "cosmetic",
        "default",
        "loot",
        "melee",
        "mod",
        "modular",
        "nav_arbitration",
        "nav_codex",
        "nav_orders",
        "nav_relic",
        "nav_search",
        "nav_settings",
        "nav_wishlist",
        "nav_worldstate",
        "operator",
        "pistol",
        "primary",
        "rifle",
        "sentinel",
        "shotgun",
        "vendor_news",
        "void_fissure",
        "warframe",
        "world_time",
        "ws_invasions",
        "ws_weekly",
    }
)

_LIGHT_THEME_RELIC_TINTS: Dict[str, str] = {
    "relic_lith": "#92400E",
    "relic_meso": "#0369A1",
    "relic_neo": "#3730A3",
    "relic_axi": "#A16207",
    "relic_requiem": "#9F1239",
}


def _is_light_theme_colors(theme_colors: Optional[Dict[str, str]]) -> bool:
    if not isinstance(theme_colors, dict) or not theme_colors:
        return False
    if is_paper_brutal_theme(theme_colors):
        return True
    bg_c = QColor(theme_colors.get("bg", "#120C20"))
    return (0.299 * bg_c.red() + 0.587 * bg_c.green() + 0.114 * bg_c.blue()) / 255.0 >= 0.55


def resolve_theme_icon_tint(
    category_key: str,
    theme_colors: Optional[Dict[str, str]],
) -> Tuple[str, str]:
    """Return `(color_hex, theme_key)` for tinting monochrome/relic icons on light themes.

    Dark themes return `("", "dark")` to preserve original bright silhouettes.
    """
    if not _is_light_theme_colors(theme_colors):
        return "", "dark"
    raw = str(category_key or "").strip().lower()
    if raw.endswith(".png"):
        raw = raw[:-4]
    canon = _TEXT_ICON_ALIASES.get(raw, raw)
    is_paper = is_paper_brutal_theme(theme_colors)
    t_key = "paper_brutal" if is_paper else "light"
    if canon in _LIGHT_THEME_RELIC_TINTS:
        return _LIGHT_THEME_RELIC_TINTS[canon], t_key
    if canon in _LIGHT_THEME_MONO_ICONS or raw in _LIGHT_THEME_MONO_ICONS or canon.startswith("polarities/"):
        return ("#181818" if is_paper else "#374151"), t_key
    return "", t_key


class ClickableTextIcon(QLabel):
    """Compact 20x20 static Text Icon that opens HD preview strictly on left-click (never on hover)."""

    clicked = pyqtSignal()

    def __init__(
        self,
        *,
        manager: "IconManager",
        category_key: str,
        item_name: str,
        thumb_url: Optional[str] = None,
        wiki_name: Optional[str] = None,
        slug: str = "",
        en_name: str = "",
        zh_name: str = "",
        image_name: str = "",
        image_url: str = "",
        size: int = DEFAULT_TEXT_ICON_SIZE,
        lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ClickableTextIcon")
        self._manager = manager
        self._size = max(14, int(size))
        self._lang = lang
        self._theme_colors = dict(theme_colors) if theme_colors else None

        self._category_key = category_key
        self._item_name = item_name
        self._thumb_url = thumb_url or ""
        self._wiki_name = wiki_name or ""
        self._slug = slug or ""
        self._en_name = en_name or ""
        self._zh_name = zh_name or ""
        self._image_name = image_name or ""
        self._image_url = image_url or ""

        self.setFixedSize(self._size, self._size)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._apply_slot_style()
        self._refresh_visual()

    def _apply_slot_style(self) -> None:
        is_paper = is_paper_brutal_theme(self._theme_colors)
        is_light = _is_light_theme_colors(self._theme_colors)
        if is_paper:
            self.setStyleSheet(
                "QLabel#ClickableTextIcon {"
                " background-color: transparent;"
                " border: 1px solid rgba(24, 24, 24, 0.18);"
                " border-radius: 2px;"
                " padding: 1px;"
                "}"
                "QLabel#ClickableTextIcon:hover {"
                " background-color: rgba(24, 24, 24, 0.08);"
                " border: 1px solid #181818;"
                "}"
            )
        elif is_light:
            self.setStyleSheet(
                "QLabel#ClickableTextIcon {"
                " background-color: rgba(0, 0, 0, 0.03);"
                " border: 1px solid rgba(24, 24, 24, 0.18);"
                " border-radius: 4px;"
                " padding: 1px;"
                "}"
                "QLabel#ClickableTextIcon:hover {"
                " background-color: rgba(0, 0, 0, 0.08);"
                " border: 1px solid rgba(24, 24, 24, 0.34);"
                "}"
            )
        else:
            self.setStyleSheet(
                "QLabel#ClickableTextIcon {"
                " background-color: rgba(255, 255, 255, 0.06);"
                " border: 1px solid rgba(255, 255, 255, 0.08);"
                " border-radius: 4px;"
                " padding: 1px;"
                "}"
                "QLabel#ClickableTextIcon:hover {"
                " background-color: rgba(255, 255, 255, 0.14);"
                " border: 1px solid rgba(255, 255, 255, 0.24);"
                "}"
            )

    def _refresh_visual(self) -> None:
        pm = self._manager.get_tinted_pixmap(
            self._category_key,
            size=max(12, self._size - 2),
            theme_colors=self._theme_colors,
        )
        self.setPixmap(pm)
        tip = "点击预览大图" if self._lang in ("zh_CN", "zh_TW") else "Click to preview image"
        self.setToolTip(tip)

    def set_theme_colors(self, theme_colors: Optional[Dict[str, str]]) -> None:
        if isinstance(theme_colors, dict) and theme_colors:
            self._theme_colors = dict(theme_colors)
            self._apply_slot_style()
            self._refresh_visual()

    def update_item(
        self,
        *,
        category_key: str,
        item_name: str,
        thumb_url: Optional[str] = None,
        wiki_name: Optional[str] = None,
        slug: str = "",
        en_name: str = "",
        zh_name: str = "",
        image_name: str = "",
        image_url: str = "",
        lang: Optional[str] = None,
        theme_colors: Optional[Dict[str, str]] = None,
    ) -> None:
        self._category_key = category_key
        self._item_name = item_name
        self._thumb_url = thumb_url or ""
        self._wiki_name = wiki_name or ""
        self._slug = slug or ""
        self._en_name = en_name or ""
        self._zh_name = zh_name or ""
        self._image_name = image_name or ""
        self._image_url = image_url or ""
        if lang is not None:
            self._lang = lang
        if theme_colors is not None:
            self._theme_colors = dict(theme_colors)
            self._apply_slot_style()
        self._refresh_visual()

    def mousePressEvent(self, event: QMouseEvent) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            event.accept()
            self.clicked.emit()
            self._manager.show_preview(
                anchor=self,
                item_name=self._item_name,
                thumb_url=self._thumb_url,
                wiki_name=self._wiki_name,
                slug=self._slug,
                en_name=self._en_name,
                zh_name=self._zh_name,
                image_name=self._image_name,
                image_url=self._image_url,
                lang=self._lang,
                theme_colors=self._theme_colors,
            )
            return
        super().mousePressEvent(event)


class IconManager(QObject):
    """Global singleton providing static 20x20 Text Icons + click-to-preview HD popup (zero disk cache)."""

    preview_loaded = pyqtSignal(str, QPixmap)  # (cache_key, hd_pixmap)

    _singleton_lock = threading.Lock()
    _instance: Optional["IconManager"] = None

    def __init__(
        self,
        *,
        static_icons_dir: Optional[str | Path] = None,
        max_memory_items: int = DEFAULT_MEMORY_LRU_CAPACITY,
        http_timeout_sec: int = DEFAULT_HTTP_TIMEOUT_SEC,
        fetcher: Optional[Callable[[str, int], Optional[bytes]]] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._static_icons_dir = (
            Path(static_icons_dir) if static_icons_dir is not None else _resolve_static_icons_dir()
        )
        self._max_memory_items = max(1, int(max_memory_items))
        self._http_timeout_sec = max(2, int(http_timeout_sec))
        self._fetcher = fetcher

        self._lock = threading.RLock()
        self._text_icon_cache: Dict[str, QPixmap] = {}
        self._tinted_icon_cache: Dict[tuple, QIcon] = {}
        self._placeholders: Dict[int, QPixmap] = {}
        self._preview_lru: "OrderedDict[str, QPixmap]" = OrderedDict()

        # Lazy-loaded Warframe.market thumb & official-tag category lookup tables
        self._wm_index_loaded = False
        self._wm_thumb_by_slug: Dict[str, str] = {}
        self._wm_thumb_by_en: Dict[str, str] = {}
        self._wm_thumb_by_zh: Dict[str, str] = {}
        self._wm_cat_by_slug: Dict[str, str] = {}
        self._wm_cat_by_en: Dict[str, str] = {}
        self._wm_cat_by_zh: Dict[str, str] = {}

        # Lazy-loaded Chinese -> canonical English reverse lookup tables (for Wiki/WFCD HD preview)
        self._zh_en_index_loaded = False
        self._zh_to_en: Dict[str, str] = {}
        self._resource_img_by_en: Dict[str, str] = {}
        self._resource_img_by_zh: Dict[str, str] = {}

        # Click-to-preview popup & QThreadRetainer lifecycle
        self._theme_colors: Dict[str, str] = resolve_theme_colors(DEFAULT_THEME_PRESET)
        self._retainer = QThreadRetainer()
        self._active_worker: Optional[_PreviewImageWorker] = None
        self._preview_generation: int = 0
        self._active_preview_name: str = ""
        self._active_preview_lang: str = "zh_CN"
        self._popup: Optional[ItemImagePreviewPopup] = None
        self._is_shut_down = False

    @classmethod
    def instance(cls) -> "IconManager":
        if cls._instance is None:
            with cls._singleton_lock:
                if cls._instance is None:
                    mgr = cls()
                    app = QCoreApplication.instance()
                    if app is not None:
                        try:
                            app.aboutToQuit.connect(mgr.shutdown)
                        except Exception:
                            pass
                    cls._instance = mgr
        return cls._instance

    @classmethod
    def reset_instance_for_tests(cls) -> None:
        with cls._singleton_lock:
            if cls._instance is not None:
                cls._instance.shutdown()
                cls._instance = None

    @property
    def memory_cache_size(self) -> int:
        with self._lock:
            return len(self._preview_lru)

    @property
    def max_memory_items(self) -> int:
        return self._max_memory_items

    @property
    def is_shut_down(self) -> bool:
        return self._is_shut_down

    def set_theme_colors(self, theme_colors: Optional[Dict[str, str]]) -> None:
        if theme_colors:
            self._theme_colors = dict(theme_colors)
            if self._popup is not None:
                try:
                    self._popup.apply_theme(self._theme_colors)
                except RuntimeError:
                    self._popup = None

    # ---- Static Text Icons (zero network, instant) ----

    def get_static_icon_path(self, category_key: str) -> Optional[Path]:
        raw = str(category_key or "").strip().lower()
        if raw.endswith(".png"):
            raw = raw[:-4]
        canon = _TEXT_ICON_ALIASES.get(raw, raw)
        if not canon:
            return None
        cand = self._static_icons_dir / f"{canon}.png"
        if cand.is_file():
            return cand
        # Fallback to bundled `assets/icons/worldstate/<canon>.png` (e.g. endo, kuva, void_traces, riven_sliver, pathos_clamp)
        ws_dir = self._static_icons_dir.parent.parent / "assets" / "icons" / "worldstate"
        ws_cand = ws_dir / f"{canon}.png"
        return ws_cand if ws_cand.is_file() else None

    def get_placeholder(self, size: int = DEFAULT_TEXT_ICON_SIZE) -> QPixmap:
        sz = max(12, int(size))
        with self._lock:
            hit = self._placeholders.get(sz)
            if hit is not None and not hit.isNull():
                return hit
        pm = QPixmap(sz, sz)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            cx = sz / 2.0
            cy = sz / 2.0
            r = sz * 0.30
            path = QPainterPath()
            path.moveTo(cx, cy - r)
            path.lineTo(cx + r, cy)
            path.lineTo(cx, cy + r)
            path.lineTo(cx - r, cy)
            path.closeSubpath()
            painter.setBrush(QColor(255, 255, 255, 32))
            painter.setPen(QPen(QColor(255, 255, 255, 80), 1.1))
            painter.drawPath(path)
        finally:
            painter.end()
        with self._lock:
            self._placeholders[sz] = pm
        return pm

    def get_text_icon(self, category_key: str, size: int = DEFAULT_TEXT_ICON_SIZE) -> QPixmap:
        """Return a static 20x20 (or custom size) Wiki Text Icon instantaneously with zero network I/O."""
        sz = max(12, int(size))
        raw = str(category_key or "").strip().lower()
        if raw.endswith(".png"):
            raw = raw[:-4]
        canon = _TEXT_ICON_ALIASES.get(raw, raw)
        if not canon:
            return self.get_placeholder(sz)

        with self._lock:
            base = self._text_icon_cache.get(canon)
        if base is None or base.isNull():
            path = self.get_static_icon_path(canon)
            if path is None:
                return self.get_placeholder(sz)
            base = QPixmap(str(path))
            if base.isNull():
                return self.get_placeholder(sz)
            with self._lock:
                self._text_icon_cache[canon] = base

        if base.width() == sz and base.height() == sz:
            return base
        return base.scaled(
            sz,
            sz,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )

    def get_tinted_qicon(
        self,
        category_key: str,
        size: int = DEFAULT_TEXT_ICON_SIZE,
        color_hex: Optional[str] = None,
        *,
        theme_key: str = "",
        active: bool = False,
    ) -> QIcon:
        """Return a theme-adapted QIcon tinted purely in memory (cache key includes icon+size+color+theme+active, zero disk cache)."""
        sz = max(12, int(size))
        raw = str(category_key or "").strip().lower()
        if raw.endswith(".png"):
            raw = raw[:-4]
        canon = _TEXT_ICON_ALIASES.get(raw, raw)
        col_norm = str(color_hex or "").strip().upper()
        theme_norm = str(theme_key or "").strip().lower()
        cache_key = (canon, sz, col_norm, theme_norm, bool(active))
        with self._lock:
            cached = self._tinted_icon_cache.get(cache_key)
            if cached is not None and not cached.isNull():
                return cached

        # Strict check: missing icon falls back to neutral placeholder (never an unrelated icon)
        if not canon or self.get_static_icon_path(canon) is None:
            pm = self.get_placeholder(sz)
        else:
            pm = self.get_text_icon(canon, size=sz)
        if pm.isNull():
            return QIcon()

        final_pm = pm
        if col_norm:
            col = QColor(col_norm)
            if col.isValid():
                tinted = QPixmap(pm.size())
                tinted.fill(Qt.GlobalColor.transparent)
                painter = QPainter(tinted)
                try:
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    painter.drawPixmap(0, 0, pm)
                    painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
                    painter.fillRect(tinted.rect(), col)
                finally:
                    painter.end()
                final_pm = tinted

        # Populate Normal/Active/Selected modes identically so native Qt style never overrides our tint
        qicon = QIcon()
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
            qicon.addPixmap(final_pm, mode, QIcon.State.Off)
            qicon.addPixmap(final_pm, mode, QIcon.State.On)

        with self._lock:
            if len(self._tinted_icon_cache) > 256:
                self._tinted_icon_cache.clear()
            self._tinted_icon_cache[cache_key] = qicon
        return qicon

    def get_mono_glyph_icon(
        self,
        glyph: str,
        size: int = 16,
        color_hex: str = "#181818",
    ) -> QIcon:
        """Draw a crisp monochrome line-art UI icon purely in memory (zero disk cache)."""
        sz = max(12, int(size))
        gname = str(glyph or "").strip().lower()
        col_norm = str(color_hex or "#181818").strip().upper()
        cache_key = (f"__glyph_{gname}", sz, col_norm, "", False)
        with self._lock:
            cached = self._tinted_icon_cache.get(cache_key)
            if cached is not None and not cached.isNull():
                return cached

        pm = QPixmap(sz, sz)
        pm.fill(Qt.GlobalColor.transparent)
        col = QColor(col_norm)
        if not col.isValid():
            col = QColor("#181818")

        painter = QPainter(pm)
        try:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            s = float(sz)
            pen_w = max(1.3, s * 0.105)
            pen = painter.pen()
            pen.setColor(col)
            pen.setWidthF(pen_w)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)

            from PyQt6.QtCore import QPointF, QRectF

            if gname == "bell":
                p = QPainterPath()
                p.moveTo(s * 0.25, s * 0.68)
                p.lineTo(s * 0.25, s * 0.45)
                p.cubicTo(s * 0.25, s * 0.20, s * 0.75, s * 0.20, s * 0.75, s * 0.45)
                p.lineTo(s * 0.75, s * 0.68)
                p.lineTo(s * 0.84, s * 0.76)
                p.lineTo(s * 0.16, s * 0.76)
                p.closeSubpath()
                painter.drawPath(p)
                painter.drawArc(QRectF(s * 0.40, s * 0.74, s * 0.20, s * 0.14), 180 * 16, 180 * 16)
            elif gname == "refresh":
                r = QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64)
                painter.drawArc(r, 40 * 16, 280 * 16)
                painter.drawLine(QPointF(s * 0.70, s * 0.16), QPointF(s * 0.76, s * 0.34))
                painter.drawLine(QPointF(s * 0.56, s * 0.32), QPointF(s * 0.76, s * 0.34))
            elif gname == "sliders":
                for y_frac, knob_x in ((0.28, 0.36), (0.50, 0.66), (0.72, 0.42)):
                    y = s * y_frac
                    painter.drawLine(QPointF(s * 0.14, y), QPointF(s * 0.86, y))
                    painter.setBrush(col)
                    painter.drawEllipse(QPointF(s * knob_x, y), s * 0.08, s * 0.08)
                    painter.setBrush(Qt.BrushStyle.NoBrush)
            elif gname == "upload":
                painter.drawLine(QPointF(s * 0.50, s * 0.66), QPointF(s * 0.50, s * 0.18))
                painter.drawLine(QPointF(s * 0.30, s * 0.36), QPointF(s * 0.50, s * 0.16))
                painter.drawLine(QPointF(s * 0.70, s * 0.36), QPointF(s * 0.50, s * 0.16))
                p = QPainterPath()
                p.moveTo(s * 0.18, s * 0.64)
                p.lineTo(s * 0.18, s * 0.82)
                p.lineTo(s * 0.82, s * 0.82)
                p.lineTo(s * 0.82, s * 0.64)
                painter.drawPath(p)
            elif gname == "shield":
                p = QPainterPath()
                p.moveTo(s * 0.50, s * 0.12)
                p.lineTo(s * 0.82, s * 0.24)
                p.lineTo(s * 0.80, s * 0.54)
                p.cubicTo(s * 0.78, s * 0.72, s * 0.64, s * 0.83, s * 0.50, s * 0.90)
                p.cubicTo(s * 0.36, s * 0.83, s * 0.22, s * 0.72, s * 0.20, s * 0.54)
                p.lineTo(s * 0.18, s * 0.24)
                p.closeSubpath()
                painter.drawPath(p)
            elif gname == "keyboard":
                painter.drawRoundedRect(QRectF(s * 0.12, s * 0.26, s * 0.76, s * 0.48), s * 0.08, s * 0.08)
                for row_y in (0.42, 0.56):
                    for col_x in (0.24, 0.41, 0.58, 0.75):
                        painter.drawPoint(QPointF(s * col_x, s * row_y))
                painter.drawLine(QPointF(s * 0.32, s * 0.64), QPointF(s * 0.68, s * 0.64))
            elif gname == "palette":
                painter.drawEllipse(QRectF(s * 0.14, s * 0.14, s * 0.72, s * 0.72))
                painter.setBrush(col)
                for dx, dy in ((0.38, 0.34), (0.60, 0.34), (0.34, 0.56), (0.58, 0.62)):
                    painter.drawEllipse(QPointF(s * dx, s * dy), s * 0.055, s * 0.055)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            elif gname == "warning":
                p = QPainterPath()
                p.moveTo(s * 0.50, s * 0.14)
                p.lineTo(s * 0.88, s * 0.84)
                p.lineTo(s * 0.12, s * 0.84)
                p.closeSubpath()
                painter.drawPath(p)
                painter.drawLine(QPointF(s * 0.50, s * 0.38), QPointF(s * 0.50, s * 0.60))
                painter.drawPoint(QPointF(s * 0.50, s * 0.73))
            elif gname == "gem":
                p = QPainterPath()
                p.moveTo(s * 0.26, s * 0.20)
                p.lineTo(s * 0.74, s * 0.20)
                p.lineTo(s * 0.88, s * 0.40)
                p.lineTo(s * 0.50, s * 0.86)
                p.lineTo(s * 0.12, s * 0.40)
                p.closeSubpath()
                painter.drawPath(p)
                painter.drawLine(QPointF(s * 0.12, s * 0.40), QPointF(s * 0.88, s * 0.40))
            elif gname == "flame":
                p = QPainterPath()
                p.moveTo(s * 0.50, s * 0.12)
                p.cubicTo(s * 0.80, s * 0.36, s * 0.84, s * 0.68, s * 0.50, s * 0.88)
                p.cubicTo(s * 0.16, s * 0.68, s * 0.20, s * 0.36, s * 0.50, s * 0.12)
                painter.drawPath(p)
            elif gname == "pin":
                painter.drawLine(QPointF(s * 0.30, s * 0.20), QPointF(s * 0.70, s * 0.20))
                painter.drawLine(QPointF(s * 0.36, s * 0.20), QPointF(s * 0.32, s * 0.52))
                painter.drawLine(QPointF(s * 0.64, s * 0.20), QPointF(s * 0.68, s * 0.52))
                painter.drawLine(QPointF(s * 0.22, s * 0.52), QPointF(s * 0.78, s * 0.52))
                painter.drawLine(QPointF(s * 0.50, s * 0.52), QPointF(s * 0.50, s * 0.86))
            elif gname == "alert":
                painter.drawEllipse(QRectF(s * 0.14, s * 0.14, s * 0.72, s * 0.72))
                painter.drawLine(QPointF(s * 0.50, s * 0.32), QPointF(s * 0.50, s * 0.56))
                painter.drawPoint(QPointF(s * 0.50, s * 0.70))
            elif gname == "swords":
                painter.drawLine(QPointF(s * 0.20, s * 0.80), QPointF(s * 0.80, s * 0.20))
                painter.drawLine(QPointF(s * 0.16, s * 0.62), QPointF(s * 0.38, s * 0.84))
                painter.drawLine(QPointF(s * 0.80, s * 0.80), QPointF(s * 0.20, s * 0.20))
                painter.drawLine(QPointF(s * 0.62, s * 0.84), QPointF(s * 0.84, s * 0.62))
            elif gname == "search":
                painter.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.50, s * 0.50))
                painter.drawLine(QPointF(s * 0.58, s * 0.58), QPointF(s * 0.84, s * 0.84))
            elif gname == "fissure":
                painter.drawEllipse(QRectF(s * 0.16, s * 0.16, s * 0.68, s * 0.68))
                painter.drawEllipse(QRectF(s * 0.34, s * 0.34, s * 0.32, s * 0.32))
                painter.drawPoint(QPointF(s * 0.50, s * 0.50))
            elif gname == "calendar":
                painter.drawRoundedRect(QRectF(s * 0.14, s * 0.22, s * 0.72, s * 0.64), s * 0.08, s * 0.08)
                painter.drawLine(QPointF(s * 0.14, s * 0.42), QPointF(s * 0.86, s * 0.42))
                painter.drawLine(QPointF(s * 0.32, s * 0.12), QPointF(s * 0.32, s * 0.28))
                painter.drawLine(QPointF(s * 0.68, s * 0.12), QPointF(s * 0.68, s * 0.28))
            elif gname == "radio":
                painter.drawEllipse(QRectF(s * 0.42, s * 0.42, s * 0.16, s * 0.16))
                painter.drawArc(QRectF(s * 0.24, s * 0.24, s * 0.52, s * 0.52), 135 * 16, 90 * 16)
                painter.drawArc(QRectF(s * 0.24, s * 0.24, s * 0.52, s * 0.52), -45 * 16, 90 * 16)
                painter.drawArc(QRectF(s * 0.10, s * 0.10, s * 0.80, s * 0.80), 135 * 16, 90 * 16)
                painter.drawArc(QRectF(s * 0.10, s * 0.10, s * 0.80, s * 0.80), -45 * 16, 90 * 16)
            elif gname == "star":
                p = QPainterPath()
                p.moveTo(s * 0.50, s * 0.12)
                p.lineTo(s * 0.60, s * 0.40)
                p.lineTo(s * 0.88, s * 0.50)
                p.lineTo(s * 0.60, s * 0.60)
                p.lineTo(s * 0.50, s * 0.88)
                p.lineTo(s * 0.40, s * 0.60)
                p.lineTo(s * 0.12, s * 0.50)
                p.lineTo(s * 0.40, s * 0.40)
                p.closeSubpath()
                painter.drawPath(p)
            elif gname == "scale":
                painter.drawLine(QPointF(s * 0.50, s * 0.16), QPointF(s * 0.50, s * 0.84))
                painter.drawLine(QPointF(s * 0.30, s * 0.84), QPointF(s * 0.70, s * 0.84))
                painter.drawLine(QPointF(s * 0.18, s * 0.30), QPointF(s * 0.82, s * 0.30))
                painter.drawLine(QPointF(s * 0.18, s * 0.30), QPointF(s * 0.12, s * 0.56))
                painter.drawLine(QPointF(s * 0.18, s * 0.30), QPointF(s * 0.28, s * 0.56))
                painter.drawLine(QPointF(s * 0.12, s * 0.56), QPointF(s * 0.28, s * 0.56))
                painter.drawLine(QPointF(s * 0.82, s * 0.30), QPointF(s * 0.72, s * 0.56))
                painter.drawLine(QPointF(s * 0.82, s * 0.30), QPointF(s * 0.88, s * 0.56))
                painter.drawLine(QPointF(s * 0.72, s * 0.56), QPointF(s * 0.88, s * 0.56))
            elif gname == "cart":
                p = QPainterPath()
                p.moveTo(s * 0.12, s * 0.22)
                p.lineTo(s * 0.26, s * 0.22)
                p.lineTo(s * 0.36, s * 0.66)
                p.lineTo(s * 0.80, s * 0.66)
                p.lineTo(s * 0.88, s * 0.32)
                p.lineTo(s * 0.29, s * 0.32)
                painter.drawPath(p)
                painter.drawEllipse(QRectF(s * 0.34, s * 0.74, s * 0.12, s * 0.12))
                painter.drawEllipse(QRectF(s * 0.66, s * 0.74, s * 0.12, s * 0.12))
            elif gname == "tag":
                p = QPainterPath()
                p.moveTo(s * 0.16, s * 0.16)
                p.lineTo(s * 0.52, s * 0.16)
                p.lineTo(s * 0.86, s * 0.50)
                p.lineTo(s * 0.50, s * 0.86)
                p.lineTo(s * 0.16, s * 0.52)
                p.closeSubpath()
                painter.drawPath(p)
                painter.drawPoint(QPointF(s * 0.34, s * 0.34))
            elif gname == "news":
                painter.drawRoundedRect(QRectF(s * 0.14, s * 0.18, s * 0.72, s * 0.64), s * 0.06, s * 0.06)
                painter.drawLine(QPointF(s * 0.26, s * 0.36), QPointF(s * 0.74, s * 0.36))
                painter.drawLine(QPointF(s * 0.26, s * 0.52), QPointF(s * 0.74, s * 0.52))
                painter.drawLine(QPointF(s * 0.26, s * 0.68), QPointF(s * 0.54, s * 0.68))
            elif gname == "target":
                painter.drawEllipse(QRectF(s * 0.18, s * 0.18, s * 0.64, s * 0.64))
                painter.drawEllipse(QRectF(s * 0.36, s * 0.36, s * 0.28, s * 0.28))
                painter.drawPoint(QPointF(s * 0.50, s * 0.50))
            elif gname == "landmark":
                painter.drawLine(QPointF(s * 0.14, s * 0.36), QPointF(s * 0.50, s * 0.14))
                painter.drawLine(QPointF(s * 0.50, s * 0.14), QPointF(s * 0.86, s * 0.36))
                painter.drawLine(QPointF(s * 0.14, s * 0.36), QPointF(s * 0.86, s * 0.36))
                painter.drawLine(QPointF(s * 0.26, s * 0.36), QPointF(s * 0.26, s * 0.78))
                painter.drawLine(QPointF(s * 0.50, s * 0.36), QPointF(s * 0.50, s * 0.78))
                painter.drawLine(QPointF(s * 0.74, s * 0.36), QPointF(s * 0.74, s * 0.78))
                painter.drawLine(QPointF(s * 0.12, s * 0.80), QPointF(s * 0.88, s * 0.80))
            elif gname in ("box", "archive"):
                painter.drawRoundedRect(QRectF(s * 0.14, s * 0.18, s * 0.72, s * 0.20), s * 0.04, s * 0.04)
                painter.drawRoundedRect(QRectF(s * 0.20, s * 0.38, s * 0.60, s * 0.44), s * 0.04, s * 0.04)
                painter.drawLine(QPointF(s * 0.40, s * 0.54), QPointF(s * 0.60, s * 0.54))
            elif gname == "sparkle":
                p = QPainterPath()
                p.moveTo(s * 0.44, s * 0.14)
                p.lineTo(s * 0.52, s * 0.40)
                p.lineTo(s * 0.78, s * 0.48)
                p.lineTo(s * 0.52, s * 0.56)
                p.lineTo(s * 0.44, s * 0.82)
                p.lineTo(s * 0.36, s * 0.56)
                p.lineTo(s * 0.10, s * 0.48)
                p.lineTo(s * 0.36, s * 0.40)
                p.closeSubpath()
                painter.drawPath(p)
                painter.drawLine(QPointF(s * 0.76, s * 0.16), QPointF(s * 0.76, s * 0.30))
                painter.drawLine(QPointF(s * 0.69, s * 0.23), QPointF(s * 0.83, s * 0.23))
            elif gname == "crown":
                p = QPainterPath()
                p.moveTo(s * 0.14, s * 0.74)
                p.lineTo(s * 0.18, s * 0.32)
                p.lineTo(s * 0.36, s * 0.50)
                p.lineTo(s * 0.50, s * 0.22)
                p.lineTo(s * 0.64, s * 0.50)
                p.lineTo(s * 0.82, s * 0.32)
                p.lineTo(s * 0.86, s * 0.74)
                p.closeSubpath()
                painter.drawPath(p)
                painter.drawLine(QPointF(s * 0.16, s * 0.84), QPointF(s * 0.84, s * 0.84))
            elif gname in ("chart", "trend"):
                painter.drawLine(QPointF(s * 0.14, s * 0.16), QPointF(s * 0.14, s * 0.84))
                painter.drawLine(QPointF(s * 0.14, s * 0.84), QPointF(s * 0.86, s * 0.84))
                p = QPainterPath()
                p.moveTo(s * 0.22, s * 0.66)
                p.lineTo(s * 0.42, s * 0.46)
                p.lineTo(s * 0.58, s * 0.58)
                p.lineTo(s * 0.80, s * 0.28)
                painter.drawPath(p)
                painter.drawLine(QPointF(s * 0.66, s * 0.28), QPointF(s * 0.80, s * 0.28))
                painter.drawLine(QPointF(s * 0.80, s * 0.28), QPointF(s * 0.80, s * 0.42))
            elif gname == "flask":
                p = QPainterPath()
                p.moveTo(s * 0.38, s * 0.16)
                p.lineTo(s * 0.62, s * 0.16)
                p.moveTo(s * 0.42, s * 0.16)
                p.lineTo(s * 0.42, s * 0.40)
                p.lineTo(s * 0.18, s * 0.80)
                p.lineTo(s * 0.82, s * 0.80)
                p.lineTo(s * 0.58, s * 0.40)
                p.lineTo(s * 0.58, s * 0.16)
                painter.drawPath(p)
                painter.drawLine(QPointF(s * 0.28, s * 0.62), QPointF(s * 0.72, s * 0.62))
            elif gname == "hourglass":
                painter.drawLine(QPointF(s * 0.22, s * 0.16), QPointF(s * 0.78, s * 0.16))
                painter.drawLine(QPointF(s * 0.22, s * 0.84), QPointF(s * 0.78, s * 0.84))
                p = QPainterPath()
                p.moveTo(s * 0.28, s * 0.16)
                p.lineTo(s * 0.72, s * 0.16)
                p.lineTo(s * 0.50, s * 0.50)
                p.lineTo(s * 0.72, s * 0.84)
                p.lineTo(s * 0.28, s * 0.84)
                p.lineTo(s * 0.50, s * 0.50)
                p.closeSubpath()
                painter.drawPath(p)
            elif gname == "skull":
                painter.drawArc(QRectF(s * 0.20, s * 0.14, s * 0.60, s * 0.54), -35 * 16, 250 * 16)
                p = QPainterPath()
                p.moveTo(s * 0.30, s * 0.60)
                p.lineTo(s * 0.30, s * 0.78)
                p.lineTo(s * 0.70, s * 0.78)
                p.lineTo(s * 0.70, s * 0.60)
                painter.drawPath(p)
                painter.drawLine(QPointF(s * 0.42, s * 0.70), QPointF(s * 0.42, s * 0.78))
                painter.drawLine(QPointF(s * 0.58, s * 0.70), QPointF(s * 0.58, s * 0.78))
                painter.setBrush(col)
                painter.drawEllipse(QPointF(s * 0.38, s * 0.44), s * 0.065, s * 0.065)
                painter.drawEllipse(QPointF(s * 0.62, s * 0.44), s * 0.065, s * 0.065)
                painter.setBrush(Qt.BrushStyle.NoBrush)
            elif gname in ("puzzle", "grid"):
                painter.drawRoundedRect(QRectF(s * 0.16, s * 0.16, s * 0.28, s * 0.28), s * 0.05, s * 0.05)
                painter.drawRoundedRect(QRectF(s * 0.56, s * 0.16, s * 0.28, s * 0.28), s * 0.05, s * 0.05)
                painter.drawRoundedRect(QRectF(s * 0.16, s * 0.56, s * 0.28, s * 0.28), s * 0.05, s * 0.05)
                painter.drawRoundedRect(QRectF(s * 0.56, s * 0.56, s * 0.28, s * 0.28), s * 0.05, s * 0.05)
            elif gname == "key":
                painter.drawEllipse(QRectF(s * 0.14, s * 0.30, s * 0.36, s * 0.36))
                painter.drawLine(QPointF(s * 0.50, s * 0.48), QPointF(s * 0.86, s * 0.48))
                painter.drawLine(QPointF(s * 0.70, s * 0.48), QPointF(s * 0.70, s * 0.66))
                painter.drawLine(QPointF(s * 0.84, s * 0.48), QPointF(s * 0.84, s * 0.62))
            else:
                painter.drawEllipse(QRectF(s * 0.22, s * 0.22, s * 0.56, s * 0.56))
        finally:
            painter.end()

        qicon = QIcon()
        for mode in (QIcon.Mode.Normal, QIcon.Mode.Active, QIcon.Mode.Selected):
            qicon.addPixmap(pm, mode, QIcon.State.Off)
            qicon.addPixmap(pm, mode, QIcon.State.On)
        with self._lock:
            if len(self._tinted_icon_cache) > 256:
                self._tinted_icon_cache.clear()
            self._tinted_icon_cache[cache_key] = qicon
        return qicon

    def get_tinted_pixmap(
        self,
        category_key: str,
        size: int = DEFAULT_TEXT_ICON_SIZE,
        color_hex: Optional[str] = None,
        *,
        theme_colors: Optional[Dict[str, str]] = None,
        theme_key: str = "",
        active: bool = False,
    ) -> QPixmap:
        """Return an in-memory theme-adapted QPixmap (dark tint on light/paper themes for monochrome & relic icons)."""
        sz = max(12, int(size))
        eff_color = str(color_hex or "").strip()
        eff_theme = str(theme_key or "").strip()
        if not eff_color and theme_colors is not None:
            eff_color, auto_theme = resolve_theme_icon_tint(category_key, theme_colors)
            if not eff_theme:
                eff_theme = auto_theme
        if not eff_color:
            return self.get_text_icon(category_key, size=sz)
        qicon = self.get_tinted_qicon(
            category_key,
            size=sz,
            color_hex=eff_color,
            theme_key=eff_theme,
            active=active,
        )
        return self.get_text_icon(category_key, size=sz) if qicon.isNull() else qicon.pixmap(sz, sz)

    def get_polarity_qicon(
        self,
        polarity: Optional[str],
        *,
        size: int = 16,
        color_hex: Optional[str] = None,
        theme_key: str = "",
        active: bool = False,
    ) -> QIcon:
        """Return an in-memory tinted QIcon for a known polarity, or an empty QIcon() for universal/unknown."""
        canon = normalize_polarity_key(polarity)
        if not canon:
            return QIcon()
        col = color_hex if color_hex else get_polarity_default_color(canon)
        return self.get_tinted_qicon(
            f"pol_{canon}",
            size=size,
            color_hex=col,
            theme_key=theme_key,
            active=active,
        )

    def get_polarity_pixmap(
        self,
        polarity: Optional[str],
        *,
        size: int = 18,
        color_hex: Optional[str] = None,
        theme_key: str = "",
    ) -> QPixmap:
        """Return an in-memory tinted QPixmap for a known polarity, or a null QPixmap() for universal/unknown."""
        sz = max(12, int(size))
        qicon = self.get_polarity_qicon(
            polarity,
            size=sz,
            color_hex=color_hex,
            theme_key=theme_key,
        )
        return QPixmap() if qicon.isNull() else qicon.pixmap(sz, sz)

    def create_static_icon_label(
        self,
        category_key: str,
        *,
        size: int = DEFAULT_TEXT_ICON_SIZE,
        tooltip: str = "",
        color_hex: Optional[str] = None,
        parent: Optional[QWidget] = None,
    ) -> QLabel:
        """Create a lightweight non-clickable static Text Icon label (for currencies, eras, rewards)."""
        sz = max(12, int(size))
        lbl = QLabel(parent)
        lbl.setFixedSize(sz, sz)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet("background: transparent; border: none;")
        if color_hex:
            qicon = self.get_tinted_qicon(category_key, size=sz, color_hex=color_hex)
            pm = qicon.pixmap(sz, sz) if not qicon.isNull() else self.get_text_icon(category_key, size=sz)
            lbl.setPixmap(pm)
        else:
            lbl.setPixmap(self.get_text_icon(category_key, size=sz))
        if tooltip:
            lbl.setToolTip(tooltip)
        return lbl

    def create_clickable_icon(
        self,
        category_key: str,
        item_name: str,
        *,
        thumb_url: Optional[str] = None,
        wiki_name: Optional[str] = None,
        slug: str = "",
        en_name: str = "",
        zh_name: str = "",
        image_name: str = "",
        image_url: str = "",
        size: int = DEFAULT_TEXT_ICON_SIZE,
        lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        parent: Optional[QWidget] = None,
    ) -> ClickableTextIcon:
        """Create a compact 20x20 clickable Text Icon that opens the HD preview popup strictly on click."""
        return ClickableTextIcon(
            manager=self,
            category_key=category_key,
            item_name=item_name,
            thumb_url=thumb_url,
            wiki_name=wiki_name,
            slug=slug,
            en_name=en_name,
            zh_name=zh_name,
            image_name=image_name,
            image_url=image_url,
            size=size,
            lang=lang,
            theme_colors=theme_colors or self._theme_colors,
            parent=parent,
        )

    # ---- Warframe.market thumb index ----

    def _ensure_wm_index_loaded(self) -> None:
        if self._wm_index_loaded:
            return
        with self._lock:
            if self._wm_index_loaded:
                return
            self._wm_index_loaded = True
            self._load_wm_thumbs_from_files()

    def _load_wm_thumbs_from_files(self) -> None:
        wm_dict_path = _resolve_static_data_file("wm_items_dict.json")
        if wm_dict_path is not None:
            try:
                raw = json.loads(wm_dict_path.read_text(encoding="utf-8"))
                for row in raw.get("items") or []:
                    if isinstance(row, list) and len(row) >= 6:
                        slug = str(row[1] or "").strip().lower()
                        en_n = str(row[2] or "").strip()
                        zh_n = str(row[3] or "").strip()
                        thumb = str(row[5] or "").strip().lstrip("/")
                        cat = str(row[6] or "").strip().lower() if len(row) >= 7 else ""
                        if thumb:
                            if slug:
                                self._wm_thumb_by_slug[slug] = thumb
                            if en_n:
                                self._wm_thumb_by_en[_norm_lookup_key(en_n)] = thumb
                            if zh_n:
                                self._wm_thumb_by_zh[_norm_lookup_key(zh_n)] = thumb
                        if cat:
                            if slug:
                                self._wm_cat_by_slug[slug] = cat
                            if en_n:
                                self._wm_cat_by_en[_norm_lookup_key(en_n)] = cat
                            if zh_n:
                                self._wm_cat_by_zh[_norm_lookup_key(zh_n)] = cat
                    elif isinstance(row, dict):
                        slug = str(row.get("slug") or "").strip().lower()
                        en_n = str(row.get("en_name") or row.get("en") or "").strip()
                        zh_n = str(row.get("zh_name") or row.get("zh") or "").strip()
                        thumb = str(row.get("thumb") or "").strip().lstrip("/")
                        cat = str(row.get("icon_category") or "").strip().lower()
                        if thumb:
                            if slug:
                                self._wm_thumb_by_slug[slug] = thumb
                            if en_n:
                                self._wm_thumb_by_en[_norm_lookup_key(en_n)] = thumb
                            if zh_n:
                                self._wm_thumb_by_zh[_norm_lookup_key(zh_n)] = thumb
                        if cat:
                            if slug:
                                self._wm_cat_by_slug[slug] = cat
                            if en_n:
                                self._wm_cat_by_en[_norm_lookup_key(en_n)] = cat
                            if zh_n:
                                self._wm_cat_by_zh[_norm_lookup_key(zh_n)] = cat
            except Exception:
                pass

        prime_path = _resolve_static_data_file("prime_prices.json")
        if prime_path is not None:
            try:
                raw = json.loads(prime_path.read_text(encoding="utf-8"))
                for it in raw.get("items") or []:
                    if not isinstance(it, dict):
                        continue
                    thumb = str(it.get("thumb") or "").strip().lstrip("/")
                    if not thumb:
                        continue
                    slug = str(it.get("slug") or "").strip().lower()
                    en_n = str(it.get("en_name") or "").strip()
                    zh_n = str(it.get("zh_name") or "").strip()
                    if slug and slug not in self._wm_thumb_by_slug:
                        self._wm_thumb_by_slug[slug] = thumb
                    if en_n:
                        k_en = _norm_lookup_key(en_n)
                        if k_en and k_en not in self._wm_thumb_by_en:
                            self._wm_thumb_by_en[k_en] = thumb
                    if zh_n:
                        k_zh = _norm_lookup_key(zh_n)
                        if k_zh and k_zh not in self._wm_thumb_by_zh:
                            self._wm_thumb_by_zh[k_zh] = thumb
            except Exception:
                pass

    def register_wm_thumb(self, *, slug: str = "", en_name: str = "", zh_name: str = "", thumb: str = "") -> None:
        th = str(thumb or "").strip().lstrip("/")
        if not th:
            return
        self._ensure_wm_index_loaded()
        with self._lock:
            if slug:
                self._wm_thumb_by_slug[slug.strip().lower()] = th
            if en_name:
                self._wm_thumb_by_en[_norm_lookup_key(en_name)] = th
            if zh_name:
                self._wm_thumb_by_zh[_norm_lookup_key(zh_name)] = th

    def lookup_wm_thumb(self, *, slug: str = "", en_name: str = "", zh_name: str = "") -> str:
        self._ensure_wm_index_loaded()
        with self._lock:
            if slug:
                th = self._wm_thumb_by_slug.get(slug.strip().lower(), "")
                if th:
                    return th
            if en_name:
                th = self._wm_thumb_by_en.get(_norm_lookup_key(en_name), "")
                if th:
                    return th
            if zh_name:
                th = self._wm_thumb_by_zh.get(_norm_lookup_key(zh_name), "")
                if th:
                    return th
        return ""

    def lookup_wm_category(self, *, slug: str = "", en_name: str = "", zh_name: str = "") -> str:
        """Lookup the WM official-tags-derived icon category from `wm_items_dict.json`."""
        self._ensure_wm_index_loaded()
        with self._lock:
            if slug:
                cat = self._wm_cat_by_slug.get(slug.strip().lower(), "")
                if cat:
                    return cat
            if en_name:
                cat = self._wm_cat_by_en.get(_norm_lookup_key(en_name), "")
                if cat:
                    return cat
            if zh_name:
                cat = self._wm_cat_by_zh.get(_norm_lookup_key(zh_name), "")
                if cat:
                    return cat
        return ""

    # ---- Chinese -> English canonical name normalization (for Wiki / WFCD) ----

    def _ensure_zh_en_index_loaded(self) -> None:
        if self._zh_en_index_loaded:
            return
        with self._lock:
            if self._zh_en_index_loaded:
                return
            self._zh_en_index_loaded = True
            self._load_zh_en_index_from_files()

    def _put_zh_en(self, zh_text: str, en_text: str, *, overwrite: bool = False) -> None:
        zh = str(zh_text or "").strip()
        en = str(en_text or "").strip()
        if not zh or not en or _CJK_RE.search(en):
            return
        k = _norm_lookup_key(zh)
        if not k:
            return
        if overwrite or k not in self._zh_to_en:
            self._zh_to_en[k] = en

    def _load_zh_en_index_from_files(self) -> None:
        # 1. `data/weapons_riven.json` (highest priority for weapons, e.g. 月神 -> Soma, 认知&冲击 -> Ack & Brunt)
        weapons_path = _resolve_static_data_file("weapons_riven.json")
        if weapons_path is not None:
            try:
                raw = json.loads(weapons_path.read_text(encoding="utf-8"))
                weapons_map = raw.get("weapons") or {}
                if isinstance(weapons_map, dict):
                    for zh_name, info in weapons_map.items():
                        if not isinstance(info, dict):
                            continue
                        en_n = str(info.get("en_name") or "").strip()
                        if en_n:
                            self._put_zh_en(zh_name, en_n, overwrite=True)
                    aliases = raw.get("aliases") or {}
                    if isinstance(aliases, dict):
                        for alias_zh, target_zh in aliases.items():
                            target_info = weapons_map.get(target_zh)
                            if isinstance(target_info, dict):
                                en_n = str(target_info.get("en_name") or "").strip()
                                if en_n:
                                    self._put_zh_en(alias_zh, en_n)
            except Exception:
                pass

        # 2. `data/resources_wiki.json` (74 materials + aliases + pre-resolved Wiki image_url)
        res_path = _resolve_static_data_file("resources_wiki.json")
        if res_path is not None:
            try:
                rows = json.loads(res_path.read_text(encoding="utf-8"))
                if isinstance(rows, list):
                    for row in rows:
                        if not isinstance(row, dict):
                            continue
                        zh_n = str(row.get("name_zh") or "").strip()
                        en_n = str(row.get("name_en") or "").strip()
                        img_u = str(row.get("image_url") or "").strip()
                        if en_n:
                            if zh_n:
                                self._put_zh_en(zh_n, en_n)
                            for al in row.get("aliases") or []:
                                al_s = str(al or "").strip()
                                if al_s and _CJK_RE.search(al_s):
                                    self._put_zh_en(al_s, en_n)
                            if img_u.startswith("http"):
                                k_en = _norm_lookup_key(en_n)
                                if k_en and k_en not in self._resource_img_by_en:
                                    self._resource_img_by_en[k_en] = img_u
                                if zh_n:
                                    k_zh = _norm_lookup_key(zh_n)
                                    if k_zh and k_zh not in self._resource_img_by_zh:
                                        self._resource_img_by_zh[k_zh] = img_u
            except Exception:
                pass

        # 3. `data/baro_catalog.json` (Baro Ki'Teer zh_overrides + en_overrides)
        baro_path = _resolve_static_data_file("baro_catalog.json")
        if baro_path is not None:
            try:
                raw = json.loads(baro_path.read_text(encoding="utf-8"))
                zh_ov = raw.get("zh_overrides") or {}
                en_ov = raw.get("en_overrides") or {}
                if isinstance(zh_ov, dict):
                    for en_k, zh_v in zh_ov.items():
                        canon_en = str(en_ov.get(en_k) or "").strip() or _smart_title_en(en_k)
                        self._put_zh_en(zh_v, canon_en)
                        # Also index stripped variant without trailing `(装饰)` / `蓝图`
                        stripped_zh = _strip_display_noise(str(zh_v), strip_blueprint=True)
                        if stripped_zh and stripped_zh != str(zh_v).strip():
                            self._put_zh_en(stripped_zh, _strip_display_noise(canon_en, strip_blueprint=True) or canon_en)
            except Exception:
                pass

        # 4. `data/wm_items_dict.json` (all 3,900+ WM items)
        wm_dict_path = _resolve_static_data_file("wm_items_dict.json")
        if wm_dict_path is not None:
            try:
                raw = json.loads(wm_dict_path.read_text(encoding="utf-8"))
                for row in raw.get("items") or []:
                    if isinstance(row, list) and len(row) >= 4:
                        en_n = str(row[2] or "").strip()
                        zh_n = str(row[3] or "").strip()
                    elif isinstance(row, dict):
                        en_n = str(row.get("en_name") or row.get("en") or "").strip()
                        zh_n = str(row.get("zh_name") or row.get("zh") or "").strip()
                    else:
                        continue
                    if en_n and zh_n:
                        self._put_zh_en(zh_n, en_n)
                        # Also map base name without 一套 / Set when base isn't already mapped
                        if zh_n.endswith("一套") and en_n.lower().endswith(" set"):
                            self._put_zh_en(zh_n[:-2].strip(), en_n[:-4].strip())
            except Exception:
                pass

        # 5. Built-in Warframe/Circuit/Valence/Worldstate item dictionaries (e.g. Fieldron, Circuit Incarnons)
        try:
            from src.weekly_vendors import (
                CALENDAR_REWARD_ZH,
                CIRCUIT_INCARNON_ZH,
                VALENCE_WEAPON_ZH,
                WARFRAME_ZH,
            )

            for _k, (zh_nm, en_nm) in CIRCUIT_INCARNON_ZH.items():
                self._put_zh_en(zh_nm, en_nm)
            for en_k, zh_disp in WARFRAME_ZH.items():
                en_cap = _smart_title_en(en_k)
                self._put_zh_en(zh_disp, en_cap)
                # Also index the Chinese nickname inside parens if present, e.g. '磁力' -> 'Mag'
                m_nick = re.search(r"[（(]([^()（）]+)[）)]", zh_disp)
                if m_nick:
                    self._put_zh_en(m_nick.group(1).strip(), en_cap)
            for en_k, zh_nm in VALENCE_WEAPON_ZH.items():
                self._put_zh_en(zh_nm, _smart_title_en(en_k))
            for en_k, zh_nm in CALENDAR_REWARD_ZH.items():
                self._put_zh_en(zh_nm, _smart_title_en(en_k))
        except Exception:
            pass

        try:
            from src.worldstate_client import ITEM_EXACT_ZH

            for en_k, zh_nm in ITEM_EXACT_ZH.items():
                self._put_zh_en(zh_nm, _smart_title_en(en_k))
        except Exception:
            pass

    def resolve_english_wiki_title(
        self,
        *,
        wiki_name: str = "",
        en_name: str = "",
        zh_name: str = "",
        item_name: str = "",
    ) -> str:
        """Normalize any display/bilingual/Chinese item name into a clean canonical English Wiki title."""
        candidates = [wiki_name, en_name, zh_name, item_name]
        # Pass 1: try cleaning each candidate; if we obtain a pure-English title, return it immediately
        cleaned_cjk_candidates: List[str] = []
        raw_cjk_candidates: List[str] = []
        for raw in candidates:
            s_raw = str(raw or "").strip()
            if not s_raw:
                continue
            cleaned = _strip_display_noise(s_raw, strip_blueprint=True)
            if cleaned and not _CJK_RE.search(cleaned):
                return cleaned
            if cleaned:
                cleaned_cjk_candidates.append(cleaned)
            pre_bp = _strip_display_noise(s_raw, strip_blueprint=False)
            if pre_bp and pre_bp != cleaned:
                raw_cjk_candidates.append(pre_bp)
            raw_cjk_candidates.append(s_raw)

        # Pass 2: reverse-lookup Chinese candidates in bundled local dictionaries
        if cleaned_cjk_candidates or raw_cjk_candidates:
            self._ensure_zh_en_index_loaded()
            with self._lock:
                for cand in cleaned_cjk_candidates + raw_cjk_candidates:
                    k = _norm_lookup_key(cand)
                    if not k:
                        continue
                    en_hit = self._zh_to_en.get(k, "")
                    if en_hit:
                        return _strip_display_noise(en_hit, strip_blueprint=True) or en_hit

        # Fallback: return the first cleaned string even if unresolved
        return cleaned_cjk_candidates[0] if cleaned_cjk_candidates else ""

    # ---- Multi-source HD URL resolution & Pure Memory LRU ----

    def resolve_candidate_urls(
        self,
        *,
        thumb_url: str = "",
        slug: str = "",
        en_name: str = "",
        zh_name: str = "",
        image_name: str = "",
        image_url: str = "",
        wiki_name: str = "",
        item_name: str = "",
    ) -> List[str]:
        """Resolve HD preview URLs in strict priority:
        1. Warframe.market CDN (`https://warframe.market/static/assets/{thumb}`)
        2. WFCD / Warframestat CDN (`https://cdn.warframestat.us/img/{imageName}`)
        3. Direct `image_url` (upscaled to 300px if Wiki thumb URL, plus original fallback)
        4. Official Wiki API (`wiki_api://{canonical_en_title}` -> `pithumbsize=300` with redirects & search fallback)
        """
        urls: List[str] = []
        canon_en = self.resolve_english_wiki_title(
            wiki_name=wiki_name,
            en_name=en_name,
            zh_name=zh_name,
            item_name=item_name,
        )

        # 1. Warframe.market CDN
        th = str(thumb_url or "").strip().lstrip("/")
        if not th and (slug or en_name or zh_name or canon_en):
            th = self.lookup_wm_thumb(slug=slug, en_name=en_name or canon_en, zh_name=zh_name or item_name)
            if not th and canon_en and canon_en != en_name:
                th = self.lookup_wm_thumb(en_name=canon_en)
        if th:
            if th.startswith("http://") or th.startswith("https://"):
                urls.append(th)
            else:
                urls.append(f"{WM_ASSET_BASE_URL}{th}")

        # 2. WFCD / Warframestat CDN
        img_name = str(image_name or "").strip().lstrip("/")
        if img_name:
            if img_name.startswith("http://") or img_name.startswith("https://"):
                urls.append(img_name)
            else:
                urls.append(f"{WFCD_CDN_BASE_URL}{img_name}")

        # 3. Direct pre-resolved URL (upgrade Wiki 128px thumb -> 300px for crisp popup, keep original fallback)
        direct_url = str(image_url or "").strip()
        if not direct_url and (canon_en or zh_name or item_name):
            self._ensure_zh_en_index_loaded()
            with self._lock:
                if canon_en:
                    direct_url = self._resource_img_by_en.get(_norm_lookup_key(canon_en), "")
                if not direct_url and (zh_name or item_name):
                    direct_url = self._resource_img_by_zh.get(_norm_lookup_key(zh_name or item_name), "")
        if direct_url.startswith("http://") or direct_url.startswith("https://"):
            if "wiki.warframe.com" in direct_url and "/128px-" in direct_url:
                urls.append(direct_url.replace("/128px-", "/300px-"))
            urls.append(direct_url)

        # 4. Official Wiki API fallback (normalized canonical English title)
        title = canon_en or str(wiki_name or "").strip() or str(en_name or "").strip()
        if title:
            urls.append(f"{_WIKI_API_SCHEME}{title}")

        deduped: List[str] = []
        seen: set[str] = set()
        for u in urls:
            if u not in seen:
                seen.add(u)
                deduped.append(u)
        return deduped

    @staticmethod
    def build_cache_key(
        *,
        thumb_url: str = "",
        slug: str = "",
        en_name: str = "",
        image_name: str = "",
        image_url: str = "",
        wiki_name: str = "",
        item_name: str = "",
    ) -> str:
        seed = (
            slug.strip().lower()
            or thumb_url.strip().lower()
            or image_name.strip().lower()
            or image_url.strip()
            or wiki_name.strip().lower()
            or en_name.strip().lower()
            or item_name.strip().lower()
        )
        if not seed:
            return ""
        return hashlib.sha1(seed.encode("utf-8")).hexdigest()[:16]

    def _lru_get(self, cache_key: str) -> Optional[QPixmap]:
        with self._lock:
            pm = self._preview_lru.get(cache_key)
            if pm is not None and not pm.isNull():
                self._preview_lru.move_to_end(cache_key)
                return pm
            return None

    def _lru_put(self, cache_key: str, pixmap: QPixmap) -> None:
        if pixmap.isNull():
            return
        with self._lock:
            self._preview_lru[cache_key] = pixmap
            self._preview_lru.move_to_end(cache_key)
            while len(self._preview_lru) > self._max_memory_items:
                self._preview_lru.popitem(last=False)

    # ---- Click-to-Preview Popup Controller ----

    def _ensure_popup(self, theme_colors: Optional[Dict[str, str]] = None) -> ItemImagePreviewPopup:
        if self._popup is None:
            self._popup = ItemImagePreviewPopup(theme_colors=theme_colors or self._theme_colors)
        else:
            try:
                self._popup.apply_theme(theme_colors or self._theme_colors)
            except RuntimeError:
                self._popup = ItemImagePreviewPopup(theme_colors=theme_colors or self._theme_colors)
        return self._popup

    def show_preview(
        self,
        *,
        anchor: Optional[QWidget],
        item_name: str,
        thumb_url: str = "",
        wiki_name: str = "",
        slug: str = "",
        en_name: str = "",
        zh_name: str = "",
        image_name: str = "",
        image_url: str = "",
        lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
    ) -> Optional[ItemImagePreviewPopup]:
        """Open the click-triggered HD preview popup, checking pure memory LRU before async fetch."""
        if self._is_shut_down:
            return None

        popup = self._ensure_popup(theme_colors=theme_colors)
        self._active_preview_name = item_name
        self._active_preview_lang = lang
        self._preview_generation += 1
        gen = self._preview_generation

        # Cancel any prior in-flight preview worker safely via QThreadRetainer
        if self._active_worker is not None:
            prev = self._active_worker
            self._active_worker = None
            self._retainer.retire(prev, stop_fn=prev.cancel)

        cache_key = self.build_cache_key(
            thumb_url=thumb_url,
            slug=slug,
            en_name=en_name,
            image_name=image_name,
            image_url=image_url,
            wiki_name=wiki_name,
            item_name=item_name,
        )

        # 1. Pure memory LRU hit -> instant HD display
        if cache_key:
            hit = self._lru_get(cache_key)
            if hit is not None:
                popup.show_pixmap(item_name, hit)
                popup.position_near(anchor)
                popup.show()
                return popup

        candidates = self.resolve_candidate_urls(
            thumb_url=thumb_url,
            slug=slug,
            en_name=en_name,
            zh_name=zh_name,
            image_name=image_name,
            image_url=image_url,
            wiki_name=wiki_name,
            item_name=item_name,
        )
        if not candidates or not cache_key:
            popup.show_failed(item_name, lang=lang)
            popup.position_near(anchor)
            popup.show()
            return popup

        popup.show_loading(item_name, lang=lang)
        popup.position_near(anchor)
        popup.show()

        worker = _PreviewImageWorker(
            generation=gen,
            cache_key=cache_key,
            candidate_urls=candidates,
            timeout=self._http_timeout_sec,
            fetcher=self._fetcher,
        )
        worker.loaded.connect(self._on_preview_worker_loaded)
        self._active_worker = worker
        self._retainer.track(worker)
        worker.start()
        return popup

    def _on_preview_worker_loaded(self, generation: int, cache_key: str, img: QImage, success: bool) -> None:
        if self._is_shut_down:
            return

        if success and not img.isNull():
            pm = QPixmap.fromImage(img)
            if not pm.isNull():
                self._lru_put(cache_key, pm)
                self.preview_loaded.emit(cache_key, pm)
                if generation == self._preview_generation and self._popup is not None:
                    try:
                        if self._popup.isVisible():
                            self._popup.show_pixmap(self._active_preview_name, pm)
                    except RuntimeError:
                        self._popup = None
                return

        if generation == self._preview_generation and self._popup is not None:
            try:
                if self._popup.isVisible():
                    self._popup.show_failed(self._active_preview_name, lang=self._active_preview_lang)
            except RuntimeError:
                self._popup = None

    def hide_preview(self) -> None:
        """Hide any currently visible preview popup (e.g. on tab switch)."""
        if self._popup is not None:
            try:
                if self._popup.isVisible():
                    self._popup.hide()
            except RuntimeError:
                self._popup = None

    def shutdown(self, timeout_ms: int = 2000) -> None:
        """Close preview popup, retire active worker, and drain QThreadRetainer before app exit."""
        self._is_shut_down = True
        self._preview_generation += 1
        if self._popup is not None:
            try:
                self._popup.hide()
                self._popup.deleteLater()
            except RuntimeError:
                pass
            self._popup = None
        if self._active_worker is not None:
            prev = self._active_worker
            self._active_worker = None
            self._retainer.retire(prev, stop_fn=prev.cancel)
        self._retainer.wait_all(timeout_ms=timeout_ms)
        with self._lock:
            self._preview_lru.clear()


def normalize_wiki_title(raw_name: str, *, manager: Optional[IconManager] = None) -> str:
    """Normalize a display/bilingual/Chinese item name into a canonical English Warframe Wiki title."""
    mgr = manager or IconManager.instance()
    return mgr.resolve_english_wiki_title(wiki_name=raw_name, item_name=raw_name)
