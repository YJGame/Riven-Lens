"""Warframe Relic Dynamic Freshness Engine, EV Calculator, & Fastest-Farm Ranker.

Architecture:
  - Pure stdlib networking (`urllib.request` + `gzip` + `json`), zero extra dependencies.
  - NEVER hardcodes a vaulted/unvaulted boolean table. All 6 relic states
    (`active`, `tau_legends`, `railjack`, `resurgence`, `baro`, `vaulted`) are
    derived dynamically from:
      1. `browse.wf/warframe-public-export-plus/` (`ExportRelics.json`,
         `ExportRewards.json`, `ExportRegions.json`, `ExportSyndicates.json`)
      2. `WFCD/warframe-drop-data` (`drops.warframestat.us/data/relics.json`,
         `missionRewards.json`)
      3. Live `worldState.php` `PrimeVaultTraders` (Varzia / Prime Resurgence)
      4. Live Baro Ki'Teer inventory (`VoidTraderInfo`)
      5. Lightweight `data/relic_overrides.json` (mission duration weights &
         optional day-1 hotfix patches).
  - Persists parsed catalog atomically to `get_data_dir() / "relic_catalog_cache.json"`.
"""

from __future__ import annotations

import gzip
import json
import lzma
import os
import re
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from src.data_updater import get_data_dir, resolve_data_file
from src.io_utils import atomic_write_json, http_get_bytes, http_get_json
from src.public_export_client import get_public_export_client
from src.icon_manager import infer_item_category_key

# ---------------------------------------------------------------------------
# Upstream Endpoints & Cache Constants
# ---------------------------------------------------------------------------

BROWSE_WF_EXPORT_BASE = "https://browse.wf/warframe-public-export-plus"
EXPORT_RELICS_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportRelics.json"
EXPORT_REWARDS_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportRewards.json"
EXPORT_REGIONS_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportRegions.json"
EXPORT_SYNDICATES_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportSyndicates.json"
EXPORT_DICT_ZH_URL = f"{BROWSE_WF_EXPORT_BASE}/dict.zh.json"

DE_PUBLIC_EXPORT_INDEX_URL = "https://origin.warframe.com/PublicExport/index_en.txt.lzma"
DE_PUBLIC_EXPORT_MANIFEST_BASE = "https://content.warframe.com/PublicExport/Manifest/"

WFCD_DROPS_BASE = "https://drops.warframestat.us/data"
WFCD_RELICS_URL = f"{WFCD_DROPS_BASE}/relics.json"
WFCD_MISSION_REWARDS_URL = f"{WFCD_DROPS_BASE}/missionRewards.json"

RELIC_CACHE_FILENAME = "relic_catalog_cache.json"
RELIC_OVERRIDES_FILENAME = "relic_overrides.json"
RELIC_CACHE_SCHEMA_VERSION = 5
RELIC_CACHE_MAX_AGE_SEC = 12 * 3600  # 12 hours
RELIC_HTTP_TIMEOUT_SEC = 20

# Official DE Relic refinement drop chances (%) per single item slot
# Standard 6-item relic: 3 Common, 2 Uncommon, 1 Rare
REFINEMENT_CHANCES: Dict[str, Dict[str, float]] = {
    "Intact": {"Common": 25.33, "Uncommon": 11.0, "Rare": 2.0},
    "Exceptional": {"Common": 23.33, "Uncommon": 13.0, "Rare": 4.0},
    "Flawless": {"Common": 20.0, "Uncommon": 17.0, "Rare": 6.0},
    "Radiant": {"Common": 16.67, "Uncommon": 20.0, "Rare": 10.0},
}

RELIC_TIER_ZH: Dict[str, str] = {
    "Lith": "古纪",
    "Meso": "前纪",
    "Neo": "中纪",
    "Axi": "后纪",
    "Requiem": "安魂",
    "Vanguard": "先锋",
    "Omnia": "全能",
}

RELIC_TIER_ORDER: Dict[str, int] = {
    "Lith": 1,
    "Meso": 2,
    "Neo": 3,
    "Axi": 4,
    "Requiem": 5,
    "Vanguard": 6,
    "Omnia": 7,
}

RELIC_STATUS_META: Dict[str, Tuple[int, str, str, str]] = {
    # status_key -> (sort_priority, label_zh, label_en, color_hex)
    "active": (0, "常规在池", "Active", "#34D399"),
    "resurgence": (1, "Prime 重生 (1阿耶)", "Resurgence (1 Aya)", "#38BDF8"),
    "tau_legends": (2, "Tau 永久出库", "Tau Prime Legends", "#C084FC"),
    "railjack": (3, "九重天常驻", "Railjack", "#60A5FA"),
    "baro": (4, "奸商限定", "Baro Exclusive", "#F5C542"),
    "vaulted": (5, "已入库", "Vaulted", "#94A3B8"),
}

RARITY_ZH: Dict[str, str] = {
    "Common": "铜",
    "Uncommon": "银",
    "Rare": "金",
}

RARITY_COLORS: Dict[str, str] = {
    "Common": "#CD8C52",
    "Uncommon": "#CBD5E1",
    "Rare": "#F5C542",
}

MISSION_TYPE_ZH: Dict[str, str] = {
    "Capture": "捕获",
    "Extermination": "歼灭",
    "Exterminate": "歼灭",
    "Endless Extermination": "无尽歼灭",
    "Ascension": "飞升",
    "Rescue": "救援",
    "Sabotage": "破坏",
    "Excavation": "挖掘",
    "Void Cascade": "虚空覆涌",
    "Disruption": "中断",
    "Spy": "间谍",
    "Assassination": "刺杀",
    "Void Flood": "虚空洪流",
    "Alchemy": "元素转换",
    "Legacyte Harvest": "古董捕获",
    "Hive": "清巢",
    "Assault": "强袭",
    "Hijack": "劫持",
    "Bounty": "赏金",
    "Tau War": "佩里塔远征",
    "Harvest": "采收花粉",
    "Convoy": "护送车队",
    "Convoy Defense": "护送车队",
    "Convoy_defense": "护送车队",
    "Orokin Sabotage": "奥罗金破坏",
    "Dark Sector Defense": "黑暗地带防御",
    "Dark Sector Survival": "黑暗地带生存",
    "Dark Sector Excavation": "黑暗地带挖掘",
    "Dark Sector Disruption": "黑暗地带中断",
    "Dark Sector Defection": "黑暗地带叛逃",
    "Conjunction Survival": "合相生存",
    "Void Armageddon": "虚空决战",
    "Railjack": "九重天",
    "Skirmish": "前哨战",
    "Volatile": "爆发",
    "Orphix": "奥影",
    "Caches": "资源储藏箱",
    "Derelict": "遗迹支线",
    "Mobile Defense": "移动防御",
    "Defense": "防御",
    "Interception": "拦截",
    "Interception (Archwing)": "拦截（曲翼）",
    "Infested Salvage": "资源回收",
    "Survival": "生存",
    "Mirror Defense": "镜像防御",
    "Defection": "叛逃",
    "Pvpve": "对战 (PvPvE)",
    "Mayhem": "混乱",
    "Racket": "黑帮交易",
    "Sanctuary Onslaught": "圣殿突袭",
    "Elite Sanctuary Onslaught": "精英圣殿突袭",
    "Syndicate": "集团兑换",
    "Resurgence": "瓦奇娅兑换",
    "Baro": "虚空商人",
}

_MT_ENUM_MAP: Dict[str, str] = {
    "MT_CAPTURE": "Capture",
    "MT_EXTERMINATION": "Extermination",
    "MT_RESCUE": "Rescue",
    "MT_SABOTAGE": "Sabotage",
    "MT_EXCAVATE": "Excavation",
    "MT_VOID_CASCADE": "Void Cascade",
    "MT_ARTIFACT": "Disruption",
    "MT_INTEL": "Spy",
    "MT_ASSASSINATION": "Assassination",
    "MT_CORRUPTION": "Void Flood",
    "MT_VOID_FLOOD": "Void Flood",
    "MT_ALCHEMY": "Alchemy",
    "MT_ENDLESS_CAPTURE": "Legacyte Harvest",
    "MT_HIVE": "Hive",
    "MT_ASSAULT": "Assault",
    "MT_RETRIEVAL": "Hijack",
    "MT_TAU_WAR": "Tau War",
    "MT_CONVOY_DEFENSE": "Convoy Defense",
    "MT_ARMAGEDDON": "Void Armageddon",
    "MT_VOID_ARMAGEDDON": "Void Armageddon",
    "MT_RAILJACK": "Railjack",
    "MT_SKIRMISH": "Skirmish",
    "MT_VOLATILE": "Volatile",
    "MT_ORPHIX": "Orphix",
    "MT_RAILJACK_SPY": "Spy",
    "MT_RAILJACK_DEFENSE": "Defense",
    "MT_RAILJACK_SURVIVAL": "Survival",
    "MT_RAILJACK_EXTERMINATE": "Extermination",
    "MT_MOBILE_DEFENSE": "Mobile Defense",
    "MT_DEFENSE": "Defense",
    "MT_TERRITORY": "Interception",
    "MT_PURIFY": "Infested Salvage",
    "MT_SURVIVAL": "Survival",
    "MT_DEFENSE_MIRROR": "Mirror Defense",
    "MT_MIRROR_DEFENSE": "Mirror Defense",
    "MT_EVACUATION": "Defection",
}

_PLANET_ZH: Dict[str, str] = {
    "Mercury": "水星",
    "Venus": "金星",
    "Earth": "地球",
    "Mars": "火星",
    "Deimos": "火卫二",
    "Phobos": "火卫一",
    "Ceres": "谷神星",
    "Jupiter": "木星",
    "Europa": "欧罗巴",
    "Saturn": "土星",
    "Uranus": "天王星",
    "Neptune": "海王星",
    "Pluto": "冥王星",
    "Sedna": "赛德娜",
    "Eris": "阋神星",
    "Eris Mortem": "阋神星",
    "Void": "虚空",
    "Lua": "月球",
    "Kuva Fortress": "赤毒要塞",
    "Zariman": "扎里曼",
    "Duviri": "双衍王境",
    "Sanctum Anatomica": "解剖圣所",
    "Höllvania": "霍瓦尼亚",
    "Hollvania": "霍瓦尼亚",
    "RelayStationSanctuary": "中继站 · 圣殿",
    "Sanctuary": "圣殿",
    "Perita": "佩里塔",
    "Fornax": "熔城",
    "Tau": "Tau 星区",
    "DeepSpace Proxima": "深空比邻星",
    "Earth Proxima": "地球比邻星",
    "Venus Proxima": "金星比邻星",
    "Saturn Proxima": "土星比邻星",
    "Neptune Proxima": "海王星比邻星",
    "Pluto Proxima": "冥王星比邻星",
    "Veil Proxima": "面纱比邻星",
    "Veil": "面纱比邻星",
    "Cetus": "希图斯",
    "Orb Vallis": "奥布山谷",
    "Cambion Drift": "魔胎之境",
}

_REQUIEM_MOD_NAMES: Dict[str, str] = {
    "lohk": "Lohk",
    "xata": "Xata",
    "jahu": "Jahu",
    "vome": "Vome",
    "ris": "Ris",
    "fass": "Fass",
    "netra": "Netra",
    "khra": "Khra",
    "oull": "Oull",
}

