"""Warframe Live Worldstate client & localizer (WarframeStatus API + local cache).

Fetches live PC Worldstate cycles, Void Fissures, Sortie, Archon Hunt, Invasions,
Alerts, Syndicate Missions, Nightwave, Timed Events, Void Trader (Baro Ki'Teer),
Daily Deals (Darvo), Steel Path weekly reward, and Official News.

Design principles:
  - Pure stdlib networking (`urllib.request` + `json`), zero extra dependencies.
  - On-demand only (triggered when user opens the Worldstate tab or clicks Refresh;
    never polls while Control Panel is hidden).
  - Real-time countdowns are computed locally from UTC ISO timestamps (`expiry` / `activation`).
  - Full Simplified Chinese Warframe terminology localization + local disk cache fallback.
"""

from __future__ import annotations

import concurrent.futures
import email.utils
import gzip
import json
import logging
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from src.data_updater import get_data_dir
from src.dummy_proof import format_friendly_network_error
from src.weekly_vendors import (
    CalendarDay,
    CalendarEventItem,
    CalendarInfo,
    CircuitInfo,
    DescendiaFloor,
    DescendiaInfo,
    ValenceShopRotation,
    build_coda_and_tenet_rotations,
    compute_bird3_shard_key,
    compute_next_weekly_reset_utc,
    fetch_wiki_weekly_extras,
    localize_calendar_reward,
    localize_circuit_incarnon,
    localize_descendia_challenge,
    localize_descendia_mission,
    localize_warframe_name,
)

WORLDSTATE_API_BASE = "https://api.warframestat.us/pc"
ORACLE_BOUNTY_CYCLE_URL = "https://oracle.browse.wf/bounty-cycle"
OFFICIAL_WORLDSTATE_URL = "https://api.warframe.com/cdn/worldState.php"
OFFICIAL_WORLDSTATE_SOURCES: Tuple[Tuple[str, str, str], ...] = (
    # (label_zh, label_en, url)
    ("DE 官方直连", "DE Official CDN", "https://api.warframe.com/cdn/worldState.php"),
    ("DE 官方动态源", "DE Dynamic", "https://content.warframe.com/dynamic/worldState.php"),
    ("browse.wf 镜像", "browse.wf", "https://oracle.browse.wf/worldState.min.json"),
)
_logger = logging.getLogger(__name__)
DEFAULT_WORLDSTATE_CACHE_PATH = get_data_dir() / "worldstate_cache.json"
WORLDSTATE_TIMEOUT_SEC = 7
ORACLE_BOUNTY_TIMEOUT_SEC = 6
OFFICIAL_SYNC_TIMEOUT_SEC = 7
SOURCE_COOLDOWN_SEC = 900.0  # 15 minutes circuit-breaker cooldown
UPSTREAM_STALE_TRIGGER_SEC = 180.0
CACHE_STALE_WARN_MINUTES = 15.0


