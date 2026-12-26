"""Global Wishlist ("我想要") Store — atomic persistence, Prime part progress, & cross-module sync.

Architecture guarantees:
  - Pure local read-only / no-login design.
  - Persisted atomically to `get_data_dir() / "wishlist.json"` via temp-file + `os.replace`.
  - Never bundled in public releases (listed in `.gitignore` and release hygiene filters).
  - Emits PyQt signals (`wishlist_changed`, `baro_owned_sync_requested`) for instant UI sync.
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QObject, pyqtSignal

from src.data_updater import get_data_dir, resolve_data_file
from src.icon_manager import infer_item_category_key, normalize_wiki_title
from src.io_utils import atomic_write_json, resolve_user_config_path
from src.settings_manager import load_user_settings, save_user_settings

DEFAULT_WISHLIST_FILENAME = "wishlist.json"
LEGACY_MARKET_WATCHLIST_FILENAME = "market_watchlist.json"
WISHLIST_SCHEMA_VERSION = 1
MAX_MARKET_SEARCH_HISTORY = 10
VALID_ORDER_DISPLAY_LIMITS: Tuple[int, ...] = (10, 20, 30, 50, 0)  # 0 means "All"
DEFAULT_ORDER_DISPLAY_LIMIT = 10


def normalize_order_display_limit(value: Any) -> int:
    """Normalize persisted order display limit to one of `VALID_ORDER_DISPLAY_LIMITS`."""
    try:
        iv = int(value)
    except (TypeError, ValueError):
        return DEFAULT_ORDER_DISPLAY_LIMIT
    return iv if iv in VALID_ORDER_DISPLAY_LIMITS else DEFAULT_ORDER_DISPLAY_LIMIT


@dataclass
class MarketHistoryEntry:
    """One recent manual market price lookup history entry."""

    slug: str
    en_name: str
    zh_name: str = ""
    max_rank: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "slug": self.slug,
            "en_name": self.en_name,
            "zh_name": self.zh_name,
        }
        if self.max_rank is not None:
            out["max_rank"] = int(self.max_rank)
        return out

    @classmethod
    def from_dict(cls, raw: Any) -> Optional["MarketHistoryEntry"]:
        if not isinstance(raw, dict):
            return None
        slug = str(raw.get("slug") or "").strip().lower()
        en_name = str(raw.get("en_name") or "").strip()
        zh_name = str(raw.get("zh_name") or "").strip()
        if not slug:
            return None
        mr = raw.get("max_rank")
        mr_val = (
            int(mr)
            if isinstance(mr, (int, float)) and not isinstance(mr, bool) and int(mr) > 0
            else None
        )
        return cls(slug=slug, en_name=en_name or slug, zh_name=zh_name, max_rank=mr_val)


def evaluate_target_price_hit(
    item: Any,
    current_sell_price: Optional[int],
    current_buy_price: Optional[int] = None,
) -> bool:
    """Return True if *item*'s current price meets its configured target alert condition."""
    t_dir = str(getattr(item, "target_direction", "") or "").strip().lower()
    t_price = getattr(item, "target_price", None)
    if not t_dir or t_price is None or int(t_price) <= 0:
        return False
    if t_dir == "buy_below":
        return current_sell_price is not None and int(current_sell_price) <= int(t_price)
    if t_dir == "sell_above":
        ref = current_sell_price if current_sell_price is not None else current_buy_price
        return ref is not None and int(ref) >= int(t_price)
    return False

WISHLIST_TYPES: Tuple[str, ...] = (
    "prime_set",
    "market_item",
    "rotation_item",
    "relic",
    "resource",
)

ROTATION_SOURCES: Tuple[str, ...] = (
    "baro",
    "circuit_frame",
    "circuit_incarnon",
    "coda",
    "tenet",
)

VALENCE_ELEMENTS: Tuple[Tuple[str, str, str], ...] = (
    ("", "任意元素", "Any Element"),
    ("impact", "冲击", "Impact"),
    ("heat", "火焰", "Heat"),
    ("cold", "冰冻", "Cold"),
    ("electricity", "电击", "Electricity"),
    ("toxin", "毒素", "Toxin"),
    ("magnetic", "磁力", "Magnetic"),
    ("radiation", "辐射", "Radiation"),
)

_ELEMENT_ALIASES: Dict[str, str] = {
    "impact": "impact",
    "冲击": "impact",
    "heat": "heat",
    "fire": "heat",
    "火焰": "heat",
    "火": "heat",
    "cold": "cold",
    "ice": "cold",
    "冰冻": "cold",
    "冰": "cold",
    "electricity": "electricity",
    "electric": "electricity",
    "电击": "electricity",
    "电": "electricity",
    "toxin": "toxin",
    "poison": "toxin",
    "毒素": "toxin",
    "毒": "toxin",
    "magnetic": "magnetic",
    "磁力": "magnetic",
    "磁": "magnetic",
    "radiation": "radiation",
    "辐射": "radiation",
}

_PRIME_PART_SUFFIXES_EN: Tuple[str, ...] = (
    "blueprint",
    "neuroptics",
    "chassis",
    "systems",
    "barrel",
    "receiver",
    "stock",
    "blade",
    "handle",
    "hilt",
    "guard",
    "grip",
    "string",
    "lower limb",
    "upper limb",
    "link",
    "head",
    "gauntlet",
    "boot",
    "blades",
    "pouch",
    "stars",
    "disc",
    "chain",
    "ornament",
    "subcortex",
    "cerebrum",
    "carapace",
    "harness",
    "wings",
    "band",
    "buckle",
    "collar",
    "casing",
    "core",
    "engine",
    "pod",
    "weapon pod",
)

_NORM_KEY_RE = re.compile(r"[^a-z0-9\u4e00-\u9fff]+")


def normalize_match_key(text: str) -> str:
    """Normalize an item/weapon/part name into a comparison key."""
    s = str(text or "").strip().lower()
    if not s:
        return ""
    s = re.sub(r"\s*\[[^\]]*\]\s*", " ", s)
    s = _NORM_KEY_RE.sub("", s)
    return s


def normalize_element_key(element: str) -> str:
    s = str(element or "").strip().lower()
    if not s:
        return ""
    return _ELEMENT_ALIASES.get(s, s)


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    """Atomically write JSON via sibling temp file + `os.replace`."""
    atomic_write_json(path, payload, compact=False)


def _resolve_static_data_file(filename: str) -> Optional[Path]:
    return resolve_data_file(filename)


_BARO_CATALOG_KEYS_LOCK = threading.Lock()
_BARO_CATALOG_KEY_MAP: Optional[Dict[str, str]] = None


def _load_baro_catalog_key_map() -> Dict[str, str]:
    """Build normalized lookup map `{norm_key: canonical_baro_key}` from `data/baro_catalog.json`."""
    global _BARO_CATALOG_KEY_MAP
    with _BARO_CATALOG_KEYS_LOCK:
        if _BARO_CATALOG_KEY_MAP is not None:
            return _BARO_CATALOG_KEY_MAP
        mapping: Dict[str, str] = {}
        path = _resolve_static_data_file("baro_catalog.json")
        if path is not None:
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    en_over = raw.get("en_overrides") or {}
                    zh_over = raw.get("zh_overrides") or {}
                    recs = raw.get("recommendations") or {}
                    if isinstance(zh_over, dict):
                        for raw_k, zh_v in zh_over.items():
                            canon = str((en_over or {}).get(raw_k) or raw_k).strip()
                            if not canon:
                                continue
                            if canon == canon.lower():
                                canon = canon.title()
                            for cand in (raw_k, canon, zh_v):
                                nk = normalize_match_key(str(cand or ""))
                                if nk and nk not in mapping:
                                    mapping[nk] = canon
                    if isinstance(recs, dict):
                        for raw_k in recs.keys():
                            canon = str((en_over or {}).get(raw_k) or raw_k).strip()
                            if not canon:
                                continue
                            if canon == canon.lower():
                                canon = canon.title()
                            for cand in (raw_k, canon):
                                nk = normalize_match_key(str(cand or ""))
                                if nk and nk not in mapping:
                                    mapping[nk] = canon
            except Exception:
                pass
        _BARO_CATALOG_KEY_MAP = mapping
        return mapping