_NON_PRIME_DROP_ZH: Dict[str, Tuple[str, str]] = {
    "exilus weapon adapter blueprint": ("武器特殊功能槽连接器 蓝图", "modular"),
    "exilus warframe adapter blueprint": ("战甲特殊功能槽连接器 蓝图", "modular"),
    "ayatan amber star": ("阿耶檀识琥珀星", "loot"),
    "ayatan cyan star": ("阿耶檀识青蓝星", "loot"),
    "riven sliver": ("裂罅碎银", "loot"),
    "forma blueprint": ("Forma 蓝图", "forma"),
    "requiem ultimatum": ("安魂通牒", "loot"),
}

_KUVA_QTY_RE = re.compile(r"^\s*(\d[\d,]*)\s*[xX×]?\s*kuva\s*$", re.IGNORECASE)
_QTY_PREFIX_RE = re.compile(r"^\s*(\d[\d,]*)\s*[xX×]?\s+(.+?)\s*$")


def localize_relic_drop_name(en_name: str) -> Tuple[str, str]:
    """Return `(zh_name, icon_category_override)` for known non-Prime / Requiem relic drops."""
    raw = str(en_name or "").strip()
    if not raw:
        return "", ""

    m_kuva = _KUVA_QTY_RE.match(raw)
    if m_kuva:
        return f"{m_kuva.group(1)} 赤毒", "loot"

    low = raw.lower()
    if low == "kuva":
        return "赤毒", "loot"

    hit = _NON_PRIME_DROP_ZH.get(low)
    if hit:
        return hit

    req_mod = _REQUIEM_MOD_NAMES.get(low)
    if req_mod:
        return f"{req_mod}（安魂 Mod）", "mod"

    m_qty = _QTY_PREFIX_RE.match(raw)
    if m_qty:
        qty_str = m_qty.group(1)
        rest_low = m_qty.group(2).strip().lower()
        hit_rest = _NON_PRIME_DROP_ZH.get(rest_low)
        if hit_rest:
            return f"{qty_str} {hit_rest[0]}", hit_rest[1]

    return "", ""


_NORM_RE = re.compile(r"[^a-z0-9\u4e00-\u9fff]+")
_TRAILING_PARENS_RE = re.compile(r"\s*\([^)]*\)\s*$")


def _norm_key(text: str) -> str:
    return _NORM_RE.sub("", str(text or "").strip().lower())


_PROXIMA_BY_PLANET: Dict[str, str] = {
    "earth": "Earth Proxima",
    "venus": "Venus Proxima",
    "saturn": "Saturn Proxima",
    "neptune": "Neptune Proxima",
    "pluto": "Pluto Proxima",
    "veil": "Veil Proxima",
}

_RAILJACK_MISSION_TYPES = frozenset({
    "railjack",
    "skirmish",
    "volatile",
    "orphix",
    "empyrean",
    "derelict",
})

# Complete Proxima (Railjack) node -> Proxima planet mapping (normalized base node keys).
# WFCD missionRewards.json groups Earth/Venus/Saturn/Neptune/Pluto Proxima nodes under
# plain planet names (e.g. "Saturn" -> "Kasio's Rest (Caches)"), so string-matching
# "Proxima"/"Railjack" alone misses them.
_RAILJACK_NODE_TO_PROXIMA: Dict[str, str] = {
    # Earth Proxima
    "soverstrait": "Earth Proxima",
    "bendarcluster": "Earth Proxima",
    "iotatemple": "Earth Proxima",
    "kormsbelt": "Earth Proxima",
    "ogalcluster": "Earth Proxima",
    "freeflight": "Earth Proxima",
    "positcluster": "Earth Proxima",
    "minhastedstation": "Earth Proxima",
    "rianbelt": "Earth Proxima",
    "jexlanes": "Earth Proxima",
    # Venus Proxima
    "bifrostecho": "Venus Proxima",
    "beaconshieldring": "Venus Proxima",
    "orvinhaarc": "Venus Proxima",
    "vesperstrait": "Venus Proxima",
    "fallingglory": "Venus Proxima",
    "lucklessexpanse": "Venus Proxima",
    # Saturn Proxima
    "kasiosrest": "Saturn Proxima",
    "lupalpass": "Saturn Proxima",
    "mordocluster": "Saturn Proxima",
    "nodogap": "Saturn Proxima",
    "vandcluster": "Saturn Proxima",
    "ganalensgrave": "Saturn Proxima",
    "rya": "Saturn Proxima",
    # Neptune Proxima
    "arvavector": "Neptune Proxima",
    "nuguamines": "Neptune Proxima",
    "enkiduicedrifts": "Neptune Proxima",
    "mammonsprospect": "Neptune Proxima",
    "sovereigngrasp": "Neptune Proxima",
    "bromcluster": "Neptune Proxima",
    # Pluto Proxima
    "fentonsfield": "Pluto Proxima",
    "khufuenvoy": "Pluto Proxima",
    "obolcrossing": "Pluto Proxima",
    "peregrineaxis": "Pluto Proxima",
    "profitmargin": "Pluto Proxima",
    "sevensirens": "Pluto Proxima",
    # Veil Proxima
    "flexa": "Veil Proxima",
    "h2cloud": "Veil Proxima",
    "nsugrid": "Veil Proxima",
    "r9cloud": "Veil Proxima",
    "arcsilver": "Veil Proxima",
    "calabash": "Veil Proxima",
    "erato": "Veil Proxima",
    "luyan": "Veil Proxima",
    "numina": "Veil Proxima",
    "sabmircloud": "Veil Proxima",
    "gianpoint": "Veil Proxima",
    "rusewarfield": "Veil Proxima",
}


def _strip_node_parens(node_name: str) -> str:
    return _TRAILING_PARENS_RE.sub("", str(node_name or "").strip()).strip()


def classify_railjack_source(
    *,
    planet_en: str = "",
    node_name_en: str = "",
    mission_type_en: str = "",
    node_code: str = "",
    extra_rj_nodes: Optional[Dict[str, str]] = None,
) -> Tuple[bool, str]:
    """Return `(is_railjack, canonical_proxima_planet_en)` for a mission node."""
    p_raw = str(planet_en or "").strip()
    p_low = p_raw.lower()
    n_raw = str(node_name_en or "").strip()
    n_low = n_raw.lower()
    m_low = str(mission_type_en or "").strip().lower()
    nc_low = str(node_code or "").strip().lower()

    base_key = _norm_key(_strip_node_parens(n_raw))
    matched_prox = ""
    if base_key:
        if extra_rj_nodes and base_key in extra_rj_nodes:
            matched_prox = extra_rj_nodes[base_key]
        elif base_key in _RAILJACK_NODE_TO_PROXIMA:
            matched_prox = _RAILJACK_NODE_TO_PROXIMA[base_key]

    is_rj = bool(
        matched_prox
        or "crewbattle" in nc_low
        or "proxima" in p_low
        or "railjack" in p_low
        or p_low == "veil"
        or m_low in _RAILJACK_MISSION_TYPES
        or "(derelict)" in n_low
    )
    if not is_rj:
        return False, p_raw

    if matched_prox:
        return True, matched_prox
    p_base = p_low.replace(" proxima", "").replace("_space", "").strip()
    if p_base in _PROXIMA_BY_PLANET:
        return True, _PROXIMA_BY_PLANET[p_base]
    if "proxima" in p_low:
        return True, p_raw
    if p_raw:
        return True, f"{p_raw} Proxima"
    return True, "Railjack"


def _canonical_projection_path(raw_path: str) -> str:
    """Normalize `/Lotus/StoreItems/Types/Game/Projections/...` -> `/Lotus/Types/Game/Projections/...`."""
    p = str(raw_path or "").strip()
    if "/StoreItems/" in p:
        p = p.replace("/StoreItems/", "/", 1)
    return p


def _part_lookup_keys(slug: str = "", name_en: str = "", name_zh: str = "") -> Set[str]:
    """Generate multi-key normalized aliases (slug, EN, ZH, +/- Blueprint/蓝图) for reliable reverse lookup."""
    keys: Set[str] = set()
    s = str(slug or "").strip().lower()
    if s:
        keys.add(s)
        if s.endswith("_blueprint"):
            keys.add(s[:-10])
    en = str(name_en or "").strip()
    if en:
        nk = _norm_key(en)
        if nk:
            keys.add(nk)
            if nk.endswith("blueprint") and len(nk) > 9:
                keys.add(nk[:-9])
    zh = str(name_zh or "").strip()
    if zh:
        nk_z = _norm_key(zh)
        if nk_z:
            keys.add(nk_z)
            if nk_z.endswith("蓝图") and len(nk_z) > 2:
                keys.add(nk_z[:-2])
    return keys


def _resolve_static_file(filename: str) -> Optional[Path]:
    return resolve_data_file(filename)


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    atomic_write_json(path, payload, compact=True)


def load_relic_overrides(overrides_path: Optional[Path] = None) -> Dict[str, Any]:
    """Load `data/relic_overrides.json` with safe built-in defaults."""
    path = overrides_path or _resolve_static_file(RELIC_OVERRIDES_FILENAME)
    default: Dict[str, Any] = {
        "mission_duration_minutes": {
            "Capture": 1.2,
            "Disruption": 2.8,
            "Extermination": 2.2,
            "Rescue": 2.3,
            "Sabotage": 2.5,
            "Excavation": 2.5,
            "Spy": 3.0,
            "Survival": 5.0,
            "Defense": 4.5,
            "Interception": 4.5,
            "Railjack": 4.0,
            "Skirmish": 4.5,
            "Bounty": 3.5,
            "Tau War": 3.5,
        },
        "controllable_bc_missions": ["Disruption"],
        "rotation_round_multipliers": {
            "default": {"": 1.0, "A": 1.0, "B": 3.0, "C": 4.0},
            "Disruption": {"": 1.0, "A": 1.0, "B": 1.0, "C": 1.0},
        },
        "aya_farming_recommendations": [],
        "day1_patches": {"status_overrides": {}, "extra_sources": {}},
    }
    if path is None or not path.is_file():
        return default
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            merged = dict(default)
            merged.update(raw)
            return merged
    except Exception:
        pass
    return default


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

@dataclass
class RelicDrop:
    """Single reward item inside a Void Relic."""

    item_name_en: str
    item_name_zh: str = ""
    slug: str = ""
    rarity: str = "Common"  # Common | Uncommon | Rare
    intact_chance: float = 25.33
    radiant_chance: float = 16.67
    plat_price: Optional[float] = None
    ducats: int = 0
    thumb: str = ""
    icon_category: str = "modular"
    avg_7d_price: Optional[float] = None

    @property
    def effective_avg_price(self) -> Optional[float]:
        """Return 7-day average trade price when available, falling back to `plat_price`."""
        if self.avg_7d_price is not None and self.avg_7d_price > 0:
            return float(self.avg_7d_price)
        if self.plat_price is not None and self.plat_price > 0:
            return float(self.plat_price)
        return None

    @property
    def ducat_per_plat(self) -> Optional[float]:
        if self.ducats > 0 and self.plat_price and self.plat_price > 0:
            return round(float(self.ducats) / float(self.plat_price), 2)
        return None

    def display_name(self, lang: str = "zh_CN") -> str:
        is_zh = lang in ("zh_CN", "zh_TW")
        return (self.item_name_zh or self.item_name_en) if is_zh else (self.item_name_en or self.item_name_zh)

    def to_dict(self) -> Dict[str, Any]:
        out = {
            "en": self.item_name_en,
            "zh": self.item_name_zh,
            "slug": self.slug,
            "rarity": self.rarity,
            "intact": self.intact_chance,
            "radiant": self.radiant_chance,
            "plat": self.plat_price,
            "ducats": self.ducats,
            "thumb": self.thumb,
            "cat": self.icon_category,
        }
        if self.avg_7d_price is not None:
            out["p7d"] = self.avg_7d_price
        return out

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "RelicDrop":
        plat_v = float(raw["plat"]) if raw.get("plat") is not None else None
        p7d_raw = raw.get("p7d")
        p7d_v = float(p7d_raw) if p7d_raw is not None else plat_v
        return cls(
            item_name_en=str(raw.get("en") or ""),
            item_name_zh=str(raw.get("zh") or ""),
            slug=str(raw.get("slug") or ""),
            rarity=str(raw.get("rarity") or "Common"),
            intact_chance=float(raw.get("intact") or 25.33),
            radiant_chance=float(raw.get("radiant") or 16.67),
            plat_price=plat_v,
            avg_7d_price=p7d_v,
            ducats=int(raw.get("ducats") or 0),
            thumb=str(raw.get("thumb") or ""),
            icon_category=str(raw.get("cat") or "modular"),
        )