class WorldstateSourceHealth:
    """Thread-safe circuit breaker & health memory for WorldState upstream sources."""

    def __init__(self, cooldown_sec: float = SOURCE_COOLDOWN_SEC) -> None:
        self._lock = threading.RLock()
        self._cooldown_sec = float(cooldown_sec)
        self._records: Dict[str, Dict[str, Any]] = {}

    def reset(self) -> None:
        with self._lock:
            self._records.clear()

    def record_success(self, url: str, *, now: Optional[float] = None) -> None:
        key = str(url or "").strip()
        if not key:
            return
        ts = time.time() if now is None else float(now)
        with self._lock:
            rec = self._records.setdefault(key, {})
            rec["last_ok_ts"] = ts
            rec["last_error"] = ""
            rec["fail_count"] = 0

    def record_failure(self, url: str, error: str = "", *, now: Optional[float] = None) -> None:
        key = str(url or "").strip()
        if not key:
            return
        ts = time.time() if now is None else float(now)
        with self._lock:
            rec = self._records.setdefault(key, {})
            rec["last_fail_ts"] = ts
            rec["last_error"] = str(error or "")[:160]
            rec["fail_count"] = int(rec.get("fail_count") or 0) + 1

    def cooldown_remaining_sec(self, url: str, *, now: Optional[float] = None) -> float:
        key = str(url or "").strip()
        if not key:
            return 0.0
        ts = time.time() if now is None else float(now)
        with self._lock:
            rec = self._records.get(key)
            if not rec:
                return 0.0
            last_fail = float(rec.get("last_fail_ts") or 0.0)
            last_ok = float(rec.get("last_ok_ts") or 0.0)
            if last_fail <= 0.0 or last_ok >= last_fail:
                return 0.0
            rem = self._cooldown_sec - (ts - last_fail)
            return max(0.0, rem)

    def is_cooling_down(self, url: str, *, now: Optional[float] = None) -> bool:
        return self.cooldown_remaining_sec(url, now=now) > 0.0

    def order_candidates(
        self,
        candidates: Sequence[Tuple[str, str, str]],
        *,
        force_probe: bool = False,
        now: Optional[float] = None,
    ) -> List[Tuple[str, str, str]]:
        """Put healthy sources first; cooled-down sources move to the tail unless `force_probe=True`."""
        items = list(candidates)
        if force_probe:
            return items
        healthy: List[Tuple[str, str, str]] = []
        cooling: List[Tuple[str, str, str]] = []
        for item in items:
            url = item[2]
            if self.is_cooling_down(url, now=now):
                cooling.append(item)
            else:
                healthy.append(item)
        return healthy + cooling

    def get_report(
        self,
        *,
        custom_mirror_url: str = "",
        now: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Return display-ready health rows for the Backup Source panel."""
        ts = time.time() if now is None else float(now)
        entries: List[Tuple[str, str, str, str]] = []
        mirror_clean = str(custom_mirror_url or "").strip()
        if mirror_clean.startswith(("http://", "https://")):
            entries.append(("自定义备用源", "Custom Mirror", mirror_clean, "aggregated"))
        entries.append(("WarframeStatus 主源", "WarframeStatus Primary", WORLDSTATE_API_BASE, "aggregated"))
        for l_zh, l_en, url in OFFICIAL_WORLDSTATE_SOURCES:
            entries.append((l_zh, l_en, url, "official"))

        out: List[Dict[str, Any]] = []
        with self._lock:
            for l_zh, l_en, url, pool in entries:
                rem = self.cooldown_remaining_sec(url, now=ts)
                rec = self._records.get(url) or {}
                last_ok = float(rec.get("last_ok_ts") or 0.0)
                if rem > 0.0:
                    state = "cooling"
                elif last_ok > 0.0:
                    state = "healthy"
                else:
                    state = "idle"
                out.append(
                    {
                        "label_zh": l_zh,
                        "label_en": l_en,
                        "url": url,
                        "pool": pool,
                        "state": state,
                        "cooldown_sec": int(round(rem)),
                        "last_error": str(rec.get("last_error") or ""),
                    }
                )
        return out


_SOURCE_HEALTH = WorldstateSourceHealth()


def reset_source_health() -> None:
    """Clear in-memory circuit-breaker state (used by tests & manual reset)."""
    _SOURCE_HEALTH.reset()


def get_source_health_report(custom_mirror_url: str = "") -> List[Dict[str, Any]]:
    """Return current health status of all built-in and custom WorldState sources."""
    return _SOURCE_HEALTH.get_report(custom_mirror_url=custom_mirror_url)

CLASSIC_SIX_SYNDICATES = frozenset(
    {
        "steel meridian",
        "arbiters of hexis",
        "cephalon suda",
        "the perrin sequence",
        "perrin sequence",
        "red veil",
        "new loka",
    }
)

HUB_SYNDICATE_ORDER: Dict[str, int] = {
    "Ostrons": 1,
    "Solaris United": 2,
    "Entrati": 3,
    "The Holdfasts": 4,
    "Cavia": 5,
    "The Hex": 6,
    "TauFornaxSyndicate": 7,
}

# Official DE ExportRegions Tau System node table:
# TauNodeXXX -> (name_zh, name_en, planet_en, default_faction_en)
TAU_NODE_OVERRIDES: Dict[str, Tuple[str, str, str, str]] = {
    # Fornax (熔城, worldState.php Region 26)
    "TauNode102": ("刺杀", "Assassination", "Fornax", "Fornax Drowners"),
    "TauNode104": ("虚空覆涌", "Void Cascade", "Fornax", "Fornax Drowners"),
    "TauNode112": ("作乱", "Mayhem", "Fornax", "Fornax Drowners"),
    "TauNode120": ("黑产", "Racket", "Fornax", "Fornax Drowners"),
    "TauNode122": ("间谍", "Spy", "Fornax", "Fornax Drowners"),
    "TauNode124": ("生存", "Survival", "Fornax", "Fornax Drowners"),
    # Perita (佩里塔, worldState.php Region 27)
    "TauNode151": ("橄榄石", "Olivine", "Perita", "Sentient"),
    "TauNode152": ("卵石", "Ooid", "Perita", "Sentient"),
    "TauNode153": ("石榴石", "Garnet", "Perita", "Sentient"),
    "TauNode154": ("硅石", "Silica", "Perita", "Sentient"),
    "TauNode155": ("珊瑚石", "Coral", "Perita", "Sentient"),
    "TauNode156": ("玄武岩", "Basalt", "Perita", "Sentient"),
}

# Tau nodes whose official `worldState.php` `MissionType` reuses a generic enum (e.g. `MT_DEFENSE`)
# even though the node runs a Tau-specific mission mode in-game.
TAU_NODE_MISSION_TYPE_OVERRIDES: Dict[str, str] = {
    "TauNode155": "Harvest",
    "Coral (Perita)": "Harvest",
}

_TAU_NODE_CODE_RE = re.compile(r"^TauNode(\d+)$", re.IGNORECASE)

_OFFICIAL_TIER_MAP: Dict[str, Tuple[str, int]] = {
    "VoidT1": ("Lith", 1),
    "VoidT2": ("Meso", 2),
    "VoidT3": ("Neo", 3),
    "VoidT4": ("Axi", 4),
    "VoidT5": ("Requiem", 5),
    "VoidT6": ("Omnia", 6),
}

_OFFICIAL_MISSION_TYPE_MAP: Dict[str, str] = {
    "MT_ASSASSINATION": "Assassination",
    "MT_ASSAULT": "Assault",
    "MT_ARTIFACT": "Disruption",
    "MT_ALCHEMY": "Alchemy",
    "MT_ARMAGEDDON": "Void Armageddon",
    "MT_CAPTURE": "Capture",
    "MT_CONVOY_DEFENSE": "Convoy_defense",
    "MT_CORRUPTION": "Void Flood",
    "MT_DEFENSE": "Defense",
    "MT_DEFENSE_MIRROR": "Mirror Defense",
    "MT_ENDLESS_CAPTURE": "Legacyte Harvest",
    "MT_EVACUATION": "Defection",
    "MT_EXCAVATE": "Excavation",
    "MT_EXTERMINATION": "Extermination",
    "MT_HIVE": "Hive",
    "MT_INTEL": "Spy",
    "MT_MAYHEM": "Mayhem",
    "MT_MIRROR_DEFENSE": "Mirror Defense",
    "MT_MOBILE_DEFENSE": "Mobile Defense",
    "MT_PURIFY": "Infested Salvage",
    "MT_RACKET": "Racket",
    "MT_RESCUE": "Rescue",
    "MT_RETRIEVAL": "Hijack",
    "MT_SABOTAGE": "Sabotage",
    "MT_SURVIVAL": "Survival",
    "MT_SURVIVAL_HELLSCRUB": "Hell-Scrub",
    "MT_TERRITORY": "Interception",
    "MT_VOID_ARMAGEDDON": "Void Armageddon",
    "MT_VOID_CASCADE": "Void Cascade",
    "MT_VOID_FLOOD": "Void Flood",
}

_SOL_NODES_CACHE: Optional[Dict[str, Tuple[str, str, str, str]]] = None
_SOL_NODE_TYPES_CACHE: Optional[Dict[str, str]] = None


def _load_sol_nodes() -> Dict[str, Tuple[str, str, str, str]]:
    """Lazy-load official Star Chart & Tau node metadata (`data/sol_nodes.json`)."""
    global _SOL_NODES_CACHE, _SOL_NODE_TYPES_CACHE
    if _SOL_NODES_CACHE is not None:
        return _SOL_NODES_CACHE
    loaded: Dict[str, Tuple[str, str, str, str]] = {}
    loaded_types: Dict[str, str] = {}
    candidates: List[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "data" / "sol_nodes.json")
    candidates.extend(
        [
            get_data_dir() / "sol_nodes.json",
            Path(__file__).resolve().parent.parent / "data" / "sol_nodes.json",
        ]
    )
    for path in candidates:
        try:
            if not path.is_file():
                continue
            raw = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for uid, vals in raw.items():
                    if isinstance(vals, list) and len(vals) >= 4:
                        loaded[str(uid)] = (
                            str(vals[0] or ""),
                            str(vals[1] or ""),
                            str(vals[2] or ""),
                            str(vals[3] or ""),
                        )
                        if len(vals) >= 5 and str(vals[4] or "").strip():
                            loaded_types[str(uid)] = str(vals[4]).strip()
                break
        except Exception:
            continue
    _SOL_NODES_CACHE = loaded
    _SOL_NODE_TYPES_CACHE = loaded_types
    return loaded


def _load_sol_node_mission_types() -> Dict[str, str]:
    """Return mapping of raw `SolNode*`/`ClanNode*` -> canonical English mission type."""
    if _SOL_NODE_TYPES_CACHE is None:
        _load_sol_nodes()
    return _SOL_NODE_TYPES_CACHE or {}


def resolve_official_node(raw_node: str, raw_enemy: str = "") -> Tuple[str, str]:
    """Resolve raw `SolNodeXXX` / `TauNodeXXX` from official `worldState.php` into `(Node (Planet), Faction)`."""
    node = (raw_node or "").strip()
    enemy = (raw_enemy or "").strip()
    if not node:
        return node, enemy
    if node in TAU_NODE_OVERRIDES or _TAU_NODE_CODE_RE.match(node):
        return resolve_tau_node(node, enemy)
    sol_entry = _load_sol_nodes().get(node)
    if sol_entry is not None:
        name_en, _name_zh, planet_en, faction_en = sol_entry
        norm_node = f"{name_en} ({planet_en})" if planet_en else name_en
        if not enemy or enemy.lower() == node.lower():
            enemy = faction_en or enemy
        return norm_node, enemy
    bounty_entry = SOLNODE_BOUNTY_INFO.get(node)
    if bounty_entry is not None:
        _name_zh, name_en, _mtype = bounty_entry
        return name_en, enemy
    return node, enemy


def _map_official_mission_type(raw_mt: str) -> str:
    mt = (raw_mt or "").strip()
    if not mt:
        return ""
    hit = _OFFICIAL_MISSION_TYPE_MAP.get(mt.upper())
    if hit:
        return hit
    cleaned = mt[3:] if mt.upper().startswith("MT_") else mt
    return " ".join(w.capitalize() for w in cleaned.replace("_", " ").split())


def resolve_tau_mission_type(raw_node: str, norm_node: str, mission_type: str) -> str:
    """Override generic DE mission enum for Tau nodes that run a dedicated Tau mode in-game."""
    override = (
        TAU_NODE_MISSION_TYPE_OVERRIDES.get((raw_node or "").strip())
        or TAU_NODE_MISSION_TYPE_OVERRIDES.get((norm_node or "").strip())
    )
    if override:
        return override
    return mission_type


def resolve_tau_node(raw_node: str, raw_enemy: str = "") -> Tuple[str, str]:
    """Normalize raw `TauNodeXXX` fissure/mission codes and fallback enemy until upstream maps them."""
    node = (raw_node or "").strip()
    enemy = (raw_enemy or "").strip()
    if not node:
        return node, enemy
    override = TAU_NODE_OVERRIDES.get(node)
    if override is not None:
        _name_zh, name_en, planet_en, faction_en = override
        norm_node = f"{name_en} ({planet_en})" if planet_en else name_en
        if not enemy or enemy.lower() == node.lower() or _TAU_NODE_CODE_RE.match(enemy):
            enemy = faction_en or "Sentient"
        return norm_node, enemy
    m = _TAU_NODE_CODE_RE.match(node)
    if m is not None:
        num = int(m.group(1))
        # Official worldState.php regions: Region 26 (TauNode100..149) = Fornax (熔城),
        # Region 27 (TauNode150..199) = Perita (佩里塔).
        if 100 <= num < 150:
            planet_en = "Fornax"
        elif 150 <= num < 200:
            planet_en = "Perita"
        else:
            planet_en = "Tau"
        norm_node = f"{node} ({planet_en})"
        if not enemy or enemy.lower() == node.lower() or _TAU_NODE_CODE_RE.match(enemy):
            enemy = "Sentient"
        return norm_node, enemy
    return node, enemy

# Exact SolNode -> (name_zh, name_en, mission_type_en) for Zariman / Sanctum Anatomica / 1999 Hollvania
SOLNODE_BOUNTY_INFO: Dict[str, Tuple[str, str, str]] = {
    # Zariman Ten Zero (羽化之穹 · 坚守者)
    "SolNode230": ("永视弧域", "Everview Arc", "Void Flood"),
    "SolNode231": ("哈拉科防线", "Halako Perimeter", "Extermination"),
    "SolNode232": ("涂沃主厅", "Tuvul Commons", "Void Cascade"),
    "SolNode233": ("奥金工场", "Oro Works", "Void Armageddon"),
    "SolNode235": ("翠径", "The Greenway", "Mobile Defense"),
    # Sanctum Anatomica / Entrati Labs (解剖圣所 · 科维兽)
    "SolNode715": ("埃弗沃", "Effervo", "Assassination"),
    "SolNode716": ("孽杀", "Nex", "Extermination"),
    "SolNode717": ("不灭之地", "Persto", "Survival"),
    "SolNode718": ("异化区", "Cambire", "Alchemy"),
    "SolNode719": ("墓垒", "Munio", "Mirror Defense"),
    "SolNode721": ("卫城区", "Armatus", "Disruption"),
    # 1999 Höllvania (霍瓦尼亚 · 六人组)
    "SolNode850": ("传承种收割", "Legacyte Harvest", "Legacyte Harvest"),
    "SolNode851": ("地狱净化：炽蛇军", "Hell-Scrub: Scaldra", "Hell-Scrub"),
    "SolNode852": ("地狱净化：科腐者", "Hell-Scrub: Techrot", "Hell-Scrub"),
    "SolNode853": ("歼灭：炽蛇军", "Exterminate: Scaldra", "Extermination"),
    "SolNode854": ("歼灭：科腐者", "Exterminate: Techrot", "Extermination"),
    "SolNode855": ("对战：小队 VS 小队", "Faceoff: Squad VS Squad", "Faceoff"),
    "SolNode856": ("刺杀：H-09 坦克", "Assassinate: H-09 Tank", "Assassination"),
    "SolNode857": ("对战：小队独战", "Faceoff: Single Squad", "Faceoff"),
    "SolNode858": ("至日广场", "Solstice Square", "Stage Defense"),
}

PROTOFRAME_ALLY_ZH: Dict[str, str] = {
    "lettie": "Lettie (莱蒂)",
    "quincy": "Quincy (昆西)",
    "amir": "Amir (阿米尔)",
    "arthur": "Arthur (亚瑟)",
    "aoi": "Aoi (葵)",
    "eleanor": "Eleanor (埃莉诺)",
}

ZARIMAN_TIER_SPECS: Tuple[Tuple[str, str, str], ...] = (
    ("50-55", "1/2 虚空翎羽", "1/2 VQ"),
    ("60-65", "2/3 虚空翎羽", "2/3 VQ"),
    ("70-75", "3/5 虚空翎羽", "3/5 VQ"),
    ("90-95", "4/6 虚空翎羽", "4/6 VQ"),
    ("110-115", "5/8 虚空翎羽", "5/8 VQ"),
)
CAVIA_TIER_SPECS: Tuple[Tuple[str, str, str], ...] = (
    ("55-60", "1000/1500 声望", "1000/1500 Rep"),
    ("65-70", "2000/3000 声望", "2000/3000 Rep"),
    ("75-80", "3000/4500 声望", "3000/4500 Rep"),
    ("95-100", "4000/6000 声望", "4000/6000 Rep"),
    ("115-120", "5000/7500 声望", "5000/7500 Rep"),
)
HEX_TIER_SPECS: Tuple[Tuple[str, str, str], ...] = (
    ("65-70", "1000/1500 声望", "1000/1500 Rep"),
    ("75-80", "2000/3000 声望", "2000/3000 Rep"),
    ("85-90", "3000/4500 声望", "3000/4500 Rep"),
    ("95-100", "4000/6000 声望", "4000/6000 Rep"),
    ("105-110", "5000/7500 声望", "5000/7500 Rep"),
    ("115-120", "6000/9000 声望", "6000/9000 Rep"),
    ("125-130", "7500/11250 声望", "7500/11250 Rep"),
)
# Reserved tier specs for Tau Fornax bounties once oracle.browse.wf/bounty-cycle exposes `TauFornaxSyndicate`
TAU_FORNAX_TIER_SPECS: Tuple[Tuple[str, str, str], ...] = ()

# Canonical deterministic phase sequences `(state_raw, duration_sec)` for open-world/planet cycles
CYCLE_PHASES: Dict[str, Tuple[Tuple[str, int], ...]] = {
    "cetus": (("day", 6000), ("night", 3000)),
    "cambion": (("fass", 6000), ("vome", 3000)),
    "vallis": (("warm", 400), ("cold", 1200)),
    "duviri": (("joy", 7200), ("anger", 7200), ("envy", 7200), ("sorrow", 7200), ("fear", 7200)),
    "earth": (("day", 14400), ("night", 14400)),
    "zariman": (("corpus", 9000), ("grineer", 9000)),
}

# Canonical cycle durations (seconds) used as fallback if `activation` is absent
CYCLE_DEFAULT_DURATION_SEC: Dict[Tuple[str, str], int] = {
    ("cetus", "day"): 6000,      # 100 min
    ("cetus", "night"): 3000,    # 50 min
    ("vallis", "warm"): 400,     # 6m 40s
    ("vallis", "cold"): 1200,    # 20 min
    ("cambion", "fass"): 6000,   # 100 min
    ("cambion", "vome"): 3000,   # 50 min
    ("duviri", "*"): 7200,       # 2 hours
    ("zariman", "*"): 9000,      # 2.5 hours
    ("earth", "*"): 14400,       # 4 hours
}

# ---- Authentic Warframe Simplified Chinese terminology tables ----

TIER_ZH: Dict[str, str] = {
    "Lith": "古纪",
    "Meso": "前纪",
    "Neo": "中纪",
    "Axi": "后纪",
    "Requiem": "安魂",
    "Omnia": "全能",
}

TIER_ORDER: Dict[str, int] = {
    "Lith": 1,
    "Meso": 2,
    "Neo": 3,
    "Axi": 4,
    "Requiem": 5,
    "Omnia": 6,
}

MISSION_TYPE_ZH: Dict[str, str] = {
    "Capture": "捕获",
    "Extermination": "歼灭",
    "Exterminate": "歼灭",
    "Defense": "防御",
    "Survival": "生存",
    "Disruption": "中断",
    "Mobile Defense": "移动防御",
    "Spy": "间谍",
    "Sabotage": "破坏",
    "Interception": "拦截",
    "Excavation": "挖掘",
    "Rescue": "营救",
    "Hijack": "劫持",
    "Assassination": "刺杀",
    "Defection": "叛逃",
    "Infested Salvage": "清巢",
    "Hive": "清巢",
    "Hive Sabotage": "清巢破坏",
    "Alchemy": "元素转换",
    "Void Flood": "虚空洪流",
    "Void Cascade": "虚空覆涌",
    "Void Armageddon": "虚空决战",
    "Skirmish": "前哨战",
    "Volatile": "动荡",
    "Orphix": "奥菲斯",
    "Mirror Defense": "镜像防御",
    "Shrine Defense": "祭坛防御",
    "Ascension": "扬升",
    "Orokin Sabotage": "奥罗金破坏",
    "Dark Sector Survival": "暗黑地带生存",
    "Dark Sector Defense": "暗黑地带防御",
    "Dark Sector Disruption": "暗黑地带中断",
    "Dark Sector Excavation": "暗黑地带挖掘",
    "Dark Sector Defection": "暗黑地带叛逃",
    "Extermination (Archwing)": "歼灭（空战）",
    "Interception (Archwing)": "拦截（空战）",
    "Mobile Defense (Archwing)": "移动防御（空战）",
    "Pursuit (Archwing)": "追击（空战）",
    "Rush (Archwing)": "突袭（空战）",
    "Sabotage (Archwing)": "破坏（空战）",
    "Conjunction Survival": "结合生存",
    "Assault": "突袭",
    "Arena": "竞技场",
    "Pursuit": "追击",
    "Rush": "突袭",
    "Free Roam": "自由漫步",
    "Crossfire Exterminate": "多方交战歼灭",
    "Legacyte Harvest": "传承种收割",
    "Hell-Scrub": "生存",
    "Stage Defense": "防御",
    "Faceoff": "对战",
    # Update 45: Tau mission modes
    "Harvest": "采收花粉",
    "Pollen Harvest": "采收花粉",
    "Convoy_defense": "护送车队",
    "Convoy Defense": "护送车队",
    "Convoy": "护送",
    "Racket": "黑产",
    "Mayhem": "作乱",
}

FAST_FISSURE_TYPES = frozenset({"Capture", "Extermination", "Exterminate", "Rescue", "Sabotage"})

PLANET_ZH: Dict[str, str] = {
    "Earth": "地球",
    "Venus": "金星",
    "Mercury": "水星",
    "Mars": "火星",
    "Phobos": "火卫一",
    "Deimos": "火卫二",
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
    "Dark Refractory, Deimos": "深溯池，火卫二",
    "Veil": "面纱比邻星",
    "Saturn Proxima": "土星比邻星",
    "Earth Proxima": "地球比邻星",
    "Venus Proxima": "金星比邻星",
    "Neptune Proxima": "海王星比邻星",
    "Pluto Proxima": "冥王星比邻星",
    "Höllvania": "霍瓦尼亚",
    "Hollvania": "霍瓦尼亚",
    "Sanctum Anatomica": "解剖圣所",
    # Update 45: Tau System
    "Tau": "Tau 星系",
    "Fornax": "熔城",
    "Perita": "佩里塔",
}

CYCLE_STATE_ZH: Dict[str, str] = {
    "day": "白昼",
    "night": "夜晚",
    "warm": "温暖",
    "cold": "寒冷",
    "fass": "Fass（明）",
    "vome": "Vome（暗）",
    "joy": "喜悦",
    "anger": "愤怒",
    "envy": "嫉妒",
    "sorrow": "悲伤",
    "fear": "恐惧",
    "grineer": "Grineer 占领",
    "corpus": "Corpus 占领",
}

MODIFIER_ZH: Dict[str, str] = {
    "Eximus Stronghold": "卓越者大本营",
    "Energy Reduction": "能量上限降低",
    "Augmented Enemy Armor": "敌人护甲强化",
    "Enhanced Enemy Shields": "敌人护盾强化",
    "Enemy Elemental Enhancement: Heat": "敌人元素强化：火焰",
    "Enemy Elemental Enhancement: Cold": "敌人元素强化：冰冻",
    "Enemy Elemental Enhancement: Electricity": "敌人元素强化：电击",
    "Enemy Elemental Enhancement: Toxin": "敌人元素强化：毒素",
    "Enemy Elemental Enhancement: Blast": "敌人元素强化：爆炸",
    "Enemy Elemental Enhancement: Corrosive": "敌人元素强化：腐蚀",
    "Enemy Elemental Enhancement: Gas": "敌人元素强化：毒气",
    "Enemy Elemental Enhancement: Magnetic": "敌人元素强化：磁力",
    "Enemy Elemental Enhancement: Radiation": "敌人元素强化：辐射",
    "Enemy Elemental Enhancement: Viral": "敌人元素强化：病毒",
    "Enemy Elemental Enhancement": "敌人元素强化",
    "Enemy Physical Enhancement: Impact": "敌人物理强化：冲击",
    "Enemy Physical Enhancement: Puncture": "敌人物理强化：穿刺",
    "Enemy Physical Enhancement: Slash": "敌人物理强化：切割",
    "Enemy Physical Enhancement": "敌人物理强化",
    "Radiation Hazard": "辐射灾害",
    "Environmental Hazard: Radiation Pockets": "环境灾害：辐射区域",
    "Environmental Hazard: Electromagnetic Anomalies": "环境灾害：电磁异常",
    "Environmental Hazard: Magnetic Anomalies": "环境灾害：磁力异常",
    "Environmental Hazard: Extreme Cold": "环境灾害：极寒",
    "Environmental Hazard: Cryogenic Leakage": "环境灾害：低温泄漏",
    "Environmental Hazard: Fire": "环境灾害：火焰",
    "Environmental Hazard: Dense Fog": "环境灾害：浓雾",
    "Environmental Hazard: Low Gravity": "环境灾害：低重力",
    "Environmental Effect: Radiation Pockets": "环境影响：辐射区域",
    "Environmental Effect: Electromagnetic Anomalies": "环境影响：电磁异常",
    "Environmental Effect: Extreme Cold": "环境影响：极寒",
    "Environmental Effect: Cryogenic Leakage": "环境影响：低温泄漏",
    "Environmental Effect: Fire": "环境影响：火焰",
    "Environmental Effect: Dense Fog": "环境影响：浓雾",
    "Environmental Effect: Low Gravity": "环境影响：低重力",
    "Electromagnetic Anomalies": "电磁异常",
    "Magnetic Anomalies": "磁力异常",
    "Extreme Cold": "极寒",
    "Cryogenic Leakage": "低温泄漏",
    "Fire": "火焰环境",
    "Dense Fog": "浓雾",
    "Low Gravity": "低重力",
    "Weapon Restriction: Melee Only": "武器限定：仅限近战",
    "Weapon Restriction: Bow Only": "武器限定：仅限弓箭",
    "Weapon Restriction: Sniper Only": "武器限定：仅限狙击枪",
    "Weapon Restriction: Shotgun Only": "武器限定：仅限霰弹枪",
    "Weapon Restriction: Assault Rifle Only": "武器限定：仅限突击步枪",
    "Weapon Restriction: Secondary Only": "武器限定：仅限副武器",
    "Weapon Restriction: Pistol Only": "武器限定：仅限手枪",
}

SYNDICATE_ZH: Dict[str, str] = {
    "Ostrons": "希图斯 · 欧斯特朗",
    "Solaris United": "福尔图娜 · 索拉里斯联盟",
    "Entrati": "火卫二 · 英择谛",
    "The Holdfasts": "羽化之穹 · 坚守者 (扎里曼)",
    "Cavia": "解剖圣所 · 科维兽",
    "The Hex": "1999 霍瓦尼亚 · 六人组",
    "TauFornaxSyndicate": "Tau 熔城 · 集团赏金",
    "Fornax": "Tau 熔城 · 集团赏金",
    "Steel Meridian": "钢铁防线",
    "Arbiters of Hexis": "均衡仲裁者",
    "Cephalon Suda": "苏达中枢",
    "The Perrin Sequence": "佩兰数列",
    "Perrin Sequence": "佩兰数列",
    "Red Veil": "血色面纱",
    "New Loka": "新世间",
    "Vox Solaris": "索拉里斯之声",
    "Ventkids": "通风小子",
    "Necraloid": "殁世械灵",
}

SYNDICATE_EN: Dict[str, str] = {
    "TauFornaxSyndicate": "Tau · Fornax Syndicate",
}

FACTION_ZH: Dict[str, str] = {
    "grineer": "Grineer（克隆尼）",
    "corpus": "Corpus（科普斯）",
    "infested": "Infested（感染者）",
    "infestation": "Infested（感染者）",
    "orokin": "奥罗金（堕落者）",
    "corrupted": "堕落者",
    "crossfire": "多方交战",
    "the murmur": "低语者",
    "murmur": "低语者",
    "sentient": "Sentient（灵煞）",
    "scaldra": "炽蛇军",
    "techrot": "科腐者",
    "narmer": "合一众",
    # Update 45: Tau factions
    "tau": "Tau 派系",
    "fornax drowners": "熔城溺亡者",
    "sump dazannah": "沉渣达扎纳",
    "cleaving glaive": "裂刃达克斯",
}

BOSS_ZH: Dict[str, str] = {
    "archon boreal": "执刑官 · 玻瑞尔",
    "archon amar": "执刑官 · 阿马尔",
    "archon nira": "执刑官 · 妮拉",
    "lephantis": "勒菲斯",
    "phorid": "Phorid（祸源）",
    "councilor vay hek": "Vay Hek 委员",
    "vay hek": "Vay Hek 委员",
    "lieutenant lech kril": "Lech Kril 中尉",
    "lech kril": "Lech Kril 中尉",
    "general sargas ruk": "Sargas Ruk 将军",
    "sargas ruk": "Sargas Ruk 将军",
    "tyl regor": "Tyl Regor",
    "kela de thaym": "Kela De Thaym",
    "captain vor": "Vor 上尉",
    "vor": "Vor 上尉",
    "corrupted vor": "堕落 Vor",
    "alad v": "Alad V",
    "mutalist alad v": "异融 Alad V",
    "ambulas": "Ambulas",
    "hyena pack": "鬣狗群",
    "jackal": "豺狼",
    "raptor": "猛禽",
    "the sergeant": "中士",
    "ropalolyst": "蝠力使",
    "jordas golem": "Jordas 魔像",
    "exploiter orb": "剥削者圆蛛",
    "profit-taker orb": "利润收割者圆蛛",
}

RELAY_NODE_ZH: Dict[str, str] = {
    "larunda relay": "拉伦达中继站",
    "strata relay": "地层中继站",
    "kronia relay": "克罗尼亚中继站",
    "orcus relay": "奥库斯中继站",
    "maroo's bazaar": "Maroo 的市集",
    "orb vallis": "奥布山谷",
    "plains of eidolon": "夜灵平野",
    "cambion drift": "魔胎之境",
}

EVENT_DESC_ZH: Dict[str, str] = {
    "grineer offensive": "Grineer 攻势",
    "grineer invasion generic": "Grineer 进攻",
    "corpus siege": "Corpus 围攻",
    "corpus invasion generic": "Corpus 进攻",
    "infested outbreak": "Infested 爆发",
    "infested invasion generic": "Infested 爆发",
    "phorid manifestation": "Infested 爆发（Phorid 刺杀）",
    "infested invasion phorid": "Infested 爆发（Phorid 刺杀）",
    "phorid": "Infested 爆发（Phorid 刺杀）",
    "gift from the lotus": "Lotus 的馈赠",
    "gift of the lotus": "Lotus 的馈赠",
    "tenno united alert": "Tenno 集结警报",
    "tactical alert": "战术警报",
    "thermia fractures": "热美亚裂缝",
    "seal fractures across the orb vallis": "封闭奥布山谷的热美亚裂缝",
    "seal thermia fractures": "封闭热美亚裂缝",
    "ghoul purge": "尸鬼净化",
    "eliminate the ghoul threat": "清除夜灵平野的尸鬼威胁",
    "eliminating the ghoul threat": "清除夜灵平野的尸鬼威胁",
    "balor fomorian": "巨人战舰威胁",
    "fomorian sabotage": "破坏巨人战舰",
    "destroy the balor fomorian": "摧毁巨人战舰",
    "razorback armada": "利刃豺狼舰队",
    "destroy the razorback armada": "摧毁利刃豺狼舰队",
    "plague star": "瘟疫之星",
    "operation: plague star": "行动代号：瘟疫之星",
    "belly of the beast": "野兽之腹",
    "operation: belly of the beast": "行动代号：野兽之腹",
    "gargoyle's cry": "石像鬼的哭嚎",
    "operation: gargoyle's cry": "行动代号：石像鬼的哭嚎",
    "dog days": "三伏天",
    "star days": "星日活动",
    "nights of naberus": "纳贝流士之夜",
    "tennobaum": "Tenno 圣诞季",
    "jade shadows": "碧玉之影",
    "scarlet spear": "猩红之矛",
    "orphix venom": "奥影之毒",
    "eight claw": "八爪行动",
    "operation: eight claw": "行动代号：八爪行动",
    "help clem": "协助 Clem",
    "weekly ayatan treasure hunt": "每周阿耶檀识宝物狩猎",
    "defend the relay": "保卫中继站",
    "anniversary alert": "周年庆典警报",
    "warframe anniversary": "Warframe 周年庆典",
}

BOUNTY_JOB_ZH: Dict[str, str] = {
    "capture the grineer commander": "捕获 Grineer 指挥官",
    "sabotage the enemy supply lines": "破坏敌方补给线",
    "spy catcher": "抓捕间谍",
    "find the hidden artifact": "寻找隐藏神器",
    "cull the enemy": "清除敌人",
    "weaken the grineer foothold": "削弱 Grineer 据点",
    "search and rescue": "搜索与营救",
    "assassinate the commander": "刺杀指挥官",
    "reclaim the stolen artifact": "夺回被盗神器",
    "capture the new grineer commander": "捕获新任 Grineer 指挥官",
    "anomaly retrieval (endless)": "异象回收（无尽）",
    "anomaly retrieval": "异象回收",
    "salvage": "打捞回收",
    "strip mining (endless)": "露天采矿（无尽）",
    "strip mining": "露天采矿",
    "core samples": "核心样本",
    "for science!": "为了科学！",
    "cleanse the land": "净化大地",
    "brute force": "强行突破",
    "software subterfuge": "软件渗透",
    "hunter-killer": "猎杀者",
    "protect the innocent": "保护无辜",
    "bury them": "埋葬他们",
    "agent down": "特工倒下",
    "operational intelligence": "行动情报",
    "archaeology": "考古挖掘",
    "taxmen": "税务官",
    "proof of life": "生存证明",
    "seemingly random": "看似随机",
    "resource theft": "资源窃取",
    "cold storage": "冷藏库",
    "network collapse": "网络崩溃",
    "dog days": "三伏天",
    "capture the grineer agent": "捕获 Grineer 特工",
    "rise and fall (narmer)": "兴衰沉浮（合一众）",
    "bring them home (narmer)": "带他们回家（合一众）",
    "crush the cult (narmer)": "粉碎邪教（合一众）",
    "master's voice (narmer)": "主宰之声（合一众）",
    "sabotage bounty": "破坏赏金",
    "capture their leader": "捕获敌方首领",
    "reclaim what's ours": "夺回失地",
    "isolation vault chamber a": "隔离库 A 室",
    "isolation vault chamber b": "隔离库 B 室",
    "isolation vault chamber c": "隔离库 C 室",
    "tax the taxmen": "向税务官征税",
    "served cold": "冷酷复仇",
    "dog boards": "悬浮板追击",
    "financial liberation": "财政解放",
    "falling star": "陨落之星",
    "scorched earth": "焦土政策",
    "dirt unit": "脏污小队",
    "seems legit": "看起来挺合法",
    "courier ambush": "伏击信使",
}

DAMAGE_ELEMENT_ZH: Dict[str, str] = {
    "electricity": "电击",
    "electric": "电击",
    "heat": "火焰",
    "fire": "火焰",
    "cold": "冰冻",
    "freeze": "冰冻",
    "ice": "冰冻",
    "toxin": "毒素",
    "poison": "毒素",
    "blast": "爆炸",
    "corrosive": "腐蚀",
    "gas": "毒气",
    "magnetic": "磁力",
    "radiation": "辐射",
    "viral": "病毒",
    "impact": "冲击",
    "puncture": "穿刺",
    "slash": "切割",
    "void": "虚空",
    "tau": "陶",
    "true": "真实",
}

NIGHTWAVE_UNIQUE_ZH: Dict[str, Tuple[str, str]] = {
    "seasonweeklyhardhighground": ("制高点", "在高于敌人的位置上击杀 100 名敌人"),
    "seasonweeklyhardelementarymydear": ("基础元素", "使用指定元素伤害完成本周精英挑战"),
    "seasonweeklyshotgunoffense": ("霰弹攻势", "使用霰弹枪击杀 150 名敌人"),
    "seasonweeklybeastslayer": ("野兽猎手", "完成本周赛季野兽击杀挑战"),
}

NIGHTWAVE_TITLE_ZH: Dict[str, str] = {
    "builder's touch": "工匠之触",
    "antiquarian": "古董收藏家",
    "jailer": "狱卒",
    "season weekly hard high ground": "制高点",
    "high ground": "制高点",
    "season weekly hard elementary my dear": "赛季精英 · 元素精通",
    "season weekly shotgun offense": "赛季每周 · 霰弹攻势",
    "thrill rider": "刺激骑手",
    "topping off the tank": "加满油箱",
    "mission complete": "任务完成",
    "eximus eliminator": "卓越者终结者",
    "eximus executioner": "卓越者处决者",
    "not a warning shot": "绝非警告射击",
    "warning shot": "警告射击",
    "good friend": "挚友相助",
    "survival": "生存大师",
    "elite explorer": "精英探索者",
    "season weekly beast slayer": "赛季每周 · 野兽猎手",
    "archon slayer": "执刑官猎手",
    "sortie specialist": "突击专家",
    "relic opener": "遗物开启者",
    "silent eliminator": "无声终结者",
    "catch of the day": "今日渔获",
    "earth miner": "地球矿工",
    "venus miner": "金星矿工",
    "earth fisher": "地球渔夫",
    "venus fisher": "金星渔夫",
    "gilded": "镀金",
    "polarized": "极化",
    "enhance!": "强化！",
    "saver": "节俭者",
    "kleptomaniac": "顺手牵羊",
    "now boarding": "准备登舰",
    "forward thinking": "高瞻远瞩",
    "ascendant": "飞升者",
    "hold your breath": "屏住呼吸",
    "speedster": "疾速达人",
    "power trip": "能量狂潮",
    "executioner": "处决者",
    "mow them down": "横扫千军",
    "short circuit": "短路",
    "biohazard": "生化危机",
    "cold steel": "冷酷钢铁",
    "arsonist": "纵火犯",
    "accelerator": "加速器",
    "detonator": "爆破手",
    "confiscated": "没收",
    "friendly fire": "友军火力",
    "don't fear the reaper": "无惧死神",
    "vault looter": "宝库掠夺者",
    "bounty hunter": "赏金猎人",
    "sanctuary researcher": "圣殿研究员",
    "night terror": "夜魇",
    "rise of the machine": "机械崛起",
    "profit-taker": "利润收割者",
    "hydrolyst": "水力使猎人",
    "protector": "守护者",
    "explorer": "探索者",
    "supporter": "支援者",
    "saboteur": "破坏专家",
    "assassin": "刺客",
    "rescuer": "营救者",
    "exterminator": "歼灭专家",
    "capture": "捕获专家",
    "infiltrator": "潜行渗透",
    "defense": "防御专家",
    "mobile defense": "移动防御专家",
    "excavator": "挖掘专家",
    "marksman": "神射手",
    "sword dancer": "剑舞者",
    "pistolero": "神枪手",
    "invader": "入侵者",
    "nightmare": "噩梦挑战",
    "conservationist": "生态保育者",
    "animal lover": "动物之友",
    "patron": "慷慨资助",
    "airborne": "凌空一击",
    "reanimator": "复生者",
    "deep impact": "深度冲击",
    "shatter": "粉碎打击",
    "poisoner": "施毒者",
    "spark": "电光火花",
    "meltdown": "熔毁",
    "toxic": "剧毒蔓延",
    "magnetic": "磁力风暴",
    "radiation": "辐射扩散",
    "viral": "病毒侵蚀",
    "air it out": "空降支援",
    "trampoline": "蹦床",
    "agent": "特工",
    "animator": "塑像组装师",
    "attractive": "磁力吸引",
    "communicator": "沟通者",
    "day trader": "日间交易员",
    "deep freeze": "深度冻结",
    "doppelganger": "替身魅影",
    "energizing": "能量充沛",
    "everything old is new again": "推陈出新",
    "expressive": "表情达人",
    "flyer": "空中飞人",
    "force multiplier": "力量倍增",
    "glider": "滑翔者",
    "graffiti": "涂鸦艺术",
    "hacking": "黑客入侵",
    "hand of the king": "王者之手",
    "heavy gunner": "重型炮手",
    "impersonator": "模仿者",
    "into the void": "深入虚空",
    "just visiting": "顺路拜访",
    "no mercy": "毫不留情",
    "pick a side": "选边站队",
    "researcher": "研究员",
    "sharing is caring": "乐于分享",
    "shiny": "闪闪发光",
    "socket": "镶嵌星星",
    "sound sleeper": "沉睡者",
    "the path less traveled": "钢铁之路",
    "walk in the park": "轻松漫步",
    "weak point": "弱点打击",
    "white hat": "白帽黑客",
    "zero gravity": "零重力",
}

NIGHTWAVE_DESC_EXACT_ZH: Dict[str, str] = {
    "claim an item from your foundry": "从铸造厂领取任意 1 件物品",
    "help clem with his weekly mission": "协助 Clem 完成他的每周任务",
    "successfully defend an excavator without allowing it to run out of power": "成功保护一台挖掘机且全程不断电",
    "kill 20 enemies while riding a k-drive, kaithe, velocipod or merulina.": "骑乘 K 式悬浮板、凯骏、迅敏节虫或浪漪珊瑚击杀 20 名敌人",
    "kill 20 enemies while riding a k-drive, kaithe, velocipod or merulina": "骑乘 K 式悬浮板、凯骏、迅敏节虫或浪漪珊瑚击杀 20 名敌人",
    "open one of each era/tier of relic (lith, meso, neo, axi)": "开启古纪、前纪、中纪、后纪遗物各 1 个",
    "suspend 5 or more enemies in the air at once with a heavy slam melee attack": "使用近战重击震地攻击一次性将 5 名及以上敌人浮空",
    "[ph] season weekly hard high ground desc": "在高于敌人的位置上击杀 100 名敌人",
    "[ph] season weekly beast slayer desc": "完成本周赛季野兽击杀挑战",
    "[ph] season weekly hard elementary my dear desc": "使用指定元素伤害完成本周精英挑战",
    "[ph] season weekly shotgun offense desc": "使用霰弹枪击杀 150 名敌人",
    "complete 5 nightmare missions of any type": "完成 5 项任意类型的噩梦任务",
    "complete 5 nightmare missions of any type.": "完成 5 项任意类型的噩梦任务",
    "polarize a weapon, companion, or warframe (not in simulacrum).": "极化任意武器、同伴或战甲（幻影装置内除外）",
    "polarize a weapon, companion, or warframe (not in simulacrum)": "极化任意武器、同伴或战甲（幻影装置内除外）",
    "deploy an air support charge in a mission": "在任务中部署一次空中支援呼叫器",
    "deploy an air support charge in a mission.": "在任务中部署一次空中支援呼叫器",
    "bullet jump 150 times": "进行 150 次旋身飞跃",
    "bullet jump 150 times.": "进行 150 次旋身飞跃",
    "play 1 emote": "使用 1 次表情动作",
    "place 1 glyph while in a mission": "在任务中放置 1 个浮印",
    "deploy a specter": "部署 1 个魅影",
    "donate to the leverian": "向 Leverian 博物馆捐款",
    "visit a featured dojo": "参观精选道场",
    "gild 1 modular item": "镀金 1 件模块化物品",
    "kill or capture an eidolon hydrolyst": "击杀或捕获 1 只夜灵水力使",
    "kill the profit-taker": "击杀利润收割者",
    "complete an archon hunt": "完成 1 次执刑官猎杀",
    "complete a sortie": "完成 1 次每日突击",
}

_ROMAN_SUFFIX_RE = re.compile(r"^(.+?)\s+([IVXLC]+)$")
_WEAPON_EN_TO_ZH_CACHE: Optional[Dict[str, str]] = None


def _get_weapon_en_to_zh() -> Dict[str, str]:
    """Lazy-load official English -> Simplified Chinese weapon names from `data/weapons_riven.json`."""
    global _WEAPON_EN_TO_ZH_CACHE
    if _WEAPON_EN_TO_ZH_CACHE is not None:
        return _WEAPON_EN_TO_ZH_CACHE
    mapping: Dict[str, str] = {}
    try:
        wp_path = get_data_dir() / "weapons_riven.json"
        if wp_path.is_file():
            data = json.loads(wp_path.read_text(encoding="utf-8"))
            weapons = data.get("weapons") if isinstance(data, dict) else None
            if isinstance(weapons, dict):
                for zh_name, meta in weapons.items():
                    if not isinstance(meta, dict):
                        continue
                    en_name = str(meta.get("en_name") or "").strip()
                    zh_clean = str(zh_name or "").strip()
                    if en_name and zh_clean:
                        mapping[en_name.lower()] = zh_clean
    except Exception:
        pass
    _WEAPON_EN_TO_ZH_CACHE = mapping
    return mapping


_WM_ITEM_EN_TO_ZH_CACHE: Optional[Dict[str, str]] = None
_BARO_CATALOG_CACHE: Optional[Dict[str, Any]] = None
_CODEX_ITEM_EN_TO_ZH_CACHE: Optional[Dict[str, str]] = None

BARO_CATEGORY_ORDER: Tuple[str, ...] = ("mod", "weapon", "utility", "cosmetic")
BARO_CATEGORY_LABELS: Dict[str, Tuple[str, str]] = {
    "mod": ("MOD", "Mods"),
    "weapon": ("武器", "Weapons"),
    "utility": ("遗物与功能道具", "Relics & Utility"),
    "cosmetic": ("外观与装饰", "Cosmetics & Decorations"),
}

_BARO_RELIC_RE = re.compile(
    r"^(Lith|Meso|Neo|Axi|Requiem)\s+([A-Z0-9]+)\s+Relic(?:\s*\((Intact|Exceptional|Flawless|Radiant)\))?$",
    re.IGNORECASE,
)
_BARO_FACTION_PRIMED_RE = re.compile(
    r"^primed\s+(bane|cleanse|expel|smite)\s+of\s+",
    re.IGNORECASE,
)
_BARO_COSMETIC_KEYWORDS = (
    "syandana",
    "armor",
    "armour",
    "shoulder",
    "chest plate",
    "leg plate",
    "knee plate",
    "skin",
    "arrows",
    "colors",
    "palette",
    "ephemera",
    "noggle",
    "statue",
    "plushy",
    "floof",
    "glyph",
    "badge",
    "emblem",
    "sigil",
    "prex",
    "ornament",
    "display",
    "deco",
    "pedestal",
    "liset",
    "song",
    "music",
    "scene",
    "captura",
    "gene-masking",
    "masking kit",
    "diadem",
    "earpiece",
    "crewsuit",
    "leggings",
    "sleeves",
    "cuirass",
    "hood",
    "sugatra",
    "elixis",
    "solstice",
    "immortal",
    "sekhara",
    "presence",
    "kavat",
    "kubrow",
    "sentinel",
    "mask",
    "tail",
    "wings",
)
_BARO_UTILITY_KEYWORDS = (
    "relic",
    "sands of inaros",
    "baro treasure box",
    "void surplus",
    "booster",
    "beacon",
    "catalyst",
    "reactor",
    "forma",
    "adapter",
    "blueprint",
)
_BARO_WEAPON_TOKENS = ("prisma ", " vandal", " wraith", "mara ", " prime")


def _resolve_static_data_file(filename: str) -> Optional[Path]:
    candidates: List[Path] = [get_data_dir() / filename]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "data" / filename)
    candidates.append(Path(__file__).resolve().parent.parent / "data" / filename)
    for p in candidates:
        if p.is_file():
            return p
    return None


def _get_wm_item_en_to_zh() -> Dict[str, str]:
    """Lazy-load EN -> ZH item names from `data/wm_items_dict.json`."""
    global _WM_ITEM_EN_TO_ZH_CACHE
    if _WM_ITEM_EN_TO_ZH_CACHE is not None:
        return _WM_ITEM_EN_TO_ZH_CACHE
    mapping: Dict[str, str] = {}
    try:
        p = _resolve_static_data_file("wm_items_dict.json")
        if p is not None:
            data = json.loads(p.read_text(encoding="utf-8"))
            rows = data.get("items") if isinstance(data, dict) else None
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, list) and len(row) >= 4:
                        en_n = str(row[2] or "").strip()
                        zh_n = str(row[3] or "").strip()
                        if en_n and zh_n:
                            mapping[en_n.lower()] = zh_n
    except Exception:
        pass
    _WM_ITEM_EN_TO_ZH_CACHE = mapping
    return mapping


def reload_baro_catalog() -> None:
    """Clear in-memory Baro catalog cache so hot-updated `data/baro_catalog.json` takes effect immediately."""
    global _BARO_CATALOG_CACHE
    _BARO_CATALOG_CACHE = None


def _get_baro_catalog() -> Dict[str, Any]:
    """Lazy-load static Baro Ki'Teer localization & recommendation catalog (`data/baro_catalog.json`)."""
    global _BARO_CATALOG_CACHE
    if _BARO_CATALOG_CACHE is not None:
        return _BARO_CATALOG_CACHE
    loaded: Dict[str, Any] = {}
    try:
        p = _resolve_static_data_file("baro_catalog.json")
        if p is not None:
            raw = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                loaded = raw
    except Exception:
        pass
    _BARO_CATALOG_CACHE = loaded
    return loaded


def _get_codex_item_en_to_zh() -> Dict[str, str]:
    """Lazy-load official ZH names from Codex repositories (`ModDropRepository` + `GearDropRepository`)."""
    global _CODEX_ITEM_EN_TO_ZH_CACHE
    if _CODEX_ITEM_EN_TO_ZH_CACHE is not None:
        return _CODEX_ITEM_EN_TO_ZH_CACHE
    mapping: Dict[str, str] = {}
    try:
        from src.mod_drop_data import ModDropRepository

        mrepo = ModDropRepository.instance()
        if not mrepo.list_mods():
            mrepo.load_cache()
        for rec in mrepo.list_mods():
            en = (rec.name_en or "").strip().lower()
            zh = (rec.name_zh or "").strip()
            if en and zh:
                mapping.setdefault(en, zh)
    except Exception:
        pass
    try:
        from src.gear_drop_data import GearDropRepository

        grepo = GearDropRepository.instance()
        if not grepo.list_gear():
            grepo.load_cache()
        for rec in grepo.list_gear():
            en = (rec.name_en or "").strip().lower()
            zh = (rec.name_zh or "").strip()
            if en and zh:
                mapping.setdefault(en, zh)
    except Exception:
        pass
    _CODEX_ITEM_EN_TO_ZH_CACHE = mapping
    return mapping


def localize_baro_item_name(raw: str, lang: str = "zh_CN") -> str:
    """Resolve official ZH (or cleaned EN) display name for a Baro Ki'Teer inventory item."""
    txt = (raw or "").strip()
    if not txt:
        return txt
    low = txt.lower()
    cat = _get_baro_catalog()
    en_ov = cat.get("en_overrides")
    canonical_en = str(en_ov[low]).strip() if (isinstance(en_ov, dict) and low in en_ov) else txt
    if lang not in ("zh_CN", "zh_TW"):
        return canonical_en

    # 1. Prioritize Codex official ZH names (Mods & Gear/Weapons) for 100% consistency with 资料图鉴
    codex_map = _get_codex_item_en_to_zh()
    for probe in (canonical_en.lower(), low):
        codex_hit = codex_map.get(probe)
        if codex_hit:
            return codex_hit

    # 2. Static Baro catalog ZH overrides (cosmetics, decorations, beacons, etc.)
    zh_ov = cat.get("zh_overrides")
    if isinstance(zh_ov, dict) and low in zh_ov:
        return str(zh_ov[low])

    # 3. Relics such as "Neo O1 Relic (Intact)" -> "中纪 O1 遗物"
    m_rel = _BARO_RELIC_RE.match(txt)
    if m_rel:
        era_en = m_rel.group(1).capitalize()
        code = m_rel.group(2).upper()
        era_zh = TIER_ZH.get(era_en, era_en)
        return f"{era_zh} {code} 遗物"

    # 4. Fallback to local Warframe.market official ZH dictionary
    wm_hit = _get_wm_item_en_to_zh().get(canonical_en.lower()) or _get_wm_item_en_to_zh().get(low)
    if wm_hit:
        return wm_hit.replace("·", " ")

    return localize_item_name(canonical_en, lang)


def classify_baro_item(raw_en: str, zh_name: str = "") -> str:
    """Classify a Baro Ki'Teer item into one of: `mod`, `weapon`, `utility`, `cosmetic`."""
    low = (raw_en or "").strip().lower()
    if not low:
        return "cosmetic"
    cat = _get_baro_catalog()
    cat_ov = cat.get("category_overrides")
    if isinstance(cat_ov, dict) and low in cat_ov:
        val = str(cat_ov[low])
        if val in BARO_CATEGORY_LABELS:
            return val

    # 1. Explicit cosmetics first (prevents e.g. "Prisma Arrows" / "Elixis Tiberon" from matching weapon)
    if any(kw in low for kw in _BARO_COSMETIC_KEYWORDS):
        return "cosmetic"

    # 2. Relics & utility consumables
    if _BARO_RELIC_RE.match(raw_en or "") or any(kw in low for kw in _BARO_UTILITY_KEYWORDS):
        return "utility"

    # 3. Primed Mods
    if low.startswith("primed "):
        return "mod"

    # 4. Known weapons from weapons_riven.json or weapon variant patterns
    if low in _get_weapon_en_to_zh():
        return "weapon"
    if any(tok in low for tok in _BARO_WEAPON_TOKENS):
        return "weapon"

    # 5. Remaining tradable items in WM dict that are not cosmetics/weapons/relics are Baro Mods/Stances
    if low in _get_wm_item_en_to_zh():
        return "mod"

    return "cosmetic"


def get_baro_recommendation(raw_en: str, lang: str = "zh_CN") -> Optional[Tuple[str, str, str]]:
    """Return `(tier, badge_label, tooltip_reason)` for a Baro item, or `None` if unbadged.

    Tiers: `must_buy` (必买) | `recommended` (推荐) | `avoid` (避坑).
    """
    low = (raw_en or "").strip().lower()
    if not low:
        return None
    is_zh = lang in ("zh_CN", "zh_TW")
    cat = _get_baro_catalog()
    recs = cat.get("recommendations")
    entry: Optional[Dict[str, Any]] = None
    if isinstance(recs, dict):
        hit = recs.get(low)
        if isinstance(hit, dict):
            entry = hit
    if entry is None and _BARO_FACTION_PRIMED_RE.match(low):
        entry = {
            "tier": "recommended",
            "reason_zh": "派系歧视 Prime 卡，独立乘区增伤，高波/后期配装强力推荐",
            "reason_en": "Multiplicative Primed Faction mod; strong for endgame & Steel Path builds.",
        }
    if entry is None:
        return None

    tier = str(entry.get("tier") or "").strip()
    if tier == "must_buy":
        label = "必买" if is_zh else "Must Buy"
    elif tier == "recommended":
        label = "推荐" if is_zh else "Rec"
    elif tier == "avoid":
        label = "避坑" if is_zh else "Skip"
    else:
        return None
    reason = str(entry.get("reason_zh" if is_zh else "reason_en") or "").strip()
    return (tier, label, reason)


def baro_item_stable_id(raw_en: str, unique_name: str = "") -> str:
    """Return a stable, translation-independent identifier for a Baro Ki'Teer item.

    Prefers the official DE `uniqueName` path when available; falls back to
    whitespace-normalized lowercase English name. Never uses localized ZH names.
    """
    un = str(unique_name or "").strip()
    if un:
        return un
    return re.sub(r"\s+", " ", str(raw_en or "").strip()).lower()


def group_and_sort_baro_inventory(
    inventory: Sequence[Any],
    *,
    query: str = "",
    lang: str = "zh_CN",
) -> List[Tuple[str, List[Dict[str, Any]]]]:
    """Filter, classify, and sort Baro inventory into ordered non-empty category groups.

    Sorting inside each group: recommendation priority (`must_buy` > `recommended` > unbadged > `avoid`),
    then Ducats descending, then Credits descending.
    """
    q = (query or "").strip().lower()
    tier_rank = {"must_buy": 0, "recommended": 1, "": 2, "avoid": 3}
    buckets: Dict[str, List[Dict[str, Any]]] = {k: [] for k in BARO_CATEGORY_ORDER}

    for it in inventory:
        raw_en = str(getattr(it, "item", "") or "").strip()
        if not raw_en:
            continue
        unique_name = str(getattr(it, "unique_name", "") or "").strip()
        item_id = baro_item_stable_id(raw_en, unique_name)
        norm_en = baro_item_stable_id(raw_en, "")
        ducats = int(getattr(it, "ducats", 0) or 0)
        credits = int(getattr(it, "credits", 0) or 0)
        zh_name = localize_baro_item_name(raw_en, "zh_CN")
        en_clean = localize_baro_item_name(raw_en, "en_US")
        display_name = zh_name if lang in ("zh_CN", "zh_TW") else en_clean

        if q:
            hay = f"{raw_en} {en_clean} {zh_name}".lower()
            if q not in hay:
                continue

        cat_key = classify_baro_item(raw_en, zh_name)
        rec = get_baro_recommendation(raw_en, lang)
        rec_tier = rec[0] if rec else ""
        buckets[cat_key].append(
            {
                "raw_en": raw_en,
                "unique_name": unique_name,
                "item_id": item_id,
                "norm_en": norm_en,
                "en_clean": en_clean,
                "zh_name": zh_name,
                "display_name": display_name,
                "ducats": ducats,
                "credits": credits,
                "category": cat_key,
                "rec_tier": rec_tier,
                "rec_label": rec[1] if rec else "",
                "rec_reason": rec[2] if rec else "",
                "_sort_key": (tier_rank.get(rec_tier, 2), -ducats, -credits, display_name.lower()),
            }
        )

    out: List[Tuple[str, List[Dict[str, Any]]]] = []
    for cat_key in BARO_CATEGORY_ORDER:
        rows = buckets[cat_key]
        if not rows:
            continue
        rows.sort(key=lambda r: r["_sort_key"])
        out.append((cat_key, rows))
    return out

ARCHON_SHARD_ZH: Dict[str, str] = {
    "boreal": "蔚蓝执刑官源力石（蓝）",
    "amar": "赤红执刑官源力石（红）",
    "nira": "琥珀执刑官源力石（黄）",
}

HIGH_VALUE_REWARD_KEYWORDS = (
    "forma",
    "catalyst",
    "reactor",
    "exilus",
    "umbra",
    "riven",
    "orokin",
    "adapter",
    "wraith",
    "vandal",
    "催化剂",
    "反应堆",
    "福马",
    "裂罅",
)

# High-frequency Warframe item / reward / Primed Mod / Incarnon Chinese translations
ITEM_EXACT_ZH: Dict[str, str] = {
    "orokin catalyst blueprint": "奥罗金催化剂蓝图",
    "orokin catalyst": "奥罗金催化剂",
    "orokin reactor blueprint": "奥罗金反应堆蓝图",
    "orokin reactor": "奥罗金反应堆",
    "umbra forma blueprint": "暗影福马蓝图",
    "umbra forma": "暗影福马",
    "aura forma blueprint": "光环福马蓝图",
    "stance forma blueprint": "架式福马蓝图",
    "forma blueprint": "福马蓝图",
    "forma": "福马",
    "exilus adapter": "战甲特殊功能器",
    "exilus adapter blueprint": "战甲特殊功能器蓝图",
    "exilus warframe adapter": "战甲特殊功能槽连接器",
    "exilus warframe adapter blueprint": "战甲特殊功能槽连接器蓝图",
    "exilus weapon adapter": "武器特殊功能槽连接器",
    "exilus weapon adapter blueprint": "武器特殊功能槽连接器蓝图",
    # Thermia Fractures (Buried Debts) Event Rewards
    "buried debts emblem": "雪藏的恩怨徽章",
    "amalgam shotgun spazz": "并合 霰弹枪弹幕",
    "amalgam serration": "并合 膛线",
    "amalgam barrel diffusion": "并合 弹头扩散",
    "amalgam organ shatter": "并合 肢解",
    "buried debts sigil": "雪藏的恩怨纹章",
    "omni forma blueprint": "全能福马蓝图",
    "omni forma": "全能福马",
    "archon shard": "执刑官源力石",
    "vosfor": "荧尘",
    "vosfor cache": "荧尘储藏箱",
    "ignia": "炽燃核",
    "maphica": "玛菲卡",
    "steel essence": "钢铁精华",
    "credits cache": "星币箱",
    "riven mod": "裂罅 Mod",
    "veiled riven cipher": "裂罅破解器",
    "riven cipher": "裂罅破解器",
    "arcane strike": "赋能·打击",
    "arcane acceleration": "赋能·加速",
    "arcane tempo": "赋能·节奏",
    "arcane circumvent": "赋能·规避",
    "arcane expertise": "赋能·专精",
    "melee careen": "近战·倾侧",
    "arcane avenger": "赋能·复仇者",
    "arcane rage": "赋能·狂怒",
    "arcane energize": "赋能·充沛",
    "arcane eruption": "赋能·爆发",
    "arcane ice": "赋能·冰冷",
    "primary bulwark": "主要·壁垒",
    "primary overcharge": "主要·过载",
    "secondary irradiate": "次要·辐射",
    "fieldron": "电磁力场装置",
    "detonite injector": "爆燃喷射器",
    "mutagen mass": "突变原聚合物",
    "mutalist alad v nav coordinate": "异融 Alad V 导航坐标",
    "orokin cell": "奥罗金电池",
    "nitain extract": "泥炭萃取物",
    "relic pack": "遗物组合包",
    "kuva": "赤毒",
    "endo": "内融核心",
    "credits": "星币",
    "shotgun riven mod": "霰弹枪裂罅 Mod",
    "rifle riven mod": "步枪裂罅 Mod",
    "pistol riven mod": "手枪裂罅 Mod",
    "melee riven mod": "近战裂罅 Mod",
    "kitgun riven mod": "组合枪裂罅 Mod",
    "zaw riven mod": "Zaw 裂罅 Mod",
    # Popular Baro Ki'Teer Primed Mods
    "primed continuity": "持久力 Prime",
    "primed flow": "川流不息 Prime",
    "primed pressure point": "压迫点 Prime",
    "primed reach": "剑风 Prime",
    "primed target cracker": "弱点专精 Prime",
    "primed pistol gambit": "手枪精通 Prime",
    "primed point blank": "抵近射击 Prime",
    "primed ravage": "破灭 Prime",
    "primed fever strike": "热病打击 Prime",
    "primed heated charge": "火焰装填 Prime",
    "primed cryo rounds": "低温弹头 Prime",
    "primed chilling grasp": "急冻控场 Prime",
    "primed convulsion": "痉挛 Prime",
    "primed firestorm": "烈焰风暴 Prime",
    "primed fulmination": "雷火 Prime",
    "primed sure footed": "顶天立地 Prime",
    "primed animal instinct": "动物本能 Prime",
    "primed regen": "重生 Prime",
    "primed fast hands": "快速装填 Prime",
    "primed quickdraw": "持续火力 Prime",
    "primed tactical pump": "战术上膛 Prime",
    "primed charged shell": "充电弹头 Prime",
    "primed ammo stock": "弹药储备 Prime",
    "primed slip magazine": "串联弹匣 Prime",
    "primed heavy trauma": "重创 Prime",
    "primed morphic transformer": "非晶变压器 Prime",
    "primed rubedo-lined barrel": "红晶枪管 Prime",
    "primed bane of grineer": "灭亡 Grineer Prime",
    "primed bane of corpus": "灭亡 Corpus Prime",
    "primed bane of infested": "灭亡 Infested Prime",
    "primed bane of corrupted": "灭亡堕落者 Prime",
    "primed smite grineer": "毁灭 Grineer Prime",
    "primed smite corpus": "毁灭 Corpus Prime",
    "primed smite infested": "毁灭 Infested Prime",
    "primed smite corrupted": "毁灭堕落者 Prime",
    "primed expel grineer": "驱逐 Grineer Prime",
    "primed expel corpus": "驱逐 Corpus Prime",
    "primed expel infested": "驱逐 Infested Prime",
    "primed expel corrupted": "驱逐堕落者 Prime",
    "primed cleanse grineer": "净化 Grineer Prime",
    "primed cleanse corpus": "净化 Corpus Prime",
    "primed cleanse infested": "净化 Infested Prime",
    "primed cleanse corrupted": "净化堕落者 Prime",
    "jolt": "电流震击",
    "voltaic strike": "伏打电能",
    "high voltage": "高压电流",
    "shell shock": "电冲弹药",
    "sands of inaros blueprint": "Inaros 之沙蓝图",
    # Popular Steel Path Circuit Incarnon weapons
    "torid": "托里德",
    "burston": "伯斯顿",
    "latron": "拉特昂",
    "strun": "斯特朗",
    "boar": "野猪",
    "lex": "雷克斯",
    "furis": "盗贼",
    "dual toxocyst": "双子毒囊",
    "ceramic dagger": "陶瓷匕首",
    "hate": "憎恨",
    "dread": "恐惧",
    "despair": "绝望",
    "miter": "米特尔",
    "soma": "月神",
    "boltor": "螺钉步枪",
    "braton": "布莱顿",
    "paris": "帕里斯",
    "kunai": "苦无",
    "skana": "空刃",
    "lato": "拉托",
    "magistar": "执法者",
    "nami solo": "海波单剑",
    "okina": "翁",
    "cestra": "锡斯特",
    "dera": "德拉",
    "sybaris": "席芭莉丝",
    "sicarus": "暗杀者",
    "gorgon": "蛇发女妖",
    "angstrum": "安格斯壮",
    "atomos": "原子矿融炮",
    "zylok": "宰洛克",
    "vasto": "瓦斯托",
    "bronco": "野马",
    "ack & brunt": "认知&冲击",
    "sibear": "西伯利亚冰锤",
    "anku": "安库",
    "bo": "玻之杖",
    "furax": "弗拉克斯",
    "dual ichor": "恶脓双斧",
    "gammacor": "咖玛腕甲枪",
    "opticor vandal": "奥堤克光子枪 破坏者",
    "ignis wraith": "伊格尼斯 亡魂",
    "prisma skana": "棱晶 空刃",
    "prisma grakata": "棱晶 葛拉卡达",
    "prisma gorgon": "棱晶 蛇发女妖",
    "prisma angstrum": "棱晶 安格斯壮",
    "prisma ohma": "棱晶 欧玛",
    "mara detron": "玛拉 德特昂",
    # Invasion / Wraith / Vandal base weapons
    "snipetron": "狙击特昂",
    "karak": "卡拉克",
    "sheev": "希芙",
    "machete": "马谢特砍刀",
    "twin vipers": "双子蝰蛇",
    "viper": "蝰蛇",
    "vulkar": "火神",
    "supra": "苏普拉",
    "glaxion": "冷冻光束步枪",
    "spectra": "光谱切割器",
    "quanta": "量子切割器",
    "prova": "普罗沃",
    "imperator": "凯旋将军",
    "penta": "潘塔",
    "lanka": "兰卡",
    "ferrox": "铁磁式激光步枪",
    "lenz": "楞次弓",
    "hek": "海克",
    "sobek": "鳄神",
    "grakata": "葛拉卡达",
    "twin grakatas": "双子葛拉卡达",
    "dual cestra": "双持锡斯特",
    "ignis": "伊格尼斯",
    "opticor": "奥堤克光子枪",
}

# Ordered longest-first so multi-word suffixes match before single-word suffixes
ITEM_PART_SUFFIX_ZH: Tuple[Tuple[str, str], ...] = (
    (" upper limb", "上弓臂"),
    (" lower limb", "下弓臂"),
    (" blueprint", "蓝图"),
    (" neuroptics", "头部神经光元"),
    (" subcortex", "副皮层"),
    (" heatsink", "散热器"),
    (" receiver", "枪机"),
    (" gauntlet", "拳套"),
    (" ornament", "饰物"),
    (" carapace", "甲壳"),
    (" cerebrum", "脑池"),
    (" chassis", "机体"),
    (" systems", "系统"),
    (" harness", "外甲"),
    (" barrel", "枪管"),
    (" handle", "握柄"),
    (" blades", "刀刃"),
    (" string", "弓弦"),
    (" motors", "引擎"),
    (" stock", "枪托"),
    (" blade", "刀刃"),
    (" guard", "护手"),
    (" pouch", "镖袋"),
    (" stars", "飞镖"),
    (" wings", "机翼"),
    (" hilt", "握柄"),
    (" link", "连接件"),
    (" grip", "握把"),
    (" head", "锤头"),
    (" limb", "弓臂"),
    (" boot", "战靴"),
    (" disc", "圆盘"),
)

_COUNT_PREFIX_RE = re.compile(r"^(\d[\d,]*\s*x?\s+)(.+)$", re.IGNORECASE)
_PLUS_SPLIT_RE = re.compile(r"\s+\+\s+")
_NODE_PLANET_RE = re.compile(r"^(.+?)\s*\(([^)]+)\)\s*$")


def parse_iso_utc(raw: Any) -> Optional[datetime]:
    """Parse ISO-8601 UTC string into timezone-aware `datetime`."""
    if not raw:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def format_countdown(
    target: Optional[datetime],
    *,
    now: Optional[datetime] = None,
    lang: str = "zh_CN",
) -> str:
    """Format remaining time from `now` to `target` as a compact human-readable string."""
    if target is None:
        return "-"
    ref = now or datetime.now(tz=timezone.utc)
    delta_sec = int(round((target - ref).total_seconds()))
    is_zh = lang in ("zh_CN", "zh_TW")
    if delta_sec <= 0:
        return "已结束" if is_zh else "Expired"
    days, rem = divmod(delta_sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    if is_zh:
        if days > 0:
            return f"{days}天 {hours}时 {mins}分"
        if hours > 0:
            return f"{hours}时 {mins}分 {secs:02d}秒"
        return f"{mins}分 {secs:02d}秒"
    if days > 0:
        return f"{days}d {hours}h {mins}m"
    if hours > 0:
        return f"{hours}h {mins}m {secs:02d}s"
    return f"{mins}m {secs:02d}s"


def localize_mission_type(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt:
        return txt
    spaced = txt.replace("_", " ").strip()
    if lang not in ("zh_CN", "zh_TW"):
        if "_" in txt:
            return " ".join(w.capitalize() for w in spaced.split())
        return txt
    hit = MISSION_TYPE_ZH.get(txt) or MISSION_TYPE_ZH.get(spaced)
    if hit:
        return hit
    low = spaced.lower()
    for k, v in MISSION_TYPE_ZH.items():
        if k.replace("_", " ").lower() == low:
            return v
    return txt


def localize_tier(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt or lang not in ("zh_CN", "zh_TW"):
        return txt
    return TIER_ZH.get(txt, txt)


def is_expired(target: Optional[datetime], *, now: Optional[datetime] = None) -> bool:
    """Return True if `target` is non-null and strictly in the past."""
    if target is None:
        return False
    ref = now or datetime.now(tz=timezone.utc)
    return (target - ref).total_seconds() <= 0


def extract_planet_from_node(raw: str) -> str:
    """Extract canonical English planet/region name from `Node (Planet)`."""
    txt = (raw or "").strip()
    if not txt:
        return ""
    m = _NODE_PLANET_RE.match(txt)
    if m:
        return m.group(2).strip()
    return txt


def localize_planet(planet: str, lang: str = "zh_CN") -> str:
    txt = (planet or "").strip()
    if not txt or lang not in ("zh_CN", "zh_TW"):
        return txt
    return PLANET_ZH.get(txt, txt)


def localize_planet_node(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt or lang not in ("zh_CN", "zh_TW"):
        return txt
    if txt in TAU_NODE_OVERRIDES:
        n_zh, _n_en, pl_en, _fac = TAU_NODE_OVERRIDES[txt]
        pl_zh = PLANET_ZH.get(pl_en, pl_en) if pl_en else ""
        return f"{n_zh} ({pl_zh})" if pl_zh else n_zh
    m = _NODE_PLANET_RE.match(txt)
    if not m:
        low = txt.lower()
        if low in RELAY_NODE_ZH:
            return RELAY_NODE_ZH[low]
        return PLANET_ZH.get(txt, txt)
    node_part, planet_part = m.group(1).strip(), m.group(2).strip()
    node_zh = RELAY_NODE_ZH.get(node_part.lower(), node_part)
    if node_zh == node_part:
        for _n_zh, _n_en, _pl_en, _fac in TAU_NODE_OVERRIDES.values():
            if _n_en.lower() == node_part.lower() and (
                not _pl_en or _pl_en.lower() == planet_part.lower()
            ):
                node_zh = _n_zh
                break
    planet_zh = PLANET_ZH.get(planet_part, planet_part)
    return f"{node_zh} ({planet_zh})"


def format_mission_node_title(mission_type: str, node: str, lang: str = "zh_CN") -> str:
    """Format `{mission_type} · {node} ({planet})`, deduplicating when mission type equals node name."""
    m_loc = localize_mission_type(mission_type, lang).strip()
    n_loc = localize_planet_node(node, lang).strip()
    if not m_loc:
        return n_loc
    if not n_loc:
        return m_loc
    m = _NODE_PLANET_RE.match(n_loc)
    node_base = m.group(1).strip() if m else n_loc
    if m_loc.casefold() == node_base.casefold():
        return n_loc
    return f"{m_loc} · {n_loc}"


def localize_item_name(raw: str, lang: str = "zh_CN") -> str:
    """Translate high-frequency Warframe items, rewards, weapons, Primed Mods & Incarnons into Chinese."""
    txt = (raw or "").strip()
    if not txt or lang not in ("zh_CN", "zh_TW"):
        return txt
    # Handle compound `+` reward summaries recursively (even with double spaces), deduplicating in order
    if _PLUS_SPLIT_RE.search(txt):
        translated_parts = [localize_item_name(part, lang) for part in _PLUS_SPLIT_RE.split(txt)]
        return " + ".join(dedupe_reward_tokens(translated_parts))
    low = txt.lower()
    if low in ITEM_EXACT_ZH:
        return ITEM_EXACT_ZH[low]
    wp_map = _get_weapon_en_to_zh()
    if low in wp_map:
        return wp_map[low]
    # Handle counted prefix e.g. "3x Fieldron" or "10,000 Credits" or "25000 Kuva"
    m = _COUNT_PREFIX_RE.match(txt)
    if m:
        prefix, rest = m.group(1), m.group(2).strip()
        rest_low = rest.lower()
        if rest_low in ITEM_EXACT_ZH:
            return f"{prefix}{ITEM_EXACT_ZH[rest_low]}"
        rest_tr = localize_item_name(rest, lang)
        if rest_tr != rest:
            return f"{prefix}{rest_tr}"
    # Strip weapon/Warframe component suffixes recursively (e.g. "Latron Wraith Barrel" -> "拉特昂 亡魂 枪管")
    for suf, suf_zh in ITEM_PART_SUFFIX_ZH:
        if low.endswith(suf) and len(txt) > len(suf):
            base = txt[: -len(suf)].strip()
            base_zh = localize_item_name(base, lang)
            return f"{base_zh} {suf_zh}"
    # Variant suffix / prefix translations
    if low.endswith(" wraith") and len(txt) > 7:
        base = txt[:-7].strip()
        base_zh = localize_item_name(base, lang)
        return f"{base_zh} 亡魂"
    if low.endswith(" vandal") and len(txt) > 7:
        base = txt[:-7].strip()
        base_zh = localize_item_name(base, lang)
        return f"{base_zh} 破坏者"
    if low.endswith(" prime") and len(txt) > 6:
        base = txt[:-6].strip()
        base_zh = localize_item_name(base, lang)
        if base_zh != base:
            return f"{base_zh} Prime"
    if low.startswith("prisma ") and len(txt) > 7:
        base = txt[7:].strip()
        base_zh = localize_item_name(base, lang)
        return f"棱晶 {base_zh}"
    if low.startswith("dex ") and len(txt) > 4:
        base = txt[4:].strip()
        base_zh = localize_item_name(base, lang)
        return f"Dex {base_zh}"
    return txt


def localize_faction(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt or lang not in ("zh_CN", "zh_TW"):
        return txt
    return FACTION_ZH.get(txt.lower(), txt)


def localize_boss(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt or lang not in ("zh_CN", "zh_TW"):
        return txt
    low = txt.lower()
    if low in BOSS_ZH:
        return BOSS_ZH[low]
    for k, v in BOSS_ZH.items():
        if k in low:
            return v
    return txt


def localize_event_desc(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt or lang not in ("zh_CN", "zh_TW"):
        return txt
    low = txt.lower()
    if low in EVENT_DESC_ZH:
        return EVENT_DESC_ZH[low]
    for k in sorted(EVENT_DESC_ZH.keys(), key=len, reverse=True):
        if k in low:
            return EVENT_DESC_ZH[k]
    return txt


def is_untranslated_english(text: str) -> bool:
    """Return True if `text` contains ASCII English words with no CJK characters."""
    s = (text or "").strip()
    if not s:
        return False
    if re.search(r"[\u4e00-\u9fff]", s):
        return False
    return bool(re.search(r"[A-Za-z]{2,}", s))


def localize_bounty_job(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt or lang not in ("zh_CN", "zh_TW"):
        return txt
    low = txt.lower()
    if low in BOUNTY_JOB_ZH:
        return BOUNTY_JOB_ZH[low]
    return txt


def localize_damage_element(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt or lang not in ("zh_CN", "zh_TW"):
        return txt
    return DAMAGE_ELEMENT_ZH.get(txt.lower(), txt)


def _lookup_nightwave_unique(unique_name: str) -> Optional[Tuple[str, str]]:
    if not unique_name:
        return None
    leaf = unique_name.rsplit("/", 1)[-1].strip().lower()
    leaf_compact = re.sub(r"[^a-z0-9]", "", leaf)
    return NIGHTWAVE_UNIQUE_ZH.get(leaf_compact)


def localize_nightwave_title(raw: str, lang: str = "zh_CN", *, unique_name: str = "") -> str:
    txt = (raw or "").strip()
    if lang not in ("zh_CN", "zh_TW"):
        return txt
    uq = _lookup_nightwave_unique(unique_name)
    if uq is not None:
        return uq[0]
    if not txt:
        return txt
    low = txt.lower().strip()
    if low in NIGHTWAVE_TITLE_ZH:
        return NIGHTWAVE_TITLE_ZH[low]
    # Also match stripped `[PH]` prefix or compact unique key
    clean_low = re.sub(r"^\[ph\]\s*", "", low).strip()
    if clean_low in NIGHTWAVE_TITLE_ZH:
        return NIGHTWAVE_TITLE_ZH[clean_low]
    uq_txt = _lookup_nightwave_unique(clean_low)
    if uq_txt is not None:
        return uq_txt[0]
    m = _ROMAN_SUFFIX_RE.match(txt)
    if m:
        base_zh = NIGHTWAVE_TITLE_ZH.get(m.group(1).strip().lower())
        if base_zh:
            return f"{base_zh} {m.group(2)}"
    if low.startswith("season weekly hard "):
        return "赛季精英周常"
    if low.startswith("season weekly "):
        return "赛季周常挑战"
    return txt


def localize_nightwave_desc(raw: str, lang: str = "zh_CN", *, unique_name: str = "") -> str:
    txt = (raw or "").strip()
    if lang not in ("zh_CN", "zh_TW"):
        return txt
    uq = _lookup_nightwave_unique(unique_name)
    if uq is not None and (not txt or "[ph]" in txt.lower()):
        return uq[1]
    if not txt:
        return txt
    low = txt.lower().strip()
    low_nopunct = low.rstrip(".! ")
    if low in NIGHTWAVE_DESC_EXACT_ZH:
        return NIGHTWAVE_DESC_EXACT_ZH[low]
    if low_nopunct in NIGHTWAVE_DESC_EXACT_ZH:
        return NIGHTWAVE_DESC_EXACT_ZH[low_nopunct]
    if uq is not None:
        return uq[1]
    # Pattern-based translations for common Warframe Nightwave descriptions
    weapon_slot_zh = {
        "primary": "主武器",
        "secondary": "副武器",
        "melee": "近战武器",
        "archgun": "空战枪械",
        "shotgun": "霰弹枪",
        "rifle": "步枪",
        "pistol": "手枪",
        "bow": "弓箭",
        "sniper": "狙击枪",
    }
    patterns = (
        (r"^complete\s+any\s+(\d+)\s+missions?\.?$", lambda m: f"完成任意 {m.group(1)} 项任务"),
        (r"^complete\s+(\d+)\s+missions?\.?$", lambda m: f"完成 {m.group(1)} 项任务"),
        (r"^kill\s+(\d+)\s+eximus\.?$", lambda m: f"击杀 {m.group(1)} 名卓越者"),
        (r"^kill\s+(\d+)\s+enemies\.?$", lambda m: f"击杀 {m.group(1)} 名敌人"),
        (r"^complete\s+(\d+)\s+railjack\s+missions?\.?$", lambda m: f"完成 {m.group(1)} 项航道星舰任务"),
        (r"^complete\s+(\d+)\s+steel\s+path\s+missions?\.?$", lambda m: f"完成 {m.group(1)} 项钢铁之路任务"),
        (r"^complete\s+a\s+survival\s+mission\s+reaching\s+at\s+least\s+(\d+)\s+minutes?\.?$", lambda m: f"完成至少 {m.group(1)} 分钟的生存任务"),
        (r"^open\s+(\d+)\s+relics?\.?$", lambda m: f"开启 {m.group(1)} 个虚空遗物"),
        (r"^open\s+(\d+)\s+lockers?\.?$", lambda m: f"打开 {m.group(1)} 个储物柜"),
        (r"^hack\s+(\d+)\s+consoles?\.?$", lambda m: f"破解 {m.group(1)} 个控制台"),
        (r"^bullet\s+jump\s+(\d+)\s+times?\.?$", lambda m: f"进行 {m.group(1)} 次旋身飞跃"),
        (r"^deploy\s+(?:an?|(\d+))\s+air\s+support\s+charges?(?:\s+in\s+a\s+mission)?\.?$", lambda m: f"在任务中部署 {m.group(1) or '1'} 次空中支援呼叫器"),
        (r"^polarize\s+a\s+weapon,\s*companion,?\s+or\s+warframe(?:\s+(\d+)\s+times?)?.*$", lambda m: f"极化任意武器、同伴或战甲 {m.group(1)} 次（幻影装置内除外）" if m.group(1) else "极化任意武器、同伴或战甲（幻影装置内除外）"),
        (r"^complete\s+(\d+)\s+sorties?\.?$", lambda m: f"完成 {m.group(1)} 次每日突击"),
        (r"^complete\s+(\d+)\s+invasion\s+missions?\.?$", lambda m: f"完成 {m.group(1)} 次入侵任务"),
        (r"^complete\s+(\d+)\s+syndicate\s+missions?\.?$", lambda m: f"完成 {m.group(1)} 项集团任务"),
        (r"^complete\s+(\d+)\s+nightmare\s+missions?(?:\s+of\s+any\s+type)?\.?$", lambda m: f"完成 {m.group(1)} 项任意类型的噩梦任务"),
        (r"^complete\s+(\d+)\s+bounties?.*$", lambda m: f"完成 {m.group(1)} 项赏金任务"),
        (r"^complete\s+(\d+)\s+different\s+bounties.*$", lambda m: f"完成 {m.group(1)} 项不同的赏金任务"),
        (r"^complete\s+(\d+)\s+spy\s+missions?\.?$", lambda m: f"完成 {m.group(1)} 次间谍任务"),
        (r"^complete\s+(\d+)\s+capture\s+missions?\.?$", lambda m: f"完成 {m.group(1)} 次捕获任务"),
        (r"^complete\s+(\d+)\s+exterminate\s+missions?\.?$", lambda m: f"完成 {m.group(1)} 次歼灭任务"),
        (r"^complete\s+(\d+)\s+sabotage\s+missions?\.?$", lambda m: f"完成 {m.group(1)} 次破坏任务"),
        (r"^complete\s+(\d+)\s+assassination\s+missions?\.?$", lambda m: f"完成 {m.group(1)} 次刺杀任务"),
        (r"^complete\s+(\d+)\s+rescue\s+missions?\.?$", lambda m: f"完成 {m.group(1)} 次营救任务"),
        (r"^complete\s+(\d+)\s+waves?\s+of\s+defense\.?$", lambda m: f"完成 {m.group(1)} 波防御任务"),
        (r"^complete\s+(\d+)\s+zones?\s+of\s+(elite\s+)?sanctuary\s+onslaught\.?$", lambda m: f"完成 {m.group(1)} 个{'精英' if m.group(2) else ''}圣殿突袭区域"),
        (r"^kill\s+(\d+)\s+enemies\s+with\s+([a-zA-Z]+)\s+damage\.?$", lambda m: f"使用 {localize_damage_element(m.group(2), lang)} 伤害击杀 {m.group(1)} 名敌人"),
        (r"^kill\s+(\d+)\s+enemies\s+with\s+(?:a\s+|your\s+)?(primary|secondary|melee|archgun|shotgun|rifle|pistol|bow|sniper)(?:\s+weapons?)?\.?$", lambda m: f"使用{weapon_slot_zh.get(m.group(2).lower(), m.group(2))}击杀 {m.group(1)} 名敌人"),
        (r"^kill\s+(\d+)\s+enemies\s+with\s+headshots?\.?$", lambda m: f"爆头击杀 {m.group(1)} 名敌人"),
        (r"^kill\s+(\d+)\s+enemies\s+with\s+finishers?\.?$", lambda m: f"使用处决击杀 {m.group(1)} 名敌人"),
        (r"^kill\s+(\d+)\s+enemies\s+with\s+abilities\.?$", lambda m: f"使用技能击杀 {m.group(1)} 名敌人"),
        (r"^kill\s+(\d+)\s+enemies\s+with\s+mercy\.?$", lambda m: f"使用怜悯处决击杀 {m.group(1)} 名敌人"),
        (r"^kill\s+(\d+)\s+enemies\s+while\s+sliding\.?$", lambda m: f"滑行时击杀 {m.group(1)} 名敌人"),
        (r"^kill\s+(\d+)\s+enemies\s+while\s+aim\s+gliding\.?$", lambda m: f"瞄准滑翔时击杀 {m.group(1)} 名敌人"),
        (r"^pick\s+up\s+(\d+)\s+(?:rare\s+)?mods?\.?$", lambda m: f"拾取 {m.group(1)} 张 Mod"),
        (r"^pick\s+up\s+([\d,]+)\s+credits?\.?$", lambda m: f"拾取 {m.group(1)} 星币"),
        (r"^pick\s+up\s+(\d+)\s+energy\s+orbs?\.?$", lambda m: f"拾取 {m.group(1)} 个能量球"),
        (r"^socket\s+(\d+)\s+ayatan\s+sculptures?\.?$", lambda m: f"为 {m.group(1)} 座阿耶檀识塑像镶嵌星星"),
        (r"^transmute\s+(\d+)\s+mods?\.?$", lambda m: f"转换 {m.group(1)} 张 Mod"),
        (r"^unlock\s+(\d+)\s+riven\s+mods?\.?$", lambda m: f"开启 {m.group(1)} 张裂罅 Mod"),
        (r"^catch\s+(\d+)\s+(?:rare\s+)?fish.*$", lambda m: f"捕获 {m.group(1)} 条鱼类"),
        (r"^mine\s+(\d+)\s+(?:rare\s+)?gems?.*$", lambda m: f"采集 {m.group(1)} 个稀有宝石或矿石"),
        (r"^find\s+all\s+caches?\s+in\s+(\d+)\s+sabotage\s+missions?\.?$", lambda m: f"在 {m.group(1)} 次破坏任务中找到所有储藏箱"),
        (r"^complete\s+(\d+)\s+(?:different\s+)?animal\s+captures?.*$", lambda m: f"完成 {m.group(1)} 次动物保育捕获"),
        (r"^complete\s+a\s+mission\s+with\s+only\s+a\s+(primary|secondary|melee)\s+weapon\s+equipped\.?$", lambda m: f"仅装备{weapon_slot_zh.get(m.group(1).lower(), m.group(1))}完成 1 项任务"),
    )
    for pat, fn in patterns:
        m = re.match(pat, txt, flags=re.IGNORECASE)
        if m:
            return fn(m)
    if "[ph]" in low:
        return "完成本周赛季午夜电波挑战"
    return txt


def localize_cycle_state(raw: str, lang: str = "zh_CN") -> str:
    key = (raw or "").strip().lower()
    if not key:
        return "-"
    if lang in ("zh_CN", "zh_TW"):
        return CYCLE_STATE_ZH.get(key, raw)
    return raw.capitalize()


def localize_modifier(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt or lang not in ("zh_CN", "zh_TW"):
        return txt
    for k, v in MODIFIER_ZH.items():
        if txt.lower() == k.lower() or txt.lower().startswith(k.lower()):
            return v
    return txt


def localize_syndicate(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt:
        return txt
    if lang not in ("zh_CN", "zh_TW"):
        return SYNDICATE_EN.get(txt, txt)
    return SYNDICATE_ZH.get(txt, txt)


def is_high_value_reward(text: str) -> bool:
    low = (text or "").lower()
    return any(tok in low for tok in HIGH_VALUE_REWARD_KEYWORDS)


_REWARD_SPLIT_RE = re.compile(r"\s*(?:\+|·)\s*")


def dedupe_reward_tokens(items: List[str]) -> List[str]:
    """Deduplicate reward entries case-insensitively while preserving first-seen order."""
    out: List[str] = []
    seen: set[str] = set()
    for raw in items:
        for part in _REWARD_SPLIT_RE.split(str(raw or "").strip()):
            tok = re.sub(r"\s+", " ", part).strip()
            if not tok:
                continue
            key = tok.lower()
            if key not in seen:
                seen.add(key)
                out.append(tok)
    return out


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        if val is None or val == "":
            return default
        return int(float(val))
    except (TypeError, ValueError):
        return default


def _extract_reward_summary(reward_obj: Any) -> str:
    if not isinstance(reward_obj, dict):
        return ""
    as_str = str(reward_obj.get("asString") or reward_obj.get("itemString") or "").strip()
    if as_str:
        return " + ".join(dedupe_reward_tokens([as_str]))
    parts: List[str] = []
    for ci in reward_obj.get("countedItems") or []:
        if isinstance(ci, dict):
            cnt = _safe_int(ci.get("count"), 1)
            name = str(ci.get("type") or ci.get("key") or "").strip()
            if name:
                parts.append(f"{cnt}x {name}" if cnt > 1 else name)
    for it in reward_obj.get("items") or []:
        s = str(it or "").strip()
        if s:
            parts.append(s)
    creds = _safe_int(reward_obj.get("credits"), 0)
    if creds > 0:
        parts.append(f"{creds:,} Credits")
    return " + ".join(dedupe_reward_tokens(parts))


# ---- Structured Worldstate Data Models ----

@dataclass
class CycleInfo:
    key: str            # cetus | vallis | cambion | duviri | earth | zariman
    name_zh: str
    name_en: str
    state_raw: str
    activation_utc: Optional[datetime] = None
    expiry_utc: Optional[datetime] = None
    extra_note: str = ""
    highlight_alert: bool = False  # e.g. Eidolon Night in Cetus!


def advance_cycle_to_now(
    cycle: CycleInfo,
    *,
    now: Optional[datetime] = None,
) -> CycleInfo:
    """Deterministically roll an expired open-world/planet cycle forward to the active phase at `now`.

    Protects users against upstream API cache stalls (e.g. `api.warframestat.us` freezing for
    30–120+ minutes) and local countdown boundary crossings so cycles never get stuck on `已结束`.
    """
    if cycle.expiry_utc is None:
        return cycle
    ref = now or datetime.now(tz=timezone.utc)
    if cycle.expiry_utc > ref:
        return cycle
    phases = CYCLE_PHASES.get(cycle.key)
    if not phases:
        return cycle
    st_low = (cycle.state_raw or "").strip().lower()
    cur_idx = -1
    for i, (st_name, _dur) in enumerate(phases):
        if st_name == st_low:
            cur_idx = i
            break
    if cur_idx < 0:
        return cycle

    elapsed = max(0.0, (ref - cycle.expiry_utc).total_seconds())
    total_period = sum(dur for _, dur in phases)
    if total_period <= 0:
        return cycle
    full_loops = int(elapsed // total_period)
    rem = elapsed - full_loops * total_period
    cursor_ts = cycle.expiry_utc.timestamp() + full_loops * total_period
    step_idx = (cur_idx + 1) % len(phases)

    for _ in range(len(phases) + 1):
        st_name, dur = phases[step_idx]
        if rem < dur:
            new_act = datetime.fromtimestamp(cursor_ts, tz=timezone.utc)
            new_exp = datetime.fromtimestamp(cursor_ts + dur, tz=timezone.utc)
            return CycleInfo(
                key=cycle.key,
                name_zh=cycle.name_zh,
                name_en=cycle.name_en,
                state_raw=st_name,
                activation_utc=new_act,
                expiry_utc=new_exp,
                extra_note=cycle.extra_note,
                highlight_alert=(cycle.key == "cetus" and st_name == "night"),
            )
        rem -= dur
        cursor_ts += dur
        step_idx = (step_idx + 1) % len(phases)
    return cycle


def compute_cycle_progress(
    cycle: CycleInfo,
    *,
    now: Optional[datetime] = None,
) -> float:
    """Compute elapsed fraction `[0.0, 1.0]` of a cycle so its progress bar fills over time."""
    if cycle.expiry_utc is None:
        return 0.0
    ref = now or datetime.now(tz=timezone.utc)
    remaining = (cycle.expiry_utc - ref).total_seconds()
    if remaining <= 0:
        return 1.0
    total_sec: float = 0.0
    if cycle.activation_utc is not None:
        total_sec = (cycle.expiry_utc - cycle.activation_utc).total_seconds()
    if total_sec <= 1.0:
        total_sec = float(
            CYCLE_DEFAULT_DURATION_SEC.get((cycle.key, cycle.state_raw))
            or CYCLE_DEFAULT_DURATION_SEC.get((cycle.key, "*"))
            or 3600
        )
    elapsed = total_sec - remaining
    return max(0.0, min(1.0, elapsed / total_sec))


@dataclass
class VoidTraderItem:
    item: str
    ducats: int
    credits: int
    unique_name: str = ""


@dataclass
class VoidTraderInfo:
    character: str = "Baro Ki'Teer"
    location: str = ""
    is_active: bool = False
    activation_utc: Optional[datetime] = None
    expiry_utc: Optional[datetime] = None
    inventory: List[VoidTraderItem] = field(default_factory=list)


@dataclass
class PrimeVaultTraderInfo:
    """Live Prime Resurgence (Varzia) state parsed from DE official `worldState.php`."""

    node: str = "Maroo's Bazaar"
    activation_utc: Optional[datetime] = None
    expiry_utc: Optional[datetime] = None
    relic_paths: List[str] = field(default_factory=list)
    manifest_items: List[str] = field(default_factory=list)


@dataclass
class MissionStep:
    mission_type: str
    node: str
    modifier: str = ""


@dataclass
class SortieInfo:
    boss: str = ""
    faction: str = ""
    expiry_utc: Optional[datetime] = None
    steps: List[MissionStep] = field(default_factory=list)


@dataclass
class ArchonHuntInfo:
    boss: str = ""
    shard_zh: str = ""
    shard_key: str = ""  # "crimson" | "amber" | "azure"
    expiry_utc: Optional[datetime] = None
    steps: List[MissionStep] = field(default_factory=list)


@dataclass
class ArchimedeaModifier:
    key: str
    name: str
    description: str = ""
    is_hard: bool = False  # True = Elite Archimedea (精英科研) extra risk variable


@dataclass
class ArchimedeaMission:
    mission_type: str
    deviation: Optional[ArchimedeaModifier] = None
    risks: List[ArchimedeaModifier] = field(default_factory=list)


@dataclass
class ArchimedeaInfo:
    kind: str  # "CT_LAB" (Deep) | "CT_HEX" (Temporal)
    title_zh: str
    title_en: str
    expiry_utc: Optional[datetime] = None
    missions: List[ArchimedeaMission] = field(default_factory=list)
    personal_modifiers: List[ArchimedeaModifier] = field(default_factory=list)


_ARCHIMEDEA_DICT_CACHE: Optional[Dict[str, Dict[str, str]]] = None


def _get_archimedea_dict() -> Dict[str, Dict[str, str]]:
    """Lazy-load official Chinese/English Archimedea modifiers from `data/archimedea_dict.json`."""
    global _ARCHIMEDEA_DICT_CACHE
    if _ARCHIMEDEA_DICT_CACHE is not None:
        return _ARCHIMEDEA_DICT_CACHE
    mapping: Dict[str, Dict[str, str]] = {}
    try:
        p = get_data_dir() / "archimedea_dict.json"
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                mapping = data
    except Exception:
        pass
    _ARCHIMEDEA_DICT_CACHE = mapping
    return mapping


def localize_archimedea_modifier(
    key: str,
    fallback_name: str = "",
    fallback_desc: str = "",
    lang: str = "zh_CN",
) -> Tuple[str, str]:
    """Return `(name, description)` for an Archimedea deviation, risk variable, or personal modifier."""
    is_zh = lang in ("zh_CN", "zh_TW")
    db = _get_archimedea_dict()
    k_clean = (key or "").strip()
    ent = db.get(k_clean)
    if not isinstance(ent, dict) and (k_clean or fallback_name):
        target_norm = re.sub(r"[^a-z0-9]+", "", (k_clean or fallback_name).lower())
        fb_norm = re.sub(r"[^a-z0-9]+", "", (fallback_name or "").lower())
        for dk, dv in db.items():
            if not isinstance(dv, dict):
                continue
            dk_norm = re.sub(r"[^a-z0-9]+", "", dk.lower())
            en_norm = re.sub(r"[^a-z0-9]+", "", str(dv.get("name_en") or "").lower())
            if target_norm and target_norm in (dk_norm, en_norm):
                ent = dv
                break
            if fb_norm and fb_norm in (dk_norm, en_norm):
                ent = dv
                break
    if isinstance(ent, dict):
        nm = str(ent.get("name_zh" if is_zh else "name_en") or "").strip()
        ds = str(ent.get("desc_zh" if is_zh else "desc_en") or "").strip()
        if nm:
            return nm, ds or fallback_desc
    return (fallback_name or key or "").strip(), (fallback_desc or "").strip()


@dataclass
class FissureInfo:
    node: str
    mission_type: str
    enemy: str
    tier: str
    tier_num: int
    is_hard: bool = False   # Steel Path
    is_storm: bool = False  # Railjack Void Storm
    expiry_utc: Optional[datetime] = None

    @property
    def is_fast(self) -> bool:
        return self.mission_type in FAST_FISSURE_TYPES

    @property
    def planet(self) -> str:
        return extract_planet_from_node(self.node)

    @property
    def is_tau(self) -> bool:
        p = (self.planet or "").strip().lower()
        n = (self.node or "").strip().lower()
        return p in ("tau", "fornax", "perita") or n.startswith("taunode")


@dataclass
class InvasionInfo:
    node: str
    desc: str
    attacker_faction: str
    attacker_reward: str
    defender_faction: str
    defender_reward: str
    completion_pct: float = 0.0
    vs_infested: bool = False


@dataclass
class AlertInfo:
    description: str
    node: str
    mission_type: str
    faction: str
    reward: str
    expiry_utc: Optional[datetime] = None


@dataclass
class KuvaMissionInfo:
    node: str
    mission_type: str
    enemy: str = ""
    is_flood: bool = False
    archwing: bool = False
    sharkwing: bool = False
    activation_utc: Optional[datetime] = None
    expiry_utc: Optional[datetime] = None


@dataclass
class BountyJob:
    title: str
    mission_type: str = ""       # Explicit mission type (especially Zariman / Cavia / 1999)
    node_name: str = ""          # Localized node display name
    difficulty: str = "normal"   # "normal" | "sp" | "both"
    level_range: str = ""        # e.g. "50-55" | "Lv 5-15" | "Lv 100"
    standing_reward: str = ""    # e.g. "1/2 虚空翎羽" | "1000/1500 声望" | "3,450 声望"
    ally: str = ""               # Protoframe ally (1999 Hex)
    challenge_hint: str = ""     # Official bounty bonus challenge description


@dataclass
class SyndicateInfo:
    syndicate: str
    job_titles: List[str] = field(default_factory=list)
    jobs: List[BountyJob] = field(default_factory=list)
    node_count: int = 0
    expiry_utc: Optional[datetime] = None


_BOUNTY_CHALLENGES_CACHE: Optional[Dict[str, Dict[str, str]]] = None


def _get_bounty_challenges_db() -> Dict[str, Dict[str, str]]:
    """Lazy-load official Zariman / Cavia / 1999 challenge strings from `data/bounty_challenges.json`."""
    global _BOUNTY_CHALLENGES_CACHE
    if _BOUNTY_CHALLENGES_CACHE is not None:
        return _BOUNTY_CHALLENGES_CACHE
    mapping: Dict[str, Dict[str, str]] = {}
    try:
        p = get_data_dir() / "bounty_challenges.json"
        if p.is_file():
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                mapping = data
    except Exception:
        pass
    _BOUNTY_CHALLENGES_CACHE = mapping
    return mapping


def _translate_oracle_challenge(path_str: str, lang: str = "zh_CN") -> str:
    """Resolve `/Lotus/Types/Challenges/...` to official Chinese/English bounty challenge text."""
    full_path = (path_str or "").strip()
    if not full_path:
        return ""
    is_zh = lang in ("zh_CN", "zh_TW")
    db = _get_bounty_challenges_db()
    entry = db.get(full_path)
    if isinstance(entry, dict):
        txt = str(entry.get("zh" if is_zh else "en") or "").strip()
        if txt:
            return txt
    leaf = full_path.rsplit("/", 1)[-1].strip()
    if not leaf:
        return ""
    # Fallback keyword rules if a brand-new challenge is added in a future update
    low = leaf.lower()
    zh_rules = (
        ("defeatvoidangel", "唤醒并击败虚空天使"),
        ("exterminatefast", "限时完成歼灭"),
        ("usevoidrifts", "找到并激活虚空泉脉"),
        ("useallturrets", "激活全部防御炮塔"),
        ("killcorpus", "击杀 Corpus 敌人"),
        ("killgrineer", "击杀 Grineer 敌人"),
        ("activateconduits", "快速启动导管"),
        ("activatelohksurge", "激活虚空泉脉"),
        ("destroydecoration", "破坏实验室装饰物"),
        ("mechweakpoint", "摧毁重型炮兵的弱点"),
        ("explodinginfested", "科腐者敌人死亡时会爆炸"),
        ("infestedcrossfire", "科腐者从地下钻出，成为额外的威胁"),
        ("destroyspeakers", "摧毁科腐不洁者上的音响"),
        ("safecracker", "找到并打开科腐者补给箱"),
        ("destroyhazards", "摧毁炽蛇军艾弗旺容器"),
        ("abilitykill", "使用战甲技能击杀敌人"),
        ("destroyprops", "摧毁固定物品"),
    )
    if is_zh:
        for tok, zh_txt in zh_rules:
            if tok in low:
                return zh_txt
    cleaned = re.sub(r"^(Zariman|EntratiLab|LichVania|Vania)", "", leaf)
    cleaned = re.sub(r"(Easy|Normal|Hard|VeryHard)?Challenge$", "", cleaned)
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", cleaned).strip()
    return spaced or leaf


def _extract_protoframe_ally(ally_path: str, lang: str = "zh_CN") -> str:
    leaf = (ally_path or "").rsplit("/", 1)[-1].replace("AllyAgent", "").strip()
    if not leaf:
        return ""
    if lang in ("zh_CN", "zh_TW"):
        return PROTOFRAME_ALLY_ZH.get(leaf.lower(), leaf)
    return leaf


@dataclass
class NightwaveChallenge:
    title: str
    desc: str
    reputation: int
    is_daily: bool = False
    is_elite: bool = False
    expiry_utc: Optional[datetime] = None
    unique_name: str = ""


@dataclass
class NightwaveInfo:
    season: int = 0
    tag: str = ""
    expiry_utc: Optional[datetime] = None
    challenges: List[NightwaveChallenge] = field(default_factory=list)


@dataclass
class WorldEventInfo:
    description: str
    tooltip: str = ""
    node: str = ""
    rewards: str = ""
    expiry_utc: Optional[datetime] = None
    event_id: str = ""


@dataclass
class DailyDealInfo:
    item: str
    original_price: int
    sale_price: int
    discount: int
    total: int
    sold: int
    expiry_utc: Optional[datetime] = None


@dataclass
class NewsItem:
    message: str
    link: str
    date_utc: Optional[datetime] = None
    priority: bool = False


@dataclass
class SteelPathInfo:
    reward_name: str = ""
    cost: int = 0
    expiry_utc: Optional[datetime] = None


SP_INCURSIONS_URL = "https://browse.wf/sp-incursions.txt"
SP_INCURSIONS_TIMEOUT_SEC = 8
SP_INCURSIONS_CACHE_FILENAME = "sp_incursions_cache.json"
SP_INCURSIONS_CACHE_TTL_SEC = 12 * 3600

# Canonical mission type filter options for Steel Path Daily Incursions: (key, zh_label, en_label)
SP_INCURSION_FILTER_TYPES: Tuple[Tuple[str, str, str], ...] = (
    ("Capture", "捕获", "Capture"),
    ("Extermination", "歼灭", "Extermination"),
    ("Sabotage", "破坏", "Sabotage"),
    ("Rescue", "救援", "Rescue"),
    ("Spy", "间谍", "Spy"),
    ("Mobile Defense", "移动防御", "Mobile Defense"),
    ("Survival", "生存", "Survival"),
    ("Defense", "防御", "Defense"),
    ("Interception", "拦截", "Interception"),
    ("Excavation", "挖掘", "Excavation"),
    ("Disruption", "中断", "Disruption"),
    ("Assassination", "刺杀", "Assassination"),
    ("Hijack", "劫持", "Hijack"),
    ("Defection", "叛逃", "Defection"),
    ("Other", "其他", "Other"),
)
_SP_INCURSION_VALID_FILTER_KEYS = frozenset(k for k, _, _ in SP_INCURSION_FILTER_TYPES)


def normalize_sp_incursion_mission_type(raw_type: str) -> str:
    """Map raw mission type strings (incl. Dark Sector / Archwing variants) into canonical filter keys."""
    s = (raw_type or "").strip()
    if not s:
        return "Other"
    if s in _SP_INCURSION_VALID_FILTER_KEYS and s != "Other":
        return s
    low = s.lower()
    if "mobile defense" in low:
        return "Mobile Defense"
    if "exterminat" in low:
        return "Extermination"
    if "capture" in low:
        return "Capture"
    if "sabotage" in low:
        return "Sabotage"
    if "rescue" in low:
        return "Rescue"
    if "spy" in low:
        return "Spy"
    if "survival" in low:
        return "Survival"
    if "defense" in low:
        return "Defense"
    if "interception" in low:
        return "Interception"
    if "excavation" in low:
        return "Excavation"
    if "disruption" in low:
        return "Disruption"
    if "assassination" in low:
        return "Assassination"
    if "hijack" in low:
        return "Hijack"
    if "defection" in low:
        return "Defection"
    return "Other"


@dataclass
class SteelPathIncursionInfo:
    node_id: str
    node: str
    mission_type: str
    filter_type: str
    faction: str = ""


def parse_sp_incursions_text(
    text: str,
    *,
    now_utc: Optional[datetime] = None,
) -> Tuple[List[SteelPathIncursionInfo], datetime]:
    """Parse `browse.wf/sp-incursions.txt` for the current UTC day (resets 00:00 UTC)."""
    ref = (now_utc or datetime.now(tz=timezone.utc)).astimezone(timezone.utc)
    today_midnight = datetime(ref.year, ref.month, ref.day, 0, 0, 0, tzinfo=timezone.utc)
    today_ts = int(today_midnight.timestamp())
    next_reset = today_midnight + timedelta(days=1)

    if not text or not isinstance(text, str):
        return [], next_reset

    node_types = _load_sol_node_mission_types()
    matched_nodes: List[str] = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or ";" not in line:
            continue
        ts_part, nodes_part = line.split(";", 1)
        try:
            ts_val = int(ts_part.strip())
        except ValueError:
            continue
        if ts_val == today_ts:
            matched_nodes = [n.strip() for n in nodes_part.split(",") if n.strip()]
            break

    items: List[SteelPathIncursionInfo] = []
    for nid in matched_nodes:
        norm_node, norm_faction = resolve_official_node(nid)
        raw_mtype = node_types.get(nid, "")
        items.append(
            SteelPathIncursionInfo(
                node_id=nid,
                node=norm_node or nid,
                mission_type=raw_mtype,
                filter_type=normalize_sp_incursion_mission_type(raw_mtype),
                faction=norm_faction,
            )
        )
    return items, next_reset


def filter_sp_incursions(
    items: Sequence[SteelPathIncursionInfo],
    allowed_types: Optional[Sequence[str]],
) -> List[SteelPathIncursionInfo]:
    """Filter Steel Path Incursions by user-selected canonical mission types (`None` = all)."""
    if allowed_types is None:
        return list(items)
    allowed_set = {str(t).strip() for t in allowed_types if str(t).strip()}
    return [it for it in items if it.filter_type in allowed_set]


def _default_get_text(url: str, timeout: int) -> str:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "WarframeRivenLens/3.0 (https://github.com/YJGame/Riven-Lens)",
            "Accept": "text/plain,*/*;q=0.8",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def fetch_sp_incursions(
    *,
    now_utc: Optional[datetime] = None,
    cache_path: Optional[Path] = None,
    fetcher: Optional[Callable[[str, int], str]] = None,
    timeout: int = SP_INCURSIONS_TIMEOUT_SEC,
) -> Tuple[List[SteelPathIncursionInfo], datetime]:
    """Fetch and cache `browse.wf/sp-incursions.txt` (12h local cache + stale fallback)."""
    ref = (now_utc or datetime.now(tz=timezone.utc)).astimezone(timezone.utc)
    cpath = cache_path if cache_path is not None else (get_data_dir() / SP_INCURSIONS_CACHE_FILENAME)

    cached_text: Optional[str] = None
    cached_ts: float = 0.0
    if cpath is not None and cpath.is_file():
        try:
            obj = json.loads(cpath.read_text(encoding="utf-8"))
            if isinstance(obj, dict) and isinstance(obj.get("text"), str):
                cached_text = obj["text"]
                cached_ts = float(obj.get("fetched_at") or 0.0)
        except Exception:
            cached_text = None

    if cached_text and (time.time() - cached_ts) < SP_INCURSIONS_CACHE_TTL_SEC and fetcher is None:
        return parse_sp_incursions_text(cached_text, now_utc=ref)

    get_fn = fetcher or _default_get_text
    try:
        fresh_text = get_fn(SP_INCURSIONS_URL, timeout)
        if isinstance(fresh_text, str) and ";" in fresh_text:
            if cpath is not None:
                try:
                    cpath.parent.mkdir(parents=True, exist_ok=True)
                    tmp = cpath.with_suffix(".tmp")
                    tmp.write_text(
                        json.dumps(
                            {"fetched_at": time.time(), "text": fresh_text},
                            ensure_ascii=False,
                        ),
                        encoding="utf-8",
                    )
                    tmp.replace(cpath)
                except Exception:
                    pass
            return parse_sp_incursions_text(fresh_text, now_utc=ref)
    except Exception:
        pass

    if cached_text:
        return parse_sp_incursions_text(cached_text, now_utc=ref)
    return parse_sp_incursions_text("", now_utc=ref)


@dataclass
class WorldstateSnapshot:
    fetched_at_utc: datetime
    from_cache: bool = False
    source_label: str = "WarframeStatus"
    cycles: List[CycleInfo] = field(default_factory=list)
    void_trader: Optional[VoidTraderInfo] = None
    prime_vault_trader: Optional[PrimeVaultTraderInfo] = None
    sortie: Optional[SortieInfo] = None
    archon_hunt: Optional[ArchonHuntInfo] = None
    archimedeas: List[ArchimedeaInfo] = field(default_factory=list)
    fissures: List[FissureInfo] = field(default_factory=list)
    invasions: List[InvasionInfo] = field(default_factory=list)
    alerts: List[AlertInfo] = field(default_factory=list)
    kuva: List[KuvaMissionInfo] = field(default_factory=list)
    syndicates: List[SyndicateInfo] = field(default_factory=list)
    nightwave: Optional[NightwaveInfo] = None
    events: List[WorldEventInfo] = field(default_factory=list)
    daily_deals: List[DailyDealInfo] = field(default_factory=list)
    news: List[NewsItem] = field(default_factory=list)
    steel_path: Optional[SteelPathInfo] = None
    sp_incursions: List[SteelPathIncursionInfo] = field(default_factory=list)
    sp_incursions_reset_utc: Optional[datetime] = None
    circuit: Optional[CircuitInfo] = None
    descendia: Optional[DescendiaInfo] = None
    calendar: Optional[CalendarInfo] = None
    coda_rotation: Optional[ValenceShopRotation] = None
    tenet_rotation: Optional[ValenceShopRotation] = None
    acrithis_items: List[str] = field(default_factory=list)
    natahgasa_items: List[Any] = field(default_factory=list)
    bird3_shard_key: str = ""
    clock_offset_sec: float = 0.0
    upstream_timestamp_utc: Optional[datetime] = None
    official_synced: bool = False
    used_fallback_source: bool = False
    source_display_zh: str = ""
    source_display_en: str = ""
    arbitration: Optional[Dict[str, Any]] = None
    sources_meta: Dict[str, str] = field(default_factory=dict)
    raw_payload: Optional[Dict[str, Any]] = field(default=None, repr=False)

    def aligned_now_utc(self, now: Optional[datetime] = None) -> datetime:
        ref = now or datetime.now(tz=timezone.utc)
        if abs(self.clock_offset_sec) < 0.001:
            return ref
        return ref + timedelta(seconds=self.clock_offset_sec)

    def age_minutes(self, now: Optional[datetime] = None) -> float:
        ref = now or datetime.now(tz=timezone.utc)
        return max(0.0, (ref - self.fetched_at_utc).total_seconds() / 60.0)

    def is_cache_stale(self, now: Optional[datetime] = None) -> bool:
        return self.age_minutes(now) >= CACHE_STALE_WARN_MINUTES


def _apply_official_cycle_sync(
    cycle: CycleInfo,
    official_sync: Dict[str, Any],
    *,
    now: datetime,
) -> Tuple[CycleInfo, bool]:
    """Snap Cetus, Cambion Drift, or Zariman to DE's live `worldState.php` syndicate window."""
    if not isinstance(official_sync, dict) or not official_sync:
        return cycle, False
    now_ts = now.timestamp()
    if cycle.key in ("cetus", "cambion"):
        exp_key = "cetus_exp" if cycle.key == "cetus" else "entrati_exp"
        exp_ts = float(official_sync.get(exp_key) or official_sync.get("cetus_exp") or 0.0)
        if exp_ts > now_ts:
            night_start = exp_ts - 3000.0
            day_start = exp_ts - 9000.0
            if now_ts < night_start:
                st = "day" if cycle.key == "cetus" else "fass"
                act_dt = datetime.fromtimestamp(day_start, tz=timezone.utc)
                exp_dt = datetime.fromtimestamp(night_start, tz=timezone.utc)
            else:
                st = "night" if cycle.key == "cetus" else "vome"
                act_dt = datetime.fromtimestamp(night_start, tz=timezone.utc)
                exp_dt = datetime.fromtimestamp(exp_ts, tz=timezone.utc)
            return (
                CycleInfo(
                    key=cycle.key,
                    name_zh=cycle.name_zh,
                    name_en=cycle.name_en,
                    state_raw=st,
                    activation_utc=act_dt,
                    expiry_utc=exp_dt,
                    extra_note=cycle.extra_note,
                    highlight_alert=(cycle.key == "cetus" and st == "night"),
                ),
                True,
            )
    elif cycle.key == "zariman":
        z_act = float(official_sync.get("zariman_act") or 0.0)
        z_exp = float(official_sync.get("zariman_exp") or 0.0)
        if z_exp > now_ts:
            # Advance first so corpus/grineer parity matches the current 150-min slot
            rolled = advance_cycle_to_now(cycle, now=now)
            act_dt = datetime.fromtimestamp(z_act if z_act > 0 else (z_exp - 9000.0), tz=timezone.utc)
            exp_dt = datetime.fromtimestamp(z_exp, tz=timezone.utc)
            return (
                CycleInfo(
                    key=rolled.key,
                    name_zh=rolled.name_zh,
                    name_en=rolled.name_en,
                    state_raw=rolled.state_raw,
                    activation_utc=act_dt,
                    expiry_utc=exp_dt,
                    extra_note=rolled.extra_note,
                    highlight_alert=False,
                ),
                True,
            )
    return cycle, False


def parse_worldstate_payload(
    raw: Dict[str, Any],
    *,
    lang: str = "zh_CN",
    from_cache: bool = False,
    fetched_at_utc: Optional[datetime] = None,
    source_label: str = "WarframeStatus",
    clock_offset_sec: float = 0.0,
    now: Optional[datetime] = None,
) -> WorldstateSnapshot:
    """Parse WarframeStatus `/pc` JSON payload into a clean `WorldstateSnapshot`."""
    base_now = now or datetime.now(tz=timezone.utc)
    eff_offset = float(clock_offset_sec or 0.0)
    official_sync = raw.get("_officialSync") if isinstance(raw.get("_officialSync"), dict) else None
    now_utc = base_now + timedelta(seconds=eff_offset) if abs(eff_offset) >= 0.001 else base_now
    upstream_ts = parse_iso_utc(raw.get("timestamp"))
    fetched = fetched_at_utc or upstream_ts or base_now
    snap = WorldstateSnapshot(
        fetched_at_utc=fetched,
        from_cache=from_cache,
        source_label="Cache" if from_cache else source_label,
        clock_offset_sec=eff_offset,
        upstream_timestamp_utc=upstream_ts,
        official_synced=bool(official_sync),
        raw_payload=raw,
    )

    # 1. Open-World & Planet Time Cycles
    cycle_specs = (
        ("cetusCycle", "cetus", "夜灵平野 (希图斯)", "Plains of Eidolon (Cetus)"),
        ("vallisCycle", "vallis", "奥布山谷 (福尔图娜)", "Orb Vallis (Fortuna)"),
        ("cambionCycle", "cambion", "魔胎之境 (火卫二)", "Cambion Drift (Deimos)"),
        ("duviriCycle", "duviri", "双衍王境 (螺旋)", "Duviri Spiral"),
        ("zarimanCycle", "zariman", "扎里曼号", "Zariman Ten Zero"),
        ("earthCycle", "earth", "地球常规节点", "Earth"),
    )
    any_official_cycle = False
    for field_name, ckey, zh_name, en_name in cycle_specs:
        cobj = raw.get(field_name)
        if not isinstance(cobj, dict):
            continue
        state_raw = str(cobj.get("state") or "").strip().lower()
        activation = parse_iso_utc(cobj.get("activation"))
        expiry = parse_iso_utc(cobj.get("expiry"))
        extra = ""
        if ckey == "duviri":
            for ch in cobj.get("choices") or []:
                if isinstance(ch, dict) and str(ch.get("category") or "").lower() == "hard":
                    items = [
                        localize_circuit_incarnon(str(x), lang)
                        for x in (ch.get("choices") or [])
                        if str(x).strip()
                    ]
                    if items:
                        lbl = "钢铁回廊灵化：" if lang in ("zh_CN", "zh_TW") else "SP Circuit: "
                        extra = lbl + " / ".join(items[:5])
                        break
        cyc = CycleInfo(
            key=ckey,
            name_zh=zh_name,
            name_en=en_name,
            state_raw=state_raw,
            activation_utc=activation,
            expiry_utc=expiry,
            extra_note=extra,
            highlight_alert=(ckey == "cetus" and state_raw == "night"),
        )
        if official_sync:
            cyc, snapped = _apply_official_cycle_sync(cyc, official_sync, now=now_utc)
            if snapped:
                any_official_cycle = True
        cyc = advance_cycle_to_now(cyc, now=now_utc)
        snap.cycles.append(cyc)
    if any_official_cycle:
        snap.official_synced = True

    # 2. Void Trader (Baro Ki'Teer)
    vt = raw.get("voidTrader")
    if isinstance(vt, dict):
        act = parse_iso_utc(vt.get("activation"))
        exp = parse_iso_utc(vt.get("expiry"))
        inv_raw = vt.get("inventory") or []
        inv: List[VoidTraderItem] = []
        for it in inv_raw:
            if isinstance(it, dict):
                nm = str(it.get("item") or "").strip()
                if nm:
                    inv.append(
                        VoidTraderItem(
                            item=nm,
                            ducats=_safe_int(it.get("ducats"), 0),
                            credits=_safe_int(it.get("credits"), 0),
                            unique_name=str(it.get("uniqueName") or it.get("unique_name") or "").strip(),
                        )
                    )
        is_act = bool(vt.get("active")) or (
            act is not None and exp is not None and act <= now_utc < exp
        )
        snap.void_trader = VoidTraderInfo(
            character=str(vt.get("character") or "Baro Ki'Teer"),
            location=str(vt.get("location") or ""),
            is_active=is_act,
            activation_utc=act,
            expiry_utc=exp,
            inventory=inv,
        )

    # 3. Sortie
    so = raw.get("sortie")
    if isinstance(so, dict) and (so.get("variants") or so.get("missions")):
        steps: List[MissionStep] = []
        for v in (so.get("variants") or so.get("missions") or []):
            if isinstance(v, dict):
                steps.append(
                    MissionStep(
                        mission_type=str(v.get("missionType") or v.get("type") or ""),
                        node=str(v.get("node") or ""),
                        modifier=str(v.get("modifier") or ""),
                    )
                )
        snap.sortie = SortieInfo(
            boss=str(so.get("boss") or ""),
            faction=str(so.get("faction") or ""),
            expiry_utc=parse_iso_utc(so.get("expiry")),
            steps=steps,
        )

    # 4. Archon Hunt
    ah = raw.get("archonHunt")
    if isinstance(ah, dict) and ah.get("missions"):
        boss_raw = str(ah.get("boss") or "")
        shard_zh = ""
        shard_key = ""
        shard_key_map = {"amar": "crimson", "nira": "amber", "boreal": "azure"}
        for k_arch, sh_txt in ARCHON_SHARD_ZH.items():
            if k_arch in boss_raw.lower():
                shard_zh = sh_txt
                shard_key = shard_key_map.get(k_arch, "")
                break
        ah_steps = [
            MissionStep(
                mission_type=str(m.get("type") or m.get("missionType") or ""),
                node=str(m.get("node") or ""),
            )
            for m in (ah.get("missions") or [])
            if isinstance(m, dict)
        ]
        snap.archon_hunt = ArchonHuntInfo(
            boss=boss_raw,
            shard_zh=shard_zh,
            shard_key=shard_key,
            expiry_utc=parse_iso_utc(ah.get("expiry")),
            steps=ah_steps,
        )

    # 4b. Weekly Archimedea (深层科研 Deep Archimedea + 时光科研 Temporal Archimedea)
    # Deduplicate by `kind` (API may emit both current + upcoming/duplicate entries for CT_LAB / CT_HEX)
    arch_raw_list = raw.get("archimedeas") or []
    if isinstance(arch_raw_list, list):
        seen_arch: Dict[str, Tuple[int, float, int, ArchimedeaInfo]] = {}
        for ar in arch_raw_list:
            if not isinstance(ar, dict):
                continue
            exp_utc = parse_iso_utc(ar.get("expiry"))
            if is_expired(exp_utc, now=now_utc):
                continue
            act_utc = parse_iso_utc(ar.get("activation"))
            raw_type = str(ar.get("typeKey") or ar.get("type") or "")
            kind = re.sub(r"\s+", "", raw_type).upper()
            if kind == "CT_LAB":
                t_zh, t_en = "深层科研 · 解剖圣所", "Deep Archimedea (Sanctum Anatomica)"
            elif kind == "CT_HEX":
                t_zh, t_en = "时光科研 · 1999 霍瓦尼亚", "Temporal Archimedea (Höllvania)"
            else:
                t_zh, t_en = f"每周科研 ({kind})", f"Archimedea ({kind})"

            missions: List[ArchimedeaMission] = []
            for ms in ar.get("missions") or []:
                if not isinstance(ms, dict):
                    continue
                mtype = str(ms.get("missionTypeKey") or ms.get("missionType") or "").strip()
                if kind == "CT_LAB" and mtype == "Defense":
                    mtype = "Mirror Defense"
                dev_obj = ms.get("deviation")
                dev: Optional[ArchimedeaModifier] = None
                if isinstance(dev_obj, dict):
                    dk = str(dev_obj.get("key") or "").strip()
                    dname, ddesc = localize_archimedea_modifier(
                        dk,
                        str(dev_obj.get("name") or ""),
                        str(dev_obj.get("description") or ""),
                        lang=lang,
                    )
                    dev = ArchimedeaModifier(key=dk, name=dname, description=ddesc, is_hard=False)
                risks: List[ArchimedeaModifier] = []
                for rk in ms.get("risks") or []:
                    if not isinstance(rk, dict):
                        continue
                    rk_key = str(rk.get("key") or "").strip()
                    rname, rdesc = localize_archimedea_modifier(
                        rk_key,
                        str(rk.get("name") or ""),
                        str(rk.get("description") or ""),
                        lang=lang,
                    )
                    risks.append(
                        ArchimedeaModifier(
                            key=rk_key,
                            name=rname,
                            description=rdesc,
                            is_hard=bool(rk.get("isHard", False)),
                        )
                    )
                missions.append(ArchimedeaMission(mission_type=mtype, deviation=dev, risks=risks))

            pmods: List[ArchimedeaModifier] = []
            for pm in ar.get("personalModifiers") or []:
                if not isinstance(pm, dict):
                    continue
                pk = str(pm.get("key") or "").strip()
                pname, pdesc = localize_archimedea_modifier(
                    pk,
                    str(pm.get("name") or ""),
                    str(pm.get("description") or ""),
                    lang=lang,
                )
                pmods.append(ArchimedeaModifier(key=pk, name=pname, description=pdesc))

            if missions or pmods:
                info = ArchimedeaInfo(
                    kind=kind,
                    title_zh=t_zh,
                    title_en=t_en,
                    expiry_utc=exp_utc,
                    missions=missions,
                    personal_modifiers=pmods,
                )
                # Prefer currently active entry -> earlier expiry (current week) -> richer details
                is_active_rank = 0 if (act_utc is None or act_utc <= now_utc) else 1
                exp_rank = exp_utc.timestamp() if exp_utc is not None else float("inf")
                richness = -(len(missions) * 10 + sum(len(m.risks) for m in missions) + len(pmods))
                cand_key = (is_active_rank, exp_rank, richness)
                prev = seen_arch.get(kind)
                if prev is None or cand_key < prev[:3]:
                    seen_arch[kind] = (is_active_rank, exp_rank, richness, info)
        snap.archimedeas = [v[3] for v in seen_arch.values()]
        snap.archimedeas.sort(key=lambda a: (0 if a.kind == "CT_LAB" else (1 if a.kind == "CT_HEX" else 2)))

    # 5. Void Fissures (prefer live DE official ActiveMissions when synced, plus Void Storms)
    ws_fissures_raw = [f for f in (raw.get("fissures") or []) if isinstance(f, dict)]
    official_active_missions = (
        official_sync.get("active_missions")
        if official_sync and isinstance(official_sync.get("active_missions"), list)
        else None
    )
    if official_active_missions:
        ws_by_id: Dict[str, Dict[str, Any]] = {}
        for f in ws_fissures_raw:
            fid = str(f.get("id") or "").strip()
            if fid and not f.get("isStorm"):
                ws_by_id[fid] = f
        for am in official_active_missions:
            if not isinstance(am, dict):
                continue
            raw_node = str(am.get("node") or "").strip()
            act_ms = am.get("activation_ms")
            exp_ms = am.get("expiry_ms")
            if not raw_node or not isinstance(exp_ms, (int, float)) or exp_ms <= 0:
                continue
            if isinstance(act_ms, (int, float)) and act_ms > 0:
                act = datetime.fromtimestamp(float(act_ms) / 1000.0, tz=timezone.utc)
                if act > now_utc:
                    continue
            exp = datetime.fromtimestamp(float(exp_ms) / 1000.0, tz=timezone.utc)
            if exp <= now_utc:
                continue
            mod_key = str(am.get("modifier") or "").strip()
            tier, tnum = _OFFICIAL_TIER_MAP.get(mod_key, (mod_key, 99))
            mtype = _map_official_mission_type(str(am.get("mission_type") or ""))
            oid = str(am.get("id") or "").strip()
            ws_hit = ws_by_id.get(oid) if oid else None
            if raw_node in TAU_NODE_OVERRIDES or _TAU_NODE_CODE_RE.match(raw_node):
                norm_node, norm_enemy = resolve_tau_node(raw_node, "")
            elif ws_hit is not None and str(ws_hit.get("node") or "").strip():
                norm_node, norm_enemy = resolve_official_node(
                    str(ws_hit.get("node") or ""),
                    str(ws_hit.get("enemy") or ""),
                )
            else:
                norm_node, norm_enemy = resolve_official_node(raw_node, "")
            mtype = resolve_tau_mission_type(raw_node, norm_node, mtype)
            snap.fissures.append(
                FissureInfo(
                    node=norm_node,
                    mission_type=mtype,
                    enemy=norm_enemy,
                    tier=tier,
                    tier_num=tnum,
                    is_hard=bool(am.get("hard", False)),
                    is_storm=False,
                    expiry_utc=exp,
                )
            )
        # Retain Void Storms from WarframeStatus (ActiveMissions only covers non-Railjack fissures)
        for f in ws_fissures_raw:
            if f.get("expired") or not f.get("isStorm"):
                continue
            act = parse_iso_utc(f.get("activation"))
            if act is not None and act > now_utc:
                continue
            exp = parse_iso_utc(f.get("expiry"))
            if exp is not None and exp <= now_utc:
                continue
            tier = str(f.get("tier") or "")
            tnum = _safe_int(f.get("tierNum"), TIER_ORDER.get(tier, 99))
            norm_node, norm_enemy = resolve_tau_node(
                str(f.get("node") or ""),
                str(f.get("enemy") or ""),
            )
            snap.fissures.append(
                FissureInfo(
                    node=norm_node,
                    mission_type=str(f.get("missionType") or ""),
                    enemy=norm_enemy,
                    tier=tier,
                    tier_num=tnum,
                    is_hard=bool(f.get("isHard", False)),
                    is_storm=True,
                    expiry_utc=exp,
                )
            )
    else:
        for f in ws_fissures_raw:
            if f.get("expired"):
                continue
            act = parse_iso_utc(f.get("activation"))
            if act is not None and act > now_utc:
                continue
            exp = parse_iso_utc(f.get("expiry"))
            if exp is not None and exp <= now_utc:
                continue
            tier = str(f.get("tier") or "")
            tnum = _safe_int(f.get("tierNum"), TIER_ORDER.get(tier, 99))
            raw_ws_node = str(f.get("node") or "")
            norm_node, norm_enemy = resolve_tau_node(
                raw_ws_node,
                str(f.get("enemy") or ""),
            )
            mtype = resolve_tau_mission_type(
                raw_ws_node,
                norm_node,
                str(f.get("missionType") or ""),
            )
            snap.fissures.append(
                FissureInfo(
                    node=norm_node,
                    mission_type=mtype,
                    enemy=norm_enemy,
                    tier=tier,
                    tier_num=tnum,
                    is_hard=bool(f.get("isHard", False)),
                    is_storm=bool(f.get("isStorm", False)),
                    expiry_utc=exp,
                )
            )
    snap.fissures.sort(
        key=lambda x: (
            TIER_ORDER.get(x.tier, x.tier_num if x.tier_num > 0 else 99),
            1 if x.is_storm else 0,
            1 if x.is_hard else 0,
            x.mission_type,
        )
    )

    # 6. Invasions (non-completed only)
    for inv in raw.get("invasions") or []:
        if not isinstance(inv, dict) or inv.get("completed"):
            continue
        att = inv.get("attacker") if isinstance(inv.get("attacker"), dict) else {}
        dfn = inv.get("defender") if isinstance(inv.get("defender"), dict) else {}
        att_rew = _extract_reward_summary(att.get("reward") or inv.get("attackerReward"))
        def_rew = _extract_reward_summary(dfn.get("reward") or inv.get("defenderReward"))
        try:
            comp_pct = max(0.0, min(100.0, float(inv.get("completion") or 0.0)))
        except Exception:
            comp_pct = 0.0
        snap.invasions.append(
            InvasionInfo(
                node=str(inv.get("node") or ""),
                desc=str(inv.get("desc") or ""),
                attacker_faction=str(att.get("faction") or inv.get("attackingFaction") or ""),
                attacker_reward=att_rew,
                defender_faction=str(dfn.get("faction") or inv.get("defendingFaction") or ""),
                defender_reward=def_rew,
                completion_pct=comp_pct,
                vs_infested=bool(inv.get("vsInfested", inv.get("vsInfestation", False))),
            )
        )

    # 7. Alerts
    for al in raw.get("alerts") or []:
        if not isinstance(al, dict) or al.get("expired"):
            continue
        ms = al.get("mission") if isinstance(al.get("mission"), dict) else {}
        snap.alerts.append(
            AlertInfo(
                description=str(ms.get("description") or al.get("tag") or "Alert"),
                node=str(ms.get("node") or ""),
                mission_type=str(ms.get("type") or ""),
                faction=str(ms.get("faction") or ""),
                reward=_extract_reward_summary(ms.get("reward")),
                expiry_utc=parse_iso_utc(al.get("expiry")),
            )
        )

    # 7b. Kuva Siphon / Kuva Flood (optional public `kuva` array from WarframeStatus API)
    for km in raw.get("kuva") or []:
        if not isinstance(km, dict) or km.get("expired"):
            continue
        node = str(km.get("node") or km.get("nodeKey") or "").strip()
        if not node:
            continue
        exp = parse_iso_utc(km.get("expiry"))
        if exp is not None and exp <= now_utc:
            continue
        act = parse_iso_utc(km.get("activation"))
        raw_type = str(km.get("type") or km.get("missionType") or km.get("typeKey") or "").strip()
        type_lc = raw_type.lower()
        is_flood = bool(
            km.get("isFlood")
            or km.get("flood")
            or ("flood" in type_lc)
            or ("flood" in str(km.get("typeKey") or "").lower())
        )
        snap.kuva.append(
            KuvaMissionInfo(
                node=node,
                mission_type=raw_type or "Capture",
                enemy=str(km.get("enemy") or km.get("faction") or "Grineer"),
                is_flood=is_flood,
                archwing=bool(km.get("archwing", False)),
                sharkwing=bool(km.get("sharkwing", False)),
                activation_utc=act,
                expiry_utc=exp,
            )
        )
    snap.kuva.sort(
        key=lambda x: (
            0 if x.is_flood else 1,
            x.expiry_utc.timestamp() if x.expiry_utc is not None else float("inf"),
            x.node,
        )
    )

    # 8. Open-World & Hub Bounties ONLY (Classic 6 Relay Syndicates removed; deduplicated; Normal + SP combined)
    seen_hubs: Dict[str, SyndicateInfo] = {}
    seen_hub_rank: Dict[str, Tuple[int, float]] = {}
    tau_fornax_exp: Optional[datetime] = None
    is_zh = lang in ("zh_CN", "zh_TW")
    for syn in raw.get("syndicateMissions") or []:
        if not isinstance(syn, dict):
            continue
        name = str(syn.get("syndicate") or "").strip()
        if not name or name.lower() in CLASSIC_SIX_SYNDICATES:
            continue
        exp_utc = parse_iso_utc(syn.get("expiry"))
        if name == "TauFornaxSyndicate" and exp_utc is not None:
            if tau_fornax_exp is None or (exp_utc > now_utc and (tau_fornax_exp <= now_utc or exp_utc < tau_fornax_exp)):
                tau_fornax_exp = exp_utc
        raw_jobs = [j for j in (syn.get("jobs") or []) if isinstance(j, dict) and str(j.get("type") or "").strip()]
        if not raw_jobs:
            continue
        act_utc = parse_iso_utc(syn.get("activation"))
        # Deduplicate upcoming/expired rotations: prefer currently active (0) -> upcoming (1) -> expired (2)
        is_exp = exp_utc is not None and exp_utc <= now_utc
        is_future = act_utc is not None and act_utc > now_utc
        rank = (2 if is_exp else (1 if is_future else 0), exp_utc.timestamp() if exp_utc else float("inf"))
        if name in seen_hubs and rank >= seen_hub_rank[name]:
            continue
        seen_hub_rank[name] = rank

        bjobs: List[BountyJob] = []
        for j in raw_jobs:
            jtype = str(j.get("type") or "").strip()
            lvs = j.get("enemyLevels") or []
            min_lv = int(lvs[0]) if len(lvs) >= 1 and str(lvs[0]).isdigit() else 0
            max_lv = int(lvs[1]) if len(lvs) >= 2 and str(lvs[1]).isdigit() else min_lv
            diff = "sp" if min_lv >= 100 else "normal"
            if min_lv > 0 and max_lv > min_lv:
                lv_str = f"Lv {min_lv}-{max_lv}"
            elif min_lv > 0:
                lv_str = f"Lv {min_lv}"
            else:
                lv_str = ""
            st_stages = [int(x) for x in (j.get("standingStages") or []) if str(x).isdigit()]
            st_sum = sum(st_stages)
            st_str = ""
            if st_sum > 0:
                if name == "Entrati":
                    st_str = f"{st_sum} 母亲代币" if is_zh else f"{st_sum} Tokens"
                else:
                    st_str = f"{st_sum:,} 声望" if is_zh else f"{st_sum:,} Rep"
            bjobs.append(
                BountyJob(
                    title=jtype,
                    mission_type="",
                    node_name="",
                    difficulty=diff,
                    level_range=lv_str,
                    standing_reward=st_str,
                )
            )
        seen_hubs[name] = SyndicateInfo(
            syndicate=name,
            job_titles=[bj.title for bj in bjobs],
            jobs=bjobs,
            node_count=0,
            expiry_utc=exp_utc,
        )

    # Supplement Zariman (羽化之穹), Cavia (解剖圣所), and 1999 Hex (霍瓦尼亚) from oracle.browse.wf/bounty-cycle
    oracle = raw.get("_oracleBounties")
    if isinstance(oracle, dict):
        ob_exp: Optional[datetime] = None
        raw_exp_ms = oracle.get("expiry")
        if isinstance(raw_exp_ms, (int, float)) and raw_exp_ms > 0:
            try:
                ob_exp = datetime.fromtimestamp(float(raw_exp_ms) / 1000.0, tz=timezone.utc)
            except Exception:
                ob_exp = None
        ob_map = oracle.get("bounties") if isinstance(oracle.get("bounties"), dict) else {}
        oracle_specs = (
            ("ZarimanSyndicate", "The Holdfasts", ZARIMAN_TIER_SPECS),
            ("EntratiLabSyndicate", "Cavia", CAVIA_TIER_SPECS),
            ("HexSyndicate", "The Hex", HEX_TIER_SPECS),
            # Reserved hook: auto-activates once oracle.browse.wf/bounty-cycle adds TauFornaxSyndicate
            ("TauFornaxSyndicate", "TauFornaxSyndicate", TAU_FORNAX_TIER_SPECS),
        )
        for okey, syn_name, tier_specs in oracle_specs:
            items = ob_map.get(okey)
            if not isinstance(items, list) or not items:
                continue
            bjobs = []
            for idx, it in enumerate(items):
                if not isinstance(it, dict):
                    continue
                node_code = str(it.get("node") or "").strip()
                if node_code in SOLNODE_BOUNTY_INFO:
                    n_zh, n_en, mtype = SOLNODE_BOUNTY_INFO[node_code]
                elif node_code in TAU_NODE_OVERRIDES:
                    n_zh, n_en, _pl_en, _fac = TAU_NODE_OVERRIDES[node_code]
                    mtype = str(it.get("missionType") or "").strip()
                else:
                    n_zh, n_en, mtype = (node_code, node_code, str(it.get("missionType") or "").strip())
                node_disp = n_zh if is_zh else n_en
                chal = _translate_oracle_challenge(str(it.get("challenge") or ""), lang)
                ally = _extract_protoframe_ally(str(it.get("ally") or ""), lang)
                lv_str = ""
                rew_str = ""
                if idx < len(tier_specs):
                    lv_str = f"Lv {tier_specs[idx][0]}"
                    rew_str = tier_specs[idx][1] if is_zh else tier_specs[idx][2]
                bjobs.append(
                    BountyJob(
                        title=node_disp,
                        mission_type=mtype,
                        node_name=node_disp,
                        difficulty="",
                        level_range=lv_str,
                        standing_reward=rew_str,
                        ally=ally,
                        challenge_hint=chal,
                    )
                )
            if bjobs:
                seen_hubs[syn_name] = SyndicateInfo(
                    syndicate=syn_name,
                    job_titles=[bj.title for bj in bjobs],
                    jobs=bjobs,
                    node_count=0,
                    expiry_utc=ob_exp,
                )

    # Fallback rotation timer for Tau Fornax Syndicate until oracle.browse.wf exposes its job list
    if "TauFornaxSyndicate" not in seen_hubs:
        if tau_fornax_exp is None:
            official_sync = raw.get("_officialSync")
            if isinstance(official_sync, dict):
                raw_tf_exp = official_sync.get("tau_fornax_exp")
                if isinstance(raw_tf_exp, (int, float)) and raw_tf_exp > 1_500_000_000:
                    try:
                        tau_fornax_exp = datetime.fromtimestamp(float(raw_tf_exp), tz=timezone.utc)
                    except Exception:
                        tau_fornax_exp = None
        if tau_fornax_exp is not None:
            seen_hubs["TauFornaxSyndicate"] = SyndicateInfo(
                syndicate="TauFornaxSyndicate",
                job_titles=[],
                jobs=[],
                node_count=0,
                expiry_utc=tau_fornax_exp,
            )

    snap.syndicates = sorted(
        seen_hubs.values(),
        key=lambda s: (HUB_SYNDICATE_ORDER.get(s.syndicate, 99), s.syndicate),
    )

    # 9. Nightwave
    nw = raw.get("nightwave")
    if isinstance(nw, dict) and (nw.get("activeChallenges") or nw.get("season")):
        chals: List[NightwaveChallenge] = []
        for ch in nw.get("activeChallenges") or []:
            if not isinstance(ch, dict):
                continue
            chals.append(
                NightwaveChallenge(
                    title=str(ch.get("title") or ""),
                    desc=str(ch.get("desc") or ""),
                    reputation=_safe_int(ch.get("reputation"), 0),
                    is_daily=bool(ch.get("isDaily", False)),
                    is_elite=bool(ch.get("isElite", False)),
                    expiry_utc=parse_iso_utc(ch.get("expiry")),
                    unique_name=str(ch.get("uniqueName") or ch.get("id") or ""),
                )
            )
        chals.sort(key=lambda c: (-c.reputation, 0 if c.is_elite else (2 if c.is_daily else 1)))
        snap.nightwave = NightwaveInfo(
            season=_safe_int(nw.get("season"), 0),
            tag=str(nw.get("tag") or ""),
            expiry_utc=parse_iso_utc(nw.get("expiry")),
            challenges=chals,
        )

    # 10. Timed Events
    for ev in raw.get("events") or []:
        if not isinstance(ev, dict) or ev.get("expired"):
            continue
        rew_parts: List[str] = []
        for r in ev.get("rewards") or []:
            s = _extract_reward_summary(r)
            if s:
                rew_parts.append(s)
        for step in ev.get("interimSteps") or []:
            if isinstance(step, dict):
                s = _extract_reward_summary(step.get("reward"))
                if s:
                    rew_parts.append(s)
        deduped_rewards = dedupe_reward_tokens(rew_parts)
        snap.events.append(
            WorldEventInfo(
                description=str(ev.get("description") or ev.get("tooltip") or "Event"),
                tooltip=str(ev.get("tooltip") or ""),
                node=str(ev.get("node") or ""),
                rewards=" + ".join(deduped_rewards),
                expiry_utc=parse_iso_utc(ev.get("expiry")),
                event_id=str(ev.get("id") or ""),
            )
        )

    # 11. Daily Deals (Darvo)
    for dd in raw.get("dailyDeals") or []:
        if not isinstance(dd, dict):
            continue
        snap.daily_deals.append(
            DailyDealInfo(
                item=str(dd.get("item") or ""),
                original_price=_safe_int(dd.get("originalPrice"), 0),
                sale_price=_safe_int(dd.get("salePrice"), 0),
                discount=_safe_int(dd.get("discount"), 0),
                total=_safe_int(dd.get("total"), 0),
                sold=_safe_int(dd.get("sold"), 0),
                expiry_utc=parse_iso_utc(dd.get("expiry")),
            )
        )

    # 12. Steel Path Weekly Reward (Teshin)
    sp = raw.get("steelPath")
    if isinstance(sp, dict):
        cur = sp.get("currentReward") if isinstance(sp.get("currentReward"), dict) else {}
        if cur.get("name"):
            snap.steel_path = SteelPathInfo(
                reward_name=str(cur.get("name") or ""),
                cost=_safe_int(cur.get("cost"), 0),
                expiry_utc=parse_iso_utc(sp.get("expiry")),
            )

    # 13. Official News (prefer Chinese translation when UI is Chinese; newest first)
    use_zh_news = lang in ("zh_CN", "zh_TW")
    news_items: List[NewsItem] = []
    for n in raw.get("news") or []:
        if not isinstance(n, dict):
            continue
        trans = n.get("translations") if isinstance(n.get("translations"), dict) else {}
        msg = ""
        if use_zh_news:
            msg = str(trans.get("zh") or trans.get("tc") or "").strip()
        if not msg:
            msg = str(n.get("message") or trans.get("en") or "").strip()
        if not msg:
            continue
        news_items.append(
            NewsItem(
                message=msg,
                link=str(n.get("link") or "").strip(),
                date_utc=parse_iso_utc(n.get("date")),
                priority=bool(n.get("priority", False)),
            )
        )
    news_items.sort(
        key=lambda x: (
            1 if x.priority else 0,
            x.date_utc.timestamp() if x.date_utc else 0.0,
        ),
        reverse=True,
    )
    snap.news = news_items[:12]

    # 14. Duviri Circuit (无尽回廊 — Normal 3 Warframes + Steel Path 5 Incarnon Genesis Adapters)
    duv_raw = raw.get("duviriCycle")
    if isinstance(duv_raw, dict) and isinstance(duv_raw.get("choices"), list):
        norm_frames: List[str] = []
        norm_frames_en: List[str] = []
        sp_incarnons: List[str] = []
        sp_incarnons_en: List[str] = []
        for ch_grp in duv_raw.get("choices") or []:
            if not isinstance(ch_grp, dict):
                continue
            cat = str(ch_grp.get("category") or ch_grp.get("categoryKey") or "").lower()
            items = [str(x).strip() for x in (ch_grp.get("choices") or []) if str(x).strip()]
            if "normal" in cat:
                norm_frames = [localize_warframe_name(x, lang) for x in items]
                norm_frames_en = [localize_warframe_name(x, "en") for x in items]
            elif "hard" in cat:
                sp_incarnons = [localize_circuit_incarnon(x, lang) for x in items]
                sp_incarnons_en = [localize_circuit_incarnon(x, "en") for x in items]
        if norm_frames or sp_incarnons:
            snap.circuit = CircuitInfo(
                normal_frames=norm_frames,
                steel_path_incarnons=sp_incarnons,
                expiry_utc=compute_next_weekly_reset_utc(now_utc),
                normal_frames_en=norm_frames_en,
                steel_path_incarnons_en=sp_incarnons_en,
            )

    # 15. The Descendia (沉沦之地 — 21-floor weekly gauntlet + Normal & Steel Path rewards)
    wiki_extras = raw.get("_wikiExtras") if isinstance(raw.get("_wikiExtras"), dict) else {}
    wiki_desc_rewards = (
        wiki_extras.get("descendia_rewards")
        if isinstance(wiki_extras.get("descendia_rewards"), dict)
        else {}
    )
    desc_raw = raw.get("descendia")
    if isinstance(desc_raw, dict):
        d_floors: List[DescendiaFloor] = []
        norm_rews: List[str] = []
        sp_rews: List[str] = []
        for ch in desc_raw.get("challenges") or []:
            if not isinstance(ch, dict):
                continue
            fl_idx = _safe_int(ch.get("index"), 0)
            mtype = localize_descendia_mission(str(ch.get("typeKey") or ch.get("type") or ""), lang)
            raw_chal = str(ch.get("challenge") or ch.get("challengeKey") or "").strip()
            chal_name = localize_descendia_challenge(raw_chal, lang)
            wr = wiki_desc_rewards.get(str(fl_idx))
            nr = localize_item_name(str(wr[0]), lang) if isinstance(wr, list) and len(wr) >= 1 and wr[0] else ""
            sr = localize_item_name(str(wr[1]), lang) if isinstance(wr, list) and len(wr) >= 2 and wr[1] else ""
            if nr:
                norm_rews.append(f"#{fl_idx} {nr}")
            if sr:
                sp_rews.append(f"#{fl_idx} {sr}")
            d_floors.append(
                DescendiaFloor(
                    index=fl_idx,
                    mission_type=mtype,
                    challenge=chal_name,
                    normal_reward=nr,
                    steel_path_reward=sr,
                )
            )
        d_floors.sort(key=lambda f: f.index)
        has_live_desc = bool(norm_rews or sp_rews)
        snap.descendia = DescendiaInfo(
            expiry_utc=parse_iso_utc(desc_raw.get("expiry")) or compute_next_weekly_reset_utc(now_utc),
            total_floors=len(d_floors) or 21,
            floors=d_floors,
            normal_rewards_summary=norm_rews,
            steel_path_rewards_summary=sp_rews,
            is_live_rewards=has_live_desc,
        )

    # 16. 1999 POM-2 Calendar (季节、待办挑战、大奖 2 选 1、覆写增益)
    cal_raw = raw.get("calendar")
    if isinstance(cal_raw, dict):
        c_days: List[CalendarDay] = []
        for d in cal_raw.get("days") or []:
            if not isinstance(d, dict):
                continue
            evs: List[CalendarEventItem] = []
            for ev in d.get("events") or []:
                if not isinstance(ev, dict):
                    continue
                etype = str(ev.get("type") or "").strip()
                if etype == "To Do":
                    ch = ev.get("challenge") if isinstance(ev.get("challenge"), dict) else {}
                    evs.append(
                        CalendarEventItem(
                            event_type="To Do",
                            title=str(ch.get("title") or "").strip(),
                            description=str(ch.get("description") or "").strip(),
                        )
                    )
                elif "Prize" in etype or ev.get("reward"):
                    raw_r = str(ev.get("reward") or "").strip()
                    loc_r = localize_calendar_reward(raw_r, lang)
                    if loc_r == raw_r:
                        loc_r = localize_item_name(raw_r, lang)
                    evs.append(CalendarEventItem(event_type="Big Prize!", title=loc_r, reward=loc_r))
                elif etype == "Override" or isinstance(ev.get("upgrade"), dict):
                    up = ev.get("upgrade") if isinstance(ev.get("upgrade"), dict) else {}
                    evs.append(
                        CalendarEventItem(
                            event_type="Override",
                            title=str(up.get("title") or "").strip(),
                            description=str(up.get("description") or "").strip().replace("\n", " · "),
                        )
                    )
            if evs:
                date_str = str(d.get("date") or "")[:10]
                c_days.append(CalendarDay(date_str=date_str, events=evs))
        snap.calendar = CalendarInfo(
            season=str(cal_raw.get("season") or "").strip(),
            year_iteration=_safe_int(cal_raw.get("yearIteration"), 0),
            expiry_utc=parse_iso_utc(cal_raw.get("expiry")) or compute_next_weekly_reset_utc(now_utc),
            days=c_days,
        )

    # 17. Coda (Eleanor), Tenet (Ergo Glast), and live weekly Acrithis offerings
    coda_rot, tenet_rot = build_coda_and_tenet_rotations(wiki_extras, lang=lang, now=now_utc)
    snap.coda_rotation = coda_rot
    snap.tenet_rotation = tenet_rot
    raw_ac = wiki_extras.get("acrithis_items") if isinstance(wiki_extras, dict) else None
    if isinstance(raw_ac, list):
        snap.acrithis_items = [str(x).strip() for x in raw_ac if str(x).strip()]
    raw_natah = wiki_extras.get("natahgasa_items") if isinstance(wiki_extras, dict) else None
    if isinstance(raw_natah, list):
        snap.natahgasa_items = [
            x for x in raw_natah
            if (isinstance(x, dict) and str(x.get("name") or "").strip())
            or (isinstance(x, str) and x.strip())
        ]
    wiki_b3 = str(wiki_extras.get("bird3_shard") or "").strip() if isinstance(wiki_extras, dict) else ""
    snap.bird3_shard_key = compute_bird3_shard_key(now_utc, wiki_shard_key=wiki_b3)

    # 18. Prime Resurgence (Varzia / PrimeVaultTraders) from official worldState.php sync
    official_sync_raw = raw.get("_officialSync") if isinstance(raw.get("_officialSync"), dict) else {}
    pvt_raw = official_sync_raw.get("prime_vault_trader")
    if isinstance(pvt_raw, dict):
        act_ms = float(pvt_raw.get("activation_ms") or 0.0)
        exp_ms = float(pvt_raw.get("expiry_ms") or 0.0)
        snap.prime_vault_trader = PrimeVaultTraderInfo(
            node=str(pvt_raw.get("node") or "Maroo's Bazaar"),
            activation_utc=datetime.fromtimestamp(act_ms / 1000.0, tz=timezone.utc) if act_ms > 0 else None,
            expiry_utc=datetime.fromtimestamp(exp_ms / 1000.0, tz=timezone.utc) if exp_ms > 0 else None,
            relic_paths=[str(p) for p in (pvt_raw.get("relic_paths") or []) if str(p).strip()],
            manifest_items=[str(p) for p in (pvt_raw.get("manifest_items") or []) if str(p).strip()],
        )

    return snap


def load_cached_worldstate(
    lang: str = "zh_CN",
    cache_path: Optional[str | Path] = None,
) -> Optional[WorldstateSnapshot]:
    """Load last cached Worldstate JSON from disk so offline/initial view is never blank."""
    path = Path(cache_path) if cache_path else DEFAULT_WORLDSTATE_CACHE_PATH
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        payload = raw.get("payload") if isinstance(raw.get("payload"), dict) else raw
        fetched = parse_iso_utc(raw.get("fetched_at_iso"))
        clock_off = float(raw.get("clock_offset_sec") or 0.0)
        snap = parse_worldstate_payload(
            payload,
            lang=lang,
            from_cache=True,
            fetched_at_utc=fetched,
            clock_offset_sec=clock_off,
        )
        # Load cached Steel Path Incursions from disk (zero network call)
        try:
            sp_cpath = get_data_dir() / SP_INCURSIONS_CACHE_FILENAME
            if sp_cpath.is_file():
                sp_obj = json.loads(sp_cpath.read_text(encoding="utf-8"))
                if isinstance(sp_obj, dict) and isinstance(sp_obj.get("text"), str):
                    inc_items, inc_reset = parse_sp_incursions_text(
                        sp_obj["text"],
                        now_utc=snap.aligned_now_utc(),
                    )
                    snap.sp_incursions = inc_items
                    snap.sp_incursions_reset_utc = inc_reset
        except Exception:
            pass
        return snap
    except Exception:
        return None


def _save_worldstate_cache(
    payload: Dict[str, Any],
    cache_path: Optional[str | Path] = None,
    *,
    clock_offset_sec: float = 0.0,
) -> None:
    path = Path(cache_path) if cache_path else DEFAULT_WORLDSTATE_CACHE_PATH
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        now_iso = datetime.now(tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        tmp = path.with_suffix(path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(
                {
                    "fetched_at_iso": now_iso,
                    "clock_offset_sec": round(float(clock_offset_sec), 3),
                    "payload": payload,
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        tmp.replace(path)
    except Exception:
        pass


def _parse_http_date_header(date_hdr: Optional[str]) -> Optional[datetime]:
    if not date_hdr:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(date_hdr)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


def _needs_official_cycle_sync(raw: Dict[str, Any], *, aligned_now: datetime) -> bool:
    """Return True if WarframeStatus snapshot timestamp is stale or any open-world cycle has expired."""
    up_ts = parse_iso_utc(raw.get("timestamp"))
    if up_ts is not None and (aligned_now - up_ts).total_seconds() >= UPSTREAM_STALE_TRIGGER_SEC:
        return True
    for field_name in ("cetusCycle", "vallisCycle", "cambionCycle", "duviriCycle", "zarimanCycle", "earthCycle"):
        cobj = raw.get(field_name)
        if isinstance(cobj, dict):
            exp = parse_iso_utc(cobj.get("expiry"))
            if exp is not None and exp <= aligned_now:
                return True
    return False


def _ms_to_iso_utc(ms_val: Any) -> str:
    try:
        ms = float(ms_val or 0.0)
        if ms <= 0.0:
            return ""
        return datetime.fromtimestamp(ms / 1000.0, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except Exception:
        return ""


def _extract_oid_date_ms(obj: Any) -> float:
    if not isinstance(obj, dict):
        return 0.0
    try:
        return float(((obj.get("$date") or {}).get("$numberLong")) or 0.0)
    except Exception:
        return 0.0


def _extract_official_sync_from_payload(data: Dict[str, Any]) -> Dict[str, Any]:
    """Extract `_officialSync` (ActiveMissions, PrimeVaultTraders, Syndicate anchors) from raw `worldState.php`."""
    if not isinstance(data, dict):
        return {}
    sync: Dict[str, Any] = {}
    raw_t = data.get("Time")
    if isinstance(raw_t, (int, float)) and raw_t > 1_500_000_000:
        sync["server_time"] = float(raw_t)

    tag_map = {
        "CetusSyndicate": ("cetus_act", "cetus_exp"),
        "EntratiSyndicate": ("entrati_act", "entrati_exp"),
        "ZarimanSyndicate": ("zariman_act", "zariman_exp"),
        "SolarisSyndicate": ("solaris_act", "solaris_exp"),
        "TauFornaxSyndicate": ("tau_fornax_act", "tau_fornax_exp"),
    }
    for sm in data.get("SyndicateMissions") or []:
        if not isinstance(sm, dict):
            continue
        tag = str(sm.get("Tag") or "")
        if tag not in tag_map:
            continue
        act_k, exp_k = tag_map[tag]
        act_ms = _extract_oid_date_ms(sm.get("Activation"))
        exp_ms = _extract_oid_date_ms(sm.get("Expiry"))
        if act_ms > 0:
            sync[act_k] = act_ms / 1000.0
        if exp_ms > 0:
            sync[exp_k] = exp_ms / 1000.0

    active_missions: List[Dict[str, Any]] = []
    for am in data.get("ActiveMissions") or []:
        if not isinstance(am, dict):
            continue
        node = str(am.get("Node") or "").strip()
        if not node:
            continue
        act_ms = _extract_oid_date_ms(am.get("Activation"))
        exp_ms = _extract_oid_date_ms(am.get("Expiry"))
        if exp_ms <= 0:
            continue
        oid = str((am.get("_id") or {}).get("$oid") or "").strip() if isinstance(am.get("_id"), dict) else ""
        active_missions.append(
            {
                "id": oid,
                "node": node,
                "mission_type": str(am.get("MissionType") or "").strip(),
                "modifier": str(am.get("Modifier") or "").strip(),
                "hard": bool(am.get("Hard", False)),
                "activation_ms": act_ms,
                "expiry_ms": exp_ms,
            }
        )
    if active_missions:
        sync["active_missions"] = active_missions

    pvt_list = data.get("PrimeVaultTraders") or []
    if isinstance(pvt_list, list) and pvt_list:
        t0 = pvt_list[0] if isinstance(pvt_list[0], dict) else {}
        if t0:
            p_act = _extract_oid_date_ms(t0.get("Activation"))
            p_exp = _extract_oid_date_ms(t0.get("Expiry"))
            relic_paths: List[str] = []
            manifest_items: List[str] = []
            seen_rel_paths: Set[str] = set()
            for mf_key in ("Manifest", "EvergreenManifest"):
                for entry in t0.get(mf_key) or []:
                    if not isinstance(entry, dict):
                        continue
                    it_type = str(entry.get("ItemType") or "").strip()
                    if not it_type:
                        continue
                    manifest_items.append(it_type)
                    if "Projection" in it_type and it_type not in seen_rel_paths:
                        seen_rel_paths.add(it_type)
                        relic_paths.append(it_type)
            sync["prime_vault_trader"] = {
                "node": str(t0.get("Node") or "Maroo's Bazaar"),
                "activation_ms": p_act,
                "expiry_ms": p_exp,
                "relic_paths": relic_paths,
                "manifest_items": manifest_items,
            }
    return sync


def _fetch_official_worldstate_raw(
    *,
    timeout: int = OFFICIAL_SYNC_TIMEOUT_SEC,
    force_probe: bool = False,
    official_fetcher: Optional[Callable[[str, int], Dict[str, Any]]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any], Optional[float], str, str]:
    """Fetch raw `worldState.php` with automatic failover across `OFFICIAL_WORLDSTATE_SOURCES`.

    Returns `(raw_data, official_sync, server_offset, hit_label_zh, hit_label_en)`.
    """
    ordered = _SOURCE_HEALTH.order_candidates(OFFICIAL_WORLDSTATE_SOURCES, force_probe=force_probe)
    last_exc: Optional[Exception] = None
    for label_zh, label_en, url in ordered:
        try:
            date_utc: Optional[datetime] = None
            local_before = time.time()
            if official_fetcher is not None:
                data = official_fetcher(url, timeout)
            else:
                req = urllib.request.Request(
                    url,
                    headers={
                        "Accept": "application/json",
                        "Accept-Encoding": "gzip",
                        "User-Agent": "RivenLens/3.0",
                    },
                )
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    raw_bytes = resp.read()
                    if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                        raw_bytes = gzip.decompress(raw_bytes)
                    date_utc = _parse_http_date_header(resp.headers.get("Date"))
                data = json.loads(raw_bytes.decode("utf-8", errors="replace"))
            local_after = time.time()
            local_mid = (local_before + local_after) / 2.0

            if not isinstance(data, dict) or not any(
                k in data for k in ("ActiveMissions", "SyndicateMissions", "VoidTraders", "Sorties", "Time")
            ):
                raise RuntimeError("Invalid official worldState.php payload")

            sync = _extract_official_sync_from_payload(data)
            server_offset: Optional[float] = None
            if date_utc is not None:
                server_offset = date_utc.timestamp() - local_mid
            elif "server_time" in sync:
                server_offset = float(sync["server_time"]) - local_mid

            _SOURCE_HEALTH.record_success(url)
            return data, sync, server_offset, label_zh, label_en
        except Exception as exc:
            _SOURCE_HEALTH.record_failure(url, str(exc))
            last_exc = exc

    raise RuntimeError(f"All official worldState.php sources failed: {last_exc}") from last_exc


def _fetch_official_worldstate_sync(
    timeout: int = OFFICIAL_SYNC_TIMEOUT_SEC,
    *,
    force_probe: bool = False,
) -> Tuple[Dict[str, Any], Optional[float]]:
    """Fetch DE's official `worldState.php` (with multi-source failover) for live sync."""
    _raw, sync, offset, _lzh, _len = _fetch_official_worldstate_raw(
        timeout=timeout,
        force_probe=force_probe,
    )
    return sync, offset


OFFICIAL_LOTUS_ITEM_EN: Dict[str, str] = {
    # Full ItemType paths (lowercased)
    "/lotus/types/items/research/energycomponent": "Fieldron",
    "/lotus/types/items/research/chemcomponent": "Detonite Injector",
    "/lotus/types/items/research/biocomponent": "Mutagen Mass",
    "/lotus/types/items/miscitems/infestedaladcoordinate": "Mutalist Alad V Nav Coordinate",
    "/lotus/types/items/miscitems/infestedaladcoordinateb": "Mutalist Alad V Nav Coordinate",
    "/lotus/types/items/miscitems/mutalistaladvcoordinate": "Mutalist Alad V Nav Coordinate",
    # Tail class names (lowercased)
    "energycomponent": "Fieldron",
    "chemcomponent": "Detonite Injector",
    "biocomponent": "Mutagen Mass",
    "infestedaladcoordinate": "Mutalist Alad V Nav Coordinate",
    "mutalistaladvcoordinate": "Mutalist Alad V Nav Coordinate",
    "orokincatalystblueprint": "Orokin Catalyst Blueprint",
    "orokinreactorblueprint": "Orokin Reactor Blueprint",
    "formablueprint": "Forma Blueprint",
    "utilityunlockerblueprint": "Exilus Warframe Adapter Blueprint",
    "weaponutilityunlockerblueprint": "Exilus Weapon Adapter Blueprint",
    "exilusadapterblueprint": "Exilus Warframe Adapter Blueprint",
    "exilusweaponadapterblueprint": "Exilus Weapon Adapter Blueprint",
    "alertium": "Nitain Extract",
    "orokincell": "Orokin Cell",
    "kavatgene": "Kavat Genetic Code",
    "kavatgeneticcode": "Kavat Genetic Code",
    "kubrowegg": "Kubrow Egg",
    "voidtrace": "Void Traces",
}


def _resolve_official_lotus_item_en(raw_path: str) -> str:
    """Resolve a raw DE `worldState.php` `ItemType` path to its official English item name.

    Prevents internal class names like `EnergyComponent` / `ChemComponent` / `BioComponent`
    from leaking as camelCase strings (`Energy Component`) and ensures Wiki image preview
    receives the canonical English title (`Fieldron`, `Detonite Injector`, `Mutagen Mass`).
    """
    s = str(raw_path or "").strip()
    if not s:
        return ""
    norm_full = s.replace("/StoreItems/", "/", 1).lower()
    if norm_full in OFFICIAL_LOTUS_ITEM_EN:
        return OFFICIAL_LOTUS_ITEM_EN[norm_full]
    tail = s.rsplit("/", 1)[-1] if "/" in s else s
    tail_low = tail.lower()
    if tail_low in OFFICIAL_LOTUS_ITEM_EN:
        return OFFICIAL_LOTUS_ITEM_EN[tail_low]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", tail).strip()


def _normalize_invasion_loc_tag(raw_tag: str, lang: str = "zh_CN") -> str:
    """Normalize DE `worldState.php` Invasion `LocTag` into clean Chinese (or friendly English)."""
    s = str(raw_tag or "").strip()
    if not s:
        return ""
    tail = s.rsplit("/", 1)[-1] if "/" in s else s
    cleaned = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", tail).strip()
    low = cleaned.lower()
    is_zh = lang in ("zh_CN", "zh_TW")

    if "phorid" in low:
        return "Infested 爆发（Phorid 刺杀）" if is_zh else "Phorid Manifestation"
    if "corpus" in low and ("invasion" in low or "siege" in low or "generic" in low):
        return "Corpus 进攻" if is_zh else "Corpus Siege"
    if "grineer" in low and ("invasion" in low or "offensive" in low or "generic" in low):
        return "Grineer 进攻" if is_zh else "Grineer Offensive"
    if "infested" in low and ("invasion" in low or "outbreak" in low or "generic" in low):
        return "Infested 爆发" if is_zh else "Infested Outbreak"
    return localize_event_desc(cleaned, lang) if is_zh else cleaned


def synthesize_warframestat_payload_from_official(
    official_data: Dict[str, Any],
    official_sync: Dict[str, Any],
    *,
    lang: str = "zh_CN",
    now_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Convert raw DE `worldState.php` into a WarframeStatus-compatible payload for seamless failover.

    Ensures Fissures, Baro Ki'Teer, Varzia/Resurgence, Sortie, Archon Hunt, Alerts,
    Invasions, Open-World Cycles, Events, Daily Deals, and News remain live even when
    `api.warframestat.us` is completely unreachable.
    """
    now = now_utc or datetime.now(tz=timezone.utc)
    now_ts = now.timestamp()
    sol_nodes = _load_sol_nodes()

    def _node_label(node_code: str) -> str:
        code = str(node_code or "").strip()
        if code in TAU_NODE_OVERRIDES:
            _nzh, nen, pen, _fac = TAU_NODE_OVERRIDES[code]
            return f"{nen} ({pen})"
        if code in sol_nodes:
            nen, _nzh, pen, _fac = sol_nodes[code]
            return f"{nen} ({pen})" if pen else nen
        return code

    def _clean_lotus_name(raw_path: str) -> str:
        return _resolve_official_lotus_item_en(raw_path)

    payload: Dict[str, Any] = {
        "timestamp": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "_officialSync": official_sync,
        "fissures": [],  # Populated directly from `_officialSync["active_missions"]` in parse_worldstate_payload
    }

    # 1. Open-world cycles (Cetus / Cambion / Zariman anchored by official_sync; Vallis deterministic)
    cetus_exp = float(official_sync.get("cetus_exp") or 0.0)
    if cetus_exp > now_ts:
        night_start = cetus_exp - 3000.0
        is_day = now_ts < night_start
        payload["cetusCycle"] = {
            "state": "day" if is_day else "night",
            "isDay": is_day,
            "activation": _ms_to_iso_utc((cetus_exp - 9000.0 if is_day else night_start) * 1000.0),
            "expiry": _ms_to_iso_utc((night_start if is_day else cetus_exp) * 1000.0),
        }
    entrati_exp = float(official_sync.get("entrati_exp") or cetus_exp)
    if entrati_exp > now_ts:
        vome_start = entrati_exp - 3000.0
        is_fass = now_ts < vome_start
        payload["cambionCycle"] = {
            "active": "fass" if is_fass else "vome",
            "state": "fass" if is_fass else "vome",
            "activation": _ms_to_iso_utc((entrati_exp - 9000.0 if is_fass else vome_start) * 1000.0),
            "expiry": _ms_to_iso_utc((vome_start if is_fass else entrati_exp) * 1000.0),
        }
    zariman_exp = float(official_sync.get("zariman_exp") or 0.0)
    if zariman_exp > now_ts:
        payload["zarimanCycle"] = {
            "state": "corpus",
            "isCorpus": True,
            "activation": _ms_to_iso_utc((zariman_exp - 9000.0) * 1000.0),
            "expiry": _ms_to_iso_utc(zariman_exp * 1000.0),
        }
    # Orb Vallis deterministic cycle (26m40s = 1600s; warm = 400s, cold = 1200s; epoch 2018-11-10T08:13:48Z)
    vallis_epoch = 1541837628.0
    v_elapsed = (now_ts - vallis_epoch) % 1600.0
    v_is_warm = v_elapsed < 400.0
    v_start = now_ts - v_elapsed if v_is_warm else now_ts - (v_elapsed - 400.0)
    v_end = v_start + (400.0 if v_is_warm else 1200.0)
    payload["vallisCycle"] = {
        "state": "warm" if v_is_warm else "cold",
        "isWarm": v_is_warm,
        "activation": _ms_to_iso_utc(v_start * 1000.0),
        "expiry": _ms_to_iso_utc(v_end * 1000.0),
    }

    # 2. Void Trader (Baro Ki'Teer)
    vts = official_data.get("VoidTraders") or []
    if isinstance(vts, list) and vts and isinstance(vts[0], dict):
        vt0 = vts[0]
        act_ms = _extract_oid_date_ms(vt0.get("Activation"))
        exp_ms = _extract_oid_date_ms(vt0.get("Expiry"))
        inv_list: List[Dict[str, Any]] = []
        for entry in vt0.get("Manifest") or []:
            if not isinstance(entry, dict):
                continue
            uid = str(entry.get("ItemType") or "").strip()
            inv_list.append(
                {
                    "item": _clean_lotus_name(uid),
                    "uniqueName": uid,
                    "ducats": int(entry.get("PrimePrice") or 0),
                    "credits": int(entry.get("RegularPrice") or 0),
                }
            )
        payload["voidTrader"] = {
            "character": str(vt0.get("Character") or "Baro Ki'Teer"),
            "location": _node_label(str(vt0.get("Node") or "")),
            "active": (act_ms / 1000.0) <= now_ts < (exp_ms / 1000.0) if exp_ms > 0 else bool(inv_list),
            "activation": _ms_to_iso_utc(act_ms),
            "expiry": _ms_to_iso_utc(exp_ms),
            "inventory": inv_list,
        }

    # 3. Sortie
    sorties = official_data.get("Sorties") or []
    if isinstance(sorties, list) and sorties and isinstance(sorties[0], dict):
        s0 = sorties[0]
        variants: List[Dict[str, Any]] = []
        for v in s0.get("Variants") or []:
            if not isinstance(v, dict):
                continue
            mt = _OFFICIAL_MISSION_TYPE_MAP.get(str(v.get("missionType") or ""), str(v.get("missionType") or ""))
            mod = str(v.get("modifierType") or "").replace("SORTIE_MODIFIER_", "").replace("_", " ").title()
            variants.append({"missionType": mt, "node": _node_label(str(v.get("node") or "")), "modifier": mod})
        payload["sortie"] = {
            "boss": str(s0.get("Boss") or "").replace("SORTIE_BOSS_", "").replace("_", " ").title(),
            "faction": "",
            "expiry": _ms_to_iso_utc(_extract_oid_date_ms(s0.get("Expiry"))),
            "variants": variants,
        }

    # 4. Archon Hunt (LiteSorties)
    lites = official_data.get("LiteSorties") or []
    if isinstance(lites, list) and lites and isinstance(lites[0], dict):
        l0 = lites[0]
        missions: List[Dict[str, Any]] = []
        for m in l0.get("Missions") or []:
            if not isinstance(m, dict):
                continue
            mt = _OFFICIAL_MISSION_TYPE_MAP.get(str(m.get("missionType") or ""), str(m.get("missionType") or ""))
            missions.append({"type": mt, "node": _node_label(str(m.get("node") or ""))})
        payload["archonHunt"] = {
            "boss": str(l0.get("Boss") or "").replace("SORTIE_BOSS_", "").replace("_", " ").title(),
            "faction": "Narmer",
            "expiry": _ms_to_iso_utc(_extract_oid_date_ms(l0.get("Expiry"))),
            "missions": missions,
        }

    # 4b. Weekly Archimedea (Conquests -> CT_LAB Deep Archimedea + CT_HEX Temporal Archimedea)
    conquests = official_data.get("Conquests") or []
    if isinstance(conquests, list) and conquests:
        arch_out: List[Dict[str, Any]] = []
        for cq in conquests:
            if not isinstance(cq, dict):
                continue
            ctype = str(cq.get("Type") or "").strip()
            if not ctype:
                continue
            act_iso = _ms_to_iso_utc(_extract_oid_date_ms(cq.get("Activation")))
            exp_iso = _ms_to_iso_utc(_extract_oid_date_ms(cq.get("Expiry")))
            cq_missions: List[Dict[str, Any]] = []
            for ms in cq.get("Missions") or []:
                if not isinstance(ms, dict):
                    continue
                raw_mt = str(ms.get("missionType") or "").strip()
                mt = _OFFICIAL_MISSION_TYPE_MAP.get(raw_mt.upper(), _OFFICIAL_MISSION_TYPE_MAP.get(raw_mt, raw_mt))
                diffs = ms.get("difficulties") or []
                norm_diff: Optional[Dict[str, Any]] = None
                hard_diff: Optional[Dict[str, Any]] = None
                for d in diffs:
                    if not isinstance(d, dict):
                        continue
                    dt = str(d.get("type") or "").strip().upper()
                    if dt == "CD_NORMAL":
                        norm_diff = d
                    elif dt == "CD_HARD":
                        hard_diff = d
                dev_key = str(
                    (norm_diff or {}).get("deviation")
                    or (hard_diff or {}).get("deviation")
                    or ""
                ).strip()
                dev_obj = {"key": dev_key, "name": "", "description": ""} if dev_key else None
                norm_risks = [str(r).strip() for r in ((norm_diff or {}).get("risks") or []) if str(r).strip()]
                hard_risks = [str(r).strip() for r in ((hard_diff or {}).get("risks") or []) if str(r).strip()]
                norm_set = set(norm_risks)
                risks_out: List[Dict[str, Any]] = []
                seen_r: Set[str] = set()
                for rk in norm_risks:
                    if rk not in seen_r:
                        seen_r.add(rk)
                        risks_out.append({"key": rk, "name": "", "description": "", "isHard": False})
                for rk in hard_risks:
                    if rk not in seen_r:
                        seen_r.add(rk)
                        risks_out.append({"key": rk, "name": "", "description": "", "isHard": rk not in norm_set})
                cq_missions.append(
                    {
                        "missionType": mt,
                        "missionTypeKey": mt,
                        "deviation": dev_obj,
                        "risks": risks_out,
                    }
                )
            pmods_out: List[Dict[str, Any]] = []
            for var_key in cq.get("Variables") or []:
                vk = str(var_key or "").strip()
                if vk:
                    pmods_out.append({"key": vk, "name": "", "description": ""})
            if cq_missions or pmods_out:
                arch_out.append(
                    {
                        "typeKey": ctype,
                        "type": ctype,
                        "activation": act_iso,
                        "expiry": exp_iso,
                        "missions": cq_missions,
                        "personalModifiers": pmods_out,
                    }
                )
        if arch_out:
            payload["archimedeas"] = arch_out

    # 5. Alerts
    alerts_out: List[Dict[str, Any]] = []
    for al in official_data.get("Alerts") or []:
        if not isinstance(al, dict):
            continue
        mi = al.get("MissionInfo") if isinstance(al.get("MissionInfo"), dict) else {}
        mr = mi.get("missionReward") if isinstance(mi.get("missionReward"), dict) else {}
        items_list = [_clean_lotus_name(x) for x in (mr.get("items") or []) if x]
        for ci in mr.get("countedItems") or []:
            if isinstance(ci, dict) and ci.get("ItemType"):
                cnt = int(ci.get("ItemCount") or 1)
                nm = _clean_lotus_name(str(ci.get("ItemType")))
                items_list.append(f"{cnt}x {nm}" if cnt > 1 else nm)
        mt = _OFFICIAL_MISSION_TYPE_MAP.get(str(mi.get("missionType") or ""), str(mi.get("missionType") or ""))
        alerts_out.append(
            {
                "id": str((al.get("_id") or {}).get("$oid") or ""),
                "activation": _ms_to_iso_utc(_extract_oid_date_ms(al.get("Activation"))),
                "expiry": _ms_to_iso_utc(_extract_oid_date_ms(al.get("Expiry"))),
                "mission": {
                    "node": _node_label(str(mi.get("location") or "")),
                    "type": mt,
                    "faction": str(mi.get("faction") or "").replace("FC_", "").title(),
                    "minEnemyLevel": int(mi.get("minEnemyLevel") or 0),
                    "maxEnemyLevel": int(mi.get("maxEnemyLevel") or 0),
                    "reward": {
                        "credits": int(mr.get("credits") or 0),
                        "asString": " + ".join(items_list) if items_list else (f"{int(mr.get('credits') or 0):,}cr" if mr.get("credits") else ""),
                        "items": items_list,
                    },
                },
            }
        )
    payload["alerts"] = alerts_out

    # 6. Invasions
    invs_out: List[Dict[str, Any]] = []
    for inv in official_data.get("Invasions") or []:
        if not isinstance(inv, dict) or inv.get("Completed"):
            continue
        def _fmt_inv_rew(rew_obj: Any) -> Dict[str, Any]:
            if not isinstance(rew_obj, dict):
                return {"asString": ""}
            parts: List[str] = []
            for ci in rew_obj.get("countedItems") or []:
                if isinstance(ci, dict) and ci.get("ItemType"):
                    cnt = int(ci.get("ItemCount") or 1)
                    nm = _clean_lotus_name(str(ci.get("ItemType")))
                    parts.append(f"{cnt}x {nm}" if cnt > 1 else nm)
            return {"asString": " + ".join(parts)}
        cnt = int(inv.get("Count") or 0)
        goal = max(1, int(inv.get("Goal") or 1))
        vs_inf = "INFESTATION" in str(inv.get("Faction") or "").upper() or "INFESTATION" in str(inv.get("DefenderFaction") or "").upper()
        comp = ((cnt + goal) / (2.0 * goal) * 100.0) if not vs_inf else (100.0 - abs(cnt) / goal * 100.0)
        invs_out.append(
            {
                "id": str((inv.get("_id") or {}).get("$oid") or ""),
                "node": _node_label(str(inv.get("Node") or "")),
                "desc": _normalize_invasion_loc_tag(str(inv.get("LocTag") or ""), lang),
                "attackingFaction": str(inv.get("Faction") or "").replace("FC_", "").title(),
                "defendingFaction": str(inv.get("DefenderFaction") or "").replace("FC_", "").title(),
                "attackerReward": _fmt_inv_rew(inv.get("AttackerReward")),
                "defenderReward": _fmt_inv_rew(inv.get("DefenderReward")),
                "completion": max(0.0, min(100.0, round(comp, 1))),
                "vsInfested": vs_inf,
                "completed": False,
            }
        )
    payload["invasions"] = invs_out

    # 7. Daily Deals (Darvo)
    deals_out: List[Dict[str, Any]] = []
    for dd in official_data.get("DailyDeals") or []:
        if not isinstance(dd, dict):
            continue
        orig_p = int(dd.get("OriginalPrice") or 0)
        sale_p = int(dd.get("SalePrice") or 0)
        disc = int(round((1.0 - sale_p / orig_p) * 100)) if orig_p > 0 else 0
        deals_out.append(
            {
                "item": _clean_lotus_name(str(dd.get("StoreItem") or "")),
                "originalPrice": orig_p,
                "salePrice": sale_p,
                "discount": disc,
                "total": int(dd.get("AmountTotal") or 0),
                "sold": int(dd.get("AmountSold") or 0),
                "expiry": _ms_to_iso_utc(_extract_oid_date_ms(dd.get("Expiry"))),
            }
        )
    payload["dailyDeals"] = deals_out

    # 8. News (Events in DE worldState.php)
    news_out: List[Dict[str, Any]] = []
    for ev in official_data.get("Events") or []:
        if not isinstance(ev, dict):
            continue
        msgs = ev.get("Messages") or []
        msg_txt = ""
        lang_prefs = ("zh", "en") if lang in ("zh_CN", "zh_TW") else ("en", "zh")
        for pref in lang_prefs:
            for m in msgs:
                if isinstance(m, dict) and str(m.get("LanguageCode") or "").lower().startswith(pref):
                    msg_txt = str(m.get("Message") or "").strip()
                    break
            if msg_txt:
                break
        if msg_txt:
            news_out.append(
                {
                    "id": str((ev.get("_id") or {}).get("$oid") or ""),
                    "message": msg_txt,
                    "link": str(ev.get("Prop") or ""),
                    "date": _ms_to_iso_utc(_extract_oid_date_ms(ev.get("Date"))),
                }
            )
    payload["news"] = news_out
    return payload


@dataclass
class _SourceFetchResult:
    """Single upstream source fetch outcome for concurrent WorldState merging."""

    name: str
    label_zh: str
    label_en: str
    url: str
    health_key: str
    kind: str  # "official" | "aggregated" | "arbitration"
    priority: int
    ok: bool = False
    http_status: str = "ERR"
    elapsed_ms: int = 0
    error: str = ""
    raw_data: Optional[Dict[str, Any]] = None
    official_sync: Optional[Dict[str, Any]] = None
    clock_offset: Optional[float] = None
    snapshot: Optional[WorldstateSnapshot] = None
    arb_current: Optional[Dict[str, Any]] = None
    arb_upcoming_count: int = 0
    arb_schedule: Optional[Any] = None


def _extract_realtime_arbitration(raw: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Extract live arbitration mission dict from WarframeStatus raw payload when present."""
    if not isinstance(raw, dict):
        return None
    arb = raw.get("arbitration")
    if isinstance(arb, dict) and (arb.get("node") or arb.get("type") or arb.get("expiry")):
        return {
            "node": str(arb.get("node") or ""),
            "type": str(arb.get("type") or ""),
            "enemy": str(arb.get("enemy") or ""),
            "expiry": str(arb.get("expiry") or ""),
            "source": "realtime",
        }
    return None


def _snapshot_module_counts(
    snap: Optional[WorldstateSnapshot],
    *,
    arb_count: int = 0,
) -> Dict[str, int]:
    """Count parsed items across the 11 canonical WorldState modules for comparison logging."""
    if snap is None:
        return {
            "fissures": 0,
            "arbitration": arb_count,
            "sortie": 0,
            "archonHunt": 0,
            "circuit": 0,
            "deepArchimedea": 0,
            "temporalArchimedea": 0,
            "voidTrader": 0,
            "vaultTrader": 0,
            "invasions": 0,
            "cycles": 0,
        }
    deep_cnt = sum(1 for a in snap.archimedeas if a.kind == "CT_LAB" and (a.missions or a.personal_modifiers))
    temp_cnt = sum(1 for a in snap.archimedeas if a.kind == "CT_HEX" and (a.missions or a.personal_modifiers))
    circuit_cnt = (
        len(snap.circuit.normal_frames) + len(snap.circuit.steel_path_incarnons)
        if snap.circuit is not None
        else 0
    )
    vt_cnt = (
        max(1, len(snap.void_trader.inventory))
        if snap.void_trader is not None
        else 0
    )
    vault_cnt = (
        max(1, len(snap.prime_vault_trader.relic_paths))
        if snap.prime_vault_trader is not None
        else 0
    )
    return {
        "fissures": len(snap.fissures),
        "arbitration": arb_count,
        "sortie": len(snap.sortie.steps) if (snap.sortie and snap.sortie.steps) else (1 if snap.sortie else 0),
        "archonHunt": (
            len(snap.archon_hunt.steps)
            if (snap.archon_hunt and snap.archon_hunt.steps)
            else (1 if snap.archon_hunt else 0)
        ),
        "circuit": circuit_cnt,
        "deepArchimedea": deep_cnt,
        "temporalArchimedea": temp_cnt,
        "voidTrader": vt_cnt,
        "vaultTrader": vault_cnt,
        "invasions": len(snap.invasions),
        "cycles": len(snap.cycles),
    }


def _format_merge_comparison_log(results: Sequence[_SourceFetchResult]) -> str:
    """Build a concise `[WorldStateMerge]` comparison log across all fetched sources."""
    lines: List[str] = ["[WorldStateMerge] Multi-source fetch comparison:"]
    for res in results:
        status_tag = f"OK({res.http_status})" if res.ok else f"FAIL({res.http_status})"
        if res.kind == "arbitration":
            detail = (
                f"arbitration={res.arb_upcoming_count}"
                if res.ok
                else f"err={res.error[:80]}"
            )
            lines.append(f"  - {res.name}: {status_tag} {res.elapsed_ms}ms | {detail}")
            continue
        if not res.ok:
            lines.append(f"  - {res.name}: {status_tag} {res.elapsed_ms}ms | err={res.error[:80]}")
            continue
        arb_n = 1 if res.arb_current else 0
        cnts = _snapshot_module_counts(res.snapshot, arb_count=arb_n)
        summary = " ".join(f"{k}={v}" for k, v in cnts.items())
        lines.append(f"  - {res.name}: {status_tag} {res.elapsed_ms}ms | {summary}")
    return "\n".join(lines)


def _fissure_dedup_key(f: FissureInfo) -> Tuple[str, str, str, bool, bool]:
    return (
        (f.node or "").strip().lower(),
        (f.mission_type or "").strip().lower(),
        (f.tier or "").strip().lower(),
        bool(f.is_hard),
        bool(f.is_storm),
    )


def merge_worldstate_snapshots(
    results: Sequence[_SourceFetchResult],
    *,
    fetched_at_utc: Optional[datetime] = None,
    clock_offset_sec: float = 0.0,
) -> WorldstateSnapshot:
    """Field-level complementary merge across all succeeded WorldState sources (never overwrite non-empty with empty)."""
    now_dt = fetched_at_utc or datetime.now(tz=timezone.utc)
    world_ok = [r for r in results if r.ok and r.kind in ("official", "aggregated") and r.snapshot is not None]
    arb_ok = [r for r in results if r.ok and r.kind == "arbitration"]
    if not world_ok:
        raise RuntimeError("No succeeded WorldState source available for merge")

    # Priority ordering:
    # - Official sources first (DE Official CDN -> DE Dynamic -> browse.wf) for canonical accuracy
    # - Aggregated sources (Mirror -> WarframeStatus) as complementary fallback/enrichment
    official_ok = sorted([r for r in world_ok if r.kind == "official"], key=lambda r: r.priority)
    agg_ok = sorted([r for r in world_ok if r.kind == "aggregated"], key=lambda r: r.priority)
    official_first = official_ok + agg_ok
    agg_first = agg_ok + official_ok

    # Determine primary display metadata (preserve existing failover UI semantics)
    primary_meta = agg_ok[0] if agg_ok else official_ok[0]
    if primary_meta.kind == "aggregated":
        source_label = primary_meta.name
        used_fallback = primary_meta.name != "WarframeStatus"
        source_disp_zh = "自定义备用源" if primary_meta.name == "Mirror" else "PC 国际服实时同步"
        source_disp_en = "Custom Mirror" if primary_meta.name == "Mirror" else "PC Live Sync"
    else:
        source_label = primary_meta.label_en
        used_fallback = True
        source_disp_zh = primary_meta.label_zh
        source_disp_en = primary_meta.label_en

    base_snap = official_first[0].snapshot
    assert base_snap is not None
    merged = WorldstateSnapshot(
        fetched_at_utc=now_dt,
        from_cache=False,
        source_label=source_label,
        clock_offset_sec=clock_offset_sec,
        upstream_timestamp_utc=next(
            (r.snapshot.upstream_timestamp_utc for r in official_first if r.snapshot and r.snapshot.upstream_timestamp_utc),
            None,
        ),
        official_synced=bool(official_ok) or any(bool(r.snapshot and r.snapshot.official_synced) for r in world_ok),
        used_fallback_source=used_fallback,
        source_display_zh=source_disp_zh,
        source_display_en=source_disp_en,
        raw_payload=next((r.snapshot.raw_payload for r in agg_first if r.snapshot and r.snapshot.raw_payload), None),
    )
    sources_meta: Dict[str, str] = {}

    # 1. Fissures: prefer official source with richest list; supplement from WarframeStatus/others if empty or sparse
    best_off_fiss = max(official_ok, key=lambda r: len(r.snapshot.fissures), default=None) if official_ok else None
    best_agg_fiss = max(agg_ok, key=lambda r: len(r.snapshot.fissures), default=None) if agg_ok else None
    fiss_list: List[FissureInfo] = []
    fiss_seen: set[Tuple[str, str, str, bool, bool]] = set()
    fiss_sources: List[str] = []

    def _absorb_fissures(res_item: Optional[_SourceFetchResult]) -> None:
        if res_item is None or res_item.snapshot is None:
            return
        added = 0
        for f in res_item.snapshot.fissures:
            dk = _fissure_dedup_key(f)
            if dk not in fiss_seen:
                fiss_seen.add(dk)
                fiss_list.append(f)
                added += 1
        if added > 0 and res_item.name not in fiss_sources:
            fiss_sources.append(res_item.name)

    off_fiss_cnt = len(best_off_fiss.snapshot.fissures) if (best_off_fiss and best_off_fiss.snapshot) else 0
    agg_fiss_cnt = len(best_agg_fiss.snapshot.fissures) if (best_agg_fiss and best_agg_fiss.snapshot) else 0
    if best_off_fiss is not None and off_fiss_cnt > 0:
        _absorb_fissures(best_off_fiss)
        has_norm = any((not f.is_hard and not f.is_storm) for f in fiss_list)
        has_sp = any((f.is_hard and not f.is_storm) for f in fiss_list)
        has_storm = any(f.is_storm for f in fiss_list)
        need_supplement = (
            off_fiss_cnt < 5
            or (agg_fiss_cnt >= off_fiss_cnt + 3)
            or (not (has_norm and has_sp and has_storm) and agg_fiss_cnt > 0)
        )
        if need_supplement:
            for extra in official_ok + agg_ok:
                if extra is not best_off_fiss:
                    _absorb_fissures(extra)
    else:
        for extra in agg_ok + official_ok:
            _absorb_fissures(extra)

    fiss_list.sort(key=lambda f: (f.is_storm, f.is_hard, f.tier_num, f.node))
    merged.fissures = fiss_list
    if fiss_sources:
        sources_meta["fissures"] = "+".join(fiss_sources)

    # 2. Arbitration: live current mission from realtime source + upcoming schedule from arbitration source
    live_arb_res = next((r for r in agg_first if r.arb_current), None)
    arb_sched_res = arb_ok[0] if arb_ok else None
    arb_parts: List[str] = []
    arb_payload: Dict[str, Any] = {}
    if live_arb_res is not None and live_arb_res.arb_current:
        arb_payload["current"] = dict(live_arb_res.arb_current)
        arb_parts.append(live_arb_res.name)
    if arb_sched_res is not None and arb_sched_res.arb_schedule is not None:
        sched = arb_sched_res.arb_schedule
        arb_payload["upcoming_count"] = int(arb_sched_res.arb_upcoming_count)
        try:
            cur_slot = sched.current_slot()
            if cur_slot is not None and "current" not in arb_payload:
                arb_payload["current"] = {
                    "node": cur_slot.node_code,
                    "source": "schedule",
                }
        except Exception:
            pass
        arb_parts.append(arb_sched_res.name)
    if arb_payload:
        merged.arbitration = arb_payload
        sources_meta["arbitration"] = "+".join(arb_parts)

    # 3. Sortie (official first, non-empty steps preferred)
    sortie_pick = next(
        (r for r in official_first if r.snapshot and r.snapshot.sortie and r.snapshot.sortie.steps),
        None,
    ) or next((r for r in official_first if r.snapshot and r.snapshot.sortie), None)
    if sortie_pick and sortie_pick.snapshot:
        merged.sortie = sortie_pick.snapshot.sortie
        sources_meta["sortie"] = sortie_pick.name

    # 4. Archon Hunt (official first, non-empty steps preferred)
    archon_pick = next(
        (r for r in official_first if r.snapshot and r.snapshot.archon_hunt and r.snapshot.archon_hunt.steps),
        None,
    ) or next((r for r in official_first if r.snapshot and r.snapshot.archon_hunt), None)
    if archon_pick and archon_pick.snapshot:
        merged.archon_hunt = archon_pick.snapshot.archon_hunt
        sources_meta["archonHunt"] = archon_pick.name

    # 5. Circuit (Duviri): prefer non-empty frames/incarnons (official first, aggregated fallback)
    def _circuit_score(r: _SourceFetchResult) -> int:
        c = r.snapshot.circuit if r.snapshot else None
        if c is None:
            return 0
        return len(c.normal_frames) + len(c.steel_path_incarnons)

    circuit_pick = next((r for r in official_first if _circuit_score(r) > 0), None) or next(
        (r for r in official_first if r.snapshot and r.snapshot.circuit is not None),
        None,
    )
    if circuit_pick and circuit_pick.snapshot:
        merged.circuit = circuit_pick.snapshot.circuit
        sources_meta["circuit"] = circuit_pick.name

    # 6. Deep Archimedea (CT_LAB) & Temporal Archimedea (CT_HEX) independently
    merged_archimedeas: List[ArchimedeaInfo] = []
    for kind_code, meta_key in (("CT_LAB", "deepArchimedea"), ("CT_HEX", "temporalArchimedea")):
        picked_arch: Optional[ArchimedeaInfo] = None
        picked_src = ""
        for r in official_first:
            if not r.snapshot:
                continue
            cand = next(
                (a for a in r.snapshot.archimedeas if a.kind == kind_code and (a.missions or a.personal_modifiers)),
                None,
            )
            if cand is not None:
                picked_arch = cand
                picked_src = r.name
                break
        if picked_arch is not None:
            merged_archimedeas.append(picked_arch)
            sources_meta[meta_key] = picked_src
    merged.archimedeas = merged_archimedeas

    # 7. Void Trader (Baro Ki'Teer): prefer official + non-empty inventory manifest
    vt_pick = next(
        (r for r in official_first if r.snapshot and r.snapshot.void_trader and r.snapshot.void_trader.inventory),
        None,
    ) or next((r for r in official_first if r.snapshot and r.snapshot.void_trader is not None), None)
    if vt_pick and vt_pick.snapshot:
        merged.void_trader = vt_pick.snapshot.void_trader
        sources_meta["voidTrader"] = vt_pick.name

    # 8. Prime Vault Trader (Varzia): prefer official + non-empty relic manifest
    vault_pick = next(
        (
            r
            for r in official_first
            if r.snapshot and r.snapshot.prime_vault_trader and r.snapshot.prime_vault_trader.relic_paths
        ),
        None,
    ) or next((r for r in official_first if r.snapshot and r.snapshot.prime_vault_trader is not None), None)
    if vault_pick and vault_pick.snapshot:
        merged.prime_vault_trader = vault_pick.snapshot.prime_vault_trader
        sources_meta["vaultTrader"] = vault_pick.name

    # 9. Cycles: complementary merge by cycle key so no planet/open-world cycle is left blank
    cycles_by_key: Dict[str, CycleInfo] = {}
    cycle_order: List[str] = []
    cycle_sources: List[str] = []
    for r in official_first:
        if not r.snapshot:
            continue
        used_r = False
        for cyc in r.snapshot.cycles:
            if not cyc.key:
                continue
            existing = cycles_by_key.get(cyc.key)
            if existing is None:
                cycles_by_key[cyc.key] = cyc
                cycle_order.append(cyc.key)
                used_r = True
            elif existing.expiry_utc is None and cyc.expiry_utc is not None:
                cycles_by_key[cyc.key] = cyc
                used_r = True
            elif not existing.extra_note and cyc.extra_note:
                existing.extra_note = cyc.extra_note
                used_r = True
        if used_r and r.name not in cycle_sources:
            cycle_sources.append(r.name)
    merged.cycles = [cycles_by_key[k] for k in cycle_order]
    if cycle_sources:
        sources_meta["cycles"] = "+".join(cycle_sources)

    # 10. Invasions: complementary merge by normalized node (official first, avoids Corpus 进攻 vs 围攻 duplicates)
    invs_merged: List[InvasionInfo] = []
    inv_seen: set[str] = set()
    inv_sources: List[str] = []
    for r in official_first:
        if not r.snapshot or not r.snapshot.invasions:
            continue
        added = 0
        for iv in r.snapshot.invasions:
            ik = (iv.node or "").strip().lower()
            if not ik:
                ik = f"{iv.desc}:{iv.attacker_reward}:{iv.defender_reward}".strip().lower()
            if ik not in inv_seen:
                inv_seen.add(ik)
                invs_merged.append(iv)
                added += 1
        if added > 0 and r.name not in inv_sources:
            inv_sources.append(r.name)
    merged.invasions = invs_merged
    if inv_sources:
        sources_meta["invasions"] = "+".join(inv_sources)

    # 11. Complementary fill for remaining modules (never overwrite non-empty with empty)
    def _pick_nonempty_list(attr: str, order: Sequence[_SourceFetchResult]) -> List[Any]:
        best_res = max(
            (r for r in order if r.snapshot and getattr(r.snapshot, attr, None)),
            key=lambda r: len(getattr(r.snapshot, attr)),
            default=None,
        )
        return list(getattr(best_res.snapshot, attr)) if (best_res and best_res.snapshot) else []

    def _pick_nonempty_obj(attr: str, order: Sequence[_SourceFetchResult]) -> Any:
        for r in order:
            if r.snapshot:
                val = getattr(r.snapshot, attr, None)
                if val is not None:
                    return val
        return None

    merged.alerts = _pick_nonempty_list("alerts", official_first)
    merged.kuva = _pick_nonempty_list("kuva", agg_first)
    merged.syndicates = _pick_nonempty_list("syndicates", official_first)
    merged.events = _pick_nonempty_list("events", official_first)
    merged.daily_deals = _pick_nonempty_list("daily_deals", official_first)
    merged.news = _pick_nonempty_list("news", official_first)
    merged.nightwave = _pick_nonempty_obj("nightwave", official_first)
    merged.steel_path = _pick_nonempty_obj("steel_path", official_first)
    merged.descendia = _pick_nonempty_obj("descendia", official_first)
    merged.calendar = _pick_nonempty_obj("calendar", official_first)
    merged.coda_rotation = _pick_nonempty_obj("coda_rotation", official_first)
    merged.tenet_rotation = _pick_nonempty_obj("tenet_rotation", official_first)
    merged.acrithis_items = _pick_nonempty_list("acrithis_items", official_first)
    merged.natahgasa_items = _pick_nonempty_list("natahgasa_items", official_first)
    merged.bird3_shard_key = next(
        (r.snapshot.bird3_shard_key for r in official_first if r.snapshot and r.snapshot.bird3_shard_key),
        "",
    )
    merged.sources_meta = sources_meta
    return merged


def fetch_worldstate(
    lang: str = "zh_CN",
    *,
    timeout: int = WORLDSTATE_TIMEOUT_SEC,
    cache_path: Optional[str | Path] = None,
    mirror_url: str = "",
    fetcher: Optional[Callable[[str, int], Dict[str, Any]]] = None,
    official_fetcher: Optional[Callable[[str, int], Dict[str, Any]]] = None,
    force_probe: bool = False,
) -> WorldstateSnapshot:
    """Fetch live PC Worldstate via concurrent multi-source pull + comparison log + field-level merge.

    Concurrent source pool (respecting per-source 15-minute cooldown circuit breaker):
      1. DE Official CDN (`https://api.warframe.com/cdn/worldState.php`)
      2. DE Official Dynamic (`https://content.warframe.com/dynamic/worldState.php`)
      3. `browse.wf` mirror (`https://oracle.browse.wf/worldState.min.json`)
      4. WarframeStatus aggregated (`https://api.warframestat.us/pc`) (+ optional custom Mirror)
      5. Arbitration schedule (`https://browse.wf/arbys.txt`)
    """
    api_lang = "zh" if lang in ("zh_CN", "zh_TW") else "en"
    primary_url = f"{WORLDSTATE_API_BASE}?language={api_lang}"
    per_source_timeout = max(3, min(int(timeout or WORLDSTATE_TIMEOUT_SEC), 8))

    def _http_get_json(target_url: str, to_sec: int, *, accept_gzip: bool = False) -> Tuple[Dict[str, Any], Optional[datetime], str]:
        hdrs = {
            "Accept": "application/json",
            "Accept-Language": api_lang,
            "User-Agent": "RivenLens/3.0",
        }
        if accept_gzip:
            hdrs["Accept-Encoding"] = "gzip"
        req = urllib.request.Request(target_url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=to_sec) as resp:
            status_code = str(getattr(resp, "status", 200) or 200)
            raw_bytes = resp.read()
            if (resp.headers.get("Content-Encoding") or "").lower() == "gzip":
                raw_bytes = gzip.decompress(raw_bytes)
            server_dt = _parse_http_date_header(resp.headers.get("Date"))
            return json.loads(raw_bytes.decode("utf-8", errors="replace")), server_dt, status_code

    def _default_get(target_url: str, to_sec: int) -> Dict[str, Any]:
        payload, _dt, _st = _http_get_json(target_url, to_sec)
        return payload

    # Build aggregated source candidates: optional custom Mirror + WarframeStatus primary
    agg_candidates: List[Tuple[str, str, str, int]] = []
    mirror_clean = str(mirror_url or "").strip()
    if mirror_clean.startswith(("http://", "https://")):
        sep = "&" if "?" in mirror_clean else "?"
        full_mirror = mirror_clean if "language=" in mirror_clean else f"{mirror_clean}{sep}language={api_lang}"
        agg_candidates.append(("Mirror", full_mirror, mirror_clean, 0))
    agg_candidates.append(("WarframeStatus", primary_url, WORLDSTATE_API_BASE, 1))

    has_official_pool = (fetcher is None) or (official_fetcher is not None)

    # Filter aggregated candidates by cooldown (unless force_probe=True)
    active_agg: List[Tuple[str, str, str, int]] = []
    for name, url, hkey, prio in agg_candidates:
        if not force_probe and has_official_pool and _SOURCE_HEALTH.is_cooling_down(hkey):
            continue
        active_agg.append((name, url, hkey, prio))

    # Build official pool candidates (skip cooled-down ones unless all are cooled down or force_probe=True)
    active_official: List[Tuple[str, str, str, int]] = []
    if has_official_pool:
        non_cooled_off = [
            (l_zh, l_en, url, idx)
            for idx, (l_zh, l_en, url) in enumerate(OFFICIAL_WORLDSTATE_SOURCES)
            if force_probe or not _SOURCE_HEALTH.is_cooling_down(url)
        ]
        if non_cooled_off:
            active_official = non_cooled_off
        else:
            active_official = [
                (l_zh, l_en, url, idx)
                for idx, (l_zh, l_en, url) in enumerate(OFFICIAL_WORLDSTATE_SOURCES)
            ]

    def _run_agg_fetch(name: str, target_url: str, health_key: str, prio: int) -> _SourceFetchResult:
        res = _SourceFetchResult(
            name=name,
            label_zh="自定义备用源" if name == "Mirror" else "WarframeStatus 主源",
            label_en="Custom Mirror" if name == "Mirror" else "WarframeStatus",
            url=target_url,
            health_key=health_key,
            kind="aggregated",
            priority=prio,
        )
        t0 = time.monotonic()
        try:
            src_timeout = (
                min(per_source_timeout, 5)
                if (name == "WarframeStatus" and has_official_pool and fetcher is None)
                else per_source_timeout
            )
            clock_offset = 0.0
            http_status = "200"
            if fetcher is not None:
                raw = fetcher(target_url, src_timeout)
            else:
                local_before = time.time()
                raw, server_dt, http_status = _http_get_json(target_url, src_timeout)
                local_after = time.time()
                if server_dt is not None:
                    clock_offset = server_dt.timestamp() - ((local_before + local_after) / 2.0)
            if not isinstance(raw, dict):
                raise RuntimeError("Invalid Worldstate JSON response")
            _SOURCE_HEALTH.record_success(health_key)
            res.ok = True
            res.http_status = http_status
            res.raw_data = raw
            res.clock_offset = clock_offset
            res.arb_current = _extract_realtime_arbitration(raw)
        except urllib.error.HTTPError as exc:
            _SOURCE_HEALTH.record_failure(health_key, str(exc))
            res.http_status = str(exc.code)
            res.error = str(exc)
        except Exception as exc:
            _SOURCE_HEALTH.record_failure(health_key, str(exc))
            res.http_status = "TIMEOUT" if isinstance(exc, TimeoutError) else "ERR"
            res.error = str(exc)
        finally:
            res.elapsed_ms = int(round((time.monotonic() - t0) * 1000))
        return res

    def _run_official_fetch(l_zh: str, l_en: str, url: str, prio: int) -> _SourceFetchResult:
        res = _SourceFetchResult(
            name=l_en,
            label_zh=l_zh,
            label_en=l_en,
            url=url,
            health_key=url,
            kind="official",
            priority=prio,
        )
        t0 = time.monotonic()
        try:
            date_utc: Optional[datetime] = None
            http_status = "200"
            local_before = time.time()
            if official_fetcher is not None:
                data = official_fetcher(url, per_source_timeout)
            else:
                data, date_utc, http_status = _http_get_json(url, per_source_timeout, accept_gzip=True)
            local_after = time.time()
            local_mid = (local_before + local_after) / 2.0
            if not isinstance(data, dict) or not any(
                k in data for k in ("ActiveMissions", "SyndicateMissions", "VoidTraders", "Sorties", "Time")
            ):
                raise RuntimeError("Invalid official worldState.php payload")
            sync = _extract_official_sync_from_payload(data)
            server_offset: Optional[float] = None
            if date_utc is not None:
                server_offset = date_utc.timestamp() - local_mid
            elif "server_time" in sync:
                server_offset = float(sync["server_time"]) - local_mid
            _SOURCE_HEALTH.record_success(url)
            res.ok = True
            res.http_status = http_status
            res.raw_data = data
            res.official_sync = sync
            res.clock_offset = server_offset
        except urllib.error.HTTPError as exc:
            _SOURCE_HEALTH.record_failure(url, str(exc))
            res.http_status = str(exc.code)
            res.error = str(exc)
        except Exception as exc:
            _SOURCE_HEALTH.record_failure(url, str(exc))
            res.http_status = "TIMEOUT" if isinstance(exc, TimeoutError) else "ERR"
            res.error = str(exc)
        finally:
            res.elapsed_ms = int(round((time.monotonic() - t0) * 1000))
        return res

    def _run_arb_schedule_fetch() -> _SourceFetchResult:
        from src.arbitration_client import ARBITRATION_SCHEDULE_URL, fetch_arbitration_schedule

        res = _SourceFetchResult(
            name="ArbitrationSchedule",
            label_zh="仲裁排期源",
            label_en="ArbitrationSchedule",
            url=ARBITRATION_SCHEDULE_URL,
            health_key=ARBITRATION_SCHEDULE_URL,
            kind="arbitration",
            priority=10,
        )
        t0 = time.monotonic()
        try:
            sched = fetch_arbitration_schedule(
                lang=lang,
                timeout=min(per_source_timeout, 5),
                cache_path=None,
            )
            _SOURCE_HEALTH.record_success(ARBITRATION_SCHEDULE_URL)
            res.ok = True
            res.http_status = "200"
            res.arb_schedule = sched
            res.arb_upcoming_count = len(sched.slots)
        except Exception as exc:
            _SOURCE_HEALTH.record_failure(ARBITRATION_SCHEDULE_URL, str(exc))
            res.http_status = "ERR"
            res.error = str(exc)
        finally:
            res.elapsed_ms = int(round((time.monotonic() - t0) * 1000))
        return res

    # Fast-path compatibility when caller configured a custom mirror with a mock `fetcher` only
    results: List[_SourceFetchResult] = []
    if mirror_clean and fetcher is not None and official_fetcher is None and active_agg:
        first_res = _run_agg_fetch(*active_agg[0])
        results.append(first_res)
        if not first_res.ok and len(active_agg) > 1:
            results.append(_run_agg_fetch(*active_agg[1]))
    else:
        # True concurrent pull across all non-cooled sources
        tasks: List[Callable[[], _SourceFetchResult]] = []
        for l_zh, l_en, url, prio in active_official:
            tasks.append(lambda z=l_zh, e=l_en, u=url, p=prio: _run_official_fetch(z, e, u, p))
        for name, url, hkey, prio in active_agg:
            tasks.append(lambda n=name, u=url, h=hkey, p=prio: _run_agg_fetch(n, u, h, p))
        if fetcher is None and official_fetcher is None:
            try:
                from src.arbitration_client import ARBITRATION_SCHEDULE_URL

                if force_probe or not _SOURCE_HEALTH.is_cooling_down(ARBITRATION_SCHEDULE_URL):
                    tasks.append(_run_arb_schedule_fetch)
            except Exception:
                pass

        if tasks:
            max_workers = max(1, min(len(tasks), 6))
            with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
                futs = [executor.submit(fn) for fn in tasks]
                for fut in futs:
                    try:
                        results.append(fut.result())
                    except Exception:
                        pass

    world_ok = [r for r in results if r.ok and r.kind in ("official", "aggregated")]
    if not world_ok:
        first_err = next((r.error for r in results if r.error), "Unknown error")
        friendly = format_friendly_network_error(
            RuntimeError(first_err),
            service="WarframeStatus API",
            lang=lang,
        )
        raise RuntimeError(friendly)

    # Resolve best server clock offset & official sync window across succeeded sources
    official_ok = sorted([r for r in world_ok if r.kind == "official"], key=lambda r: r.priority)
    best_official_sync = next((r.official_sync for r in official_ok if r.official_sync), None)
    best_clock_offset = next(
        (float(r.clock_offset) for r in official_ok if r.clock_offset is not None),
        next((float(r.clock_offset) for r in world_ok if r.clock_offset is not None), 0.0),
    )
    aligned_now = datetime.now(tz=timezone.utc) + timedelta(seconds=best_clock_offset)

    # Fetch shared lightweight extras (oracle bounties & wiki weekly extras) once in real network mode
    oracle_bounties: Optional[Dict[str, Any]] = None
    wiki_extras: Optional[Dict[str, Any]] = None
    if fetcher is None and official_fetcher is None:
        try:
            ob_data = _default_get(ORACLE_BOUNTY_CYCLE_URL, ORACLE_BOUNTY_TIMEOUT_SEC)
            if isinstance(ob_data, dict):
                oracle_bounties = ob_data
        except Exception:
            pass
        try:
            wiki_extras = fetch_wiki_weekly_extras(expected_week_utc=aligned_now)
        except Exception:
            pass

    # Parse every succeeded source into its own WorldstateSnapshot for transparent comparison & field-level merge
    fetched_at = datetime.now(tz=timezone.utc)
    cache_payload_best: Optional[Dict[str, Any]] = None
    for res in world_ok:
        try:
            if res.kind == "official":
                synth = synthesize_warframestat_payload_from_official(
                    res.raw_data or {},
                    res.official_sync or {},
                    lang=lang,
                    now_utc=aligned_now,
                )
                if oracle_bounties is not None:
                    synth["_oracleBounties"] = oracle_bounties
                if wiki_extras is not None:
                    synth["_wikiExtras"] = wiki_extras
                res.snapshot = parse_worldstate_payload(
                    synth,
                    lang=lang,
                    from_cache=False,
                    fetched_at_utc=fetched_at,
                    source_label=res.label_en,
                    clock_offset_sec=best_clock_offset,
                )
                if cache_payload_best is None:
                    cache_payload_best = synth
            else:
                raw_copy = dict(res.raw_data or {})
                if best_official_sync and "_officialSync" not in raw_copy:
                    raw_copy["_officialSync"] = best_official_sync
                if oracle_bounties is not None and "_oracleBounties" not in raw_copy:
                    raw_copy["_oracleBounties"] = oracle_bounties
                if wiki_extras is not None and "_wikiExtras" not in raw_copy:
                    raw_copy["_wikiExtras"] = wiki_extras
                res.snapshot = parse_worldstate_payload(
                    raw_copy,
                    lang=lang,
                    from_cache=False,
                    fetched_at_utc=fetched_at,
                    source_label=res.name,
                    clock_offset_sec=best_clock_offset,
                )
                cache_payload_best = raw_copy
        except Exception as exc:
            res.ok = False
            res.error = f"parse error: {exc}"

    # Emit `[WorldStateMerge]` comparison summary log before merging
    merge_log = _format_merge_comparison_log(results)
    _logger.info(merge_log)

    merged = merge_worldstate_snapshots(
        results,
        fetched_at_utc=fetched_at,
        clock_offset_sec=best_clock_offset,
    )

    if cache_payload_best is not None:
        _save_worldstate_cache(cache_payload_best, cache_path=cache_path, clock_offset_sec=best_clock_offset)

    if fetcher is None and official_fetcher is None:
        try:
            inc_items, inc_reset = fetch_sp_incursions(now_utc=aligned_now)
            merged.sp_incursions = inc_items
            merged.sp_incursions_reset_utc = inc_reset
        except Exception:
            pass

    return merged


@dataclass
class WorldstateAlertEvent:
    dedup_key: str
    title: str
    body: str


class WorldstateAlertEvaluator:
    """Evaluates live Worldstate snapshots for user-selected high-value tray alerts (persisted & deduplicated)."""

    _RETENTION_SEC = 14 * 86400

    def __init__(self, state_path: Optional[Path] = None) -> None:
        self._state_path: Optional[Path] = Path(state_path) if state_path is not None else None
        self._notified_ts: Dict[str, float] = {}
        self._load_state()

    def _load_state(self) -> None:
        if self._state_path is None or not self._state_path.is_file():
            return
        try:
            raw = json.loads(self._state_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                cutoff = time.time() - self._RETENTION_SEC
                self._notified_ts = {
                    str(k): float(v)
                    for k, v in raw.items()
                    if isinstance(k, str) and isinstance(v, (int, float)) and float(v) >= cutoff
                }
        except Exception:
            self._notified_ts = {}

    def _save_state(self) -> None:
        if self._state_path is None:
            return
        try:
            cutoff = time.time() - self._RETENTION_SEC
            pruned = {k: v for k, v in self._notified_ts.items() if v >= cutoff}
            self._notified_ts = pruned
            self._state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(pruned, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self._state_path)
        except Exception:
            pass

    def _mark_notified(self, dkey: str) -> bool:
        """Return True if `dkey` has NEVER been notified before, and record it."""
        if dkey in self._notified_ts:
            return False
        self._notified_ts[dkey] = time.time()
        return True

    def clear_history(self) -> None:
        self._notified_ts.clear()
        self._save_state()

    def evaluate(
        self,
        snap: WorldstateSnapshot,
        prefs: Dict[str, Any],
        *,
        lang: str = "zh_CN",
        now: Optional[datetime] = None,
    ) -> List[WorldstateAlertEvent]:
        if not isinstance(prefs, dict) or not prefs.get("enabled", False):
            return []
        ref = now or datetime.now(tz=timezone.utc)
        is_zh = lang in ("zh_CN", "zh_TW")
        events: List[WorldstateAlertEvent] = []

        # 1. Cetus Night approaching (within 5 minutes of nightfall) or just entered night (< 5 min in)
        if prefs.get("cetus_night", True):
            for cyc in snap.cycles:
                if cyc.key != "cetus" or cyc.expiry_utc is None:
                    continue
                rem_sec = (cyc.expiry_utc - ref).total_seconds()
                exp_min = int(cyc.expiry_utc.timestamp()) // 60
                if cyc.state_raw == "day" and 0 < rem_sec <= 300:
                    dkey = f"cetus_pre_night:{exp_min}"
                    if self._mark_notified(dkey):
                        mins = max(1, int(round(rem_sec / 60.0)))
                        events.append(
                            WorldstateAlertEvent(
                                dedup_key=dkey,
                                title="🌙 夜灵平野即将入夜" if is_zh else "🌙 Cetus Night Approaching",
                                body=(
                                    f"距离希图斯夜晚仅剩约 {mins} 分钟，准备三傻狩猎！"
                                    if is_zh
                                    else f"Plains of Eidolon enters Night in ~{mins} min!"
                                ),
                            )
                        )
                elif cyc.state_raw == "night" and rem_sec >= 2400:
                    dkey = f"cetus_night_start:{exp_min}"
                    if self._mark_notified(dkey):
                        events.append(
                            WorldstateAlertEvent(
                                dedup_key=dkey,
                                title="🌙 夜灵平野已入夜" if is_zh else "🌙 Cetus Night Started",
                                body=(
                                    "夜灵平野当前为夜晚，可立即前往狩猎三傻！"
                                    if is_zh
                                    else "Plains of Eidolon is now in Night cycle!"
                                ),
                            )
                        )

        # 2. High-value Invasion rewards (Orokin Catalyst / Reactor / Forma / Exilus / Wraith / Vandal)
        if prefs.get("potato_invasion", True):
            for iv in snap.invasions:
                if not (is_high_value_reward(iv.attacker_reward) or is_high_value_reward(iv.defender_reward)):
                    continue
                dkey = f"inv:{iv.node}|{iv.attacker_reward}|{iv.defender_reward}"
                if not self._mark_notified(dkey):
                    continue
                att_r = localize_item_name(iv.attacker_reward, lang) or "-"
                def_r = localize_item_name(iv.defender_reward, lang) or "-"
                rew_txt = def_r if iv.vs_infested else f"{att_r} vs {def_r}"
                events.append(
                    WorldstateAlertEvent(
                        dedup_key=dkey,
                        title="★ 发现稀有入侵奖励" if is_zh else "★ High-Value Invasion Alert",
                        body=f"{localize_planet_node(iv.node, lang)}：{rew_txt}" if is_zh else f"{iv.node}: {rew_txt}",
                    )
                )

        # 3. High-value Timed Alerts (Forma / Catalyst / Reactor / Gift From The Lotus)
        if prefs.get("forma_alert", True):
            for al in snap.alerts:
                if is_expired(al.expiry_utc, now=ref):
                    continue
                if not (is_high_value_reward(al.reward) or "lotus" in (al.description or "").lower()):
                    continue
                exp_min = (int(al.expiry_utc.timestamp()) // 60) if al.expiry_utc else 0
                dkey = f"alert:{al.node}|{al.reward}|{exp_min}"
                if not self._mark_notified(dkey):
                    continue
                rew_txt = localize_item_name(al.reward, lang) or localize_event_desc(al.description, lang)
                events.append(
                    WorldstateAlertEvent(
                        dedup_key=dkey,
                        title="🔔 稀有限时警报" if is_zh else "🔔 Rare Alert Active",
                        body=(
                            f"{localize_planet_node(al.node, lang)} · {rew_txt}"
                            if is_zh
                            else f"{al.node} · {rew_txt}"
                        ),
                    )
                )

        # 4. Void Trader (Baro Ki'Teer) arrived at Relay
        if prefs.get("baro_arrived", True) and snap.void_trader is not None and snap.void_trader.is_active:
            vt = snap.void_trader
            exp_min = (int(vt.expiry_utc.timestamp()) // 60) if vt.expiry_utc else 0
            dkey = f"baro:{exp_min}"
            if self._mark_notified(dkey):
                loc = localize_planet_node(vt.location, lang) or "-"
                events.append(
                    WorldstateAlertEvent(
                        dedup_key=dkey,
                        title="💎 虚空商人已抵达！" if is_zh else "💎 Baro Ki'Teer Has Arrived!",
                        body=(
                            f"已抵达 {loc}（共 {len(vt.inventory)} 件商品），可在「实时世界状态」查看清单。"
                            if is_zh
                            else f"Arrived at {loc} ({len(vt.inventory)} items). Check Live Worldstate tab."
                        ),
                    )
                )

        if events:
            self._save_state()
        return events