def detect_baro_trackable(
    *,
    name_en: str = "",
    name_zh: str = "",
    slug: str = "",
    baro_key: str = "",
    rotation_source: str = "",
) -> Tuple[bool, str]:
    """Detect whether an item is sold by Baro Ki'Teer via `baro_catalog.json` or `mod_drop_data`."""
    if str(rotation_source or "").strip().lower() == "baro":
        return True, str(baro_key or name_en or "").strip()

    key_map = _load_baro_catalog_key_map()
    slug_sp = str(slug or "").strip().replace("_", " ")
    for cand in (baro_key, name_en, name_zh, slug_sp):
        nk = normalize_match_key(str(cand or ""))
        if nk and nk in key_map:
            return True, key_map[nk]

    # Secondary check: ModDropRepository sources mentioning Baro Ki'Teer
    query_key = str(name_en or slug_sp or "").strip()
    if query_key:
        try:
            from src.mod_drop_data import ModDropRepository

            info = ModDropRepository.instance().get_mod_sources(query_key)
            if info:
                grouped = info.get("grouped_sources") or {}
                for src in grouped.get("shop") or []:
                    loc_en = str(getattr(src, "location_en", "") or "").lower()
                    loc_zh = str(getattr(src, "location_zh", "") or "")
                    if "baro" in loc_en or "虚空商人" in loc_zh or "奸商" in loc_zh:
                        return True, str(name_en or baro_key or query_key).strip()
        except Exception:
            pass
    return False, ""


@dataclass
class WishlistPrimePart:
    """One component part of a tracked Prime set."""

    slug: str
    name_en: str
    name_zh: str = ""
    owned: bool = False
    plat_price: Optional[float] = None
    ducats: int = 0

    def display_name(self, lang: str = "zh_CN") -> str:
        is_zh = lang in ("zh_CN", "zh_TW")
        return (self.name_zh or self.name_en) if is_zh else (self.name_en or self.name_zh)

    def short_part_label(self, set_name_en: str = "", set_name_zh: str = "", lang: str = "zh_CN") -> str:
        """Strip the parent Prime set prefix so inline part chips stay compact."""
        full = self.display_name(lang)
        prefix = (set_name_zh if lang in ("zh_CN", "zh_TW") else set_name_en).strip()
        for tail in ("一套", " Set", " set"):
            if prefix.endswith(tail):
                prefix = prefix[: -len(tail)].strip()
        if prefix and full.lower().startswith(prefix.lower()):
            rest = full[len(prefix) :].strip(" -·_")
            if rest:
                return rest
        # Fallback: take text after "Prime"
        m = re.search(r"prime\s+(.+)$", full, flags=re.IGNORECASE)
        if m and m.group(1).strip():
            return m.group(1).strip()
        return full

    def to_dict(self) -> Dict[str, Any]:
        return {
            "slug": self.slug,
            "name_en": self.name_en,
            "name_zh": self.name_zh,
            "owned": bool(self.owned),
            "plat_price": self.plat_price,
            "ducats": int(self.ducats or 0),
        }

    @classmethod
    def from_dict(cls, raw: Any) -> Optional["WishlistPrimePart"]:
        if not isinstance(raw, dict):
            return None
        slug = str(raw.get("slug") or "").strip().lower()
        name_en = str(raw.get("name_en") or "").strip()
        name_zh = str(raw.get("name_zh") or "").strip()
        if not slug and not name_en:
            return None
        if not slug:
            slug = re.sub(r"[^a-z0-9]+", "_", name_en.lower()).strip("_")
        plat_raw = raw.get("plat_price")
        plat_val: Optional[float] = None
        if isinstance(plat_raw, (int, float)) and not isinstance(plat_raw, bool) and plat_raw > 0:
            plat_val = round(float(plat_raw), 1)
        try:
            duc = max(0, int(raw.get("ducats") or 0))
        except (TypeError, ValueError):
            duc = 0
        return cls(
            slug=slug,
            name_en=name_en or slug.replace("_", " ").title(),
            name_zh=name_zh,
            owned=bool(raw.get("owned", False)),
            plat_price=plat_val,
            ducats=duc,
        )


@dataclass
class WishlistItem:
    """Universal tracked wishlist entry covering all 5 Warframe target categories."""

    id: str
    item_type: str  # prime_set | market_item | rotation_item | relic | resource
    name_en: str
    name_zh: str = ""
    slug: str = ""
    icon_category: str = ""
    thumb_url: str = ""
    image_url: str = ""
    wiki_name: str = ""
    wiki_url: str = ""
    notes: str = ""
    archived: bool = False
    obtained: bool = False
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    # prime_set fields
    parts: List[WishlistPrimePart] = field(default_factory=list)

    # market_item fields
    target_price: Optional[int] = None
    target_direction: str = "buy_below"  # buy_below | sell_above
    last_sell_price: Optional[int] = None
    prev_sell_price: Optional[int] = None
    last_buy_price: Optional[int] = None
    max_rank: Optional[int] = None
    rank_filter: Optional[int] = None

    # rotation_item / cross-type Baro tracking fields
    rotation_source: str = ""  # baro | circuit_frame | circuit_incarnon | coda | tenet
    baro_key: str = ""  # stable uniqueName or normalized EN name for Baro sync
    baro_trackable: bool = False  # True if item is also sold by Baro Ki'Teer
    baro_notify_enabled: bool = True  # desktop alert when Baro brings this item
    target_element: str = ""  # coda/tenet element filter ("" = any)
    min_bonus_pct: Optional[float] = None  # coda/tenet min % threshold (e.g. 50.0)
    ducats: int = 0
    credits: int = 0

    # relic fields
    relic_era: str = ""  # lith | meso | neo | axi | requiem | omnia | vanguard

    # resource fields
    resource_id: str = ""
    top1_title: str = ""
    top1_location: str = ""
    top1_tips: str = ""

    def display_name(self, lang: str = "zh_CN") -> str:
        is_zh = lang in ("zh_CN", "zh_TW")
        return (self.name_zh or self.name_en) if is_zh else (self.name_en or self.name_zh)

    @property
    def owned_parts_count(self) -> int:
        return sum(1 for p in self.parts if p.owned)

    @property
    def total_parts_count(self) -> int:
        return len(self.parts)

    @property
    def progress_text(self) -> str:
        if self.item_type == "prime_set" and self.parts:
            return f"{self.owned_parts_count}/{self.total_parts_count}"
        return ""

    @property
    def is_prime_complete(self) -> bool:
        return (
            self.item_type == "prime_set"
            and len(self.parts) > 0
            and all(p.owned for p in self.parts)
        )

    @property
    def price_delta(self) -> Optional[int]:
        if self.last_sell_price is None or self.prev_sell_price is None:
            return None
        return int(self.last_sell_price) - int(self.prev_sell_price)

    def is_market_target_hit(self) -> bool:
        if not self.slug or self.target_price is None or self.target_price <= 0:
            return False
        t_dir = (self.target_direction or "buy_below").strip().lower()
        if t_dir == "sell_above":
            ref = self.last_sell_price if self.last_sell_price is not None else self.last_buy_price
            return ref is not None and int(ref) >= int(self.target_price)
        return self.last_sell_price is not None and int(self.last_sell_price) <= int(self.target_price)

    def is_baro_trackable(self) -> bool:
        """Return True if this item is sold by Baro Ki'Teer regardless of primary item_type."""
        if self.baro_trackable or (self.item_type == "rotation_item" and self.rotation_source == "baro"):
            return True
        is_trk, canon = detect_baro_trackable(
            name_en=self.name_en,
            name_zh=self.name_zh,
            slug=self.slug,
            baro_key=self.baro_key,
            rotation_source=self.rotation_source,
        )
        if is_trk:
            self.baro_trackable = True
            if not self.baro_key and canon:
                self.baro_key = canon
        return is_trk

    def effective_baro_key(self) -> str:
        raw_key = self.baro_key
        if not raw_key:
            _trk, canon = detect_baro_trackable(
                name_en=self.name_en,
                name_zh=self.name_zh,
                slug=self.slug,
                baro_key=self.baro_key,
                rotation_source=self.rotation_source,
            )
            raw_key = canon or self.name_en
        clean = str(raw_key or "").strip()
        if clean and not clean.startswith("/"):
            return re.sub(r"\s+", " ", clean).lower()
        return clean

    def effective_icon_category(self) -> str:
        if self.icon_category:
            return self.icon_category
        if self.item_type == "resource":
            return "loot"
        if self.item_type == "relic":
            era = (self.relic_era or "").strip().lower()
            if era in ("lith", "meso", "neo", "axi", "requiem"):
                return f"relic_{era}"
            return infer_item_category_key(en_name=self.name_en, zh_name=self.name_zh, slug=self.slug)
        if self.item_type == "rotation_item":
            if self.rotation_source == "circuit_frame":
                return "warframe"
            if self.rotation_source in ("coda", "tenet", "circuit_incarnon"):
                cat = infer_item_category_key(en_name=self.name_en, zh_name=self.name_zh, slug=self.slug)
                return "rifle" if cat == "default" else cat
        return infer_item_category_key(en_name=self.name_en, zh_name=self.name_zh, slug=self.slug)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "item_type": self.item_type,
            "name_en": self.name_en,
            "name_zh": self.name_zh,
            "slug": self.slug,
            "icon_category": self.icon_category,
            "thumb_url": self.thumb_url,
            "image_url": self.image_url,
            "wiki_name": self.wiki_name,
            "wiki_url": self.wiki_url,
            "notes": self.notes,
            "archived": bool(self.archived),
            "obtained": bool(self.obtained),
            "created_at": round(float(self.created_at or 0.0), 1),
            "updated_at": round(float(self.updated_at or 0.0), 1),
            "parts": [p.to_dict() for p in self.parts],
            "target_price": self.target_price,
            "target_direction": self.target_direction,
            "last_sell_price": self.last_sell_price,
            "prev_sell_price": self.prev_sell_price,
            "last_buy_price": self.last_buy_price,
            "max_rank": self.max_rank,
            "rank_filter": self.rank_filter,
            "rotation_source": self.rotation_source,
            "baro_key": self.baro_key,
            "baro_trackable": bool(self.baro_trackable),
            "baro_notify_enabled": bool(self.baro_notify_enabled),
            "target_element": self.target_element,
            "min_bonus_pct": self.min_bonus_pct,
            "ducats": int(self.ducats or 0),
            "credits": int(self.credits or 0),
            "relic_era": self.relic_era,
            "resource_id": self.resource_id,
            "top1_title": self.top1_title,
            "top1_location": self.top1_location,
            "top1_tips": self.top1_tips,
        }

    @classmethod
    def from_dict(cls, raw: Any) -> Optional["WishlistItem"]:
        if not isinstance(raw, dict):
            return None
        item_type = str(raw.get("item_type") or "").strip().lower()
        if item_type not in WISHLIST_TYPES:
            return None
        name_en = str(raw.get("name_en") or "").strip()
        name_zh = str(raw.get("name_zh") or "").strip()
        slug = str(raw.get("slug") or "").strip().lower()
        if not name_en and not name_zh and not slug:
            return None

        def _opt_int(val: Any, allow_zero: bool = True) -> Optional[int]:
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                iv = int(round(float(val)))
                if iv > 0 or (allow_zero and iv == 0):
                    return iv
            return None

        def _opt_float(val: Any) -> Optional[float]:
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                fv = float(val)
                if fv > 0:
                    return round(fv, 1)
            return None

        parts: List[WishlistPrimePart] = []
        for pr in raw.get("parts") or []:
            p = WishlistPrimePart.from_dict(pr)
            if p is not None:
                parts.append(p)

        rot_src = str(raw.get("rotation_source") or "").strip().lower()
        if rot_src not in ROTATION_SOURCES:
            rot_src = ""

        item_id = str(raw.get("id") or "").strip() or uuid.uuid4().hex[:12]
        t_dir = str(raw.get("target_direction") or "buy_below").strip().lower()
        if t_dir not in ("buy_below", "sell_above"):
            t_dir = "buy_below"

        try:
            created_at = float(raw.get("created_at") or time.time())
        except (TypeError, ValueError):
            created_at = time.time()
        try:
            updated_at = float(raw.get("updated_at") or created_at)
        except (TypeError, ValueError):
            updated_at = created_at

        return cls(
            id=item_id,
            item_type=item_type,
            name_en=name_en or name_zh or slug,
            name_zh=name_zh,
            slug=slug,
            icon_category=str(raw.get("icon_category") or "").strip().lower(),
            thumb_url=str(raw.get("thumb_url") or "").strip(),
            image_url=str(raw.get("image_url") or "").strip(),
            wiki_name=str(raw.get("wiki_name") or "").strip(),
            wiki_url=str(raw.get("wiki_url") or "").strip(),
            notes=str(raw.get("notes") or "").strip(),
            archived=bool(raw.get("archived", False)),
            obtained=bool(raw.get("obtained", False)),
            created_at=created_at,
            updated_at=updated_at,
            parts=parts,
            target_price=_opt_int(raw.get("target_price"), allow_zero=False),
            target_direction=t_dir,
            last_sell_price=_opt_int(raw.get("last_sell_price"), allow_zero=False),
            prev_sell_price=_opt_int(raw.get("prev_sell_price"), allow_zero=False),
            last_buy_price=_opt_int(raw.get("last_buy_price"), allow_zero=False),
            max_rank=_opt_int(raw.get("max_rank"), allow_zero=False),
            rank_filter=_opt_int(raw.get("rank_filter"), allow_zero=True),
            rotation_source=rot_src,
            baro_key=str(raw.get("baro_key") or "").strip(),
            baro_trackable=bool(raw.get("baro_trackable", False)) or (rot_src == "baro"),
            baro_notify_enabled=bool(raw.get("baro_notify_enabled", True)),
            target_element=normalize_element_key(str(raw.get("target_element") or "")),
            min_bonus_pct=_opt_float(raw.get("min_bonus_pct")),
            ducats=int(raw.get("ducats") or 0),
            credits=int(raw.get("credits") or 0),
            relic_era=str(raw.get("relic_era") or "").strip().lower(),
            resource_id=str(raw.get("resource_id") or "").strip(),
            top1_title=str(raw.get("top1_title") or "").strip(),
            top1_location=str(raw.get("top1_location") or "").strip(),
            top1_tips=str(raw.get("top1_tips") or "").strip(),
        )