@dataclass
class RelicFarmSource:
    """One mission node / vendor channel where a Relic can be acquired."""

    node_code: str = ""
    node_name_en: str = ""
    node_name_zh: str = ""
    planet_en: str = ""
    planet_zh: str = ""
    mission_type_en: str = ""
    mission_type_zh: str = ""
    rotation: str = ""  # "", "A", "B", "C"
    drop_chance: float = 0.0  # percentage 0..100
    source_kind: str = "star_chart"  # star_chart | railjack | tau | bounty | syndicate | resurgence | baro
    avg_round_min: float = 3.0
    expected_min_per_relic: float = 999.0
    controllable_bc: bool = False
    note_zh: str = ""
    note_en: str = ""
    # Transient live fissure overlay fields (never persisted to cache)
    fissure_active: bool = False
    fissure_label_zh: str = ""
    fissure_label_en: str = ""

    def display_location(self, lang: str = "zh_CN") -> str:
        is_zh = lang in ("zh_CN", "zh_TW")
        if is_zh:
            _node_zh_overrides = {
                "SanctuaryOnslaught": "圣殿突袭",
                "Sanctuary Onslaught": "圣殿突袭",
                "Elite Sanctuary Onslaught": "精英圣殿突袭",
            }
            node = self.node_name_zh or self.node_name_en
            if node in _node_zh_overrides:
                node = _node_zh_overrides[node]
            elif self.node_name_en in _node_zh_overrides and node == self.node_name_en:
                node = _node_zh_overrides[self.node_name_en]
            planet = self.planet_zh or self.planet_en
            if planet in _PLANET_ZH:
                planet = _PLANET_ZH[planet]
            elif self.planet_en in _PLANET_ZH and planet == self.planet_en:
                planet = _PLANET_ZH[self.planet_en]
        else:
            node = self.node_name_en or self.node_name_zh
            planet = self.planet_en or self.planet_zh
        if self.source_kind == "railjack":
            if is_zh:
                if planet and "九重天" not in planet:
                    planet = f"{planet} (九重天)"
                elif not planet:
                    planet = "九重天"
            else:
                if planet and "railjack" not in planet.lower():
                    planet = f"{planet} (Railjack)"
                elif not planet:
                    planet = "Railjack"
        if planet and node and planet.lower() not in node.lower():
            return f"{planet} · {node}"
        return node or planet

    def display_mission(self, lang: str = "zh_CN") -> str:
        is_zh = lang in ("zh_CN", "zh_TW")
        if is_zh:
            m = self.mission_type_zh or self.mission_type_en
            if m in MISSION_TYPE_ZH:
                m = MISSION_TYPE_ZH[m]
            elif self.mission_type_en in MISSION_TYPE_ZH and m == self.mission_type_en:
                m = MISSION_TYPE_ZH[self.mission_type_en]
        else:
            m = self.mission_type_en or self.mission_type_zh
        if self.rotation:
            rot_lbl = f"{self.rotation} 轮" if is_zh else f"Rot {self.rotation}"
            return f"{m} ({rot_lbl})" if m else rot_lbl
        return m

    def to_dict(self) -> Dict[str, Any]:
        return {
            "nc": self.node_code,
            "ne": self.node_name_en,
            "nz": self.node_name_zh,
            "pe": self.planet_en,
            "pz": self.planet_zh,
            "me": self.mission_type_en,
            "mz": self.mission_type_zh,
            "rot": self.rotation,
            "ch": round(self.drop_chance, 2),
            "sk": self.source_kind,
            "am": round(self.avg_round_min, 2),
            "em": round(self.expected_min_per_relic, 2),
            "cb": self.controllable_bc,
            "nt_z": self.note_zh,
            "nt_e": self.note_en,
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "RelicFarmSource":
        return cls(
            node_code=str(raw.get("nc") or ""),
            node_name_en=str(raw.get("ne") or ""),
            node_name_zh=str(raw.get("nz") or ""),
            planet_en=str(raw.get("pe") or ""),
            planet_zh=str(raw.get("pz") or ""),
            mission_type_en=str(raw.get("me") or ""),
            mission_type_zh=str(raw.get("mz") or ""),
            rotation=str(raw.get("rot") or ""),
            drop_chance=float(raw.get("ch") or 0.0),
            source_kind=str(raw.get("sk") or "star_chart"),
            avg_round_min=float(raw.get("am") or 3.0),
            expected_min_per_relic=float(raw.get("em") or 999.0),
            controllable_bc=bool(raw.get("cb", False)),
            note_zh=str(raw.get("nt_z") or ""),
            note_en=str(raw.get("nt_e") or ""),
        )


@dataclass
class RelicRecord:
    """Complete Relic entry with drops, dynamic 6-state status, EV, and ranked farm sources."""

    unique_name: str
    tier: str  # Lith | Meso | Neo | Axi | Requiem | Vanguard
    code: str  # e.g. K1, A1, I
    name_en: str
    name_zh: str
    slug: str
    base_status: str = "vaulted"  # Derived from static export before live WorldState overlay
    status: str = "vaulted"       # Final 6-state status after live WorldState overlay
    baro_ever: bool = False
    baro_in_stock: bool = False
    resurgence_expiry_iso: str = ""
    drops: List[RelicDrop] = field(default_factory=list)
    sources: List[RelicFarmSource] = field(default_factory=list)
    live_sources: List[RelicFarmSource] = field(default_factory=list)
    ev_intact_plat: float = 0.0
    ev_radiant_plat: float = 0.0
    ev_gain_per_100_traces: float = 0.0
    ev_intact_ducats: float = 0.0
    ev_radiant_ducats: float = 0.0

    def display_name(self, lang: str = "zh_CN") -> str:
        is_zh = lang in ("zh_CN", "zh_TW")
        return (self.name_zh or self.name_en) if is_zh else (self.name_en or self.name_zh)

    def icon_category(self) -> str:
        t = self.tier.lower()
        if t in ("lith", "meso", "neo", "axi", "requiem"):
            return f"relic_{t}"
        if t == "vanguard":
            return "relic_axi"
        return "relic_axi"

    def status_label(self, lang: str = "zh_CN") -> Tuple[str, str]:
        """Return `(label_text, color_hex)` for the current 6-state status."""
        _prio, zh, en, col = RELIC_STATUS_META.get(self.status, (5, "已入库", "Vaulted", "#94A3B8"))
        is_zh = lang in ("zh_CN", "zh_TW")
        if self.status == "baro":
            if self.baro_in_stock:
                return ("奸商当期在售" if is_zh else "Baro Live Now"), "#34D399"
            return ("奸商限定 · 等待返场" if is_zh else "Baro · Waiting"), col
        return (zh if is_zh else en), col

    def status_priority(self) -> int:
        if self.status == "baro" and self.baro_in_stock:
            return 1
        return RELIC_STATUS_META.get(self.status, (5, "", "", ""))[0]

    def effective_sources(self) -> List[RelicFarmSource]:
        return self.live_sources if self.live_sources else self.sources

    def to_dict(self) -> Dict[str, Any]:
        return {
            "u": self.unique_name,
            "t": self.tier,
            "c": self.code,
            "en": self.name_en,
            "zh": self.name_zh,
            "sl": self.slug,
            "bs": self.base_status,
            "be": self.baro_ever,
            "dr": [d.to_dict() for d in self.drops],
            "sr": [s.to_dict() for s in self.sources],
            "evi": round(self.ev_intact_plat, 2),
            "evr": round(self.ev_radiant_plat, 2),
            "evg": round(self.ev_gain_per_100_traces, 2),
            "evdi": round(self.ev_intact_ducats, 1),
            "evdr": round(self.ev_radiant_ducats, 1),
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "RelicRecord":
        bs = str(raw.get("bs") or "vaulted")
        rec = cls(
            unique_name=str(raw.get("u") or ""),
            tier=str(raw.get("t") or ""),
            code=str(raw.get("c") or ""),
            name_en=str(raw.get("en") or ""),
            name_zh=str(raw.get("zh") or ""),
            slug=str(raw.get("sl") or ""),
            base_status=bs,
            status=bs,
            baro_ever=bool(raw.get("be", False)),
            drops=[RelicDrop.from_dict(d) for d in (raw.get("dr") or []) if isinstance(d, dict)],
            sources=[RelicFarmSource.from_dict(s) for s in (raw.get("sr") or []) if isinstance(s, dict)],
            ev_intact_plat=float(raw.get("evi") or 0.0),
            ev_radiant_plat=float(raw.get("evr") or 0.0),
            ev_gain_per_100_traces=float(raw.get("evg") or 0.0),
            ev_intact_ducats=float(raw.get("evdi") or 0.0),
            ev_radiant_ducats=float(raw.get("evdr") or 0.0),
        )
        return rec


# ---------------------------------------------------------------------------
# Pure Core Algorithms (EV, 4-Player Odds, 6-State Classification, Farming ETA)
# ---------------------------------------------------------------------------

def classify_relic_status(
    *,
    star_chart_hit: bool = False,
    tau_hit: bool = False,
    railjack_hit: bool = False,
    resurgence_hit: bool = False,
    baro_ever: bool = False,
    baro_live: bool = False,
) -> str:
    """Dynamically classify a relic into one of 6 states without hardcoded vault tables.

    Priority:
      1. `active` (Star Chart / open-world bounties)
      2. `resurgence` (currently sold by Varzia for 1 Aya)
      3. `tau_legends` (Tau Perita mission rewards or Tau Prime Legends syndicate)
      4. `railjack` (Railjack / Derelict exclusive)
      5. `baro` (Baro Ki'Teer exclusive)
      6. `vaulted` (none of the above)
    """
    if star_chart_hit:
        return "active"
    if resurgence_hit:
        return "resurgence"
    if tau_hit:
        return "tau_legends"
    if railjack_hit:
        return "railjack"
    if baro_live or baro_ever:
        return "baro"
    return "vaulted"


def compute_relic_ev(drops: Sequence[RelicDrop]) -> Tuple[float, float, float, float, float]:
    """Compute `(ev_intact_plat, ev_radiant_plat, ev_gain_per_100_traces, ev_intact_ducats, ev_radiant_ducats)`."""
    if not drops:
        return 0.0, 0.0, 0.0, 0.0, 0.0
    ev_i_p = 0.0
    ev_r_p = 0.0
    ev_i_d = 0.0
    ev_r_d = 0.0
    for d in drops:
        p_i = max(0.0, float(d.intact_chance)) / 100.0
        p_r = max(0.0, float(d.radiant_chance)) / 100.0
        plat = float(d.plat_price) if (d.plat_price is not None and d.plat_price > 0) else 0.0
        duc = float(d.ducats or 0)
        ev_i_p += p_i * plat
        ev_r_p += p_r * plat
        ev_i_d += p_i * duc
        ev_r_d += p_r * duc
    # Radiant costs exactly 100 Void Traces
    gain_100 = ev_r_p - ev_i_p
    return (
        round(ev_i_p, 2),
        round(ev_r_p, 2),
        round(gain_100, 2),
        round(ev_i_d, 1),
        round(ev_r_d, 1),
    )


def compute_squad_drop_chance(single_chance_pct: float, players: int = 4) -> float:
    """Compute probability (%) that at least 1 of `players` identical relics rolls the target item."""
    p = max(0.0, min(1.0, float(single_chance_pct) / 100.0))
    n = max(1, int(players))
    return round((1.0 - (1.0 - p) ** n) * 100.0, 1)


def compute_expected_minutes_per_relic(
    mission_type_en: str,
    rotation: str,
    drop_chance_pct: float,
    overrides: Optional[Dict[str, Any]] = None,
) -> Tuple[float, float, bool]:
    """Return `(expected_min_per_relic, avg_round_min, controllable_bc)`.

    Formula: `expected_min = (avg_round_min * rot_multiplier) / (drop_chance_pct / 100)`.
    """
    cfg = overrides or load_relic_overrides()
    dur_map = cfg.get("mission_duration_minutes") or {}
    ctrl_list = {str(x).lower() for x in (cfg.get("controllable_bc_missions") or ["Disruption"])}
    rot_maps = cfg.get("rotation_round_multipliers") or {}

    m_clean = str(mission_type_en or "").strip()
    if m_clean.lower() == "convoy_defense":
        m_clean = "Convoy Defense"
    elif m_clean.lower() == "orokin sabotage":
        m_clean = "Sabotage"
    elif m_clean.lower().startswith("dark sector "):
        m_clean = m_clean[12:].strip()
    elif m_clean.lower() == "conjunction survival":
        m_clean = "Survival"
    avg_round = float(dur_map.get(m_clean, 3.5))
    controllable = m_clean.lower() in ctrl_list

    rot_key = str(rotation or "").strip().upper()
    m_rot_map = rot_maps.get(m_clean) or rot_maps.get("default") or {"": 1.0, "A": 1.0, "B": 3.0, "C": 4.0}
    mult = float(m_rot_map.get(rot_key, 1.0))

    effective_round_min = avg_round * mult
    if drop_chance_pct <= 0.0:
        return 999.0, round(avg_round, 2), controllable
    expected = effective_round_min / (float(drop_chance_pct) / 100.0)
    return round(expected, 1), round(avg_round, 2), controllable


def format_radshare_chat(
    relic: RelicRecord,
    *,
    refinement: str = "radiant",
    lang: str = "zh_CN",
) -> str:
    """Format 1-click recruitment chat text for Radshare / Intactshare."""
    is_rad = str(refinement or "radiant").lower().startswith("rad")
    if lang in ("zh_CN", "zh_TW"):
        ref_zh = "光辉" if is_rad else "完整"
        return f"开 [{relic.name_zh}] {ref_zh} 1=3"
    ref_en = "rad" if is_rad else "int"
    return f"H [{relic.name_en}] {ref_en} 1/4"


def match_fissures_to_sources(
    sources: Sequence[RelicFarmSource],
    active_fissures: Sequence[Any],
    *,
    lang: str = "zh_CN",
) -> List[RelicFarmSource]:
    """Return copies of `sources` annotated with live fissure matches."""
    if not sources:
        return []
    now_utc = datetime.now(tz=timezone.utc)
    fissure_by_node_key: Dict[str, Any] = {}
    for f in active_fissures or []:
        if getattr(f, "expired", False):
            continue
        exp_dt = getattr(f, "expiry_utc", None)
        if isinstance(exp_dt, datetime) and exp_dt <= now_utc:
            continue
        node_str = str(getattr(f, "node", "") or "").strip()
        node_en = str(getattr(f, "node_en", "") or "").strip()
        for raw in (node_str, node_en):
            if not raw:
                continue
            k = _norm_key(raw)
            if k:
                fissure_by_node_key[k] = f
            # Also index bare node name before "("
            if "(" in raw:
                bare = _norm_key(raw.split("(", 1)[0])
                if bare and len(bare) >= 2:
                    fissure_by_node_key.setdefault(bare, f)

    out: List[RelicFarmSource] = []
    for s in sources:
        copied = RelicFarmSource(**{k: getattr(s, k) for k in s.__dataclass_fields__})
        copied.fissure_active = False
        copied.fissure_label_zh = ""
        copied.fissure_label_en = ""
        if fissure_by_node_key and copied.source_kind in ("star_chart", "railjack", "tau"):
            cands = [
                _norm_key(f"{copied.node_name_en} ({copied.planet_en})") if copied.planet_en else "",
                _norm_key(f"{copied.node_name_zh} ({copied.planet_zh})") if copied.planet_zh else "",
                _norm_key(copied.node_name_en),
                _norm_key(copied.node_name_zh),
            ]
            hit = None
            for c in cands:
                if c and c in fissure_by_node_key:
                    hit = fissure_by_node_key[c]
                    break
            if hit is not None:
                tier = str(getattr(hit, "tier", "") or "")
                tier_zh = RELIC_TIER_ZH.get(tier, tier)
                is_sp = bool(getattr(hit, "is_hard", False))
                is_storm = bool(getattr(hit, "is_storm", False))
                sp_zh = " · 钢铁" if is_sp else (" · 风暴" if is_storm else "")
                sp_en = " · SP" if is_sp else (" · Storm" if is_storm else "")
                copied.fissure_active = True
                copied.fissure_label_zh = f"🔥 当前有裂缝（{tier_zh}{sp_zh}，可边刷边开）"
                copied.fissure_label_en = f"🔥 Fissure Live ({tier}{sp_en} — farm & crack)"
        out.append(copied)
    return out


# ---------------------------------------------------------------------------
# Local Static Dictionary Loaders (prime_prices, sol_nodes, wm_items)
# ---------------------------------------------------------------------------

def _load_prime_price_index() -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Dict[str, Any]]]:
    """Load `data/prime_prices.json` indexed by normalized EN name and slug."""
    by_en: Dict[str, Dict[str, Any]] = {}
    by_slug: Dict[str, Dict[str, Any]] = {}
    path = _resolve_static_file("prime_prices.json")
    if path is None:
        return by_en, by_slug
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        items = raw.get("items") if isinstance(raw, dict) else raw
        rows: List[Tuple[str, Dict[str, Any]]] = []
        if isinstance(items, dict):
            rows = [(str(k), v) for k, v in items.items() if isinstance(v, dict)]
        elif isinstance(items, list):
            rows = [(str(v.get("slug") or ""), v) for v in items if isinstance(v, dict)]
        for slug_k, rec in rows:
            s = str(rec.get("slug") or slug_k or "").strip().lower()
            en = str(rec.get("en_name") or "").strip()
            plat_raw = rec.get("plat_price")
            avg7_raw = rec.get("avg_7d_price")
            if avg7_raw is None:
                avg7_raw = rec.get("avg_price_7d")
            if avg7_raw is None:
                avg7_raw = plat_raw
            entry = {
                "slug": s,
                "en_name": en,
                "zh_name": str(rec.get("zh_name") or "").strip(),
                "plat_price": plat_raw,
                "avg_7d_price": avg7_raw,
                "ducats": int(rec.get("ducats") or 0),
                "thumb": str(rec.get("thumb") or "").strip(),
            }
            if s:
                by_slug[s] = entry
            if en:
                by_en[_norm_key(en)] = entry
                if en.lower().endswith(" blueprint"):
                    stripped = en[:-10].strip()
                    if any(
                        stripped.lower().endswith(w)
                        for w in ("chassis", "neuroptics", "systems", "harness", "wings")
                    ):
                        by_en.setdefault(_norm_key(stripped), entry)
                elif any(
                    en.lower().endswith(w)
                    for w in ("chassis", "neuroptics", "systems", "harness", "wings")
                ):
                    by_en.setdefault(_norm_key(f"{en} blueprint"), entry)
    except Exception:
        pass
    return by_en, by_slug


def _load_sol_nodes_index() -> Tuple[Dict[str, Tuple[str, str, str, str, str]], Dict[str, Tuple[str, str]]]:
    """Load `data/sol_nodes.json` -> (by_code, en_node_to_zh_node_and_planet)."""
    by_code: Dict[str, Tuple[str, str, str, str, str]] = {}
    by_en_pair: Dict[str, Tuple[str, str]] = {}
    path = _resolve_static_file("sol_nodes.json")
    if path is None:
        return by_code, by_en_pair
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for code, vals in raw.items():
                if isinstance(vals, list) and len(vals) >= 4:
                    # sol_nodes.json format: [name_en, name_zh, planet_en, faction, mission_type]
                    n_en = str(vals[0] or "")
                    n_zh = str(vals[1] or "") or n_en
                    p_en = str(vals[2] or "")
                    fac = str(vals[3] or "")
                    m_en = str(vals[4] or "") if len(vals) >= 5 else ""
                    by_code[str(code)] = (n_en, n_zh, p_en, fac, m_en)
                    if n_en and p_en:
                        by_en_pair[_norm_key(f"{p_en}:{n_en}")] = (n_zh, _PLANET_ZH.get(p_en, p_en))
                    if n_en:
                        by_en_pair.setdefault(_norm_key(n_en), (n_zh, _PLANET_ZH.get(p_en, p_en)))
    except Exception:
        pass
    return by_code, by_en_pair


def _http_get_json(url: str, timeout: int = RELIC_HTTP_TIMEOUT_SEC) -> Any:
    return http_get_json(url, timeout=timeout)


def _fetch_de_public_export_relics(timeout: int = RELIC_HTTP_TIMEOUT_SEC) -> Dict[str, Dict[str, Any]]:
    """Fetch DE official Day-0 `ExportRelicArcane_en.json` via `index_en.txt.lzma`.

    Returns `{uniqueName: {'era': tier, 'category': code, 'quality': 'VPQ_BRONZE', 'name': name}}`
    for all Bronze (Intact) relics, ensuring newly launched Primes & Resurgence relics
    are available on Day 0 even if community mirrors lag.
    """
    raw_idx = http_get_bytes(DE_PUBLIC_EXPORT_INDEX_URL, timeout=timeout, accept_gzip=False)
    if len(raw_idx) <= 13:
        return {}
    filt = lzma._decode_filter_properties(lzma.FILTER_LZMA1, raw_idx[:5])
    idx_txt = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=[filt]).decompress(raw_idx[13:]).decode(
        "utf-8", errors="replace"
    )
    rel_file = next((ln.strip() for ln in idx_txt.splitlines() if "ExportRelicArcane" in ln), "")
    if not rel_file:
        return {}
    txt = http_get_bytes(DE_PUBLIC_EXPORT_MANIFEST_BASE + rel_file, timeout=timeout, accept_gzip=False).decode(
        "utf-8", errors="replace"
    )
    parsed = json.loads(txt, strict=False)
    items = parsed.get("ExportRelicArcane") if isinstance(parsed, dict) else []
    out: Dict[str, Dict[str, Any]] = {}
    for entry in items or []:
        if not isinstance(entry, dict):
            continue
        uname = str(entry.get("uniqueName") or "").strip()
        name = str(entry.get("name") or "").strip()
        if "Projection" not in uname or not uname.endswith("Bronze"):
            continue
        # Parse "Axi K14 Relic" -> tier="Axi", code="K14"
        parts = name.replace(" Relic", "").strip().split()
        if len(parts) < 2:
            continue
        tier = parts[0]
        code = " ".join(parts[1:])
        out[_canonical_projection_path(uname)] = {
            "era": tier,
            "category": code,
            "quality": "VPQ_BRONZE",
            "name": name,
        }
    return out