@dataclass(frozen=True)
class ActionableStatus:
    """Describes why a wishlist item is currently actionable."""

    item: WishlistItem
    reason_zh: str
    reason_en: str
    badge_zh: str
    badge_en: str
    priority: int = 10  # lower = higher priority
    accent_color: str = "#34D399"
    source_kind: str = ""  # baro | market | coda | tenet | circuit | prime_complete | varzia


# ---------------------------------------------------------------------------
# Local Static Catalog Loaders (Prime Sets, Relics, Resources)
# ---------------------------------------------------------------------------

_PRIME_CATALOG_CACHE: Optional[Dict[str, Dict[str, Any]]] = None
_PRIME_CATALOG_LOCK = threading.Lock()


def clear_prime_sets_catalog_cache() -> None:
    """Reset the in-memory Prime sets catalog cache so hot-updated `prime_prices.json` is reloaded."""
    global _PRIME_CATALOG_CACHE
    with _PRIME_CATALOG_LOCK:
        _PRIME_CATALOG_CACHE = None


def _extract_prime_base_en(part_en: str) -> str:
    """Extract the Prime set base name from a part name, e.g. 'Acceltra Prime Barrel' -> 'Acceltra Prime'."""
    s = str(part_en or "").strip()
    m = re.match(r"^(.+?\bPrime)\b", s, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return ""


def _extract_prime_base_zh(part_zh: str, base_en: str) -> str:
    s = str(part_zh or "").strip()
    m = re.match(r"^(.+?Prime)\b", s, flags=re.IGNORECASE)
    if m:
        return m.group(1).strip()
    return base_en


def load_prime_sets_catalog(prime_prices_path: Optional[Path] = None) -> Dict[str, Dict[str, Any]]:
    """Build a mapping `{set_slug: {slug, name_en, name_zh, thumb, parts: [...]}}` from `data/prime_prices.json`."""
    global _PRIME_CATALOG_CACHE
    if prime_prices_path is None:
        with _PRIME_CATALOG_LOCK:
            if _PRIME_CATALOG_CACHE is not None:
                return _PRIME_CATALOG_CACHE

    path = prime_prices_path or _resolve_static_data_file("prime_prices.json")
    catalog: Dict[str, Dict[str, Any]] = {}
    if path is not None and path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            items = raw.get("items", raw) if isinstance(raw, dict) else raw
            if isinstance(items, list):
                for row in items:
                    if not isinstance(row, dict):
                        continue
                    en = str(row.get("en_name") or "").strip()
                    zh = str(row.get("zh_name") or "").strip()
                    slug = str(row.get("slug") or "").strip().lower()
                    if not en or not slug or slug.endswith("_set"):
                        continue
                    base_en = _extract_prime_base_en(en)
                    if not base_en:
                        continue
                    base_zh = _extract_prime_base_zh(zh, base_en)
                    set_slug = re.sub(r"[^a-z0-9]+", "_", base_en.lower()).strip("_") + "_set"
                    entry = catalog.get(set_slug)
                    if entry is None:
                        entry = {
                            "slug": set_slug,
                            "name_en": f"{base_en} Set",
                            "name_zh": f"{base_zh} 一套",
                            "base_en": base_en,
                            "base_zh": base_zh,
                            "thumb": str(row.get("thumb") or "").strip(),
                            "parts": [],
                        }
                        catalog[set_slug] = entry
                    if not entry["thumb"] and row.get("thumb"):
                        entry["thumb"] = str(row.get("thumb") or "").strip()
                    if entry["base_zh"] == entry["base_en"] and base_zh and base_zh != base_en:
                        entry["base_zh"] = base_zh
                        entry["name_zh"] = f"{base_zh} 一套"
                    plat_val = row.get("plat_price")
                    plat_f = (
                        round(float(plat_val), 1)
                        if isinstance(plat_val, (int, float)) and not isinstance(plat_val, bool) and plat_val > 0
                        else None
                    )
                    try:
                        duc = max(0, int(row.get("ducats") or 0))
                    except (TypeError, ValueError):
                        duc = 0
                    entry["parts"].append(
                        WishlistPrimePart(
                            slug=slug,
                            name_en=en,
                            name_zh=zh or en,
                            owned=False,
                            plat_price=plat_f,
                            ducats=duc,
                        )
                    )
        except Exception:
            pass

    # Sort parts deterministically: Blueprint first, then alphabetical
    for entry in catalog.values():
        entry["parts"].sort(
            key=lambda p: (0 if p.slug.endswith("_blueprint") else 1, p.name_en.lower())
        )

    if prime_prices_path is None:
        with _PRIME_CATALOG_LOCK:
            _PRIME_CATALOG_CACHE = catalog
    return catalog


def build_prime_parts_for_set(
    set_slug_or_name: str,
    *,
    prime_prices_path: Optional[Path] = None,
) -> Tuple[str, str, str, List[WishlistPrimePart], str]:
    """Resolve `(set_slug, name_en, name_zh, parts, thumb)` for a Prime set slug or name."""
    catalog = load_prime_sets_catalog(prime_prices_path=prime_prices_path)
    q_raw = str(set_slug_or_name or "").strip()
    q_slug = re.sub(r"[^a-z0-9]+", "_", q_raw.lower()).strip("_")
    if q_slug and not q_slug.endswith("_set"):
        q_slug_set = q_slug + "_set"
    else:
        q_slug_set = q_slug

    hit = catalog.get(q_slug) or catalog.get(q_slug_set)
    if hit is None:
        q_norm = normalize_match_key(q_raw)
        for cand in catalog.values():
            if q_norm in (
                normalize_match_key(cand["name_en"]),
                normalize_match_key(cand["name_zh"]),
                normalize_match_key(cand["base_en"]),
                normalize_match_key(cand["base_zh"]),
            ):
                hit = cand
                break

    if hit is not None:
        parts_copy = [
            WishlistPrimePart(
                slug=p.slug,
                name_en=p.name_en,
                name_zh=p.name_zh,
                owned=False,
                plat_price=p.plat_price,
                ducats=p.ducats,
            )
            for p in hit["parts"]
        ]
        return (
            hit["slug"],
            hit["name_en"],
            hit["name_zh"],
            parts_copy,
            hit.get("thumb", ""),
        )

    # Fallback when Prime set is not in prime_prices.json (e.g., brand-new Warframe)
    base_en = re.sub(r"\s+(set|一套)$", "", q_raw, flags=re.IGNORECASE).strip() or q_raw
    set_slug = q_slug_set or "custom_prime_set"
    base_slug = set_slug[:-4] if set_slug.endswith("_set") else set_slug
    default_parts = [
        WishlistPrimePart(slug=f"{base_slug}_blueprint", name_en=f"{base_en} Blueprint", name_zh=f"{base_en} 蓝图"),
        WishlistPrimePart(slug=f"{base_slug}_neuroptics", name_en=f"{base_en} Neuroptics", name_zh=f"{base_en} 头部神经光元"),
        WishlistPrimePart(slug=f"{base_slug}_chassis", name_en=f"{base_en} Chassis", name_zh=f"{base_en} 机体"),
        WishlistPrimePart(slug=f"{base_slug}_systems", name_en=f"{base_en} Systems", name_zh=f"{base_en} 系统"),
    ]
    return set_slug, f"{base_en} Set", f"{base_en} 一套", default_parts, ""


def sync_baro_owned_to_settings(
    item_key: str,
    owned: bool = True,
    *,
    settings_path: Optional[str | Path] = None,
) -> List[str]:
    """Persist a Baro item's owned status directly into `user_settings.json` (`baro_owned_items`)."""
    clean_key = str(item_key or "").strip()
    if not clean_key:
        return []
    if not clean_key.startswith("/"):
        clean_key = re.sub(r"\s+", " ", clean_key).lower()
    settings = load_user_settings(settings_path)
    owned_set = {str(x).strip() for x in (settings.baro_owned_items or []) if str(x).strip()}
    if owned:
        owned_set.add(clean_key)
    else:
        owned_set.discard(clean_key)
        # Also remove any legacy mixed-case duplicate if present
        owned_set = {x for x in owned_set if (x.startswith("/") or re.sub(r"\s+", " ", x).lower() != clean_key)}
    settings.baro_owned_items = sorted(owned_set)
    save_user_settings(settings, settings_path)
    return list(settings.baro_owned_items)


# ---------------------------------------------------------------------------
# WishlistStore Singleton
# ---------------------------------------------------------------------------

class WishlistStore(QObject):
    """Thread-safe atomic JSON store & signal hub for global Wishlist items."""

    wishlist_changed = pyqtSignal()
    baro_owned_sync_requested = pyqtSignal(str, bool)  # (baro_key, owned)

    _instance: Optional["WishlistStore"] = None
    _instance_lock = threading.Lock()

    def __init__(
        self,
        path: Optional[str | Path] = None,
        *,
        settings_path: Optional[str | Path] = None,
        prime_prices_path: Optional[Path] = None,
        legacy_watchlist_path: Optional[str | Path] = None,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._path = (
            Path(path)
            if path is not None
            else resolve_user_config_path(DEFAULT_WISHLIST_FILENAME)
        )
        self._legacy_watchlist_path = (
            Path(legacy_watchlist_path)
            if legacy_watchlist_path is not None
            else (
                (self._path.parent / LEGACY_MARKET_WATCHLIST_FILENAME)
                if path is not None
                else resolve_user_config_path(LEGACY_MARKET_WATCHLIST_FILENAME)
            )
        )
        self._settings_path = Path(settings_path) if settings_path is not None else None
        self._prime_prices_path = prime_prices_path
        self._lock = threading.RLock()
        self._loaded = False
        self._items: List[WishlistItem] = []
        self._market_history: List[MarketHistoryEntry] = []
        self._order_display_limit: int = DEFAULT_ORDER_DISPLAY_LIMIT
        self._legacy_market_migrated = False

    @classmethod
    def instance(cls) -> "WishlistStore":
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    @classmethod
    def reset_instance_for_tests(cls) -> None:
        with cls._instance_lock:
            cls._instance = None

    @property
    def path(self) -> Path:
        return self._path

    def _ensure_loaded_locked(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        self._items = []
        self._market_history = []
        self._order_display_limit = DEFAULT_ORDER_DISPLAY_LIMIT
        self._legacy_market_migrated = False
        has_explicit_limit = False
        if self._path.is_file():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._legacy_market_migrated = bool(raw.get("legacy_market_migrated", False))
                    if "order_display_limit" in raw:
                        self._order_display_limit = normalize_order_display_limit(raw.get("order_display_limit"))
                        has_explicit_limit = True
                    seen_hist: set[str] = set()
                    for hrow in raw.get("market_history") or []:
                        entry = MarketHistoryEntry.from_dict(hrow)
                        if entry is not None and entry.slug not in seen_hist:
                            seen_hist.add(entry.slug)
                            self._market_history.append(entry)
                    self._market_history = self._market_history[:MAX_MARKET_SEARCH_HISTORY]
                    seen: set[str] = set()
                    for row in raw.get("items") or []:
                        item = WishlistItem.from_dict(row)
                        if item is not None and item.id not in seen:
                            seen.add(item.id)
                            self._items.append(item)
            except Exception:
                pass
        if not self._legacy_market_migrated:
            self._migrate_legacy_watchlist_file_locked(has_explicit_limit=has_explicit_limit)

    def _migrate_legacy_watchlist_file_locked(self, *, has_explicit_limit: bool = False) -> int:
        """One-time idempotent migration from legacy `data/market_watchlist.json` into `wishlist.json`."""
        legacy_path = self._legacy_watchlist_path
        if not legacy_path or not legacy_path.is_file():
            return 0
        try:
            raw = json.loads(legacy_path.read_text(encoding="utf-8"))
        except Exception:
            return 0
        if not isinstance(raw, dict):
            return 0

        def _opt_int(val: Any, *, allow_zero: bool = True) -> Optional[int]:
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                iv = int(round(float(val)))
                if iv > 0 or (allow_zero and iv == 0):
                    return iv
            return None

        migrated = 0
        existing_slugs = {
            (it.slug or "").strip().lower()
            for it in self._items
            if (it.slug or "").strip()
        }
        now = time.time()
        for fav in raw.get("favorites") or []:
            if not isinstance(fav, dict):
                continue
            slug = str(fav.get("slug") or "").strip().lower()
            if not slug or slug in existing_slugs:
                # Never overwrite an item that already exists in wishlist.json
                continue
            en_name = str(fav.get("en_name") or slug).strip()
            zh_name = str(fav.get("zh_name") or "").strip()
            t_dir = str(fav.get("target_direction") or "").strip().lower()
            t_price = _opt_int(fav.get("target_price"), allow_zero=False)
            if t_dir not in ("buy_below", "sell_above") or t_price is None:
                t_dir = "buy_below"
                t_price = None
            is_baro_trk, baro_canon = detect_baro_trackable(
                name_en=en_name,
                name_zh=zh_name,
                slug=slug,
            )
            item = WishlistItem(
                id=uuid.uuid4().hex[:12],
                item_type="market_item",
                name_en=en_name,
                name_zh=zh_name,
                slug=slug,
                icon_category=infer_item_category_key(en_name=en_name, zh_name=zh_name, slug=slug),
                wiki_name=normalize_wiki_title(en_name or zh_name),
                target_price=t_price,
                target_direction=t_dir,
                last_sell_price=_opt_int(fav.get("last_sell_price"), allow_zero=False),
                prev_sell_price=_opt_int(fav.get("prev_sell_price"), allow_zero=False),
                last_buy_price=_opt_int(fav.get("last_buy_price"), allow_zero=False),
                max_rank=_opt_int(fav.get("max_rank"), allow_zero=False),
                rank_filter=_opt_int(fav.get("rank_filter"), allow_zero=True),
                baro_key=baro_canon if is_baro_trk else "",
                baro_trackable=is_baro_trk,
                baro_notify_enabled=True,
                created_at=now,
                updated_at=now,
            )
            self._items.append(item)
            existing_slugs.add(slug)
            migrated += 1

        seen_hist = {h.slug for h in self._market_history}
        hist_added = 0
        for hrow in raw.get("history") or []:
            entry = MarketHistoryEntry.from_dict(hrow)
            if entry is not None and entry.slug not in seen_hist:
                seen_hist.add(entry.slug)
                self._market_history.append(entry)
                hist_added += 1
        self._market_history = self._market_history[:MAX_MARKET_SEARCH_HISTORY]

        limit_migrated = False
        if not has_explicit_limit and "order_display_limit" in raw:
            self._order_display_limit = normalize_order_display_limit(raw.get("order_display_limit"))
            limit_migrated = True

        self._legacy_market_migrated = True
        if migrated > 0 or hist_added > 0 or limit_migrated or self._path.is_file():
            try:
                self._save_locked()
            except Exception:
                pass
        return migrated

    def _save_locked(self) -> None:
        payload = {
            "schema_version": WISHLIST_SCHEMA_VERSION,
            "updated_at": round(time.time(), 1),
            "legacy_market_migrated": self._legacy_market_migrated,
            "order_display_limit": self._order_display_limit,
            "market_history": [h.to_dict() for h in self._market_history],
            "items": [it.to_dict() for it in self._items],
        }
        _atomic_write_json(self._path, payload)

    def get_order_display_limit(self) -> int:
        with self._lock:
            self._ensure_loaded_locked()
            return self._order_display_limit

    def set_order_display_limit(self, limit: int) -> int:
        norm = normalize_order_display_limit(limit)
        with self._lock:
            self._ensure_loaded_locked()
            if self._order_display_limit != norm:
                self._order_display_limit = norm
                self._save_locked()
            return self._order_display_limit

    def get_history(self) -> List[MarketHistoryEntry]:
        with self._lock:
            self._ensure_loaded_locked()
            return [MarketHistoryEntry(**h.__dict__) for h in self._market_history]

    def add_history(
        self,
        slug: str,
        en_name: str,
        zh_name: str = "",
        max_rank: Optional[int] = None,
    ) -> List[MarketHistoryEntry]:
        s = str(slug or "").strip().lower()
        if not s:
            return self.get_history()
        entry = MarketHistoryEntry(
            slug=s,
            en_name=str(en_name or s).strip(),
            zh_name=str(zh_name or "").strip(),
            max_rank=max_rank,
        )
        with self._lock:
            self._ensure_loaded_locked()
            self._market_history = [h for h in self._market_history if h.slug != s]
            self._market_history.insert(0, entry)
            self._market_history = self._market_history[:MAX_MARKET_SEARCH_HISTORY]
            self._save_locked()
            return [MarketHistoryEntry(**h.__dict__) for h in self._market_history]

    def reload(self) -> None:
        with self._lock:
            self._loaded = False
            self._ensure_loaded_locked()
        self.wishlist_changed.emit()

    def list_items(
        self,
        *,
        item_type: Optional[str] = None,
        include_archived: bool = False,
    ) -> List[WishlistItem]:
        with self._lock:
            self._ensure_loaded_locked()
            out: List[WishlistItem] = []
            for it in self._items:
                if not include_archived and it.archived:
                    continue
                if item_type and it.item_type != item_type:
                    continue
                out.append(it)
            return out

    def get_item(self, item_id: str) -> Optional[WishlistItem]:
        with self._lock:
            self._ensure_loaded_locked()
            for it in self._items:
                if it.id == item_id:
                    return it
            return None

    def find_item(
        self,
        *,
        item_type: Optional[str] = None,
        slug: str = "",
        name_en: str = "",
        name_zh: str = "",
        baro_key: str = "",
        resource_id: str = "",
        rotation_source: str = "",
        include_archived: bool = False,
    ) -> Optional[WishlistItem]:
        s_slug = str(slug or "").strip().lower()
        s_baro = str(baro_key or "").strip().lower()
        s_res = str(resource_id or "").strip().lower()
        s_rot = str(rotation_source or "").strip().lower()
        n_en = normalize_match_key(name_en)
        n_zh = normalize_match_key(name_zh)

        with self._lock:
            self._ensure_loaded_locked()
            for it in self._items:
                if not include_archived and it.archived:
                    continue
                if item_type and it.item_type != item_type:
                    continue
                if s_rot and it.rotation_source != s_rot:
                    continue
                if s_res and it.resource_id.lower() == s_res:
                    return it
                if s_baro and it.baro_key.lower() == s_baro:
                    return it
                if s_slug and it.slug.lower() == s_slug:
                    return it
                if n_en and normalize_match_key(it.name_en) == n_en:
                    return it
                if n_zh and it.name_zh and normalize_match_key(it.name_zh) == n_zh:
                    return it
            return None

    def is_wishlisted(
        self,
        *,
        item_type: Optional[str] = None,
        slug: str = "",
        name_en: str = "",
        name_zh: str = "",
        baro_key: str = "",
        resource_id: str = "",
        rotation_source: str = "",
    ) -> bool:
        return (
            self.find_item(
                item_type=item_type,
                slug=slug,
                name_en=name_en,
                name_zh=name_zh,
                baro_key=baro_key,
                resource_id=resource_id,
                rotation_source=rotation_source,
            )
            is not None
        )

    # ------------------------------------------------------------------
    # CRUD & Domain Operations
    # ------------------------------------------------------------------
    def add_item(self, item: WishlistItem) -> WishlistItem:
        with self._lock:
            self._ensure_loaded_locked()
            now = time.time()
            item.created_at = item.created_at or now
            item.updated_at = now
            if not item.id:
                item.id = uuid.uuid4().hex[:12]
            self._items.insert(0, item)
            self._save_locked()
        self.wishlist_changed.emit()
        return item

    def add_prime_set(
        self,
        set_slug_or_name: str,
        *,
        name_en: str = "",
        name_zh: str = "",
        parts: Optional[List[WishlistPrimePart]] = None,
        thumb_url: str = "",
    ) -> WishlistItem:
        resolved_slug, res_en, res_zh, res_parts, res_thumb = build_prime_parts_for_set(
            set_slug_or_name,
            prime_prices_path=self._prime_prices_path,
        )
        final_en = name_en or res_en
        final_zh = name_zh or res_zh
        final_parts = parts if parts is not None else res_parts
        final_thumb = thumb_url or res_thumb

        existing = self.find_item(item_type="prime_set", slug=resolved_slug, name_en=final_en)
        if existing is not None:
            return existing

        cat = infer_item_category_key(en_name=final_en, zh_name=final_zh, slug=resolved_slug)
        item = WishlistItem(
            id=uuid.uuid4().hex[:12],
            item_type="prime_set",
            name_en=final_en,
            name_zh=final_zh,
            slug=resolved_slug,
            icon_category=cat,
            thumb_url=final_thumb,
            wiki_name=re.sub(r"\s+set$", "", final_en, flags=re.IGNORECASE).strip(),
            parts=final_parts,
        )
        return self.add_item(item)

    def add_market_item(
        self,
        slug: str,
        name_en: str,
        name_zh: str = "",
        *,
        target_price: Optional[int] = None,
        target_direction: str = "buy_below",
        last_sell_price: Optional[int] = None,
        last_buy_price: Optional[int] = None,
        max_rank: Optional[int] = None,
        rank_filter: Optional[int] = None,
        thumb_url: str = "",
        icon_category: str = "",
    ) -> WishlistItem:
        clean_slug = str(slug or "").strip().lower()
        existing = self.find_item(item_type="market_item", slug=clean_slug, name_en=name_en)
        if existing is not None:
            with self._lock:
                if target_price is not None:
                    existing.target_price = int(target_price) if int(target_price) > 0 else None
                if target_direction in ("buy_below", "sell_above"):
                    existing.target_direction = target_direction
                if last_sell_price is not None:
                    existing.last_sell_price = int(last_sell_price)
                if last_buy_price is not None:
                    existing.last_buy_price = int(last_buy_price)
                if thumb_url:
                    existing.thumb_url = thumb_url
                existing.updated_at = time.time()
                self._save_locked()
            self.wishlist_changed.emit()
            return existing

        is_baro_trk, baro_canon = detect_baro_trackable(
            name_en=name_en or clean_slug,
            name_zh=name_zh,
            slug=clean_slug,
        )
        item = WishlistItem(
            id=uuid.uuid4().hex[:12],
            item_type="market_item",
            name_en=name_en or clean_slug,
            name_zh=name_zh,
            slug=clean_slug,
            icon_category=icon_category or infer_item_category_key(en_name=name_en, zh_name=name_zh, slug=clean_slug),
            thumb_url=thumb_url,
            wiki_name=normalize_wiki_title(name_en or name_zh),
            target_price=int(target_price) if target_price and int(target_price) > 0 else None,
            target_direction=target_direction if target_direction in ("buy_below", "sell_above") else "buy_below",
            last_sell_price=last_sell_price,
            last_buy_price=last_buy_price,
            max_rank=max_rank,
            rank_filter=rank_filter,
            baro_key=baro_canon if is_baro_trk else "",
            baro_trackable=is_baro_trk,
            baro_notify_enabled=True,
        )
        return self.add_item(item)

    def add_rotation_item(
        self,
        rotation_source: str,
        name_en: str,
        name_zh: str = "",
        *,
        baro_key: str = "",
        target_element: str = "",
        min_bonus_pct: Optional[float] = None,
        ducats: int = 0,
        credits: int = 0,
        icon_category: str = "",
    ) -> WishlistItem:
        src = str(rotation_source or "").strip().lower()
        if src not in ROTATION_SOURCES:
            src = "baro"
        b_key = str(baro_key or "").strip() or (name_en.strip() if src == "baro" else "")
        existing = self.find_item(
            item_type="rotation_item",
            rotation_source=src,
            baro_key=b_key if src == "baro" else "",
            name_en=name_en,
        )
        if existing is not None:
            with self._lock:
                if target_element:
                    existing.target_element = normalize_element_key(target_element)
                if min_bonus_pct is not None:
                    existing.min_bonus_pct = round(float(min_bonus_pct), 1) if float(min_bonus_pct) > 0 else None
                if ducats:
                    existing.ducats = int(ducats)
                if credits:
                    existing.credits = int(credits)
                existing.updated_at = time.time()
                self._save_locked()
            self.wishlist_changed.emit()
            return existing

        cat = icon_category
        if not cat:
            if src == "circuit_frame":
                cat = "warframe"
            else:
                cat = infer_item_category_key(en_name=name_en, zh_name=name_zh)
                if cat == "default" and src in ("coda", "tenet", "circuit_incarnon"):
                    cat = "rifle"

        item = WishlistItem(
            id=uuid.uuid4().hex[:12],
            item_type="rotation_item",
            name_en=name_en,
            name_zh=name_zh,
            icon_category=cat,
            wiki_name=normalize_wiki_title(name_en or name_zh),
            rotation_source=src,
            baro_key=b_key,
            target_element=normalize_element_key(target_element),
            min_bonus_pct=round(float(min_bonus_pct), 1) if min_bonus_pct and float(min_bonus_pct) > 0 else None,
            ducats=int(ducats or 0),
            credits=int(credits or 0),
        )
        return self.add_item(item)

    def add_relic(
        self,
        name_en: str,
        name_zh: str = "",
        *,
        slug: str = "",
        relic_era: str = "",
    ) -> WishlistItem:
        clean_slug = str(slug or "").strip().lower() or re.sub(r"[^a-z0-9]+", "_", name_en.lower()).strip("_")
        existing = self.find_item(item_type="relic", slug=clean_slug, name_en=name_en)
        if existing is not None:
            return existing
        era = str(relic_era or "").strip().lower()
        if not era:
            low = (name_en + " " + name_zh).lower()
            for cand_era, zh_tok in (
                ("lith", "古纪"),
                ("meso", "前纪"),
                ("neo", "中纪"),
                ("axi", "后纪"),
                ("requiem", "安魂"),
                ("omnia", "全能"),
                ("vanguard", "先锋"),
            ):
                if cand_era in low or zh_tok in low:
                    era = cand_era
                    break
        cat = infer_item_category_key(en_name=name_en, zh_name=name_zh, slug=clean_slug)
        item = WishlistItem(
            id=uuid.uuid4().hex[:12],
            item_type="relic",
            name_en=name_en,
            name_zh=name_zh,
            slug=clean_slug,
            icon_category=cat,
            wiki_name=normalize_wiki_title(name_en),
            relic_era=era,
        )
        return self.add_item(item)

    def add_resource(
        self,
        resource_id: str,
        name_en: str,
        name_zh: str = "",
        *,
        wiki_url: str = "",
        image_url: str = "",
        top1_title: str = "",
        top1_location: str = "",
        top1_tips: str = "",
    ) -> WishlistItem:
        rid = str(resource_id or "").strip() or re.sub(r"[^a-z0-9]+", "_", name_en.lower()).strip("_")
        existing = self.find_item(item_type="resource", resource_id=rid, name_en=name_en)
        if existing is not None:
            return existing
        item = WishlistItem(
            id=uuid.uuid4().hex[:12],
            item_type="resource",
            name_en=name_en,
            name_zh=name_zh,
            icon_category="loot",
            image_url=image_url,
            wiki_name=name_en,
            wiki_url=wiki_url,
            resource_id=rid,
            top1_title=top1_title,
            top1_location=top1_location,
            top1_tips=top1_tips,
        )
        return self.add_item(item)

    def remove_item(self, item_id: str) -> bool:
        with self._lock:
            self._ensure_loaded_locked()
            before = len(self._items)
            self._items = [it for it in self._items if it.id != item_id]
            removed = len(self._items) < before
            if removed:
                self._save_locked()
        if removed:
            self.wishlist_changed.emit()
        return removed

    def toggle_prime_part(
        self,
        item_id: str,
        part_slug: str,
        owned: Optional[bool] = None,
    ) -> Optional[WishlistItem]:
        """Toggle or explicitly set a Prime part's owned flag and persist atomically."""
        target_slug = str(part_slug or "").strip().lower()
        updated: Optional[WishlistItem] = None
        with self._lock:
            self._ensure_loaded_locked()
            for it in self._items:
                if it.id != item_id or it.item_type != "prime_set":
                    continue
                for p in it.parts:
                    if p.slug.lower() == target_slug:
                        p.owned = (not p.owned) if owned is None else bool(owned)
                        it.updated_at = time.time()
                        self._save_locked()
                        updated = it
                        break
                break
        if updated is not None:
            self.wishlist_changed.emit()
        return updated

    def archive_item(self, item_id: str, archived: bool = True) -> Optional[WishlistItem]:
        updated: Optional[WishlistItem] = None
        with self._lock:
            self._ensure_loaded_locked()
            for it in self._items:
                if it.id == item_id:
                    it.archived = bool(archived)
                    if archived:
                        it.obtained = True
                    it.updated_at = time.time()
                    self._save_locked()
                    updated = it
                    break
        if updated is not None:
            self.wishlist_changed.emit()
        return updated

    def mark_obtained(
        self,
        item_id: str,
        obtained: bool = True,
        *,
        archive_on_obtain: bool = True,
        sync_settings: bool = True,
    ) -> Optional[WishlistItem]:
        """Mark an item obtained. For Baro rotation items, automatically syncs `baro_owned_items`."""
        updated: Optional[WishlistItem] = None
        baro_sync_key: str = ""
        with self._lock:
            self._ensure_loaded_locked()
            for it in self._items:
                if it.id == item_id:
                    it.obtained = bool(obtained)
                    if obtained and archive_on_obtain:
                        it.archived = True
                    elif not obtained:
                        it.archived = False
                    it.updated_at = time.time()
                    self._save_locked()
                    updated = it
                    if it.is_baro_trackable():
                        baro_sync_key = it.effective_baro_key()
                    break
        if updated is not None:
            if baro_sync_key:
                if sync_settings:
                    try:
                        sync_baro_owned_to_settings(
                            baro_sync_key,
                            owned=bool(obtained),
                            settings_path=self._settings_path,
                        )
                    except Exception:
                        pass
                self.baro_owned_sync_requested.emit(baro_sync_key, bool(obtained))
            self.wishlist_changed.emit()
        return updated

    def list_market_tracked_items(self) -> List[WishlistItem]:
        """Return all active (non-archived) wishlist items that have a Warframe.market slug."""
        with self._lock:
            self._ensure_loaded_locked()
            return [it for it in self._items if not it.archived and bool((it.slug or "").strip())]

    def update_market_price(
        self,
        slug: str,
        sell_price: Optional[int],
        buy_price: Optional[int] = None,
    ) -> Optional[WishlistItem]:
        updated, _hit = self.record_market_price_update(slug, sell_price, buy_price)
        return updated

    def record_market_price_update(
        self,
        slug: str,
        sell_price: Optional[int],
        buy_price: Optional[int] = None,
    ) -> Tuple[Optional[WishlistItem], bool]:
        """Update live WM prices for a tracked item (preserving `prev_sell_price`) and check target hit."""
        clean_slug = str(slug or "").strip().lower()
        if not clean_slug:
            return None, False
        updated: Optional[WishlistItem] = None
        did_change = False
        hit = False
        with self._lock:
            self._ensure_loaded_locked()
            for it in self._items:
                if not it.archived and (it.slug or "").strip().lower() == clean_slug:
                    changed = False
                    if sell_price is not None and sell_price > 0:
                        sp = int(sell_price)
                        if it.last_sell_price != sp:
                            if it.last_sell_price is not None:
                                it.prev_sell_price = it.last_sell_price
                            it.last_sell_price = sp
                            changed = True
                    if buy_price is not None and buy_price > 0:
                        bp = int(buy_price)
                        if it.last_buy_price != bp:
                            it.last_buy_price = bp
                            changed = True
                    hit = it.is_market_target_hit()
                    updated = it
                    if changed:
                        it.updated_at = time.time()
                        self._save_locked()
                        did_change = True
                    break
        if did_change:
            self.wishlist_changed.emit()
        return updated, hit

    def update_market_target(
        self,
        item_id: str,
        target_price: Optional[int],
        target_direction: str = "buy_below",
    ) -> Optional[WishlistItem]:
        updated: Optional[WishlistItem] = None
        with self._lock:
            self._ensure_loaded_locked()
            for it in self._items:
                if it.id == item_id and bool((it.slug or "").strip()):
                    it.target_price = int(target_price) if target_price and int(target_price) > 0 else None
                    it.target_direction = target_direction if target_direction in ("buy_below", "sell_above") else "buy_below"
                    it.updated_at = time.time()
                    self._save_locked()
                    updated = it
                    break
        if updated is not None:
            self.wishlist_changed.emit()
        return updated

    def update_rotation_target(
        self,
        item_id: str,
        *,
        target_element: str = "",
        min_bonus_pct: Optional[float] = None,
    ) -> Optional[WishlistItem]:
        updated: Optional[WishlistItem] = None
        with self._lock:
            self._ensure_loaded_locked()
            for it in self._items:
                if it.id == item_id and it.item_type == "rotation_item":
                    it.target_element = normalize_element_key(target_element)
                    it.min_bonus_pct = round(float(min_bonus_pct), 1) if min_bonus_pct and float(min_bonus_pct) > 0 else None
                    it.updated_at = time.time()
                    self._save_locked()
                    updated = it
                    break
        if updated is not None:
            self.wishlist_changed.emit()
        return updated

    def set_baro_notify_enabled(self, item_id: str, enabled: bool) -> Optional[WishlistItem]:
        """Toggle Baro Ki'Teer arrival alert for a wishlist item and persist atomically."""
        updated: Optional[WishlistItem] = None
        with self._lock:
            self._ensure_loaded_locked()
            for it in self._items:
                if it.id == item_id:
                    it.baro_notify_enabled = bool(enabled)
                    it.updated_at = time.time()
                    self._save_locked()
                    updated = it
                    break
        if updated is not None:
            self.wishlist_changed.emit()
        return updated

    # ------------------------------------------------------------------
    # Cross-Module Matching Helpers (Relic OCR, Baro, Coda/Tenet, Circuit)
    # ------------------------------------------------------------------
    def match_missing_prime_part(
        self,
        *,
        slug: str = "",
        en_name: str = "",
        zh_name: str = "",
    ) -> Optional[Tuple[WishlistItem, WishlistPrimePart]]:
        """Return `(WishlistItem, WishlistPrimePart)` if this reward is an UNOWNED part in an active Prime wishlist."""
        s_slug = str(slug or "").strip().lower()
        k_en = normalize_match_key(en_name)
        k_zh = normalize_match_key(zh_name)
        if not s_slug and not k_en and not k_zh:
            return None

        with self._lock:
            self._ensure_loaded_locked()
            for it in self._items:
                if it.archived or it.item_type != "prime_set":
                    continue
                for p in it.parts:
                    if p.owned:
                        continue
                    if s_slug and p.slug.lower() == s_slug:
                        return (it, p)
                    if k_en and normalize_match_key(p.name_en) == k_en:
                        return (it, p)
                    if k_zh and p.name_zh and normalize_match_key(p.name_zh) == k_zh:
                        return (it, p)
            return None

    @staticmethod
    def _baro_match_keys_for_item(it: WishlistItem) -> set[str]:
        slug_sp = it.slug.replace("_", " ") if it.slug else ""
        keys = {
            k
            for k in (
                it.baro_key.strip().lower(),
                normalize_match_key(it.baro_key),
                normalize_match_key(it.name_en),
                normalize_match_key(it.name_zh),
                normalize_match_key(slug_sp),
            )
            if k
        }
        cat_map = _load_baro_catalog_key_map()
        for k in list(keys):
            canon = cat_map.get(k)
            if canon:
                nk = normalize_match_key(canon)
                if nk:
                    keys.add(nk)
        return keys

    def match_baro_item(
        self,
        *,
        item_id: str = "",
        raw_en: str = "",
        en_clean: str = "",
        display_name: str = "",
    ) -> Optional[WishlistItem]:
        """Return matching active wishlist item (any item_type) for a Baro inventory entry."""
        keys = {
            k
            for k in (
                str(item_id or "").strip().lower(),
                normalize_match_key(raw_en),
                normalize_match_key(en_clean),
                normalize_match_key(display_name),
            )
            if k
        }
        cat_map = _load_baro_catalog_key_map()
        for k in list(keys):
            canon = cat_map.get(k)
            if canon:
                nk = normalize_match_key(canon)
                if nk:
                    keys.add(nk)
        if not keys:
            return None
        with self._lock:
            self._ensure_loaded_locked()
            for it in self._items:
                if it.archived:
                    continue
                if keys & self._baro_match_keys_for_item(it):
                    return it
            return None

    def find_live_baro_entry(self, it: WishlistItem, worldstate_snapshot: Any) -> Optional[Any]:
        """Return the matching live Baro inventory item if Baro is active and selling `it`."""
        if worldstate_snapshot is None:
            return None
        vt = getattr(worldstate_snapshot, "void_trader", None)
        if vt is None or not (getattr(vt, "is_active", False) or getattr(vt, "active", False)):
            return None
        baro_inv = list(getattr(vt, "inventory", None) or [])
        if not baro_inv:
            return None
        it_keys = self._baro_match_keys_for_item(it)
        if not it_keys:
            return None
        cat_map = _load_baro_catalog_key_map()
        for b_item in baro_inv:
            b_name = str(getattr(b_item, "item", "") or "")
            b_uid = str(getattr(b_item, "unique_name", "") or "")
            b_keys = {
                k
                for k in (b_uid.strip().lower(), normalize_match_key(b_name))
                if k
            }
            for k in list(b_keys):
                canon = cat_map.get(k)
                if canon:
                    nk = normalize_match_key(canon)
                    if nk:
                        b_keys.add(nk)
            if it_keys & b_keys:
                return b_item
        return None

    def match_valence_weapon(
        self,
        shop_key: str,
        *,
        weapon_en: str = "",
        weapon_zh: str = "",
        element_en: str = "",
        bonus_pct: Optional[float] = None,
    ) -> Tuple[Optional[WishlistItem], bool]:
        """Return `(matched_item, meets_threshold)` for a Coda/Tenet shop weapon."""
        src = str(shop_key or "").strip().lower()
        k_en = normalize_match_key(weapon_en)
        k_zh = normalize_match_key(weapon_zh)
        if not k_en and not k_zh:
            return None, False

        with self._lock:
            self._ensure_loaded_locked()
            for it in self._items:
                if it.archived or it.item_type != "rotation_item" or it.rotation_source != src:
                    continue
                if (k_en and normalize_match_key(it.name_en) == k_en) or (
                    k_zh and it.name_zh and normalize_match_key(it.name_zh) == k_zh
                ):
                    el_ok = True
                    if it.target_element:
                        el_ok = normalize_element_key(element_en) == it.target_element
                    pct_ok = True
                    if it.min_bonus_pct is not None and it.min_bonus_pct > 0:
                        pct_ok = bonus_pct is not None and float(bonus_pct) >= float(it.min_bonus_pct)
                    return it, (el_ok and pct_ok)
            return None, False

    def match_circuit_reward(
        self,
        *,
        is_steel_path: bool,
        name_en: str = "",
        name_zh: str = "",
    ) -> Optional[WishlistItem]:
        src = "circuit_incarnon" if is_steel_path else "circuit_frame"
        k_en = normalize_match_key(name_en)
        k_zh = normalize_match_key(name_zh)
        if not k_en and not k_zh:
            return None
        with self._lock:
            self._ensure_loaded_locked()
            for it in self._items:
                if it.archived or it.item_type != "rotation_item" or it.rotation_source != src:
                    continue
                if (k_en and normalize_match_key(it.name_en) == k_en) or (
                    k_zh and it.name_zh and normalize_match_key(it.name_zh) == k_zh
                ):
                    return it
            return None

    def evaluate_actionable_items(
        self,
        worldstate_snapshot: Any = None,
    ) -> List[ActionableStatus]:
        """Compute all currently actionable wishlist items across Market, Baro, Circuit, Coda/Tenet, and Prime Sets."""
        results: List[ActionableStatus] = []
        active_items = self.list_items(include_archived=False)

        # Pre-index worldstate snapshot if provided
        baro_inv: List[Any] = []
        baro_active = False
        circuit_frames: List[str] = []
        circuit_frames_en: List[str] = []
        circuit_incarnons: List[str] = []
        circuit_incarnons_en: List[str] = []
        valence_rotations: List[Any] = []

        if worldstate_snapshot is not None:
            vt = getattr(worldstate_snapshot, "void_trader", None)
            if vt is not None and (getattr(vt, "is_active", False) or getattr(vt, "active", False)):
                baro_active = True
                baro_inv = list(getattr(vt, "inventory", None) or [])
            ci = getattr(worldstate_snapshot, "circuit", None)
            if ci is not None:
                circuit_frames = list(getattr(ci, "normal_frames", None) or [])
                circuit_frames_en = list(getattr(ci, "normal_frames_en", None) or [])
                circuit_incarnons = list(getattr(ci, "steel_path_incarnons", None) or [])
                circuit_incarnons_en = list(getattr(ci, "steel_path_incarnons_en", None) or [])
            for rot_attr in ("coda_rotation", "tenet_rotation"):
                rot = getattr(worldstate_snapshot, rot_attr, None)
                if rot is not None:
                    valence_rotations.append(rot)

        for it in active_items:
            # 0. Universal Baro Ki'Teer live check (scans ALL active wishlist items, not just rotation_item)
            if baro_active and baro_inv:
                b_hit = self.find_live_baro_entry(it, worldstate_snapshot)
                if b_hit is not None:
                    duc = int(getattr(b_hit, "ducats", 0) or 0)
                    results.append(
                        ActionableStatus(
                            item=it,
                            reason_zh=f"虚空商人正在出售 · {duc:,} 杜卡德",
                            reason_en=f"Baro in stock · {duc:,} Ducats",
                            badge_zh="奸商在售",
                            badge_en="Baro Live",
                            priority=0,
                            accent_color="#F5C542",
                            source_kind="baro",
                        )
                    )

            if it.item_type == "market_item" and it.is_market_target_hit():
                t_dir = (it.target_direction or "buy_below").lower()
                sym = "≥" if t_dir == "sell_above" else "≤"
                ref_p = it.last_sell_price if it.last_sell_price is not None else it.last_buy_price
                results.append(
                    ActionableStatus(
                        item=it,
                        reason_zh=f"当前价 {ref_p} {sym} 目标 {it.target_price}",
                        reason_en=f"Now {ref_p} {sym} Target {it.target_price}",
                        badge_zh="市场达标",
                        badge_en="Price Hit",
                        priority=1,
                        accent_color="#34D399",
                        source_kind="market",
                    )
                )
            elif it.item_type == "prime_set" and it.is_prime_complete:
                results.append(
                    ActionableStatus(
                        item=it,
                        reason_zh=f"已集齐全部部件 ({it.progress_text})，可一键归档",
                        reason_en=f"All parts collected ({it.progress_text}), ready to archive",
                        badge_zh="已集齐",
                        badge_en="Complete",
                        priority=2,
                        accent_color="#F5C542",
                        source_kind="prime_complete",
                    )
                )
            elif it.item_type == "prime_set" and not it.is_prime_complete:
                # Check if any unowned part drops from a currently active Varzia (Prime Resurgence) relic
                try:
                    from src.relic_data import RelicRepository

                    repo = RelicRepository.instance()
                    res_relic_names_zh: List[str] = []
                    res_relic_names_en: List[str] = []
                    for part in it.parts:
                        if part.owned:
                            continue
                        for r_rec in repo.find_resurgence_relics_for_part(
                            slug=part.slug,
                            name_en=part.name_en,
                            name_zh=part.name_zh,
                        ):
                            if r_rec.name_zh not in res_relic_names_zh:
                                res_relic_names_zh.append(r_rec.name_zh)
                            if r_rec.name_en not in res_relic_names_en:
                                res_relic_names_en.append(r_rec.name_en)
                    if res_relic_names_zh:
                        sample_zh = " / ".join(res_relic_names_zh[:2])
                        sample_en = " / ".join(res_relic_names_en[:2])
                        results.append(
                            ActionableStatus(
                                item=it,
                                reason_zh=f"瓦奇娅正在出售缺件遗物（1 阿耶）：{sample_zh}",
                                reason_en=f"Varzia selling needed relics (1 Aya): {sample_en}",
                                badge_zh="瓦奇娅可换",
                                badge_en="Varzia Live",
                                priority=1,
                                accent_color="#38BDF8",
                                source_kind="varzia",
                            )
                        )
                except Exception:
                    pass
            elif it.item_type == "rotation_item":
                if it.rotation_source == "baro":
                    pass  # Already handled by universal Baro live check above
                elif it.rotation_source == "circuit_frame" and (circuit_frames or circuit_frames_en):
                    pool_keys = {normalize_match_key(x) for x in circuit_frames + circuit_frames_en if x}
                    if normalize_match_key(it.name_en) in pool_keys or (
                        it.name_zh and normalize_match_key(it.name_zh) in pool_keys
                    ):
                        results.append(
                            ActionableStatus(
                                item=it,
                                reason_zh="本周普通无尽回廊战甲池包含此目标",
                                reason_en="Available in this week's Normal Circuit",
                                badge_zh="本周可刷",
                                badge_en="This Week",
                                priority=3,
                                accent_color="#38BDF8",
                                source_kind="circuit",
                            )
                        )
                elif it.rotation_source == "circuit_incarnon" and (circuit_incarnons or circuit_incarnons_en):
                    pool_keys = {normalize_match_key(x) for x in circuit_incarnons + circuit_incarnons_en if x}
                    if normalize_match_key(it.name_en) in pool_keys or (
                        it.name_zh and normalize_match_key(it.name_zh) in pool_keys
                    ):
                        results.append(
                            ActionableStatus(
                                item=it,
                                reason_zh="本周钢铁无尽回廊灵化之源包含此目标",
                                reason_en="Available in this week's Steel Path Circuit",
                                badge_zh="本周可刷",
                                badge_en="This Week",
                                priority=3,
                                accent_color="#FB7185",
                                source_kind="circuit",
                            )
                        )
                elif it.rotation_source in ("coda", "tenet") and valence_rotations:
                    for rot in valence_rotations:
                        if getattr(rot, "shop_key", "") != it.rotation_source:
                            continue
                        for w in getattr(rot, "weapons", None) or []:
                            w_en = str(getattr(w, "weapon_en", "") or "")
                            w_zh = str(getattr(w, "weapon_zh", "") or "")
                            if (
                                normalize_match_key(w_en) == normalize_match_key(it.name_en)
                                or (it.name_zh and normalize_match_key(w_zh) == normalize_match_key(it.name_zh))
                            ):
                                el_en = str(getattr(w, "element_en", "") or "")
                                el_zh = str(getattr(w, "element_zh", "") or el_en)
                                pct = getattr(w, "bonus_pct", None)
                                el_ok = (not it.target_element) or (
                                    normalize_element_key(el_en) == it.target_element
                                )
                                pct_ok = (not it.min_bonus_pct) or (
                                    pct is not None and float(pct) >= float(it.min_bonus_pct)
                                )
                                if el_ok and pct_ok:
                                    pct_txt = f"{float(pct):.0f}%" if pct is not None else "--%"
                                    results.append(
                                        ActionableStatus(
                                            item=it,
                                            reason_zh=f"当前商店在售 · {el_zh} {pct_txt}",
                                            reason_en=f"In shop now · {el_en.capitalize()} {pct_txt}",
                                            badge_zh="属性达标",
                                            badge_en="Shop Hit",
                                            priority=1,
                                            accent_color="#A78BFA",
                                            source_kind=it.rotation_source,
                                        )
                                    )
                                break

        results.sort(key=lambda r: (r.priority, -r.item.updated_at))
        return results