# ---------------------------------------------------------------------------
# Multi-Source Parser & Builder
# ---------------------------------------------------------------------------

_REQUIEM_VENDOR_CODES = frozenset({"I", "II", "III", "IV"})
_REQUIEM_ETERNA_CODES = frozenset({"ETERNA"})


def _build_requiem_eterna_sources() -> List[RelicFarmSource]:
    return [
        RelicFarmSource(
            node_code="KuvaFlood",
            node_name_en="Kuva Flood (Guaranteed)",
            node_name_zh="赤毒洪潮（必掉安魂 Eterna 遗物）",
            planet_en="Kuva Siphon",
            planet_zh="赤毒虹吸",
            mission_type_en="Sabotage",
            mission_type_zh="赤毒洪潮",
            rotation="",
            drop_chance=100.0,
            source_kind="star_chart",
            avg_round_min=4.0,
            expected_min_per_relic=4.0,
            note_zh="每小时刷新 1 个赤毒洪潮，100% 必掉 1 颗安魂 Eterna 遗物",
            note_en="100% guaranteed Requiem Eterna Relic drop per Kuva Flood",
        ),
        RelicFarmSource(
            node_code="KuvaSiphon",
            node_name_en="Kuva Siphon (50%)",
            node_name_zh="赤毒虹吸器（50% 概率）",
            planet_en="Kuva Siphon",
            planet_zh="赤毒虹吸",
            mission_type_en="Capture",
            mission_type_zh="赤毒虹吸器",
            rotation="",
            drop_chance=50.0,
            source_kind="star_chart",
            avg_round_min=3.5,
            expected_min_per_relic=7.0,
            note_zh="普通赤毒虹吸器任务 50% 概率掉落安魂 Eterna 遗物",
            note_en="50% chance to drop Requiem Eterna Relic on Kuva Siphon completion",
        ),
        RelicFarmSource(
            node_code="LichThrall",
            node_name_en="Kuva Lich Thralls / Sister Hounds",
            node_name_zh="赤毒玄骸奴仆 / 姐妹猎犬击杀",
            planet_en="Lich Territory",
            planet_zh="玄骸领地",
            mission_type_en="Extermination",
            mission_type_zh="玄骸任务",
            rotation="",
            drop_chance=5.0,
            source_kind="star_chart",
            avg_round_min=3.0,
            expected_min_per_relic=60.0,
            note_zh="处决赤毒奴仆或姐妹猎犬时有 5% 概率额外掉落安魂 Eterna 遗物",
            note_en="5% drop chance from Mercy-killing Kuva Thralls or Sister Hounds",
        ),
    ]


def _build_requiem_palladino_sources() -> List[RelicFarmSource]:
    return [
        RelicFarmSource(
            node_code="IronWakePalladino",
            node_name_en="Iron Wake · Palladino",
            node_name_zh="钢铁守望 · 帕拉蒂诺",
            planet_en="Earth",
            planet_zh="地球",
            mission_type_en="Vendor (Riven Sliver)",
            mission_type_zh="商店常驻兑换（裂罅碎银）",
            rotation="",
            drop_chance=100.0,
            source_kind="star_chart",
            avg_round_min=1.0,
            expected_min_per_relic=999.0,
            note_zh="前往地球「钢铁守望」找帕拉蒂诺 (Palladino)，使用裂罅碎银 (Riven Sliver) 直接购买兑换",
            note_en="Visit Palladino at Iron Wake (Earth) to purchase directly with Riven Slivers",
        ),
    ]


def build_relic_catalog_from_sources(
    *,
    export_relics: Optional[Dict[str, Any]] = None,
    export_rewards: Optional[Dict[str, Any]] = None,
    export_regions: Optional[Dict[str, Any]] = None,
    export_syndicates: Optional[Dict[str, Any]] = None,
    wfcd_relics: Optional[List[Dict[str, Any]]] = None,
    wfcd_missions: Optional[Dict[str, Any]] = None,
    de_public_relics: Optional[Dict[str, Dict[str, Any]]] = None,
    overrides: Optional[Dict[str, Any]] = None,
) -> List[RelicRecord]:
    """Assemble full `List[RelicRecord]` from official Export + WFCD data + local prices."""
    cfg = overrides or load_relic_overrides()
    prime_by_en, prime_by_slug = _load_prime_price_index()
    sol_by_code, sol_by_en = _load_sol_nodes_index()

    # 1. Index WFCD intact drops by (tier_lower, code_lower)
    wfcd_drops_map: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
    for entry in wfcd_relics or []:
        if not isinstance(entry, dict):
            continue
        if str(entry.get("state") or "").lower() != "intact":
            continue
        t = str(entry.get("tier") or "").strip()
        rn = str(entry.get("relicName") or "").strip()
        if t and rn:
            wfcd_drops_map[(t.lower(), rn.lower())] = list(entry.get("rewards") or [])

    # 2. Build reverse map from ExportRegions + ExportRewards: canonical_proj_path -> sources
    # Track which rewardManifests belong to which regions (star_chart / railjack / tau)
    manifest_to_regions: Dict[str, List[Tuple[str, str, str, str, str]]] = {}
    export_rj_nodes: Dict[str, str] = {}
    # tuple: (node_code, node_en, planet_en, mission_en, source_kind)
    for node_code, reg in (export_regions or {}).items():
        if not isinstance(reg, dict):
            continue
        sys_name = str(reg.get("systemName") or "")
        mt_raw = str(reg.get("missionType") or "")
        mt_en = _MT_ENUM_MAP.get(mt_raw, mt_raw.replace("MT_", "").replace("_", " ").title())
        sol = sol_by_code.get(node_code)
        if sol:
            n_en, _nzh, p_en_raw, _fac, m_en_sol = sol
            if m_en_sol:
                mt_en = m_en_sol
        else:
            n_en = str(reg.get("name") or node_code).rsplit("/", 1)[-1]
            p_en_raw = sys_name.rsplit("/", 1)[-1].replace("_SPACE", " Proxima")

        is_tau_reg = "Tau" in node_code or "TauRegion" in sys_name or mt_raw == "MT_TAU_WAR"
        is_rj_reg, rj_prox_en = classify_railjack_source(
            planet_en=p_en_raw,
            node_name_en=n_en,
            mission_type_en=mt_en,
            node_code=node_code,
        )
        if not is_rj_reg and (
            "_SPACE" in sys_name
            or "proxima" in sys_name.lower()
            or mt_raw.startswith("MT_RAILJACK")
            or mt_raw in ("MT_SKIRMISH", "MT_VOLATILE", "MT_ORPHIX")
        ):
            is_rj_reg = True
            _, rj_prox_en = classify_railjack_source(
                planet_en=p_en_raw or sys_name.rsplit("/", 1)[-1],
                node_name_en=n_en,
                mission_type_en="Railjack",
                node_code=node_code,
            )

        if is_tau_reg:
            sk = "tau"
            p_en = "Perita"
        elif is_rj_reg:
            sk = "railjack"
            p_en = rj_prox_en
            bk = _norm_key(_strip_node_parens(n_en))
            if bk:
                export_rj_nodes[bk] = p_en
        else:
            sk = "star_chart"
            p_en = p_en_raw

        manifests = reg.get("rewardManifests") or []
        if not manifests:
            continue
        for mf in manifests:
            if mf:
                manifest_to_regions.setdefault(str(mf), []).append((node_code, n_en, p_en, mt_en, sk))

    # Map canonical_proj_path -> set of source_kinds + list of RelicFarmSource
    proj_kinds: Dict[str, Set[str]] = {}
    proj_sources: Dict[str, List[RelicFarmSource]] = {}

    def _add_source_for_proj(proj_path: str, src: RelicFarmSource) -> None:
        cp = _canonical_projection_path(proj_path)
        proj_kinds.setdefault(cp, set()).add(src.source_kind)
        proj_sources.setdefault(cp, []).append(src)

    # Scan ExportRewards decks
    for deck_path, pools in (export_rewards or {}).items():
        if not isinstance(pools, list):
            continue
        regions_for_deck = manifest_to_regions.get(deck_path) or []
        # Infer kind from deck path if no region explicitly references it
        deck_low = deck_path.lower()
        inferred_kind = ""
        if "taumission" in deck_low or "oldpeace" in deck_low or "perita" in deck_low:
            inferred_kind = "tau"
        elif any(k in deck_low for k in ("railjack", "derelict", "crewbattle", "corpusproxima", "empyrean")):
            inferred_kind = "railjack"
        elif "bounty" in deck_low or "plains" in deck_low or "venus" in deck_low or "deimos" in deck_low:
            inferred_kind = "star_chart"

        for pool_idx, pool in enumerate(pools):
            if not isinstance(pool, list):
                continue
            rot_letter = ("A", "B", "C")[pool_idx] if len(pools) >= 3 and pool_idx < 3 else ""
            for entry in pool:
                if not isinstance(entry, dict):
                    continue
                item_type = str(entry.get("type") or "")
                if "Projection" not in item_type:
                    continue
                prob = float(entry.get("probability") or 0.0)
                chance_pct = prob * 100.0 if prob <= 1.0 else prob
                cp = _canonical_projection_path(item_type)

                if regions_for_deck:
                    for node_code, n_en, p_en, mt_en, sk in regions_for_deck:
                        sol = sol_by_code.get(node_code)
                        n_zh = sol[1] if sol else n_en
                        p_zh = _PLANET_ZH.get(p_en, p_en)
                        mt_zh = MISSION_TYPE_ZH.get(mt_en, mt_en)
                        exp_min, avg_min, ctrl_bc = compute_expected_minutes_per_relic(
                            mt_en, rot_letter, chance_pct, cfg
                        )
                        _add_source_for_proj(
                            cp,
                            RelicFarmSource(
                                node_code=node_code,
                                node_name_en=n_en,
                                node_name_zh=n_zh,
                                planet_en=p_en,
                                planet_zh=p_zh,
                                mission_type_en=mt_en,
                                mission_type_zh=mt_zh,
                                rotation=rot_letter,
                                drop_chance=round(chance_pct, 2),
                                source_kind=sk,
                                avg_round_min=avg_min,
                                expected_min_per_relic=exp_min,
                                controllable_bc=ctrl_bc,
                            ),
                        )
                elif inferred_kind:
                    # Record kind even if node wasn't mapped via ExportRegions
                    proj_kinds.setdefault(cp, set()).add(inferred_kind)

    # Scan ExportSyndicates for Tau / Prime Legends syndicate relic favours
    for syn_key, syn_val in (export_syndicates or {}).items():
        if not isinstance(syn_val, dict):
            continue
        is_tau_syn = any(k in syn_key.lower() for k in ("tau", "perita", "fornax", "legend"))
        for fav in syn_val.get("favours") or []:
            if not isinstance(fav, dict):
                continue
            it = str(fav.get("storeItem") or fav.get("item") or "")
            if "Projection" not in it:
                continue
            cp = _canonical_projection_path(it)
            sk = "tau" if is_tau_syn else "star_chart"
            cost = int(fav.get("standingCost") or 0)
            _add_source_for_proj(
                cp,
                RelicFarmSource(
                    node_code=syn_key,
                    node_name_en=f"{syn_key} ({cost:,} Standing)" if cost else syn_key,
                    node_name_zh=f"集团商店 ({cost:,} 声望)" if cost else "集团商店",
                    planet_en="Tau" if is_tau_syn else "Relay",
                    planet_zh="Tau 星区" if is_tau_syn else "中继站",
                    mission_type_en="Syndicate",
                    mission_type_zh="集团兑换",
                    rotation="",
                    drop_chance=100.0,
                    source_kind=sk,
                    avg_round_min=1.0,
                    expected_min_per_relic=1.0,
                ),
            )

    # 3. Supplement readable Star Chart mission sources from WFCD missionRewards.json
    wfcd_sources_by_name: Dict[str, List[RelicFarmSource]] = {}
    wfcd_kinds_by_name: Dict[str, Set[str]] = {}
    for planet_en, nodes in (wfcd_missions or {}).items():
        if not isinstance(nodes, dict):
            continue
        is_tau_planet = planet_en.lower() in ("perita", "fornax", "tau")
        for node_en, node_data in nodes.items():
            if not isinstance(node_data, dict):
                continue
            mt_en = str(node_data.get("gameMode") or "")
            mt_zh = MISSION_TYPE_ZH.get(mt_en, mt_en)
            is_rj_node, rj_planet_en = classify_railjack_source(
                planet_en=planet_en,
                node_name_en=node_en,
                mission_type_en=mt_en,
                extra_rj_nodes=export_rj_nodes,
            )
            if is_tau_planet:
                sk = "tau"
                eff_planet_en = planet_en
                eff_planet_zh = _PLANET_ZH.get(eff_planet_en, eff_planet_en)
            elif is_rj_node:
                sk = "railjack"
                eff_planet_en = rj_planet_en
                eff_planet_zh = _PLANET_ZH.get(eff_planet_en, eff_planet_en)
            else:
                sk = "star_chart"
                eff_planet_en = planet_en
                eff_planet_zh = _PLANET_ZH.get(eff_planet_en, eff_planet_en)

            if sk == "railjack":
                n_zh = node_en
                p_zh_final = eff_planet_zh
            else:
                n_zh, p_zh_sol = sol_by_en.get(
                    _norm_key(f"{eff_planet_en}:{node_en}"),
                    sol_by_en.get(_norm_key(node_en), (node_en, eff_planet_zh)),
                )
                p_zh_final = p_zh_sol or eff_planet_zh

            rewards = node_data.get("rewards")
            rot_pairs: List[Tuple[str, List[Dict[str, Any]]]] = []
            if isinstance(rewards, dict):
                for rot, rlist in rewards.items():
                    if isinstance(rlist, list):
                        rot_pairs.append((str(rot), rlist))
            elif isinstance(rewards, list):
                rot_pairs.append(("", rewards))

            for rot, rlist in rot_pairs:
                for rew in rlist:
                    if not isinstance(rew, dict):
                        continue
                    iname = str(rew.get("itemName") or "")
                    if not iname.endswith("Relic"):
                        continue
                    ch = float(rew.get("chance") or 0.0)
                    exp_min, avg_min, ctrl_bc = compute_expected_minutes_per_relic(mt_en, rot, ch, cfg)
                    rk = _norm_key(iname)
                    wfcd_kinds_by_name.setdefault(rk, set()).add(sk)
                    wfcd_sources_by_name.setdefault(rk, []).append(
                        RelicFarmSource(
                            node_name_en=node_en,
                            node_name_zh=n_zh,
                            planet_en=eff_planet_en,
                            planet_zh=p_zh_final,
                            mission_type_en=mt_en,
                            mission_type_zh=mt_zh,
                            rotation=rot,
                            drop_chance=round(ch, 2),
                            source_kind=sk,
                            avg_round_min=avg_min,
                            expected_min_per_relic=exp_min,
                            controllable_bc=ctrl_bc,
                        )
                    )

    # 4. Build RelicRecord list from ExportRelics (VPQ_BRONZE = canonical Intact relic)
    records: List[RelicRecord] = []
    seen_slugs: Set[str] = set()
    day1_status = (cfg.get("day1_patches") or {}).get("status_overrides") or {}

    def _enrich_drop(en_name: str, rarity: str, intact_ch: float) -> RelicDrop:
        r_clean = rarity.capitalize()
        if r_clean not in ("Common", "Uncommon", "Rare"):
            if intact_ch <= 5.0:
                r_clean = "Rare"
            elif intact_ch <= 15.0:
                r_clean = "Uncommon"
            else:
                r_clean = "Common"
        rad_ch = REFINEMENT_CHANCES["Radiant"].get(r_clean, intact_ch)
        non_prime_zh, non_prime_icon = localize_relic_drop_name(en_name)
        if non_prime_zh:
            slug_np = re.sub(r"[^a-z0-9]+", "_", en_name.lower()).strip("_")
            p_rec_np = prime_by_en.get(_norm_key(en_name))
            plat_v_np = p_rec_np.get("plat_price") if p_rec_np else None
            plat_f_np = round(float(plat_v_np), 1) if isinstance(plat_v_np, (int, float)) and plat_v_np > 0 else None
            avg7_v_np = p_rec_np.get("avg_7d_price") if p_rec_np else None
            avg7_f_np = round(float(avg7_v_np), 1) if isinstance(avg7_v_np, (int, float)) and avg7_v_np > 0 else plat_f_np
            return RelicDrop(
                item_name_en=en_name,
                item_name_zh=non_prime_zh,
                slug=(p_rec_np["slug"] if p_rec_np and p_rec_np.get("slug") else slug_np),
                rarity=r_clean,
                intact_chance=round(intact_ch, 2),
                radiant_chance=round(rad_ch, 2),
                plat_price=plat_f_np,
                avg_7d_price=avg7_f_np,
                ducats=int(p_rec_np.get("ducats") or 0) if p_rec_np else 0,
                thumb=str(p_rec_np.get("thumb") or "") if p_rec_np else "",
                icon_category=non_prime_icon or infer_item_category_key(en_name=en_name, slug=slug_np),
            )
        p_rec = prime_by_en.get(_norm_key(en_name))
        if p_rec:
            plat_v = p_rec.get("plat_price")
            plat_f = round(float(plat_v), 1) if isinstance(plat_v, (int, float)) and plat_v > 0 else None
            avg7_v = p_rec.get("avg_7d_price")
            avg7_f = round(float(avg7_v), 1) if isinstance(avg7_v, (int, float)) and avg7_v > 0 else plat_f
            return RelicDrop(
                item_name_en=p_rec["en_name"] or en_name,
                item_name_zh=p_rec["zh_name"] or en_name,
                slug=p_rec["slug"],
                rarity=r_clean,
                intact_chance=round(intact_ch, 2),
                radiant_chance=round(rad_ch, 2),
                plat_price=plat_f,
                avg_7d_price=avg7_f,
                ducats=int(p_rec.get("ducats") or 0),
                thumb=str(p_rec.get("thumb") or ""),
                icon_category=infer_item_category_key(en_name=en_name, slug=p_rec["slug"]),
            )
        slug_fb = re.sub(r"[^a-z0-9]+", "_", en_name.lower()).strip("_")
        return RelicDrop(
            item_name_en=en_name,
            item_name_zh=en_name,
            slug=slug_fb,
            rarity=r_clean,
            intact_chance=round(intact_ch, 2),
            radiant_chance=round(rad_ch, 2),
            plat_price=None,
            ducats=0,
            icon_category=infer_item_category_key(en_name=en_name, slug=slug_fb),
        )

    # Merge DE Official PublicExport + browse.wf ExportRelics + WFCD relics.json (union so Day-0 Primes never get dropped!)
    merged_relic_entries: Dict[Tuple[str, str], Tuple[str, Dict[str, Any]]] = {}
    # 1. browse.wf ExportRelics (primary metadata & rewardManifest)
    for unique_name, meta in (export_relics or {}).items():
        if not isinstance(meta, dict) or meta.get("quality") != "VPQ_BRONZE":
            continue
        t = str(meta.get("era") or "").strip()
        c = str(meta.get("category") or "").strip()
        if t and c:
            merged_relic_entries[(t.lower(), c.lower())] = (_canonical_projection_path(unique_name), dict(meta))
    # 2. DE Official PublicExport (Day-0 official uniqueNames for newest Primes & Resurgence relics!)
    for unique_name, meta in (de_public_relics or {}).items():
        if not isinstance(meta, dict):
            continue
        t = str(meta.get("era") or "").strip()
        c = str(meta.get("category") or "").strip()
        if not t or not c:
            continue
        key_tc = (t.lower(), c.lower())
        if key_tc not in merged_relic_entries:
            merged_relic_entries[key_tc] = (_canonical_projection_path(unique_name), dict(meta))
        else:
            # Ensure canonical DE uniqueName is preserved if browse.wf entry lacked it
            prev_u, prev_m = merged_relic_entries[key_tc]
            if not prev_u:
                merged_relic_entries[key_tc] = (_canonical_projection_path(unique_name), prev_m)
    # 3. Any remaining relics present only in WFCD drops relics.json (safety net)
    for (t_low, c_low) in wfcd_drops_map.keys():
        if (t_low, c_low) not in merged_relic_entries:
            t_cap = t_low.capitalize()
            c_up = c_low.upper()
            merged_relic_entries[(t_low, c_low)] = (
                "",
                {"era": t_cap, "category": c_up, "quality": "VPQ_BRONZE"},
            )

    for unique_name, meta in merged_relic_entries.values():
        tier = str(meta.get("era") or "").strip()
        code = str(meta.get("category") or "").strip()
        if not tier or not code:
            continue
        name_en = f"{tier} {code} Relic"
        tier_zh = RELIC_TIER_ZH.get(tier, tier)
        name_zh = f"{tier_zh} {code} 遗物"
        slug = re.sub(r"[^a-z0-9]+", "_", name_en.lower()).strip("_")
        if slug in seen_slugs:
            continue
        seen_slugs.add(slug)

        # Drops: prefer WFCD human-readable rewards, fallback to ExportRewards manifest
        drops: List[RelicDrop] = []
        wf_list = wfcd_drops_map.get((tier.lower(), code.lower()))
        if wf_list:
            for w_rew in wf_list:
                en_n = str(w_rew.get("itemName") or "").strip()
                if not en_n:
                    continue
                ch = float(w_rew.get("chance") or 25.33)
                rar = "Rare" if ch <= 5.0 else ("Uncommon" if ch <= 15.0 else "Common")
                drops.append(_enrich_drop(en_n, rar, ch))
        else:
            rm_path = str(meta.get("rewardManifest") or "")
            rm_pools = (export_rewards or {}).get(rm_path) or []
            if rm_pools and isinstance(rm_pools[0], list):
                for r_ent in rm_pools[0]:
                    if not isinstance(r_ent, dict):
                        continue
                    t_raw = str(r_ent.get("type") or "").rsplit("/", 1)[-1]
                    en_guess = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", t_raw).strip()
                    rar_raw = str(r_ent.get("rarity") or "COMMON").upper()
                    rar = "Rare" if "RARE" in rar_raw else ("Uncommon" if "UNCOMMON" in rar_raw else "Common")
                    ch = REFINEMENT_CHANCES["Intact"].get(rar, 25.33)
                    drops.append(_enrich_drop(en_guess, rar, ch))

        rar_order = {"Rare": 0, "Uncommon": 1, "Common": 2}
        drops.sort(key=lambda d: (rar_order.get(d.rarity, 3), -(d.plat_price or 0.0), d.item_name_en))

        cp = _canonical_projection_path(unique_name)
        rk = _norm_key(name_en)
        kinds = set(proj_kinds.get(cp) or set()) | set(wfcd_kinds_by_name.get(rk) or set())

        # Requiem Eterna is ALWAYS Active (Kuva Flood / Kuva Siphon / Lich Thralls);
        # Requiem I–IV are ALWAYS Active via Iron Wake · Palladino (Riven Sliver exchange)
        is_requiem_eterna = (tier.lower() == "requiem") and (code.upper() in _REQUIEM_ETERNA_CODES)
        is_requiem_i_iv = (tier.lower() == "requiem") and (code.upper() in _REQUIEM_VENDOR_CODES)
        raw_sources = list(wfcd_sources_by_name.get(rk) or []) + list(proj_sources.get(cp) or [])
        if is_requiem_eterna:
            kinds.add("star_chart")
            raw_sources = _build_requiem_eterna_sources() + raw_sources
        elif is_requiem_i_iv:
            kinds.add("star_chart")
            raw_sources = _build_requiem_palladino_sources()

        dedup_sources: Dict[Tuple[str, str, str], RelicFarmSource] = {}
        for s in raw_sources:
            key = (_norm_key(s.planet_en), _norm_key(s.node_name_en), s.rotation)
            prev = dedup_sources.get(key)
            if prev is None or s.expected_min_per_relic < prev.expected_min_per_relic:
                dedup_sources[key] = s
        ranked_sources = sorted(
            dedup_sources.values(),
            key=lambda s: (s.expected_min_per_relic, -s.drop_chance, s.node_name_en),
        )[:20]

        baro_ever = ("baro" in unique_name.lower()) or ("voidtrader" in unique_name.lower())
        # Strict Tau detection: ONLY when actually present in Tau mission/syndicate pools (never force Vanguard!)
        tau_hit = "tau" in kinds
        base_status = classify_relic_status(
            star_chart_hit=("star_chart" in kinds) or is_requiem_eterna or is_requiem_i_iv,
            tau_hit=tau_hit,
            railjack_hit="railjack" in kinds,
            resurgence_hit=False,
            baro_ever=baro_ever,
            baro_live=False,
        )
        # If a relic hits Tau pools and is NOT exclusively a regular Star Chart relic, tag Tau Prime Legends
        if tau_hit and ("star_chart" not in kinds):
            base_status = "tau_legends"
        if slug in day1_status:
            base_status = str(day1_status[slug])

        ev_i_p, ev_r_p, ev_g, ev_i_d, ev_r_d = compute_relic_ev(drops)
        records.append(
            RelicRecord(
                unique_name=cp,
                tier=tier,
                code=code,
                name_en=name_en,
                name_zh=name_zh,
                slug=slug,
                base_status=base_status,
                status=base_status,
                baro_ever=baro_ever,
                drops=drops,
                sources=ranked_sources,
                ev_intact_plat=ev_i_p,
                ev_radiant_plat=ev_r_p,
                ev_gain_per_100_traces=ev_g,
                ev_intact_ducats=ev_i_d,
                ev_radiant_ducats=ev_r_d,
            )
        )

    records.sort(key=lambda r: (r.status_priority(), RELIC_TIER_ORDER.get(r.tier, 99), r.code))
    return records


# ---------------------------------------------------------------------------
# Singleton Repository with Cache & Live WorldState Overlay
# ---------------------------------------------------------------------------

class RelicRepository:
    """Thread-safe singleton managing Relic catalog cache, live WorldState overlays, & reverse lookups."""

    _instance: Optional["RelicRepository"] = None
    _instance_lock = threading.Lock()

    def __init__(
        self,
        cache_path: Optional[Path] = None,
        overrides_path: Optional[Path] = None,
    ) -> None:
        self._lock = threading.RLock()
        self._cache_path = Path(cache_path) if cache_path else (get_data_dir() / RELIC_CACHE_FILENAME)
        self._overrides_path = overrides_path
        self._overrides: Dict[str, Any] = load_relic_overrides(overrides_path)
        self._records: List[RelicRecord] = []
        self._by_slug: Dict[str, RelicRecord] = {}
        self._by_unique: Dict[str, RelicRecord] = {}
        self._by_norm_name: Dict[str, RelicRecord] = {}
        self._part_index: Dict[str, List[Tuple[RelicRecord, RelicDrop]]] = {}
        self._fetched_at: float = 0.0
        self._source_summary: str = ""
        self._loaded_from_disk: bool = False
        self._last_snapshot: Any = None

    @classmethod
    def instance(cls) -> "RelicRepository":
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def _rebuild_indices_locked(self) -> None:
        self._by_slug.clear()
        self._by_unique.clear()
        self._by_norm_name.clear()
        self._part_index.clear()
        for r in self._records:
            self._by_slug[r.slug] = r
            if r.unique_name:
                self._by_unique[_canonical_projection_path(r.unique_name)] = r
            self._by_norm_name[_norm_key(r.name_en)] = r
            self._by_norm_name[_norm_key(r.name_zh)] = r
            self._by_norm_name[_norm_key(f"{r.tier} {r.code}")] = r
            self._by_norm_name[_norm_key(f"{RELIC_TIER_ZH.get(r.tier, r.tier)} {r.code}")] = r
            for d in r.drops:
                keys = _part_lookup_keys(slug=d.slug, name_en=d.item_name_en, name_zh=d.item_name_zh)
                for k in keys:
                    self._part_index.setdefault(k, []).append((r, d))

    def reload(self) -> int:
        """Zero-restart hot reload: clear in-memory Relic indices and reload from disk cache + overrides."""
        with self._lock:
            self._records = []
            self._by_slug.clear()
            self._by_unique.clear()
            self._by_norm_name.clear()
            self._part_index.clear()
            self._fetched_at = 0.0
            self._source_summary = ""
            self._loaded_from_disk = False
            self._overrides = load_relic_overrides(self._overrides_path)
            self.load_cache()
            return len(self._records)

    def load_cache(self) -> bool:
        """Load cached relic catalog from disk if present."""
        with self._lock:
            self._loaded_from_disk = True
            if not self._cache_path.is_file():
                return False
            try:
                raw = json.loads(self._cache_path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    return False
                schema_ver = int(raw.get("schema_version") or 0)
                if schema_ver not in (4, RELIC_CACHE_SCHEMA_VERSION):
                    return False
                recs = [RelicRecord.from_dict(x) for x in (raw.get("relics") or []) if isinstance(x, dict)]
                if not recs:
                    return False
                for rec in recs:
                    for d in rec.drops:
                        zh_np, icon_np = localize_relic_drop_name(d.item_name_en)
                        if zh_np:
                            d.item_name_zh = zh_np
                        if icon_np:
                            d.icon_category = icon_np
                    # Upgrade cached Railjack sources & status in-place (fixes legacy cache entries like Lith C7)
                    rj_hits = 0
                    non_rj_star = 0
                    for s in rec.sources:
                        is_rj, prox_en = classify_railjack_source(
                            planet_en=s.planet_en,
                            node_name_en=s.node_name_en,
                            mission_type_en=s.mission_type_en,
                            node_code=s.node_code,
                        )
                        if is_rj:
                            s.source_kind = "railjack"
                            s.planet_en = prox_en
                            s.planet_zh = _PLANET_ZH.get(prox_en, prox_en)
                            if s.mission_type_en in MISSION_TYPE_ZH:
                                s.mission_type_zh = MISSION_TYPE_ZH[s.mission_type_en]
                            rj_hits += 1
                        elif s.source_kind == "star_chart":
                            non_rj_star += 1
                    if (
                        rec.base_status == "active"
                        and rec.tier.lower() != "requiem"
                        and rj_hits > 0
                        and non_rj_star == 0
                    ):
                        rec.base_status = "railjack"
                        rec.status = "railjack"
                recs.sort(key=lambda r: (r.status_priority(), RELIC_TIER_ORDER.get(r.tier, 99), r.code))
                self._records = recs
                self._fetched_at = float(raw.get("fetched_at") or 0.0)
                self._source_summary = str(raw.get("source_summary") or "")
                self._rebuild_indices_locked()
                if self._last_snapshot is not None:
                    self._apply_worldstate_locked(self._last_snapshot)
                return True
            except Exception:
                return False

    def is_cache_stale(self) -> bool:
        with self._lock:
            if not self._records:
                return True
            return (time.time() - self._fetched_at) >= RELIC_CACHE_MAX_AGE_SEC

    def refresh_from_network(
        self,
        *,
        fetcher: Optional[Callable[[str, int], Any]] = None,
        timeout: int = RELIC_HTTP_TIMEOUT_SEC,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> List[RelicRecord]:
        """Fetch latest Export + WFCD drop tables and rebuild the relic catalog."""
        get_fn = fetcher or _http_get_json
        hit_sources: List[str] = []

        # 1. Primary: DE Official PublicExport + browse.wf/warframe-public-export-plus
        de_public_relics: Dict[str, Dict[str, Any]] = {}
        if fetcher is None:
            if progress_cb:
                progress_cb("Fetching DE Official PublicExport...")
            try:
                de_public_relics = _fetch_de_public_export_relics(timeout=timeout)
                if de_public_relics:
                    hit_sources.append("DE Official")
            except Exception:
                de_public_relics = {}

        if progress_cb:
            progress_cb("Fetching browse.wf ExportRelics & Rewards...")
        export_client = get_public_export_client()
        er_raw = export_client.get_table_safe(EXPORT_RELICS_URL, timeout=timeout, fetcher=fetcher)
        export_relics: Dict[str, Any] = er_raw if isinstance(er_raw, dict) else {}
        if export_relics:
            hit_sources.append("browse.wf")
        ew_raw = export_client.get_table_safe(EXPORT_REWARDS_URL, timeout=timeout, fetcher=fetcher)
        export_rewards: Dict[str, Any] = ew_raw if isinstance(ew_raw, dict) else {}
        erg_raw = export_client.get_table_safe(EXPORT_REGIONS_URL, timeout=timeout, fetcher=fetcher)
        export_regions: Dict[str, Any] = erg_raw if isinstance(erg_raw, dict) else {}
        es_raw = export_client.get_table_safe(EXPORT_SYNDICATES_URL, timeout=timeout, fetcher=fetcher)
        export_syndicates: Dict[str, Any] = es_raw if isinstance(es_raw, dict) else {}

        if progress_cb:
            progress_cb("Fetching WFCD drop tables...")
        wfcd_relics_list: List[Dict[str, Any]] = []
        wfcd_missions_dict: Dict[str, Any] = {}
        try:
            wf_r = get_fn(WFCD_RELICS_URL, timeout)
            if isinstance(wf_r, dict):
                wfcd_relics_list = list(wf_r.get("relics") or [])
                if wfcd_relics_list:
                    hit_sources.append("WFCD")
        except Exception:
            pass
        try:
            wf_m = get_fn(WFCD_MISSION_REWARDS_URL, timeout)
            if isinstance(wf_m, dict):
                wfcd_missions_dict = dict(wf_m.get("missionRewards") or {})
        except Exception:
            pass

        overrides = load_relic_overrides(self._overrides_path)
        records = build_relic_catalog_from_sources(
            export_relics=export_relics,
            export_rewards=export_rewards,
            export_regions=export_regions,
            export_syndicates=export_syndicates,
            wfcd_relics=wfcd_relics_list,
            wfcd_missions=wfcd_missions_dict,
            de_public_relics=de_public_relics,
            overrides=overrides,
        )
        now = time.time()
        src_summary = " + ".join(hit_sources) if hit_sources else "Local Cache"
        with self._lock:
            self._overrides = overrides
            self._records = records
            self._fetched_at = now
            self._source_summary = src_summary
            self._loaded_from_disk = True
            self._rebuild_indices_locked()
            try:
                _atomic_write_json(
                    self._cache_path,
                    {
                        "schema_version": RELIC_CACHE_SCHEMA_VERSION,
                        "fetched_at": now,
                        "source_summary": src_summary,
                        "relics": [r.to_dict() for r in self._records],
                    },
                )
            except Exception:
                pass
            if self._last_snapshot is not None:
                self._apply_worldstate_locked(self._last_snapshot)
            return list(self._records)

    def get_sync_metadata(self) -> Tuple[str, float]:
        """Return `(source_summary, fetched_at_unix)` for display in RelicTabWidget."""
        with self._lock:
            return (self._source_summary or "browse.wf"), float(self._fetched_at or 0.0)

    def set_records_for_testing(self, records: Sequence[RelicRecord]) -> None:
        """Replace in-memory records (used by unit tests)."""
        with self._lock:
            self._records = list(records)
            self._fetched_at = time.time()
            self._loaded_from_disk = True
            self._rebuild_indices_locked()

    def apply_worldstate_overlay(self, snapshot: Any) -> None:
        """Overlay live Varzia Resurgence, Baro Ki'Teer, and active Fissures onto the catalog."""
        with self._lock:
            self._last_snapshot = snapshot
            if not self._loaded_from_disk:
                self.load_cache()
            if not self._records:
                return
            self._apply_worldstate_locked(snapshot)

    def _apply_worldstate_locked(self, snapshot: Any) -> None:
        resurgence_paths: Set[str] = set()
        resurgence_name_keys: Set[str] = set()
        resurgence_expiry_iso = ""
        baro_live_keys: Set[str] = set()
        active_fissures: List[Any] = []

        if snapshot is not None:
            pvt = getattr(snapshot, "prime_vault_trader", None)
            if pvt is not None:
                for p in getattr(pvt, "relic_paths", None) or []:
                    cp_p = _canonical_projection_path(p)
                    resurgence_paths.add(cp_p)
                    resurgence_name_keys.add(_norm_key(p))
                exp_dt = getattr(pvt, "expiry_utc", None) or getattr(pvt, "expiry", None)
                if isinstance(exp_dt, datetime):
                    resurgence_expiry_iso = exp_dt.isoformat()
                elif isinstance(exp_dt, str):
                    resurgence_expiry_iso = exp_dt

            vt = getattr(snapshot, "void_trader", None)
            if vt is not None and (getattr(vt, "is_active", False) or getattr(vt, "active", False)):
                for b_it in getattr(vt, "inventory", None) or []:
                    b_name = str(getattr(b_it, "item", "") or "")
                    b_uid = str(getattr(b_it, "unique_name", "") or "")
                    if b_name:
                        baro_live_keys.add(_norm_key(b_name))
                    if b_uid:
                        baro_live_keys.add(_canonical_projection_path(b_uid))

            active_fissures = list(getattr(snapshot, "fissures", None) or [])

        aya_recs = list(self._overrides.get("aya_farming_recommendations") or [])

        for r in self._records:
            cp = _canonical_projection_path(r.unique_name)
            in_resurgence = bool(
                (cp and cp in resurgence_paths)
                or (_norm_key(r.name_en) in resurgence_name_keys)
                or (_norm_key(f"{r.tier} {r.code}") in resurgence_name_keys)
            )
            in_baro_live = bool(
                (cp and cp in baro_live_keys)
                or (_norm_key(r.name_en) in baro_live_keys)
                or (_norm_key(f"{r.tier} {r.code} Relic") in baro_live_keys)
            )
            r.baro_in_stock = in_baro_live
            r.resurgence_expiry_iso = resurgence_expiry_iso if in_resurgence else ""

            r.status = classify_relic_status(
                star_chart_hit=(r.base_status == "active"),
                tau_hit=(r.base_status == "tau_legends"),
                railjack_hit=(r.base_status == "railjack"),
                resurgence_hit=in_resurgence,
                baro_ever=r.baro_ever or (r.base_status == "baro"),
                baro_live=in_baro_live,
            )

            # Build live_sources with fissure highlights + Varzia / Aya recommendations
            live_src = match_fissures_to_sources(r.sources, active_fissures)
            if in_resurgence:
                varzia_src = RelicFarmSource(
                    node_code="Varzia",
                    node_name_en="Maroo's Bazaar · Varzia (1 Aya)",
                    node_name_zh="玛鲁的市集 · 瓦奇娅（1 阿耶精华兑换）",
                    planet_en="Mars",
                    planet_zh="火星",
                    mission_type_en="Resurgence",
                    mission_type_zh="瓦奇娅兑换",
                    rotation="",
                    drop_chance=100.0,
                    source_kind="resurgence",
                    avg_round_min=0.5,
                    expected_min_per_relic=0.5,
                    note_zh="Prime 重生当期可直接使用 1 阿耶精华兑换",
                    note_en="Exchange directly at Varzia for 1 Aya during Prime Resurgence",
                )
                extra_aya: List[RelicFarmSource] = []
                for ar in aya_recs:
                    if not isinstance(ar, dict):
                        continue
                    ch = float(ar.get("drop_chance") or 20.0)
                    am = float(ar.get("avg_min") or 4.0)
                    em = round(am / (ch / 100.0), 1) if ch > 0 else 999.0
                    extra_aya.append(
                        RelicFarmSource(
                            node_name_en=str(ar.get("node_en") or ""),
                            node_name_zh=str(ar.get("node_zh") or ""),
                            mission_type_en=str(ar.get("mission_en") or "Bounty"),
                            mission_type_zh=str(ar.get("mission_zh") or "阿耶速刷"),
                            drop_chance=ch,
                            source_kind="resurgence",
                            avg_round_min=am,
                            expected_min_per_relic=em,
                            note_zh=str(ar.get("note_zh") or ""),
                            note_en=str(ar.get("note_en") or ""),
                        )
                    )
                live_src = [varzia_src] + extra_aya + live_src
            elif in_baro_live:
                live_src = [
                    RelicFarmSource(
                        node_name_en="Baro Ki'Teer (In Stock Now)",
                        node_name_zh="虚空商人 Baro Ki'Teer（当期正在出售）",
                        planet_en="Relay",
                        planet_zh="中继站",
                        mission_type_en="Baro",
                        mission_type_zh="虚空商人",
                        drop_chance=100.0,
                        source_kind="baro",
                        avg_round_min=0.5,
                        expected_min_per_relic=0.5,
                    )
                ] + live_src
            r.live_sources = live_src

        self._records.sort(key=lambda r: (r.status_priority(), RELIC_TIER_ORDER.get(r.tier, 99), r.code))

    # ------------------------------------------------------------------
    # Query & Reverse Lookup APIs
    # ------------------------------------------------------------------

    def list_relics(self) -> List[RelicRecord]:
        with self._lock:
            if not self._loaded_from_disk:
                self.load_cache()
            return list(self._records)

    def get_relic(self, name_or_slug: str) -> Optional[RelicRecord]:
        q = str(name_or_slug or "").strip()
        if not q:
            return None
        with self._lock:
            if not self._loaded_from_disk:
                self.load_cache()
            if q.lower() in self._by_slug:
                return self._by_slug[q.lower()]
            cp = _canonical_projection_path(q)
            if cp in self._by_unique:
                return self._by_unique[cp]
            nk = _norm_key(q)
            return self._by_norm_name.get(nk)

    def find_relics_for_part(
        self,
        *,
        slug: str = "",
        name_en: str = "",
        name_zh: str = "",
    ) -> List[Tuple[RelicRecord, RelicDrop]]:
        """Reverse lookup: return all `(RelicRecord, RelicDrop)` dropping this Prime part, sorted by availability."""
        keys = _part_lookup_keys(slug=slug, name_en=name_en, name_zh=name_zh)
        if not keys:
            return []
        with self._lock:
            if not self._loaded_from_disk:
                self.load_cache()
            seen: Set[str] = set()
            hits: List[Tuple[RelicRecord, RelicDrop]] = []
            for k in keys:
                for rec, drop in self._part_index.get(k) or []:
                    if rec.slug not in seen:
                        seen.add(rec.slug)
                        hits.append((rec, drop))
            rar_ord = {"Common": 0, "Uncommon": 1, "Rare": 2}
            hits.sort(
                key=lambda pair: (
                    pair[0].status_priority(),
                    rar_ord.get(pair[1].rarity, 3),
                    RELIC_TIER_ORDER.get(pair[0].tier, 99),
                    pair[0].code,
                )
            )
            return hits

    def search_relics(
        self,
        query: str = "",
        *,
        status_filter: str = "all",
        tier_filter: str = "all",
    ) -> List[RelicRecord]:
        """Bi-directional fuzzy search: matches relic name (CN/EN) OR any Prime drop name (CN/EN)."""
        q = str(query or "").strip().lower()
        q_norm = _norm_key(q)
        with self._lock:
            if not self._loaded_from_disk:
                self.load_cache()
            out: List[RelicRecord] = []
            for r in self._records:
                if status_filter != "all" and r.status != status_filter:
                    continue
                if tier_filter != "all" and r.tier.lower() != tier_filter.lower():
                    continue
                if q:
                    matched = (
                        q in r.name_en.lower()
                        or q in r.name_zh.lower()
                        or (q_norm and q_norm in _norm_key(r.name_en))
                        or (q_norm and q_norm in _norm_key(r.name_zh))
                    )
                    if not matched:
                        for d in r.drops:
                            if (
                                q in d.item_name_en.lower()
                                or q in d.item_name_zh.lower()
                                or (q_norm and q_norm in _norm_key(d.item_name_en))
                                or (q_norm and q_norm in _norm_key(d.item_name_zh))
                            ):
                                matched = True
                                break
                    if not matched:
                        continue
                out.append(r)
            return out

    def count_wishlist_missing_hits(
        self,
        relic: RelicRecord,
        missing_part_keys: Set[str],
    ) -> List[RelicDrop]:
        """Return list of drops in `relic` that match any unowned Wishlist Prime part key."""
        if not missing_part_keys:
            return []
        hits: List[RelicDrop] = []
        for d in relic.drops:
            if (
                (d.slug and d.slug.lower() in missing_part_keys)
                or (_norm_key(d.item_name_en) in missing_part_keys)
                or (d.item_name_zh and _norm_key(d.item_name_zh) in missing_part_keys)
            ):
                hits.append(d)
        return hits

    def find_resurgence_relics_for_part(
        self,
        *,
        slug: str = "",
        name_en: str = "",
        name_zh: str = "",
    ) -> List[RelicRecord]:
        """Return currently-active Varzia Resurgence relics that drop the specified Prime part."""
        return [
            rec
            for rec, _drop in self.find_relics_for_part(slug=slug, name_en=name_en, name_zh=name_zh)
            if rec.status == "resurgence"
        ]
