"""Non-Prime Warframe & Weapon Acquisition Engine (`src/gear_drop_data.py`).

Architecture:
  - Pure stdlib networking (`urllib.request` + `gzip` + `json`), zero extra dependencies.
  - Combines `WFCD/warframe-items` (`Warframes.json`, `Primary.json`, `Secondary.json`, `Melee.json`)
    with DE official `browse.wf/warframe-public-export-plus/` (`ExportWarframes.json`,
    `ExportWeapons.json`, `ExportRecipes.json`, `dict.en.json`, `dict.zh.json`).
  - Strictly excludes Prime gear (handled by the Relic tab), Exalted weapons, NPC placeholders,
    and non-masterable modular sub-parts.
  - Breaks Warframes & Weapons down by component (`总图` / `头部神经光元` / `机体` / `系统` / weapon parts)
    and localizes all acquisition channels into clean Simplified Chinese.
  - Atomic runtime cache: `get_data_dir() / "gear_drops_cache.json"`, supporting zero-restart `reload()`.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

from src.data_updater import get_data_dir, resolve_data_file
from src.io_utils import atomic_write_json, http_get_json
from src.public_export_client import build_en_to_zh_map, get_public_export_client
from src.mod_drop_data import (
    _MISSION_ZH_LOWER,
    _PLANET_ZH,
    _PLANET_ZH_LOWER,
    _SYNDICATE_ZH,
    _localize_node_string,
    _translate_enemy_name,
    build_en_to_zh_reverse_dict,
    dedup_rotation_label,
)

BROWSE_WF_EXPORT_BASE = "https://browse.wf/warframe-public-export-plus"
EXPORT_WARFRAMES_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportWarframes.json"
EXPORT_WEAPONS_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportWeapons.json"
EXPORT_RECIPES_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportRecipes.json"
EXPORT_REWARDS_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportRewards.json"
EXPORT_REGIONS_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportRegions.json"
EXPORT_SYNDICATES_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportSyndicates.json"
EXPORT_VENDORS_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportVendors.json"
EXPORT_DOJO_RECIPES_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportDojoRecipes.json"
EXPORT_ENEMIES_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportEnemies.json"
EXPORT_DICT_EN_URL = f"{BROWSE_WF_EXPORT_BASE}/dict.en.json"
EXPORT_DICT_ZH_URL = f"{BROWSE_WF_EXPORT_BASE}/dict.zh.json"

WFCD_FASTLY_BASE = "https://fastly.jsdelivr.net/gh/WFCD/warframe-items@master/data/json"
WFCD_CDN_BASE = "https://cdn.jsdelivr.net/gh/WFCD/warframe-items@master/data/json"
WFCD_RAW_BASE = "https://raw.githubusercontent.com/WFCD/warframe-items/master/data/json"

DROP_DATA_FASTLY_BASE = "https://fastly.jsdelivr.net/gh/WFCD/warframe-drop-data@gh-pages/data"
DROP_DATA_CDN_BASE = "https://cdn.jsdelivr.net/gh/WFCD/warframe-drop-data@gh-pages/data"
DROP_DATA_PRIMARY_BASE = "https://drops.warframestat.us/data"
DROP_DATA_FALLBACK_BASE = "https://raw.githubusercontent.com/WFCD/warframe-drop-data/gh-pages/data"

GEAR_DROPS_CACHE_FILENAME = "gear_drops_cache.json"
GEAR_DROPS_CACHE_SCHEMA_VERSION = 2
GEAR_DROPS_CACHE_MAX_AGE_SEC = 7 * 86400  # 7 days
GEAR_HTTP_TIMEOUT_SEC = 20

_NORM_RE = re.compile(r"[^a-z0-9\u4e00-\u9fff]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")

# Component name localization (EN lower -> ZH)
_COMPONENT_ZH_MAP: Dict[str, str] = {
    "blueprint": "总图",
    "neuroptics": "头部神经光元",
    "chassis": "机体",
    "systems": "系统",
    "barrel": "枪管",
    "receiver": "枪机",
    "stock": "枪托",
    "blade": "刀刃",
    "blades": "刀刃",
    "handle": "握柄",
    "hilt": "剑柄",
    "grip": "握把",
    "guard": "护手",
    "gauntlet": "拳套",
    "lower limb": "下弓臂",
    "upper limb": "上弓臂",
    "limb": "弓臂",
    "string": "弓弦",
    "link": "连接件",
    "ornament": "饰物",
    "pouch": "镖袋",
    "stars": "飞镖",
    "disc": "圆盘",
    "head": "锤头",
    "boot": "靴部",
    "chain": "链条",
    "motor": "马达",
    "heatsink": "散热器",
    "rivet": "铆钉",
    "subcortex": "下皮质",
    # Official DE dict.zh.json component names for internal camelCase keys
    "animacomponent": "黑夜面",
    "animuscomponent": "白昼面",
    "grnghoulsawengine": "引擎",
    "inftransformclawsweaponglove": "拳套",
    "entfistincarnonglove": "手套",
    "core": "核心",
    "acquisition": "获取方式",
}

# Generic crafting materials to skip when parsing WFCD `components`
_IGNORED_CRAFTING_COMPONENTS: Set[str] = {
    "orokin cell",
    "forma",
    "argon crystal",
    "neural sensors",
    "neurodes",
    "morphics",
    "gallium",
    "control module",
    "tellurium",
    "nitain extract",
    "fieldron",
    "detonite injector",
    "mutagen mass",
    "mutagen sample",
    "fieldron sample",
    "detonite ampule",
    "ferrite",
    "alloy plate",
    "rubedo",
    "salvage",
    "circuits",
    "nano spores",
    "plastids",
    "polymer bundle",
    "cryotic",
    "oxium",
    "kuva",
    "hexenon",
    "entratilanthorn",
    "entrati lanthorn",
    "voidgel orb",
    "thrax plasm",
    "stela",
    "shrilly",
    "cetus wisp",
    "breath of the eidolon",
    "eidolon shard",
    "heart nyth",
    "radian sentirum",
    "pyrol",
    "coprite alloy",
    "fersteel alloy",
    "auron",
    "auroxium alloy",
    "devar",
    "esher devar",
    "veridos",
    "marquise veridos",
    "crimzian",
    "star crimzian",
    "sentirum",
    "nyth",
    "travoride",
    "axidite",
    " Venerol",
    "venerol",
    "hesperon",
    "amarast",
    "zodian",
    "thyst",
    "adramalium",
    "bapholite",
    "thaumica",
    "namalon",
    "dagonic",
    "tiametrite",
    "hecipt",
    "heciphron",
    "embolos",
    "xenorhast",
    "necrathene",
    "spinal core section",
    "pustulite",
    "ganglion",
    "luczent teroglobe",
    "scintillant",
    "pathos clamp",
    "tasoma extract",
    "kovnik",
    "silphsela",
    "eevani",
    "dracroot",
    "maw fang",
    "aggri stone",
    "aggristone",
    "lamentus",
    "rune marrow",
    "connla sprout",
    "yao shrub",
    "saggen pearl",
    "nacreous pebble",
    "ariette scale",
    "uall",
    "kullervo's bane",
    "kullervos bane",
    "vainthorn",
    "vessel capillaries",
    "vestigial motes",
    "fate pearl",
    "riven sliver",
    "credits",
}

# Clan Dojo lab mappings
_DOJO_LAB_ZH: Dict[str, str] = {
    "tenno lab": "氏族道场 · Tenno 实验室复制蓝图",
    "chem lab": "氏族道场 · 化学实验室复制蓝图",
    "bio lab": "氏族道场 · 生物实验室复制蓝图",
    "energy lab": "氏族道场 · 能量实验室复制蓝图",
    "ventkids' bash lab": "氏族道场 · 通风小子涂鸦实验室复制蓝图",
    "ventkids bash lab": "氏族道场 · 通风小子涂鸦实验室复制蓝图",
    "bash lab": "氏族道场 · 通风小子涂鸦实验室复制蓝图",
    "orokin lab": "氏族道场 · 奥罗金实验室复制蓝图",
}

# Syndicate weapon prefix -> (ZH syndicate shop, EN syndicate shop)
_SYNDICATE_WEAPON_PREFIXES: Dict[str, Tuple[str, str]] = {
    "vaykor ": ("钢铁防线声望商店（125,000 声望）", "Steel Meridian Syndicate (125,000 Standing)"),
    "telos ": ("均衡仲裁者声望商店（125,000 声望）", "Arbiters of Hexis Syndicate (125,000 Standing)"),
    "synoid ": ("中枢苏达声望商店（125,000 声望）", "Cephalon Suda Syndicate (125,000 Standing)"),
    "secura ": ("佩兰数列声望商店（125,000 声望）", "The Perrin Sequence Syndicate (125,000 Standing)"),
    "rakta ": ("血色面纱声望商店（125,000 声望）", "Red Veil Syndicate (125,000 Standing)"),
    "sancti ": ("新世间声望商店（125,000 声望）", "New Loka Syndicate (125,000 Standing)"),
}

# 33 Base Warframes in Duviri Normal Circuit 11-week rotation
_DUVIRI_CIRCUIT_WARFRAMES: Set[str] = {
    "excalibur", "trinity", "ember",
    "loki", "mag", "rhino",
    "ash", "frost", "nyx",
    "saryn", "vauban", "nova",
    "nekros", "valkyr", "oberon",
    "hydroid", "mirage", "limbo",
    "mesa", "chroma", "atlas",
    "ivara", "inaros", "titania",
    "nidus", "octavia", "harrow",
    "gara", "khora", "revenant",
    "garuda", "baruuk", "hildryn",
}

# Common Warframe Quest names (EN lower -> ZH)
_QUEST_ZH: Dict[str, str] = {
    "the limbo theorem": "《Limbo 定理》系列任务",
    "hidden messages": "《隐藏的信息》系列任务",
    "the new strange": "《新疑谜团》系列任务",
    "patient zero": "《零号病患》系列任务",
    "the jordas precept": "《Jordas 枢律》系列任务",
    "sands of inaros": "《Inaros 之沙》系列任务",
    "the silver grove": "《落银树庭》系列任务",
    "the glast gambit": "《Glast 的千钧一发》系列任务",
    "octavia's anthem": "《Octavia 的赞歌》系列任务",
    "chains of harrow": "《Harrow 的枷锁》系列任务",
    "saya's vigil": "《Saya 的守夜》系列任务",
    "the sacrifice": "《牺牲》系列任务",
    "mask of the revenant": "《Revenant 的面具》系列任务",
    "the waverider": "《驭浪者》系列任务",
    "call of the tempestarii": "《风暴的呼唤》系列任务",
    "deadlock protocol": "《僵局协议》系列任务",
    "the deadlock protocol": "《僵局协议》系列任务",
    "heart of deimos": "《火卫二之心》系列任务",
    "the new war": "《新纪之战》系列任务",
    "angels of the zariman": "《扎里曼的天使》系列任务",
    "veilbreaker": "《破障者》系列任务",
    "whispers in the walls": "《墙中低语》系列任务",
    "jade shadows": "《Jade 之影》系列任务",
    "the hex": "《六人组》系列任务",
    "vor's prize": "《Vor 的战利品》系列任务",
    "once awake": "《苏醒》系列任务",
    "stolen dreams": "《被偷走的梦》系列任务",
    "the second dream": "《第二场梦》系列任务",
    "the war within": "《内战》系列任务",
}

# Known non-Warframe suits in WFCD Warframes.json to exclude
_EXCLUDED_SUIT_NAMES: Set[str] = {
    "bonewidow",
    "voidrig",
    "odonata",
    "elytron",
    "itzal",
    "amesha",
    "helminth",
    "stalker",
}

# Known Warframe Chinese display names (most keep official EN name; add CN aliases for search & display)
_WARFRAME_ZH_ALIASES: Dict[str, str] = {
    "excalibur": "Excalibur (圣剑)",
    "excalibur umbra": "Excalibur Umbra (暗影圣剑)",
    "mag": "Mag (磁力)",
    "volt": "Volt (伏特)",
    "loki": "Loki (洛基)",
    "rhino": "Rhino (犀牛)",
    "ash": "Ash (灰烬)",
    "ember": "Ember (余烬)",
    "frost": "Frost (冰霜)",
    "trinity": "Trinity (三位一体)",
    "nyx": "Nyx (暗夜)",
    "saryn": "Saryn (剧毒)",
    "banshee": "Banshee (女妖)",
    "vauban": "Vauban (工程统帅)",
    "nova": "Nova (新星)",
    "nekros": "Nekros (死灵)",
    "valkyr": "Valkyr (瓦尔基里)",
    "oberon": "Oberon (奥伯)",
    "zephyr": "Zephyr (灵风)",
    "hydroid": "Hydroid (水男)",
    "mirage": "Mirage (幻影)",
    "limbo": "Limbo (裂隙)",
    "mesa": "Mesa (女枪)",
    "chroma": "Chroma (龙甲)",
    "equinox": "Equinox (昼夜)",
    "atlas": "Atlas (擎天泰坦)",
    "wukong": "Wukong (悟空)",
    "ivara": "Ivara (弓妹)",
    "nezha": "Nezha (哪吒)",
    "inaros": "Inaros (沙甲)",
    "titania": "Titania (蝶妹)",
    "nidus": "Nidus (蛆甲)",
    "octavia": "Octavia (音乐甲)",
    "harrow": "Harrow (主教)",
    "gara": "Gara (玻璃甲)",
    "khora": "Khora (猫甲)",
    "revenant": "Revenant (亡魂)",
    "garuda": "Garuda (血妈)",
    "baruuk": "Baruuk (武僧)",
    "hildryn": "Hildryn (母牛)",
    "wisp": "Wisp (花甲)",
    "gauss": "Gauss (高斯)",
    "grendel": "Grendel (肥宅)",
    "protea": "Protea (茶妹)",
    "xaku": "Xaku (骨甲)",
    "lavos": "Lavos (炼金)",
    "sevagoth": "Sevagoth (鬼船长)",
    "yareli": "Yareli (水妹)",
    "caliban": "Caliban (卡利班)",
    "gyre": "Gyre (电妹)",
    "styanax": "Styanax (斯巴达)",
    "voruna": "Voruna (狼妹)",
    "citrine": "Citrine (水晶)",
    "kullervo": "Kullervo (刀哥)",
    "dagath": "Dagath (无头骑士)",
    "qorvex": "Qorvex (水泥)",
    "dante": "Dante (但丁)",
    "jade": "Jade (翡翠)",
    "koumei": "Koumei (孔明)",
    "cyte-09": "Cyte-09 (狙击手)",
    "temple": "Temple (吉他)",
}

# Known Assassination Boss keywords
_BOSS_TOKENS: Tuple[str, ...] = (
    "assassination",
    "captain vor",
    "jackal",
    "lech kril",
    "sargas ruk",
    "tyl regor",
    "alad v",
    "raptor",
    "hyena pack",
    "ambulas",
    "kela de thaym",
    "vay hek",
    "phorid",
    "lephantis",
    "ropalolyst",
    "jordas golem",
    "exploiter orb",
    "profit-taker",
    "zealoid prelate",
    "stalker",
    "zanuka",
    "grustrag",
    "wolf of saturn",
    "the sergeant",
    "sergeant",
    "fragmented",
)

_BOUNTY_SYNDICATE_TOKENS: Tuple[str, ...] = (
    "bounty",
    "syndicate",
    "cetus",
    "ostron",
    "fortuna",
    "solaris",
    "vox solaris",
    "little duck",
    "ventkids",
    "necralisk",
    "entrati",
    "necraloid",
    "zariman",
    "holdfasts",
    "cavalero",
    "sanctum",
    "cavia",
    "bird 3",
    "1999",
    "höllvania",
    "hollvania",
    "the hex",
    "eleanor",
    "amir",
    "aoi",
    "arthur",
    "lettie",
    "quincy",
    "simaris",
    "kahl",
    "chipper",
    "acrithis",
    "nightwave",
    "conclave",
    "tau",
    "perita",
    "赏金",
    "声望",
    "集团",
)


def _norm_key(text: str) -> str:
    return _NORM_RE.sub("", str(text or "").strip().lower())


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    atomic_write_json(path, payload, compact=True)


def _http_get_json(url: str, timeout: int = GEAR_HTTP_TIMEOUT_SEC) -> Any:
    return http_get_json(url, timeout=timeout)


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

@dataclass
class GearDropSource:
    group: str  # "shop" | "dojo" | "quest" | "boss" | "bounty" | "circuit" | "mission" | "nemesis" | "special"
    location_en: str
    location_zh: str
    chance: Optional[float] = None
    rotation: str = ""

    def display_location(self, lang: str = "zh_CN") -> str:
        return (self.location_zh or self.location_en) if lang in ("zh_CN", "zh_TW") else (self.location_en or self.location_zh)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "group": self.group,
            "location_en": self.location_en,
            "location_zh": self.location_zh,
            "chance": self.chance,
            "rotation": self.rotation,
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "GearDropSource":
        ch = d.get("chance")
        return cls(
            group=str(d.get("group") or "mission"),
            location_en=str(d.get("location_en") or ""),
            location_zh=str(d.get("location_zh") or ""),
            chance=float(ch) if isinstance(ch, (int, float)) else None,
            rotation=str(d.get("rotation") or ""),
        )


@dataclass
class GearComponent:
    name_en: str
    name_zh: str
    item_count: int = 1
    sources: List[GearDropSource] = field(default_factory=list)

    def display_name(self, lang: str = "zh_CN") -> str:
        base = (self.name_zh or self.name_en) if lang in ("zh_CN", "zh_TW") else (self.name_en or self.name_zh)
        if self.item_count > 1:
            return f"{base} ×{self.item_count}"
        return base

    def to_dict(self) -> Dict[str, Any]:
        return {
            "name_en": self.name_en,
            "name_zh": self.name_zh,
            "item_count": self.item_count,
            "sources": [s.to_dict() for s in self.sources],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "GearComponent":
        name_en = str(d.get("name_en") or "")
        name_zh = str(d.get("name_zh") or "")
        if name_en and (not name_zh or name_zh.strip().lower() in _COMPONENT_ZH_MAP):
            name_zh = _COMPONENT_ZH_MAP.get(name_en.strip().lower()) or name_zh
        return cls(
            name_en=name_en,
            name_zh=name_zh,
            item_count=max(1, int(d.get("item_count") or 1)),
            sources=[GearDropSource.from_dict(x) for x in (d.get("sources") or []) if isinstance(x, dict)],
        )


@dataclass
class GearRecord:
    kind: str  # "warframe" | "weapon"
    name_en: str
    name_zh: str
    slug: str
    weapon_slot: str = ""  # "primary" | "secondary" | "melee" | ""
    icon_category: str = "warframe"  # "warframe" | "rifle" | "shotgun" | "bow" | "pistol" | "melee"
    mastery_req: int = 0
    tradable: bool = False
    wm_slug: str = ""
    thumb: str = ""
    wiki_title: str = ""
    wiki_url: str = ""
    source_tags: List[str] = field(default_factory=list)
    primary_source_zh: str = ""
    primary_source_en: str = ""
    primary_source_color: str = "#94A3B8"
    components: List[GearComponent] = field(default_factory=list)

    def display_name(self, lang: str = "zh_CN") -> str:
        return (self.name_zh or self.name_en) if lang in ("zh_CN", "zh_TW") else self.name_en

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "name_en": self.name_en,
            "name_zh": self.name_zh,
            "slug": self.slug,
            "weapon_slot": self.weapon_slot,
            "icon_category": self.icon_category,
            "mastery_req": self.mastery_req,
            "tradable": self.tradable,
            "wm_slug": self.wm_slug,
            "thumb": self.thumb,
            "wiki_title": self.wiki_title,
            "wiki_url": self.wiki_url,
            "source_tags": list(self.source_tags),
            "primary_source_zh": self.primary_source_zh,
            "primary_source_en": self.primary_source_en,
            "primary_source_color": self.primary_source_color,
            "components": [c.to_dict() for c in self.components],
        }

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "GearRecord":
        return cls(
            kind=str(d.get("kind") or "weapon"),
            name_en=str(d.get("name_en") or ""),
            name_zh=str(d.get("name_zh") or ""),
            slug=str(d.get("slug") or ""),
            weapon_slot=str(d.get("weapon_slot") or ""),
            icon_category=str(d.get("icon_category") or "rifle"),
            mastery_req=int(d.get("mastery_req") or 0),
            tradable=bool(d.get("tradable", False)),
            wm_slug=str(d.get("wm_slug") or ""),
            thumb=str(d.get("thumb") or ""),
            wiki_title=str(d.get("wiki_title") or d.get("name_en") or ""),
            wiki_url=str(d.get("wiki_url") or ""),
            source_tags=[str(t) for t in (d.get("source_tags") or []) if t],
            primary_source_zh=str(d.get("primary_source_zh") or ""),
            primary_source_en=str(d.get("primary_source_en") or ""),
            primary_source_color=str(d.get("primary_source_color") or "#94A3B8"),
            components=[GearComponent.from_dict(x) for x in (d.get("components") or []) if isinstance(x, dict)],
        )


# ---------------------------------------------------------------------------
# Filtering, Subtype Resolution & Localization Helpers
# ---------------------------------------------------------------------------

def is_prime_gear(name_en: str, unique_name: str = "", is_prime_flag: bool = False) -> bool:
    """Return True if the Warframe or Weapon is a Prime variant (excluded from regular Gear Wiki)."""
    if is_prime_flag:
        return True
    low_n = str(name_en or "").strip().lower()
    if not low_n:
        return False
    if low_n.endswith(" prime") or " prime " in low_n or low_n.startswith("prime "):
        return True
    low_u = str(unique_name or "").strip().lower()
    if "/prime/" in low_u or low_u.endswith("prime"):
        return True
    return False


def _is_valid_wfcd_warframe(item: Dict[str, Any]) -> bool:
    name_en = str(item.get("name") or "").strip()
    if not name_en:
        return False
    uid = str(item.get("uniqueName") or "").strip()
    if is_prime_gear(name_en, uid, bool(item.get("isPrime", False))):
        return False
    low_n = name_en.lower()
    if low_n in _EXCLUDED_SUIT_NAMES:
        return False
    pcat = str(item.get("productCategory") or "").strip().lower()
    if pcat and pcat not in ("suits",):
        return False
    cat = str(item.get("category") or "").strip().lower()
    if cat and cat not in ("warframes",):
        return False
    if any(tok in uid.lower() for tok in ("archwing", "necramech", "entratimech", "/npc/", "placeholder")):
        return False
    return True


def _is_valid_wfcd_weapon(item: Dict[str, Any]) -> bool:
    name_en = str(item.get("name") or "").strip()
    if not name_en:
        return False
    uid = str(item.get("uniqueName") or "").strip()
    if is_prime_gear(name_en, uid, bool(item.get("isPrime", False))):
        return False
    if item.get("masterable") is False:
        return False
    low_u = uid.lower()
    if any(
        tok in low_u
        for tok in (
            "exalted",
            "abilityweapon",
            "powersuits",
            "operatoramp",
            "sentinelweapons",
            "archwing",
            "spaceguns",
            "spacemelee",
            "/npc/",
            "/enemies/",
            "placeholder",
            "test",
            "/skins/",
            "conclave",
            "modular/grip",
            "modular/link",
            "modular/loader",
            "modular/brace",
            "modular/scaffold",
            "modular/prism",
        )
    ):
        return False
    wtype = str(item.get("type") or "").strip().lower()
    if any(tok in wtype for tok in ("exalted", "arch-gun", "arch-melee", "archgun", "archmelee", "sentinel", "amp", "zaw component", "kitgun component")):
        return False
    return True


def _resolve_weapon_icon_category(
    weapon_slot: str,
    wtype_raw: str,
    name_en: str,
    riven_subtypes: Dict[str, str],
) -> str:
    hit = riven_subtypes.get(_norm_key(name_en))
    if hit in ("rifle", "shotgun", "bow", "pistol", "melee"):
        return hit
    wt = str(wtype_raw or "").strip().lower()
    if weapon_slot == "melee" or "melee" in wt or "glaive" in wt or "sword" in wt or "dagger" in wt or "hammer" in wt or "staff" in wt or "whip" in wt or "claw" in wt or "scythe" in wt or "nikana" in wt or "gunblade" in wt or "tonfa" in wt or "rapier" in wt or "nunchaku" in wt or "machete" in wt or "sparring" in wt or "fist" in wt or "polearm" in wt or "heavy blade" in wt or "warfan" in wt or "two-handed" in wt or "blade and whip" in wt or "assault saw" in wt:
        return "melee"
    if weapon_slot == "secondary" or "pistol" in wt or "dual pistol" in wt or "throwing" in wt or "tome" in wt:
        return "pistol"
    if "shotgun" in wt or "arm-cannon" in wt:
        return "shotgun"
    if "bow" in wt or "crossbow" in wt:
        return "bow"
    return "rifle"


def _localize_component_name(raw_name: str) -> str:
    s = str(raw_name or "").strip()
    if not s:
        return "总图"
    low = s.lower()
    if low in _COMPONENT_ZH_MAP:
        return _COMPONENT_ZH_MAP[low]
    # Handle suffix forms like "Excalibur Neuroptics Blueprint" -> "头部神经光元"
    for en_k, zh_v in (
        ("neuroptics", "头部神经光元"),
        ("chassis", "机体"),
        ("systems", "系统"),
        ("barrel", "枪管"),
        ("receiver", "枪机"),
        ("stock", "枪托"),
        ("blade", "刀刃"),
        ("handle", "握柄"),
        ("hilt", "剑柄"),
        ("guard", "护手"),
        ("gauntlet", "拳套"),
        ("upper limb", "上弓臂"),
        ("lower limb", "下弓臂"),
        ("string", "弓弦"),
        ("link", "连接件"),
        ("blueprint", "总图"),
    ):
        if en_k in low:
            return zh_v
    return s


def classify_gear_drop_location(
    raw_location: str,
    chance: Optional[float],
    sol_by_en: Optional[Dict[str, Tuple[str, str]]] = None,
    en_to_zh: Optional[Dict[str, str]] = None,
) -> GearDropSource:
    """Classify and localize a single Warframe/Weapon acquisition location into Simplified Chinese."""
    loc = str(raw_location or "").strip()
    low = loc.lower()
    sol_map = sol_by_en or {}
    rev_map = en_to_zh or {}

    # 1. Clan Dojo Labs
    for lab_k, lab_zh in _DOJO_LAB_ZH.items():
        if lab_k in low:
            return GearDropSource(group="dojo", location_en=loc, location_zh=lab_zh, chance=chance)
    if "dojo" in low or "clan research" in low:
        return GearDropSource(group="dojo", location_en=loc, location_zh="氏族道场实验室复制蓝图", chance=chance)

    # 2. In-game Market / Credits Blueprint
    if "market" in low or "credit" in low and ("blueprint" in low or "shop" in low):
        m_cr = re.search(r"(\d[\d,]*)", loc)
        if m_cr:
            return GearDropSource(
                group="shop",
                location_en=loc,
                location_zh=f"游戏内商店购买蓝图（{m_cr.group(1)} 星币）",
                chance=100.0,
            )
        return GearDropSource(group="shop", location_en=loc, location_zh="游戏内商店星币购买蓝图", chance=100.0)

    # 3. Quests
    for q_en, q_zh in _QUEST_ZH.items():
        if q_en in low:
            return GearDropSource(group="quest", location_en=loc, location_zh=f"{q_zh}奖励", chance=chance)
    if "quest" in low:
        return GearDropSource(group="quest", location_en=loc, location_zh=f"系列任务奖励（{loc}）", chance=chance)

    # 4. Baro / Invasions / Nemesis
    if "baro" in low or "void trader" in low:
        return GearDropSource(group="special", location_en=loc, location_zh="虚空商人 Baro Ki'Teer（双周轮换出售）", chance=chance)
    if "invasion" in low:
        return GearDropSource(group="special", location_en=loc, location_zh="入侵任务奖励（完成 3 次支援）", chance=chance)
    if "kuva lich" in low:
        return GearDropSource(group="nemesis", location_en=loc, location_zh="赤毒玄骸（击败对应赤毒玄骸获得）", chance=chance)
    if "sister of parvos" in low or "sisters of parvos" in low or "ergo glast" in low:
        return GearDropSource(group="nemesis", location_en=loc, location_zh="帕尔沃斯的姐妹 / Ergo Glast 商店兑换", chance=chance)
    if "technocyte coda" in low or "coda" in low and "eleanor" in low:
        return GearDropSource(group="nemesis", location_en=loc, location_zh="终幕（击败科技细胞终幕者 · Eleanor 兑换）", chance=chance)

    # 5. Duviri Circuit
    if "circuit" in low or "endless: tier" in low:
        loc_zh = dedup_rotation_label(_localize_node_string(loc, sol_map, rev_map))
        return GearDropSource(group="circuit", location_en=loc, location_zh=loc_zh or "双衍王境 · 无尽回廊（普通模式）", chance=chance)

    # 6. Assassination Boss
    if any(tok in low for tok in _BOSS_TOKENS):
        loc_zh = dedup_rotation_label(_localize_node_string(loc, sol_map, rev_map))
        if not loc_zh or loc_zh == loc:
            # Handle bare boss name via reverse dict
            boss_zh = rev_map.get(low, loc)
            loc_zh = f"刺杀 Boss · {boss_zh}"
        return GearDropSource(group="boss", location_en=loc, location_zh=loc_zh, chance=chance)

    # 7. Bounties / Syndicates / Simaris
    is_zariman_mission = "zariman" in low and any(
        m in low for m in ("void cascade", "void flood", "void armageddon", "exterminate", "mobile defense")
    )
    if not is_zariman_mission and any(tok in low for tok in _BOUNTY_SYNDICATE_TOKENS):
        loc_zh = dedup_rotation_label(_localize_node_string(loc, sol_map, rev_map))
        return GearDropSource(group="bounty", location_en=loc, location_zh=loc_zh or loc, chance=chance)

    # 8. Star Chart Missions / Enemies fallback
    loc_zh = dedup_rotation_label(_localize_node_string(loc, sol_map, rev_map))
    rot_m = re.search(r"Rotation\s+([ABC])", loc, re.IGNORECASE)
    rot = rot_m.group(1).upper() if rot_m else ""
    return GearDropSource(group="mission", location_en=loc, location_zh=loc_zh or loc, chance=chance, rotation=rot)


def _load_local_dictionaries() -> Tuple[
    Dict[str, Tuple[str, str, str]],
    Dict[str, Tuple[str, str]],
    Set[str],
    Dict[str, str],
    Dict[str, Tuple[str, str]],
]:
    """Load local `(wm_by_en, riven_zh_and_sub, baro_keys, baro_zh, sol_by_en)`."""
    wm_by_en: Dict[str, Tuple[str, str, str]] = {}
    p_wm = resolve_data_file("wm_items_dict.json")
    if p_wm is not None:
        try:
            raw = json.loads(p_wm.read_text(encoding="utf-8"))
            rows = raw.get("items", raw) if isinstance(raw, dict) else raw
            if isinstance(rows, list):
                for r in rows:
                    if isinstance(r, list) and len(r) >= 4:
                        slug = str(r[1] or "").strip().lower()
                        en = str(r[2] or "").strip()
                        zh = str(r[3] or "").strip()
                        thumb = str(r[5] or "").strip() if len(r) > 5 else ""
                        if slug and en:
                            wm_by_en[_norm_key(en)] = (slug, zh, thumb)
                            if en.lower().endswith(" set"):
                                wm_by_en.setdefault(_norm_key(en[:-4]), (slug, zh.replace(" 一套", "").strip(), thumb))
        except Exception:
            pass

    riven_zh_and_sub: Dict[str, Tuple[str, str]] = {}
    p_riv = resolve_data_file("weapons_riven.json")
    if p_riv is not None:
        try:
            raw = json.loads(p_riv.read_text(encoding="utf-8"))
            wmap = raw.get("weapons") or {}
            if isinstance(wmap, dict):
                for zh_n, rec in wmap.items():
                    if not isinstance(rec, dict):
                        continue
                    en_n = str(rec.get("en_name") or "").strip()
                    if not en_n:
                        continue
                    wtype = str(rec.get("weapon_type") or "").strip().lower()
                    rclass = str(rec.get("riven_class") or "").strip().lower()
                    wgroup = str(rec.get("weapon_group") or "").strip().lower()
                    if "bow" in wtype or "crossbow" in wtype:
                        sub = "bow"
                    elif rclass == "shotgun" or "shotgun" in wtype:
                        sub = "shotgun"
                    elif rclass == "melee" or wgroup == "melee" or "melee" in wtype:
                        sub = "melee"
                    elif rclass == "pistol" or wgroup == "secondary" or "pistol" in wtype or "throwing" in wtype:
                        sub = "pistol"
                    else:
                        sub = "rifle"
                    riven_zh_and_sub[_norm_key(en_n)] = (str(zh_n).strip(), sub)
        except Exception:
            pass

    baro_keys: Set[str] = set()
    baro_zh: Dict[str, str] = {}
    p_baro = resolve_data_file("baro_catalog.json")
    if p_baro is not None:
        try:
            raw = json.loads(p_baro.read_text(encoding="utf-8"))
            zh_ov = raw.get("zh_overrides") if isinstance(raw, dict) else {}
            if isinstance(zh_ov, dict):
                for en_k, zh_v in zh_ov.items():
                    nk = _norm_key(en_k)
                    if nk:
                        baro_keys.add(nk)
                        if zh_v:
                            baro_zh[nk] = str(zh_v)
        except Exception:
            pass

    sol_by_en: Dict[str, Tuple[str, str]] = {}
    p_sol = resolve_data_file("sol_nodes.json")
    if p_sol is not None:
        try:
            raw = json.loads(p_sol.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for vals in raw.values():
                    if isinstance(vals, list) and len(vals) >= 3:
                        n_en, n_zh, p_en = str(vals[0] or ""), str(vals[1] or ""), str(vals[2] or "")
                        if n_en and p_en:
                            pair = (n_zh or n_en, _PLANET_ZH.get(p_en, p_en))
                            sol_by_en[_norm_key(f"{p_en}:{n_en}")] = pair
                            if n_zh and _CJK_RE.search(n_zh):
                                sol_by_en.setdefault(_norm_key(n_en), pair)
        except Exception:
            pass

    return wm_by_en, riven_zh_and_sub, baro_keys, baro_zh, sol_by_en


def _compute_tags_and_primary_badge(
    kind: str,
    weapon_slot: str,
    components: Sequence[GearComponent],
) -> Tuple[List[str], str, str, str]:
    """Compute filter tags & primary source badge `(tags, zh, en, color_hex)`."""
    tags: Set[str] = set()
    groups: Set[str] = set()
    all_text = ""

    for comp in components:
        for s in comp.sources:
            groups.add(s.group)
            all_text += f" {s.location_en} {s.location_zh}".lower()

    if kind == "warframe":
        if "shop" in groups or "dojo" in groups:
            tags.add("shop_dojo")
        if "boss" in groups:
            tags.add("boss")
        if "quest" in groups:
            tags.add("quest")
        if "bounty" in groups:
            tags.add("bounty_syndicate")
        if "circuit" in groups or "special" in groups or "mission" in groups:
            tags.add("circuit_special")

        if "quest" in groups:
            return sorted(tags), "系列任务", "Quest", "#C084FC"
        if "boss" in groups:
            return sorted(tags), "刺杀 Boss", "Boss Drop", "#FB7185"
        if "dojo" in groups:
            return sorted(tags), "道场实验室", "Dojo Lab", "#38BDF8"
        if "bounty" in groups:
            return sorted(tags), "赏金", "Bounty", "#34D399"
        if "circuit" in groups:
            return sorted(tags), "无尽回廊", "Circuit", "#A78BFA"
        if "shop" in groups:
            return sorted(tags), "商店蓝图", "Market BP", "#F5C542"
        return sorted(tags), "星图/特殊", "Mission/Special", "#60A5FA"

    # Weapon tags
    if weapon_slot in ("primary", "secondary", "melee"):
        tags.add(weapon_slot)
    if "dojo" in groups:
        tags.add("dojo")
    if "nemesis" in groups:
        tags.add("nemesis")
    if "special" in groups or "bounty" in groups or any(k in all_text for k in ("baro", "虚空商人", "invasion", "入侵", "syndicate", "声望商店")):
        tags.add("baro_invasion_syndicate")

    if "nemesis" in groups:
        if "终幕" in all_text or "coda" in all_text:
            return sorted(tags), "终幕武器", "Coda", "#C084FC"
        if "姐妹" in all_text or "sister" in all_text or "tenet" in all_text:
            return sorted(tags), "姐妹/信条", "Tenet", "#38BDF8"
        return sorted(tags), "赤毒玄骸", "Kuva Lich", "#FB7185"
    if "baro" in all_text or "虚空商人" in all_text:
        return sorted(tags), "虚空商人", "Baro", "#F5C542"
    if "入侵" in all_text or "invasion" in all_text:
        return sorted(tags), "入侵奖励", "Invasion", "#F97316"
    if "dojo" in groups:
        return sorted(tags), "道场实验室", "Dojo Lab", "#38BDF8"
    if "bounty" in groups:
        return sorted(tags), "赏金", "Bounty", "#34D399"
    if "quest" in groups:
        return sorted(tags), "系列任务", "Quest", "#C084FC"
    if "boss" in groups:
        return sorted(tags), "刺杀 Boss", "Boss Drop", "#FB7185"
    if "shop" in groups:
        return sorted(tags), "商店蓝图", "Market BP", "#F5C542"
    return sorted(tags), "星图/掉落", "Mission/Drop", "#60A5FA"


def _dedup_sources(sources: List[GearDropSource], limit: int = 8) -> List[GearDropSource]:
    seen: Set[str] = set()
    out: List[GearDropSource] = []
    # Sort: fixed channels (shop/dojo/quest/nemesis/bounty/boss/circuit/special) first, then mission by chance desc
    prio = {
        "nemesis": 0,
        "dojo": 1,
        "quest": 2,
        "shop": 3,
        "boss": 4,
        "bounty": 5,
        "circuit": 6,
        "special": 7,
        "mission": 8,
    }
    ordered = sorted(sources, key=lambda s: (prio.get(s.group, 9), -(s.chance or 0.0), s.location_zh))
    for s in ordered:
        k = _norm_key(s.location_zh or s.location_en)
        if not k or k in seen:
            continue
        seen.add(k)
        out.append(s)
        if len(out) >= limit:
            break
    return out


# ---------------------------------------------------------------------------
# Reverse-Index Helpers (`browse.wf` + `WFCD/warframe-drop-data`)
# ---------------------------------------------------------------------------

_ENEMY_ZH_OVERRIDES: Dict[str, str] = {
    "void fissure corrupted enemy": "虚空裂缝 · 堕落敌人",
    "exploiter orb": "刺杀 Boss · 剥削者圆蛛（奥布山谷）",
    "profit-taker": "刺杀 Boss · 利润收割者圆蛛（奥布山谷）",
    "demolisher boiler": "天王星 · Ur (中断) · 爆破使 沸燃者",
    "demolisher thrasher": "天王星 · Ur (中断) · 爆破使 鞭击者",
    "demolisher charger": "天王星 · Ur (中断) · 爆破使 疾冲者",
    "demolisher juggernaut": "天王星 · Ur (中断) · 爆破使 巨兽",
    "demolisher": "中断任务 · 爆破使",
    "stalker": "追猎者 (Stalker)",
    "shadow stalker": "暗影追猎者 (Shadow Stalker)",
    "protector stalker": "守护追猎者 (Protector Stalker)",
    "zanuka hunter": "Zanuka 猎手",
    "the grustrag three": "三霸 (Grustrag Three)",
    "vapos aquila": "木星 · 气态巨行星 敌人",
    "drekar manic": "天王星 · 狂躁 Grineer",
    "grineer manic": "Grineer 狂躁者",
    "kuva jester": "赤毒小丑",
    "kuva guardian": "赤毒守卫者",
    "condrix": "Sentient 灵煞",
    "aerolyst": "Sentient 空灵使",
    "symbilyst": "Sentient 共生使",
    "brachiolyst": "Sentient 腕灵使",
    "conculyst": "Sentient 震荡使",
    "battalyst": "Sentient 武装使",
}

_MT_CODE_TO_EN: Dict[str, str] = {
    "MT_ASSASSINATION": "Assassination",
    "MT_CAPTURE": "Capture",
    "MT_DEFENSE": "Defense",
    "MT_DISRUPTION": "Disruption",
    "MT_EVACUATION": "Defection",
    "MT_EXCAVATION": "Excavation",
    "MT_EXTERMINATION": "Exterminate",
    "MT_HIVE": "Hive",
    "MT_HIJACK": "Hijack",
    "MT_INFESTED_SALVAGE": "Infested Salvage",
    "MT_INTEL": "Spy",
    "MT_INTERCEPTION": "Interception",
    "MT_MOBILE_DEFENSE": "Mobile Defense",
    "MT_PURSUIT": "Pursuit",
    "MT_RESCUE": "Rescue",
    "MT_RUSH": "Rush",
    "MT_SABOTAGE": "Sabotage",
    "MT_SURVIVAL": "Survival",
    "MT_VOID_CASCADE": "Void Cascade",
    "MT_VOID_FLOOD": "Void Flood",
    "MT_VOID_ARMAGEDDON": "Void Armageddon",
    "MT_ALCHEMY": "Alchemy",
    "MT_ASCENSION": "Ascension",
    "MT_SHRINE_DEFENSE": "Shrine Defense",
    "MT_MIRROR_DEFENSE": "Mirror Defense",
    "MT_CONJUNCTION_SURVIVAL": "Conjunction Survival",
    "MT_LEGACYTE_HARVEST": "Legacyte Harvest",
    "MT_STAGE_DEFENSE": "Stage Defense",
    "MT_FACEOFF": "Faceoff",
}

_TIER_LETTER_TO_NUM: Dict[str, str] = {
    "a": "1",
    "b": "2",
    "c": "3",
    "d": "4",
    "e": "5",
    "f": "6",
}

_VENDOR_MANIFEST_MAP: Tuple[Tuple[str, str, str], ...] = (
    ("chippervendormanifest", "Kahl's Garrison · Chipper (Stock)", "卡尔驻军 · Chipper 商店（储备兑换）"),
    ("archimedeanvoideclipsemanifest", "Zariman · Archimedean Yonta (Lua Thrax Plasm)", "扎里曼 · Yonta 商店（月球碎浆兑换）"),
    ("melicavendormanifest", "Deimos · Otak (Crystal Fragments)", "火卫二 · Otak 商店（水晶碎片兑换）"),
    ("ascensionvendormanifest", "Mercury Relay · Ordis (Vestigial Motes)", "水星中继站 · Ordis 商店（残余微粒兑换）"),
    ("fivefatesvendormanifest", "Earth Cetus · Koumei Shrine (Fate Pearls)", "地球希图斯 · Koumei 神龛（命运珍珠兑换）"),
    ("temple1999vendormanifest", "1999 Höllvania · Flare (Shop)", "1999 霍瓦尼亚 · Flare 商店兑换"),
    ("hexscaldranweaponsvendormanifest", "1999 Höllvania · Hex Shop", "1999 霍瓦尼亚 · 六人组商店兑换"),
    ("triadpityvendormanifest", "Tau · Triad Vendor", "Tau 星区 · 商店兑换"),
    ("nightcapvendormanifest", "Fortuna · Nightcap Vendor", "福尔图娜 · Nightcap 商店兑换"),
    ("duvirimurmurposteventvendormanifest", "Duviri · Acrithis Shop", "双衍王境 · Acrithis 商店兑换"),
    ("mechsurvivalvendormanifest", "Deimos Necralisk · Father (Entrati Standing)", "魔胎之境 · Father 声望商店"),
    ("hunhowvendormanifest", "Relay / Special Vendor", "特殊商店兑换"),
    ("aspirantzorbavendormanifest", "Relay / Special Vendor", "中继站 · 商店兑换"),
    ("waterfightvendormanifest", "Dog Days Event · Nakak", "三伏天活动 · Nakak 兑换"),
    ("fortunavalentinesvendormanifest", "Star Days Event · Ticker", "星日活动 · Ticker 兑换"),
)

_PART_SUFFIX_TABLE: Tuple[Tuple[str, str, str, str], ...] = (
    ("neuroptics", "neuroptics", "Neuroptics", "头部神经光元"),
    ("helmet", "neuroptics", "Neuroptics", "头部神经光元"),
    ("chassis", "chassis", "Chassis", "机体"),
    ("systems", "systems", "Systems", "系统"),
    ("upper limb", "upper limb", "Upper Limb", "上弓臂"),
    ("upperlimb", "upper limb", "Upper Limb", "上弓臂"),
    ("lower limb", "lower limb", "Lower Limb", "下弓臂"),
    ("lowerlimb", "lower limb", "Lower Limb", "下弓臂"),
    ("left gauntlet", "left gauntlet", "Left Gauntlet", "左拳套"),
    ("leftgauntlet", "left gauntlet", "Left Gauntlet", "左拳套"),
    ("right gauntlet", "right gauntlet", "Right Gauntlet", "右拳套"),
    ("rightgauntlet", "right gauntlet", "Right Gauntlet", "右拳套"),
    ("barrel", "barrel", "Barrel", "枪管"),
    ("receiver", "receiver", "Receiver", "枪机"),
    ("stock", "stock", "Stock", "枪托"),
    ("blades", "blade", "Blades", "刀刃"),
    ("blade", "blade", "Blade", "刀刃"),
    ("handle", "handle", "Handle", "握柄"),
    ("hilt", "hilt", "Hilt", "剑柄"),
    ("grip", "grip", "Grip", "握把"),
    ("guard", "guard", "Guard", "护手"),
    ("gauntlet", "gauntlet", "Gauntlet", "拳套"),
    ("limb", "limb", "Limb", "弓臂"),
    ("string", "string", "String", "弓弦"),
    ("link", "link", "Link", "连接件"),
    ("ornament", "ornament", "Ornament", "饰物"),
    ("pouch", "pouch", "Pouch", "镖袋"),
    ("stars", "stars", "Stars", "飞镖"),
    ("disc", "disc", "Disc", "圆盘"),
    ("head", "head", "Head", "锤头"),
    ("boot", "boot", "Boot", "靴部"),
    ("chain", "chain", "Chain", "链条"),
    ("motor", "motor", "Motor", "马达"),
    ("heatsink", "heatsink", "Heatsink", "散热器"),
    ("rivet", "rivet", "Rivet", "铆钉"),
    ("subcortex", "subcortex", "Subcortex", "下皮质"),
    ("core", "core", "Core", "核心"),
)


def _strip_store_items(uid: str) -> str:
    s = str(uid or "").strip()
    if "/StoreItems/" in s:
        return s.replace("/StoreItems/", "/", 1)
    return s


def _is_crafting_resource_uid(uid: str) -> bool:
    low = str(uid or "").strip().lower()
    if not low:
        return False
    return any(
        tok in low
        for tok in (
            "/miscitems/",
            "/resources/",
            "/fish/",
            "/gems/",
            "/minerals/",
            "/research/",
            "/restoratives/",
            "orokincell",
            "argon",
            "nitain",
            "forma",
            "kuva",
            "alloyplate",
            "ferrite",
            "rubedo",
            "salvage",
            "circuits",
            "nanospores",
            "plastids",
            "polymerbundle",
            "cryotic",
            "oxium",
            "neurode",
            "neuralsensor",
            "morphic",
            "gallium",
            "controlmodule",
            "tellurium",
            "fieldron",
            "detonite",
            "mutagen",
        )
    )


def _infer_component_meta(raw_name: str, unique_name: str = "") -> Optional[Tuple[str, str, str]]:
    """Infer `(comp_key, comp_en, comp_zh)` from a component's display name or `uniqueName`."""
    nm = str(raw_name or "").strip()
    uid = str(unique_name or "").strip()

    if nm:
        low_n = nm.lower()
        if low_n in _IGNORED_CRAFTING_COMPONENTS:
            return None
        if low_n == "blueprint":
            return ("blueprint", "Blueprint", "总图")
        for tok, ck, cen, czh in _PART_SUFFIX_TABLE:
            if tok in low_n:
                return (ck, cen, czh)
        if "blueprint" in low_n:
            return ("blueprint", "Blueprint", "总图")
        return (low_n, nm, _localize_component_name(nm))

    if not uid or _is_crafting_resource_uid(uid):
        return None
    tail = uid.rsplit("/", 1)[-1]
    low_t = tail.lower()
    # Check specific parts BEFORE generic "blueprint" (e.g. HydroidHelmetBlueprint -> neuroptics)
    for tok, ck, cen, czh in _PART_SUFFIX_TABLE:
        if tok in low_t:
            return (ck, cen, czh)
    if low_t.endswith("blueprint") or "blueprint" in low_t:
        return ("blueprint", "Blueprint", "总图")
    if "/weaponparts/" in uid.lower() or "/warframerecipes/" in uid.lower():
        return (low_t, tail, _localize_component_name(tail))
    return None


def _localize_bounty_pool(pool_id: str, rot_letter: str = "") -> Optional[Tuple[str, str, str]]:
    """Map an unregioned `ExportRewards.json` pool ID to `(loc_en, loc_zh, group)`."""
    pid = str(pool_id or "").strip()
    if not pid:
        return None
    low = pid.lower()
    rot_zh = f" · {rot_letter} 轮" if rot_letter else ""
    rot_en = f", Rotation {rot_letter}" if rot_letter else ""

    m_tier = re.search(r"tier([a-f])", low)
    tier_num = _TIER_LETTER_TO_NUM.get(m_tier.group(1), "") if m_tier else ""
    tier_zh = f" · {tier_num} 阶" if tier_num else ""
    tier_en = f" · Tier {tier_num}" if tier_num else ""

    if "zarimanjob" in low or ("zariman" in low and "bounty" in low):
        return (f"Zariman Bounty{tier_en}{rot_en}", f"扎里曼赏金{tier_zh}{rot_zh}", "bounty")
    if "cetus" in low or "eidolonjob" in low or "plaguestar" in low:
        return (f"Cetus Bounty{tier_en}{rot_en}", f"地球 · 希图斯赏金{tier_zh}{rot_zh}", "bounty")
    if "solaris" in low or "venusjob" in low or "orbvallis" in low or "profit" in low:
        if "profit" in low:
            return (f"Fortuna · Profit-Taker Bounty{tier_en}{rot_en}", f"金星 · 利润收割者赏金{tier_zh}{rot_zh}", "bounty")
        return (f"Fortuna Bounty{tier_en}{rot_en}", f"金星 · 福尔图娜赏金{tier_zh}{rot_zh}", "bounty")
    if "deimos" in low or "cambion" in low or "vaultbounty" in low:
        if "vault" in low:
            return (f"Deimos Isolation Vault Bounty{tier_en}{rot_en}", f"火卫二 · 魔胎之境隔离库赏金{tier_zh}{rot_zh}", "bounty")
        return (f"Deimos Bounty{tier_en}{rot_en}", f"火卫二 · 魔胎之境赏金{tier_zh}{rot_zh}", "bounty")
    if "entratilab" in low or "labjob" in low or "sanctum" in low:
        return (f"Sanctum Anatomica Bounty{tier_en}{rot_en}", f"火卫二 · 解剖圣所赏金{tier_zh}{rot_zh}", "bounty")
    if "1999" in low or "hex" in low:
        if "bounty" in low or "tier" in low:
            return (f"1999 Höllvania Bounty{tier_en}{rot_en}", f"1999 霍瓦尼亚赏金{tier_zh}{rot_zh}", "bounty")
        return (f"1999 Höllvania Mission{rot_en}", f"1999 霍瓦尼亚任务{rot_zh}", "mission")
    if "duviri" in low:
        if "endless" in low:
            return (f"Duviri: The Circuit{rot_en}", f"双衍王境 · 无尽回廊{rot_zh}", "circuit")
        return (f"Duviri Experience{rot_en}", f"双衍王境任务奖励{rot_zh}", "bounty")
    if "tau" in low or "perita" in low:
        return (f"Tau Mission{tier_en}{rot_en}", f"Tau 星区任务{tier_zh}{rot_zh}", "mission")
    if "sanctuary" in low or "onslaught" in low:
        if "elite" in low:
            return (f"Elite Sanctuary Onslaught{rot_en}", f"精英圣殿突袭{rot_zh}", "mission")
        return (f"Sanctuary Onslaught{rot_en}", f"圣殿突袭{rot_zh}", "mission")
    if "granum" in low or "protea" in low or "treasurer" in low:
        return (f"Granum Void{rot_en}", f"格拉努虚空{rot_zh}", "mission")
    if "railjack" in low or "crewship" in low or "skirmish" in low or "orphi" in low or "volatile" in low:
        return (f"Railjack Mission{rot_en}", f"九重天任务{rot_zh}", "mission")
    if "spy" in low:
        return (f"Spy Mission{rot_en}", f"间谍任务{rot_zh}", "mission")
    if "bossmissionrewards" in low:
        tail = pid.rsplit("/", 1)[-1].replace("Rewards", "")
        return (f"Assassination Boss ({tail})", f"刺杀 Boss · {tail}", "boss")
    return None


def _localize_enemy_drop(
    enemy_en: str,
    rev_en_to_zh: Dict[str, str],
    dict_zh: Optional[Dict[str, str]] = None,
) -> Tuple[str, str]:
    """Return `(group, location_zh)` for an enemy blueprint drop from `blueprintLocations.json`."""
    raw = str(enemy_en or "").strip()
    low = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", raw)).strip().lower()
    group = "boss" if any(tok in low for tok in _BOSS_TOKENS) else "mission"
    if low in _ENEMY_ZH_OVERRIDES:
        return group, _ENEMY_ZH_OVERRIDES[low]
    for k, v in _ENEMY_ZH_OVERRIDES.items():
        if k in low and len(k) >= 10:
            return group, v
    zh = _translate_enemy_name(raw, rev_en_to_zh, dict_zh)
    if group == "boss":
        return group, f"刺杀 Boss · {zh}"
    return group, f"敌人掉落 · {zh}"


def _build_browse_reverse_indices(
    *,
    browse_recipes: Optional[Dict[str, Any]],
    browse_rewards: Optional[Dict[str, Any]],
    browse_regions: Optional[Dict[str, Any]],
    browse_syndicates: Optional[Dict[str, Any]],
    browse_vendors: Optional[Dict[str, Any]],
    browse_dojo_recipes: Optional[Dict[str, Any]],
    dict_en: Dict[str, str],
    dict_zh: Dict[str, str],
    sol_by_en: Dict[str, Tuple[str, str]],
    rev_en_to_zh: Dict[str, str],
) -> Tuple[
    Dict[str, List[Tuple[str, str, str, str]]],
    Dict[str, List[GearDropSource]],
]:
    """Build:
      1) `gear_uid_to_parts`: `gear_uid -> [(part_uid_or_bp_uid, comp_key, comp_en, comp_zh), ...]`
      2) `item_uid_to_sources`: normalized `item_uid -> List[GearDropSource]`
    from official `browse.wf` exports (`ExportRecipes`, `ExportRewards`, `ExportRegions`,
    `ExportSyndicates`, `ExportVendors`, `ExportDojoRecipes`).
    """
    gear_uid_to_parts: Dict[str, List[Tuple[str, str, str, str]]] = {}
    item_uid_to_sources: Dict[str, List[GearDropSource]] = {}

    def _add_src(uid: str, src: GearDropSource) -> None:
        key = _strip_store_items(uid)
        if key:
            item_uid_to_sources.setdefault(key, []).append(src)

    # 1. Build recipe maps: result_uid -> recipe_bp_uid (so we link component -> component BP -> gear)
    result_to_bp: Dict[str, str] = {}
    if isinstance(browse_recipes, dict):
        for bp_uid, rec in browse_recipes.items():
            if not isinstance(rec, dict):
                continue
            res_uid = _strip_store_items(str(rec.get("resultType") or ""))
            clean_bp = _strip_store_items(bp_uid)
            if res_uid and clean_bp:
                result_to_bp[res_uid] = clean_bp

        for bp_uid, rec in browse_recipes.items():
            if not isinstance(rec, dict):
                continue
            res_uid = _strip_store_items(str(rec.get("resultType") or ""))
            clean_bp = _strip_store_items(bp_uid)
            if not res_uid or not clean_bp:
                continue
            # Only track Warframe & Weapon root recipes
            if not (res_uid.startswith("/Lotus/Powersuits/") or res_uid.startswith("/Lotus/Weapons/")):
                continue
            parts_list = gear_uid_to_parts.setdefault(res_uid, [])
            parts_list.append((clean_bp, "blueprint", "Blueprint", "总图"))
            for ing in rec.get("ingredients") or []:
                if not isinstance(ing, dict):
                    continue
                ing_uid = _strip_store_items(str(ing.get("ItemType") or ""))
                if not ing_uid or _is_crafting_resource_uid(ing_uid):
                    continue
                meta = _infer_component_meta("", ing_uid)
                if meta is None:
                    continue
                ck, cen, czh = meta
                parts_list.append((ing_uid, ck, cen, czh))
                # If the ingredient itself has a crafting blueprint (e.g. HydroidHelmetBlueprint -> HydroidHelmetComponent)
                part_bp = result_to_bp.get(ing_uid)
                if part_bp and part_bp != ing_uid:
                    parts_list.append((part_bp, ck, cen, czh))

    # 2. ExportRegions: pool_id -> list of localized (loc_en, loc_zh, group)
    pool_to_region_locs: Dict[str, List[Tuple[str, str, str]]] = {}
    if isinstance(browse_regions, dict):
        for _rid, reg in browse_regions.items():
            if not isinstance(reg, dict):
                continue
            manifests = reg.get("rewardManifests") or []
            if not manifests:
                continue
            node_key = str(reg.get("name") or "")
            sys_key = str(reg.get("systemName") or "")
            mname_key = str(reg.get("missionName") or "")
            mtype_code = str(reg.get("missionType") or "")

            node_en = str(dict_en.get(node_key) or node_key.rsplit("/", 1)[-1]).strip()
            node_zh = str(dict_zh.get(node_key) or "").strip()
            sys_en = str(dict_en.get(sys_key) or sys_key.rsplit("/", 1)[-1]).strip()
            sys_zh = str(_PLANET_ZH.get(sys_en) or dict_zh.get(sys_key) or sys_en).strip()
            if sys_zh == "扎里曼号":
                sys_zh = "扎里曼"
            mode_en = str(dict_en.get(mname_key) or _MT_CODE_TO_EN.get(mtype_code, "")).strip()
            mode_zh = str(dict_zh.get(mname_key) or _MISSION_ZH_LOWER.get(mode_en.lower(), mode_en)).strip()

            # Fallback sol_nodes lookup if node_zh missing
            if not node_zh or not _CJK_RE.search(node_zh):
                sol_hit = sol_by_en.get(_norm_key(f"{sys_en}:{node_en}")) or sol_by_en.get(_norm_key(node_en))
                if sol_hit and sol_hit[0]:
                    node_zh = sol_hit[0]
            if not node_zh:
                node_zh = node_en

            loc_en = f"{sys_en}/{node_en} ({mode_en})" if mode_en else f"{sys_en}/{node_en}"
            loc_zh = f"{sys_zh} · {node_zh} ({mode_zh})" if (mode_zh and mode_zh != node_zh) else f"{sys_zh} · {node_zh}"
            grp = "boss" if mtype_code == "MT_ASSASSINATION" else "mission"

            for mf in manifests:
                if isinstance(mf, str) and mf:
                    pool_to_region_locs.setdefault(mf, []).append((loc_en, loc_zh, grp))

    # 3. ExportRewards: map mission/boss/bounty reward entries to item_uid
    if isinstance(browse_rewards, dict):
        rot_letters = ("A", "B", "C")
        for pool_id, tiers in browse_rewards.items():
            if not isinstance(tiers, list):
                continue
            has_rotations = len(tiers) > 1
            reg_locs = pool_to_region_locs.get(pool_id, [])
            for ti, tier_entries in enumerate(tiers):
                if not isinstance(tier_entries, list):
                    continue
                rot = rot_letters[ti] if (has_rotations and ti < 3) else ""
                rot_en = f", Rotation {rot}" if rot else ""
                rot_zh = f" · {rot} 轮" if rot else ""
                for entry in tier_entries:
                    if not isinstance(entry, dict):
                        continue
                    raw_t = str(entry.get("type") or "")
                    if not raw_t or "Projection" in raw_t:
                        continue
                    item_uid = _strip_store_items(raw_t)
                    # Only index blueprints / weapon parts / warframes / weapons
                    if not (
                        "/Recipes/" in item_uid
                        or "/WeaponParts/" in item_uid
                        or "/Powersuits/" in item_uid
                        or "/Weapons/" in item_uid
                    ):
                        continue
                    prob = entry.get("probability")
                    ch_pct = round(float(prob) * 100.0, 2) if isinstance(prob, (int, float)) else None

                    if reg_locs:
                        for loc_en, loc_zh, grp in reg_locs[:6]:
                            if "bossmissionrewards" in pool_id.lower():
                                grp = "boss"
                            _add_src(
                                item_uid,
                                GearDropSource(
                                    group=grp,
                                    location_en=f"{loc_en}{rot_en}",
                                    location_zh=dedup_rotation_label(f"{loc_zh}{rot_zh}"),
                                    chance=ch_pct,
                                    rotation=rot,
                                ),
                            )
                    else:
                        bty = _localize_bounty_pool(pool_id, rot)
                        if bty is not None:
                            b_en, b_zh, b_grp = bty
                            _add_src(
                                item_uid,
                                GearDropSource(
                                    group=b_grp,
                                    location_en=b_en,
                                    location_zh=dedup_rotation_label(b_zh),
                                    chance=ch_pct,
                                    rotation=rot,
                                ),
                            )

    # 4. ExportSyndicates: syndicate favours
    if isinstance(browse_syndicates, dict):
        for _sid, syn in browse_syndicates.items():
            if not isinstance(syn, dict):
                continue
            nkey = str(syn.get("name") or "")
            syn_en = str(dict_en.get(nkey) or _sid).strip()
            syn_zh = str(_SYNDICATE_ZH.get(syn_en.lower()) or dict_zh.get(nkey) or syn_en).strip()
            if syn_zh in ("中枢 Simaris", "Cephalon Simaris"):
                syn_zh = "中枢西玛里斯"
            for fav in syn.get("favours") or []:
                if not isinstance(fav, dict):
                    continue
                raw_item = str(fav.get("storeItem") or fav.get("item") or "")
                if not raw_item:
                    continue
                item_uid = _strip_store_items(raw_item)
                if not ("/Recipes/" in item_uid or "/Weapons/" in item_uid or "/Powersuits/" in item_uid):
                    continue
                cost = fav.get("standingCost")
                if isinstance(cost, (int, float)) and cost > 0:
                    loc_en = f"{syn_en} ({int(cost):,} Standing)"
                    loc_zh = f"{syn_zh}声望商店（{int(cost):,} 声望）"
                else:
                    loc_en = f"{syn_en} Syndicate Shop"
                    loc_zh = f"{syn_zh}声望商店"
                _add_src(
                    item_uid,
                    GearDropSource(group="bounty", location_en=loc_en, location_zh=loc_zh, chance=100.0),
                )

    # 5. ExportVendors: special NPC / pity shops (Kahl/Chipper, Yonta, Otak, Ordis, Koumei, 1999, etc.)
    if isinstance(browse_vendors, dict):
        for vid, vdata in browse_vendors.items():
            if not isinstance(vdata, dict):
                continue
            low_v = str(vid).lower()
            if "radiolegion" in low_v or "baro" in low_v or "voidtrader" in low_v:
                continue
            v_en, v_zh = "", ""
            for key_tok, en_lbl, zh_lbl in _VENDOR_MANIFEST_MAP:
                if key_tok in low_v:
                    v_en, v_zh = en_lbl, zh_lbl
                    break
            if not v_zh:
                continue
            for it in vdata.get("items") or []:
                if not isinstance(it, dict):
                    continue
                raw_item = str(it.get("storeItem") or "")
                if not raw_item:
                    continue
                item_uid = _strip_store_items(raw_item)
                if not ("/Recipes/WarframeRecipes/" in item_uid or "/Recipes/Weapons/" in item_uid):
                    continue
                _add_src(
                    item_uid,
                    GearDropSource(group="bounty", location_en=v_en, location_zh=v_zh, chance=100.0),
                )

    # 6. ExportDojoRecipes: Clan Dojo labs
    if isinstance(browse_dojo_recipes, dict):
        research = browse_dojo_recipes.get("research")
        if isinstance(research, dict):
            for bp_uid, rdata in research.items():
                if not isinstance(rdata, dict):
                    continue
                clean_bp = _strip_store_items(bp_uid)
                low_bp = clean_bp.lower()
                if not ("/recipes/" in low_bp or "/clantech/" in low_bp or "/weapons/" in low_bp):
                    continue
                ings_blob = " ".join(
                    str(i.get("ItemType") or "").lower()
                    for i in (rdata.get("ingredients") or [])
                    if isinstance(i, dict)
                )
                if "/chem/" in low_bp or "chemfragment" in ings_blob or "grineer" in low_bp:
                    lab_en, lab_zh = "Chem Lab", "氏族道场 · 化学实验室复制蓝图"
                elif "/bio/" in low_bp or "biofragment" in ings_blob or "infested" in low_bp:
                    lab_en, lab_zh = "Bio Lab", "氏族道场 · 生物实验室复制蓝图"
                elif "/energy/" in low_bp or "energyfragment" in ings_blob or "corpus" in low_bp:
                    lab_en, lab_zh = "Energy Lab", "氏族道场 · 能量实验室复制蓝图"
                elif "ventkid" in low_bp or "bash" in low_bp:
                    lab_en, lab_zh = "Ventkids' Bash Lab", "氏族道场 · 通风小子涂鸦实验室复制蓝图"
                elif "orokin" in low_bp:
                    lab_en, lab_zh = "Orokin Lab", "氏族道场 · 奥罗金实验室复制蓝图"
                else:
                    lab_en, lab_zh = "Tenno Lab", "氏族道场 · Tenno 实验室复制蓝图"
                _add_src(
                    clean_bp,
                    GearDropSource(group="dojo", location_en=lab_en, location_zh=lab_zh, chance=100.0),
                )

    return gear_uid_to_parts, item_uid_to_sources


def _split_drop_item_name(item_name: str) -> Tuple[str, str, str, str]:
    """Split a drop-table item name like `'Hildryn Neuroptics Blueprint'` or `'Acceltra Blueprint'`
    into `(norm_gear_name, comp_key, comp_en, comp_zh)`.
    """
    raw = str(item_name or "").strip()
    if not raw:
        return "", "", "", ""
    # Strip trailing "Blueprint" first so we can inspect part suffix
    base = re.sub(r"\s+Blueprint$", "", raw, flags=re.IGNORECASE).strip()
    low_b = base.lower()
    for tok, ck, cen, czh in _PART_SUFFIX_TABLE:
        if low_b.endswith(" " + tok):
            gear_base = base[: -(len(tok) + 1)].strip()
            return _norm_key(gear_base), ck, cen, czh
    # Plain "<Gear> Blueprint" or "<Gear>"
    return _norm_key(base), "blueprint", "Blueprint", "总图"


def _build_drop_data_name_index(
    *,
    blueprint_locations: Optional[Any],
    mission_rewards: Optional[Any],
    sol_by_en: Dict[str, Tuple[str, str]],
    rev_en_to_zh: Dict[str, str],
) -> Dict[Tuple[str, str], List[GearDropSource]]:
    """Index `WFCD/warframe-drop-data` `blueprintLocations.json` & `missionRewards.json`
    into `(norm_gear_name, comp_key) -> List[GearDropSource]`.
    """
    out: Dict[Tuple[str, str], List[GearDropSource]] = {}

    def _add(gear_nk: str, ck: str, src: GearDropSource) -> None:
        if gear_nk and ck:
            out.setdefault((gear_nk, ck), []).append(src)

    # 1. blueprintLocations.json (Boss & Enemy drops, e.g. Exploiter Orb, Demolishers, Harrow Chassis)
    bp_list = (
        blueprint_locations.get("blueprintLocations")
        if isinstance(blueprint_locations, dict)
        else blueprint_locations
    )
    if isinstance(bp_list, list):
        for entry in bp_list:
            if not isinstance(entry, dict):
                continue
            item_name = str(entry.get("itemName") or "").strip()
            if not item_name or "prime" in item_name.lower():
                continue
            gear_nk, ck, _cen, _czh = _split_drop_item_name(item_name)
            if not gear_nk:
                continue
            for en_rec in entry.get("enemies") or []:
                if not isinstance(en_rec, dict):
                    continue
                enemy_name = str(en_rec.get("enemyName") or "").strip()
                if not enemy_name:
                    continue
                bp_ch = en_rec.get("enemyBlueprintDropChance")
                cond_ch = en_rec.get("chance")
                eff_ch: Optional[float] = None
                if isinstance(bp_ch, (int, float)) and isinstance(cond_ch, (int, float)):
                    eff_ch = round(float(bp_ch) * float(cond_ch) / 100.0, 2)
                elif isinstance(cond_ch, (int, float)):
                    eff_ch = round(float(cond_ch), 2)
                grp, loc_zh = _localize_enemy_drop(enemy_name, rev_en_to_zh)
                _add(
                    gear_nk,
                    ck,
                    GearDropSource(group=grp, location_en=enemy_name, location_zh=loc_zh, chance=eff_ch),
                )

    # 2. missionRewards.json (supplement for any mission/boss blueprint drops)
    mr_root = (
        mission_rewards.get("missionRewards")
        if isinstance(mission_rewards, dict)
        else None
    )
    if isinstance(mr_root, dict):
        for planet_en, nodes in mr_root.items():
            if not isinstance(nodes, dict):
                continue
            for node_en, ndata in nodes.items():
                if not isinstance(ndata, dict):
                    continue
                mode_en = str(ndata.get("gameMode") or "").strip()
                rewards_obj = ndata.get("rewards")
                base_loc = f"{planet_en}/{node_en} ({mode_en})" if mode_en else f"{planet_en}/{node_en}"

                def _consume_reward_rows(rows: Any, rot_letter: str = "") -> None:
                    if not isinstance(rows, list):
                        return
                    loc_full = f"{base_loc}, Rotation {rot_letter}" if rot_letter else base_loc
                    for r in rows:
                        if not isinstance(r, dict):
                            continue
                        iname = str(r.get("itemName") or "").strip()
                        if not iname or "prime" in iname.lower() or "relic" in iname.lower():
                            continue
                        low_i = iname.lower()
                        if not (
                            low_i.endswith(" blueprint")
                            or any(low_i.endswith(" " + tok) for tok, _, _, _ in _PART_SUFFIX_TABLE)
                        ):
                            continue
                        gear_nk, ck, _cen, _czh = _split_drop_item_name(iname)
                        if not gear_nk:
                            continue
                        ch = r.get("chance")
                        ch_val = round(float(ch), 2) if isinstance(ch, (int, float)) else None
                        _add(gear_nk, ck, classify_gear_drop_location(loc_full, ch_val, sol_by_en, rev_en_to_zh))

                if isinstance(rewards_obj, list):
                    _consume_reward_rows(rewards_obj, "")
                elif isinstance(rewards_obj, dict):
                    for rot_k, rows in rewards_obj.items():
                        rot_clean = str(rot_k).strip().upper()
                        _consume_reward_rows(rows, rot_clean if rot_clean in ("A", "B", "C") else "")

    return out


# ---------------------------------------------------------------------------
# Builder
# ---------------------------------------------------------------------------

def build_gear_catalog_from_sources(
    *,
    wfcd_warframes: Sequence[Dict[str, Any]] = (),
    wfcd_primary: Sequence[Dict[str, Any]] = (),
    wfcd_secondary: Sequence[Dict[str, Any]] = (),
    wfcd_melee: Sequence[Dict[str, Any]] = (),
    browse_warframes: Optional[Dict[str, Any]] = None,
    browse_weapons: Optional[Dict[str, Any]] = None,
    browse_recipes: Optional[Dict[str, Any]] = None,
    browse_rewards: Optional[Dict[str, Any]] = None,
    browse_regions: Optional[Dict[str, Any]] = None,
    browse_syndicates: Optional[Dict[str, Any]] = None,
    browse_vendors: Optional[Dict[str, Any]] = None,
    browse_dojo_recipes: Optional[Dict[str, Any]] = None,
    browse_enemies: Optional[Dict[str, Any]] = None,
    browse_dict_en: Optional[Dict[str, str]] = None,
    browse_dict_zh: Optional[Dict[str, str]] = None,
    wfcd_blueprint_locations: Optional[Any] = None,
    wfcd_mission_rewards: Optional[Any] = None,
) -> List[GearRecord]:
    """Assemble full non-Prime Warframe & Weapon `List[GearRecord]` from WFCD + browse.wf + drop-data."""
    wm_by_en, riven_zh_and_sub, baro_keys, baro_zh, sol_by_en = _load_local_dictionaries()
    riven_subtypes = {k: v[1] for k, v in riven_zh_and_sub.items()}
    rev_en_to_zh = build_en_to_zh_reverse_dict(
        browse_dict_en,
        browse_dict_zh,
        export_enemies=browse_enemies,
        export_regions=browse_regions,
        export_syndicates=browse_syndicates,
    )

    dict_en = browse_dict_en or {}
    dict_zh = browse_dict_zh or {}
    browse_en_to_zh: Dict[str, str] = {}
    for export_map in (browse_warframes, browse_weapons):
        if isinstance(export_map, dict):
            for _uid, meta in export_map.items():
                if not isinstance(meta, dict):
                    continue
                nkey = str(meta.get("name") or "").strip()
                en_v = str(dict_en.get(nkey) or "").strip()
                zh_v = str(dict_zh.get(nkey) or "").strip()
                if en_v and zh_v:
                    browse_en_to_zh[_norm_key(en_v)] = zh_v

    gear_uid_to_parts, item_uid_to_sources = _build_browse_reverse_indices(
        browse_recipes=browse_recipes,
        browse_rewards=browse_rewards,
        browse_regions=browse_regions,
        browse_syndicates=browse_syndicates,
        browse_vendors=browse_vendors,
        browse_dojo_recipes=browse_dojo_recipes,
        dict_en=dict_en,
        dict_zh=dict_zh,
        sol_by_en=sol_by_en,
        rev_en_to_zh=rev_en_to_zh,
    )
    drop_data_by_name_comp = _build_drop_data_name_index(
        blueprint_locations=wfcd_blueprint_locations,
        mission_rewards=wfcd_mission_rewards,
        sol_by_en=sol_by_en,
        rev_en_to_zh=rev_en_to_zh,
    )

    records: List[GearRecord] = []
    seen_keys: Set[Tuple[str, str]] = set()

    def _build_one(item: Dict[str, Any], kind: str, weapon_slot: str) -> Optional[GearRecord]:
        name_en = str(item.get("name") or "").strip()
        nk = _norm_key(name_en)
        if not name_en or not nk or (kind, nk) in seen_keys:
            return None
        seen_keys.add((kind, nk))

        gear_uid = _strip_store_items(str(item.get("uniqueName") or ""))
        low_en = name_en.lower()
        wm_hit = wm_by_en.get(nk)
        wm_slug = wm_hit[0] if wm_hit else ""
        thumb = wm_hit[2] if wm_hit else ""
        riven_hit = riven_zh_and_sub.get(nk)

        if kind == "warframe":
            name_zh = (
                _WARFRAME_ZH_ALIASES.get(low_en)
                or browse_en_to_zh.get(nk)
                or (wm_hit[1] if wm_hit and wm_hit[1] else "")
                or name_en
            )
            icon_cat = "warframe"
        else:
            name_zh = (
                (riven_hit[0] if riven_hit and riven_hit[0] else "")
                or (wm_hit[1] if wm_hit and wm_hit[1] else "")
                or baro_zh.get(nk, "")
                or browse_en_to_zh.get(nk, "")
                or rev_en_to_zh.get(low_en, "")
                or name_en
            )
            icon_cat = _resolve_weapon_icon_category(
                weapon_slot,
                str(item.get("type") or ""),
                name_en,
                riven_subtypes,
            )

        slug = wm_slug or re.sub(r"[^a-z0-9]+", "_", low_en).strip("_")
        mastery_req = int(item.get("masteryReq") or 0)
        tradable = bool(item.get("tradable", False) or bool(wm_slug))
        wiki_url = f"https://wiki.warframe.com/w/{urllib.parse.quote(name_en.replace(' ', '_'))}"

        # Accumulate per-component buckets: comp_key -> (comp_en, comp_zh, item_count, sources)
        comp_buckets: Dict[str, Tuple[str, str, int, List[GearDropSource]]] = {}

        def _ensure_bucket(ck: str, cen: str, czh: str, count: int = 1) -> List[GearDropSource]:
            if ck not in comp_buckets:
                comp_buckets[ck] = (cen, czh, max(1, count), [])
            return comp_buckets[ck][3]

        bp_sources: List[GearDropSource] = []

        # 1. Weapon special acquisition channels by naming / catalog
        if kind == "weapon":
            if low_en.startswith("kuva "):
                bp_sources.append(
                    GearDropSource(
                        group="nemesis",
                        location_en="Kuva Lich (defeat Lich spawned with this weapon)",
                        location_zh="赤毒玄骸（击杀赤毒幼体生成并击败玄骸获得）",
                        chance=100.0,
                    )
                )
            elif low_en.startswith("tenet "):
                bp_sources.append(
                    GearDropSource(
                        group="nemesis",
                        location_en="Sisters of Parvos / Ergo Glast (Perrin Sequence)",
                        location_zh="帕尔沃斯的姐妹（击败姐妹 / Ergo Glast 商店兑换）",
                        chance=100.0,
                    )
                )
            elif low_en.startswith("coda "):
                bp_sources.append(
                    GearDropSource(
                        group="nemesis",
                        location_en="Technocyte Coda (Eleanor shop in 1999 Höllvania)",
                        location_zh="终幕（击败科技细胞终幕者 · Eleanor 商店兑换）",
                        chance=100.0,
                    )
                )
            for pref, (syn_zh, syn_en) in _SYNDICATE_WEAPON_PREFIXES.items():
                if low_en.startswith(pref):
                    bp_sources.append(
                        GearDropSource(group="bounty", location_en=syn_en, location_zh=syn_zh, chance=100.0)
                    )
                    break
            if low_en.startswith("prisma ") or nk in baro_keys:
                bp_sources.append(
                    GearDropSource(
                        group="special",
                        location_en="Baro Ki'Teer (Void Trader)",
                        location_zh="虚空商人 Baro Ki'Teer（双周轮换出售）",
                        chance=100.0,
                    )
                )

        # 2. Market Blueprint credit cost
        bp_cost = item.get("bpCost")
        if isinstance(bp_cost, (int, float)) and bp_cost > 0:
            bp_sources.append(
                GearDropSource(
                    group="shop",
                    location_en=f"Market Blueprint ({int(bp_cost):,} Credits)",
                    location_zh=f"游戏内商店购买蓝图（{int(bp_cost):,} 星币）",
                    chance=100.0,
                )
            )

        # 3. Direct top-level `drops` on the WFCD item (e.g. Dojo lab, Quest, Boss, Invasion)
        for d in item.get("drops") or []:
            if not isinstance(d, dict):
                continue
            loc_raw = str(d.get("location") or "").strip()
            if not loc_raw:
                continue
            ch_raw = d.get("chance")
            ch_val = round(float(ch_raw) * 100.0 if isinstance(ch_raw, (int, float)) and 0 < ch_raw <= 1.0 else float(ch_raw), 2) if isinstance(ch_raw, (int, float)) else None
            bp_sources.append(classify_gear_drop_location(loc_raw, ch_val, sol_by_en, rev_en_to_zh))

        # 3b. Direct browse.wf sources attached to gear_uid itself (e.g. Syndicate weapons)
        if gear_uid and gear_uid in item_uid_to_sources:
            bp_sources.extend(item_uid_to_sources[gear_uid])

        # 4. Duviri Normal Circuit for eligible base Warframes
        if kind == "warframe" and low_en in _DUVIRI_CIRCUIT_WARFRAMES:
            bp_sources.append(
                GearDropSource(
                    group="circuit",
                    location_en="Duviri: The Circuit (Normal Weekly Rotation)",
                    location_zh="双衍王境 · 无尽回廊（普通模式周常轮换）",
                    chance=100.0,
                )
            )

        # 5. WFCD `components` array (supports BOTH hydrated `name`+`drops` AND raw `uniqueName`)
        for c in item.get("components") or []:
            if not isinstance(c, dict):
                continue
            c_name = str(c.get("name") or "").strip()
            c_uid = _strip_store_items(str(c.get("uniqueName") or ""))
            meta = _infer_component_meta(c_name, c_uid)
            if meta is None:
                continue
            ck, cen, czh = meta
            bucket = _ensure_bucket(ck, cen, czh, int(c.get("itemCount") or 1))
            for d in c.get("drops") or []:
                if not isinstance(d, dict):
                    continue
                loc_raw = str(d.get("location") or "").strip()
                if not loc_raw:
                    continue
                ch_raw = d.get("chance")
                ch_val: Optional[float] = None
                if isinstance(ch_raw, (int, float)):
                    ch_val = round(float(ch_raw) * 100.0 if 0 < ch_raw <= 1.0 else float(ch_raw), 2)
                bucket.append(classify_gear_drop_location(loc_raw, ch_val, sol_by_en, rev_en_to_zh))
            if c_uid and c_uid in item_uid_to_sources:
                bucket.extend(item_uid_to_sources[c_uid])

        # 6. `browse.wf` reverse-indexed parts & drops via `ExportRecipes`
        if gear_uid and gear_uid in gear_uid_to_parts:
            for part_uid, ck, cen, czh in gear_uid_to_parts[gear_uid]:
                srcs = item_uid_to_sources.get(part_uid)
                if srcs:
                    bucket = _ensure_bucket(ck, cen, czh, 1)
                    bucket.extend(srcs)

        # 7. `WFCD/warframe-drop-data` (`blueprintLocations` + `missionRewards`) matched by (norm_gear_name, comp_key)
        for (g_nk, ck), srcs in drop_data_by_name_comp.items():
            if g_nk != nk:
                continue
            if ck == "blueprint":
                bucket = _ensure_bucket("blueprint", "Blueprint", "总图", 1)
            else:
                meta = _infer_component_meta(ck, "")
                cen, czh = (meta[1], meta[2]) if meta else (ck.title(), _localize_component_name(ck))
                bucket = _ensure_bucket(ck, cen, czh, 1)
            bucket.extend(srcs)

        # Merge bp_sources into "blueprint" bucket
        if bp_sources:
            bp_en = "Blueprint" if (kind == "warframe" or "blueprint" in comp_buckets or len(comp_buckets) > 0) else "Acquisition"
            bp_zh = "总图" if bp_en == "Blueprint" else "获取方式"
            bucket = _ensure_bucket("blueprint", bp_en, bp_zh, 1)
            bucket.extend(bp_sources)

        # Finalize components list: keep components that have sources (or core Warframe parts with sources)
        components: List[GearComponent] = []
        for ck, (cen, czh, cnt, srcs) in comp_buckets.items():
            deduped = _dedup_sources(srcs)
            is_wf_part = kind == "warframe" and ck in ("neuroptics", "chassis", "systems")
            if deduped or is_wf_part:
                components.append(
                    GearComponent(
                        name_en=cen,
                        name_zh=czh,
                        item_count=cnt,
                        sources=deduped,
                    )
                )

        # Order components cleanly:
        # Warframe: Blueprint -> Neuroptics -> Chassis -> Systems -> others
        # Weapon: Blueprint / Acquisition -> exclusive parts alphabetically
        if len(components) > 1:
            if kind == "warframe":
                wf_order = {"blueprint": 0, "neuroptics": 1, "chassis": 2, "systems": 3}
                components.sort(key=lambda c: (wf_order.get(c.name_en.lower(), 9), c.name_en))
            else:
                components.sort(key=lambda c: (0 if c.name_en.lower() in ("blueprint", "acquisition") else 1, c.name_en))

        source_tags, p_zh, p_en, p_col = _compute_tags_and_primary_badge(kind, weapon_slot, components)

        return GearRecord(
            kind=kind,
            name_en=name_en,
            name_zh=name_zh,
            slug=slug,
            weapon_slot=weapon_slot,
            icon_category=icon_cat,
            mastery_req=mastery_req,
            tradable=tradable,
            wm_slug=wm_slug,
            thumb=thumb,
            wiki_title=name_en,
            wiki_url=wiki_url,
            source_tags=source_tags,
            primary_source_zh=p_zh,
            primary_source_en=p_en,
            primary_source_color=p_col,
            components=components,
        )

    for wf in wfcd_warframes or ():
        if isinstance(wf, dict) and _is_valid_wfcd_warframe(wf):
            rec = _build_one(wf, "warframe", "")
            if rec is not None:
                records.append(rec)

    for slot_key, w_list in (
        ("primary", wfcd_primary or ()),
        ("secondary", wfcd_secondary or ()),
        ("melee", wfcd_melee or ()),
    ):
        for wp in w_list:
            if isinstance(wp, dict) and _is_valid_wfcd_weapon(wp):
                rec = _build_one(wp, "weapon", slot_key)
                if rec is not None:
                    records.append(rec)

    for r in records:
        _apply_curated_gear_fallbacks(r)
    existing_w_slugs = {r.slug for r in records if r.kind == "weapon"}
    for ag_rec in build_curated_archgun_records():
        if ag_rec.slug not in existing_w_slugs:
            records.append(ag_rec)
            existing_w_slugs.add(ag_rec.slug)
    records.extend(build_curated_companion_records())
    records.extend(load_bundled_arcane_records(sol_by_en=sol_by_en, en_to_zh=rev_en_to_zh))
    _kind_rank = {"warframe": 0, "weapon": 1, "companion": 2, "arcane": 3}
    records.sort(key=lambda r: (_kind_rank.get(r.kind, 9), r.name_en.lower()))
    return records


# Companion subtype display metadata: key -> (zh_label, en_label, badge_color)
_COMPANION_SUBTYPE_META: Dict[str, Tuple[str, str, str]] = {
    "sentinel": ("守护", "Sentinel", "#38BDF8"),
    "moa": ("恐鸟", "MOA", "#A78BFA"),
    "hound": ("猎犬", "Hound", "#F472B6"),
    "kubrow": ("库狛", "Kubrow", "#F59E0B"),
    "kavat": ("库娃", "Kavat", "#FB923C"),
    "vulpaphyla": ("狐帕菲拉", "Vulpaphyla", "#4ADE80"),
    "predasite": ("扑猎达赛", "Predasite", "#34D399"),
}

# Curated non-Prime Companion catalog (all 7 Companion families, Wiki-verified acquisition)
# Format: (name_en, name_zh, sub_type, loc_zh, loc_en, source_group)
_CURATED_COMPANION_CATALOG: Tuple[Tuple[str, str, str, str, str, str], ...] = (
    # Sentinels (守护)
    ("Taxon", "塔克桑", "sentinel", "完成金星接合点自动获得蓝图，亦可在商店以 100,000 星币购买", "Venus Junction reward blueprint (also Market 100,000 Credits)", "quest"),
    ("Carrier", "搬运者", "sentinel", "游戏内商店购买蓝图（100,000 星币）", "In-game Market Blueprint (100,000 Credits)", "market"),
    ("Dethcube", "死亡魔方", "sentinel", "游戏内商店购买蓝图（100,000 星币）", "In-game Market Blueprint (100,000 Credits)", "market"),
    ("Diriga", "电气浮囊", "sentinel", "游戏内商店购买蓝图（100,000 星币）", "In-game Market Blueprint (100,000 Credits)", "market"),
    ("Djinn", "引灵", "sentinel", "氏族道场 · 生物实验室研究蓝图", "Clan Dojo — Bio Lab Research Blueprint", "dojo"),
    ("Helios", "赫利俄斯", "sentinel", "氏族道场 · 能量实验室研究蓝图", "Clan Dojo — Energy Lab Research Blueprint", "dojo"),
    ("Nautilus", "鹦鹉螺", "sentinel", "九重天 · 海王星比邻星 · 冰矿支线任务（总图与部件蓝图）", "Railjack — Neptune Proxima Ice Mines (BP & Parts)", "railjack"),
    ("Oxylus", "奥克绪罗斯", "sentinel", "福尔图纳 · 索拉里斯联盟（商人「业务」4 级行家，20,000 声望）", "Fortuna — The Business (Solaris United Rank 4 Doer, 20,000 Standing)", "syndicate"),
    ("Shade", "阴影", "sentinel", "游戏内商店购买蓝图（100,000 星币）", "In-game Market Blueprint (100,000 Credits)", "market"),
    ("Wyrm", "蛟龙", "sentinel", "游戏内商店购买蓝图（100,000 星币）", "In-game Market Blueprint (100,000 Credits)", "market"),
    ("Prisma Shade", "棱晶 阴影", "sentinel", "虚空商人 Baro Ki'Teer 轮换商品（500 杜卡德 + 300,000 星币）", "Baro Ki'Teer Rotating Inventory (500 Ducats + 300,000 Credits)", "baro"),
    # MOAs (恐鸟)
    ("Para MOA", "帕拉恐鸟", "moa", "福尔图纳 · 腿部（Legs）组装（模型蓝图 500 声望 + 核心/陀螺仪/支架）", "Fortuna — Legs Modular Assembly (Model BP 500 Standing + Parts)", "syndicate"),
    ("Lambeo MOA", "拉姆比欧恐鸟", "moa", "福尔图纳 · 腿部（Legs）组装（模型蓝图 500 声望 + 核心/陀螺仪/支架）", "Fortuna — Legs Modular Assembly (Model BP 500 Standing + Parts)", "syndicate"),
    ("Oloro MOA", "欧罗若恐鸟", "moa", "福尔图纳 · 腿部（Legs）组装（模型蓝图 500 声望 + 核心/陀螺仪/支架）", "Fortuna — Legs Modular Assembly (Model BP 500 Standing + Parts)", "syndicate"),
    ("Nychus MOA", "尼丘斯恐鸟", "moa", "福尔图纳 · 腿部（Legs）组装（模型蓝图 1,000 声望，需 3 级「行动者」）", "Fortuna — Legs Modular Assembly (Model BP 1,000 Standing, Rank 3)", "syndicate"),
    # Hounds (猎犬)
    ("Bhaira Hound", "拜拉猎犬", "hound", "击杀或感化「帕尔沃斯的姐妹」获得成品，或使用掉落部件在福尔图纳「腿部」组装", "Defeat/Convert Sisters of Parvos (built) or assemble dropped parts at Legs (Fortuna)", "boss"),
    ("Dorma Hound", "铎玛猎犬", "hound", "击杀或感化「帕尔沃斯的姐妹」获得成品，或使用掉落部件在福尔图纳「腿部」组装", "Defeat/Convert Sisters of Parvos (built) or assemble dropped parts at Legs (Fortuna)", "boss"),
    ("Hec Hound", "骸克猎犬", "hound", "击杀或感化「帕尔沃斯的姐妹」获得成品，或使用掉落部件在福尔图纳「腿部」组装", "Defeat/Convert Sisters of Parvos (built) or assemble dropped parts at Legs (Fortuna)", "boss"),
    # Kubrows (库狛)
    ("Huras Kubrow", "匿踪型库狛", "kubrow", "飞船孵化器随机孵化（地球野狗巢穴获取库狛蛋，或使用同品种基因印记）", "Orbiter Incubator (Kubrow Egg from Earth Kubrow Dens or Genetic Imprints)", "special"),
    ("Raksa Kubrow", "防护型库狛", "kubrow", "飞船孵化器随机孵化（地球野狗巢穴获取库狛蛋，或使用同品种基因印记）", "Orbiter Incubator (Kubrow Egg from Earth Kubrow Dens or Genetic Imprints)", "special"),
    ("Sahasa Kubrow", "突击型库狛", "kubrow", "飞船孵化器随机孵化（地球野狗巢穴获取库狛蛋，或使用同品种基因印记）", "Orbiter Incubator (Kubrow Egg from Earth Kubrow Dens or Genetic Imprints)", "special"),
    ("Sunika Kubrow", "猎杀型库狛", "kubrow", "飞船孵化器随机孵化（地球野狗巢穴获取库狛蛋，或使用同品种基因印记）", "Orbiter Incubator (Kubrow Egg from Earth Kubrow Dens or Genetic Imprints)", "special"),
    ("Chesa Kubrow", "寻猎型库狛", "kubrow", "飞船孵化器随机孵化（地球野狗巢穴获取库狛蛋，或使用同品种基因印记）", "Orbiter Incubator (Kubrow Egg from Earth Kubrow Dens or Genetic Imprints)", "special"),
    ("Helminth Charger", "Helminth 疾冲者", "kubrow", "孵化库狛蛋时点击「吸取 Helminth 囊肿」（需战甲颈部成熟粉色囊肿）", "Orbiter Incubator — Drain mature Helminth Cyst during Kubrow incubation", "special"),
    # Kavats (库娃)
    ("Adarza Kavat", "镜像型库娃", "kavat", "飞船孵化器随机孵化（火卫二扫描野生库娃获取 10 个库娃遗传密码）", "Orbiter Incubator (10 Kavat Genetic Codes from scanning Feral Kavats on Deimos)", "special"),
    ("Smeeta Kavat", "笑面型库娃", "kavat", "飞船孵化器随机孵化（火卫二扫描野生库娃获取 10 个库娃遗传密码）", "Orbiter Incubator (10 Kavat Genetic Codes from scanning Feral Kavats on Deimos)", "special"),
    ("Vasca Kavat", "噬血型库娃", "kavat", "夜灵平野夜晚让普通库娃被噬血库娃咬伤感染，提取 2 份基因印记后孵化", "Let a Kavat be bitten by a Vasca Kavat at night on Plains of Eidolon, extract 2 Imprints & incubate", "special"),
    # Vulpaphylas (狐帕菲拉)
    ("Panzer Vulpaphyla", "铁甲狐帕菲拉", "vulpaphyla", "火卫二 · 魔胎之境麻醉被感染体击倒的虚弱个体，找殁世幽都「儿子」用突变原+抗原复生", "Deimos — Tranquilize weakened Panzer Vulpaphyla in Cambion Drift, Revivify at Son (Necralisk)", "syndicate"),
    ("Sly Vulpaphyla", "狡黠狐帕菲拉", "vulpaphyla", "火卫二 · 魔胎之境麻醉被感染体击倒的虚弱个体，找殁世幽都「儿子」用突变原+抗原复生", "Deimos — Tranquilize weakened Sly Vulpaphyla in Cambion Drift, Revivify at Son (Necralisk)", "syndicate"),
    ("Crescent Vulpaphyla", "月刃狐帕菲拉", "vulpaphyla", "火卫二 · 魔胎之境麻醉被感染体击倒的虚弱个体，找殁世幽都「儿子」用突变原+抗原复生", "Deimos — Tranquilize weakened Crescent Vulpaphyla in Cambion Drift, Revivify at Son (Necralisk)", "syndicate"),
    # Predasites (扑猎达赛)
    ("Vizier Predasite", "宰相扑猎达赛", "predasite", "火卫二 · 魔胎之境麻醉被感染体击倒的虚弱个体，找殁世幽都「儿子」用突变原+抗原复生", "Deimos — Tranquilize weakened Vizier Predasite in Cambion Drift, Revivify at Son (Necralisk)", "syndicate"),
    ("Pharaoh Predasite", "法老扑猎达赛", "predasite", "火卫二 · 魔胎之境麻醉被感染体击倒的虚弱个体，找殁世幽都「儿子」用突变原+抗原复生", "Deimos — Tranquilize weakened Pharaoh Predasite in Cambion Drift, Revivify at Son (Necralisk)", "syndicate"),
    ("Medjay Predasite", "守卫扑猎达赛", "predasite", "火卫二 · 魔胎之境麻醉被感染体击倒的虚弱个体，找殁世幽都「儿子」用突变原+抗原复生", "Deimos — Tranquilize weakened Medjay Predasite in Cambion Drift, Revivify at Son (Necralisk)", "syndicate"),
)


def build_curated_companion_records() -> List[GearRecord]:
    """Build curated non-Prime Companion records across all 7 families (instant offline availability)."""
    out: List[GearRecord] = []
    for name_en, name_zh, sub_type, loc_zh, loc_en, grp in _CURATED_COMPANION_CATALOG:
        sub_zh, sub_en, badge_col = _COMPANION_SUBTYPE_META.get(sub_type, ("同伴", "Companion", "#38BDF8"))
        slug = re.sub(r"[^a-z0-9]+", "_", name_en.strip().lower()).strip("_")
        comp = GearComponent(
            name_en="Acquisition",
            name_zh="获取方式",
            sources=[
                GearDropSource(
                    group=grp,
                    location_en=loc_en,
                    location_zh=loc_zh,
                    chance=None,
                )
            ],
        )
        out.append(
            GearRecord(
                slug=slug,
                name_en=name_en,
                name_zh=name_zh,
                kind="companion",
                weapon_slot=sub_type,
                icon_category="sentinel",
                mastery_req=0,
                wiki_title=name_en,
                wiki_url=f"https://wiki.warframe.com/w/{urllib.parse.quote(name_en.replace(' ', '_'))}",
                components=[comp],
                source_tags=[sub_type, grp],
                primary_source_zh=sub_zh,
                primary_source_en=sub_en,
                primary_source_color=badge_col,
            )
        )
    return out


# Curated Archgun catalog (instant offline availability in Codex -> Weapons -> 空战武器)
_CURATED_ARCHGUN_CATALOG: Tuple[Tuple[str, str, int, str, str, str], ...] = (
    ("Mausolon", "惩戒者", 14, "制作任意殁世机甲（虚空锐将/骨寡妇）免费附赠；也可在火卫二「殁世械灵」购买部件蓝图", "Free with any Necramech (Voidrig/Bonewidow); parts also from Loid (Necraloid)", "syndicate"),
    ("Imperator", "凯旋将军", 0, "完成「Archwing」系列任务免费获得", "Awarded upon completing The Archwing quest", "quest"),
    ("Imperator Vandal", "凯旋将军·破坏者", 5, "巨人战舰（Fomorian Sabotage）入侵活动奖励蓝图与部件", "Fomorian Sabotage event reward (Blueprint, Barrel, Receiver)", "baro_invasion_syndicate"),
    ("Larkspur", "翠雀", 8, "氏族道场 · Tenno 实验室研究蓝图", "Clan Dojo — Tenno Lab Research", "dojo"),
    ("Grattler", "葛拉特勒", 4, "氏族道场 · 化学实验室研究蓝图", "Clan Dojo — Chem Lab Research", "dojo"),
    ("Kuva Grattler", "赤毒·葛拉特勒", 15, "击杀携带该武器的赤毒玄骸（Kuva Lich）直接获得成品", "Vanquish Kuva Lich carrying Kuva Grattler", "nemesis"),
    ("Kuva Ayanga", "赤毒·怒雷", 13, "击杀携带该武器的赤毒玄骸（Kuva Lich）直接获得成品", "Vanquish Kuva Lich carrying Kuva Ayanga", "nemesis"),
    ("Corvas", "黑鸦", 1, "商城购买蓝图，部件通过集团声望（均衡仲裁者/新世间/中枢苏达）兑换", "Market Blueprint; parts from Arbiters of Hexis / New Loka / Cephalon Suda", "baro_invasion_syndicate"),
    ("Fluctus", "巨浪", 2, "氏族道场 · Tenno 实验室研究蓝图，部件通过集团声望兑换", "Clan Dojo Tenno Lab Blueprint; parts from Syndicates", "dojo"),
    ("Velocitus", "极速电磁步枪", 0, "氏族道场 · Tenno 实验室研究蓝图，部件通过集团声望兑换", "Clan Dojo Tenno Lab Blueprint; parts from Syndicates", "dojo"),
    ("Phaedra", "菲德菈", 3, "商城购买蓝图，部件通过集团声望（均衡仲裁者/佩兰数列/钢铁防线）兑换", "Market Blueprint; parts from Syndicates", "baro_invasion_syndicate"),
    ("Cyngas", "合成燃气炮", 4, "商城购买蓝图，部件通过集团声望兑换", "Market Blueprint; parts from Syndicates", "baro_invasion_syndicate"),
    ("Dual Decurion", "什长双枪", 1, "商城购买蓝图，部件通过集团声望兑换", "Market Blueprint; parts from Syndicates", "baro_invasion_syndicate"),
    ("Morgha", "置灵者", 15, "火卫二 · 殁世幽都「殁世械灵」声望 2 级兑换蓝图与部件", "Deimos — Necraloid Rank 2 Syndicate offerings", "syndicate"),
    ("Cortege", "送葬者", 14, "火卫二 · 殁世幽都「殁世械灵」声望 2 级兑换蓝图与部件", "Deimos — Necraloid Rank 2 Syndicate offerings", "syndicate"),
    ("Mandonel", "辐光弩炮", 10, "火卫二 · 解剖圣所赏金 / 科维兽声望（鸟三）兑换蓝图与部件", "Deimos — Sanctum Anatomica Bounties / Bird 3 (Cavia)", "syndicate"),
    ("Arbucep", "蕈菇", 12, "商城 / 集团声望或活动商店获取蓝图与部件", "Market / Syndicate or Event Offerings", "baro_invasion_syndicate"),
)


def build_curated_archgun_records() -> List[GearRecord]:
    """Build curated non-Prime Archgun records (instant offline availability in Codex -> Weapons)."""
    out: List[GearRecord] = []
    for name_en, name_zh, mr_req, loc_zh, loc_en, grp in _CURATED_ARCHGUN_CATALOG:
        slug = re.sub(r"[^a-z0-9]+", "_", name_en.strip().lower()).strip("_")
        comp = GearComponent(
            name_en="Acquisition",
            name_zh="获取方式",
            sources=[
                GearDropSource(
                    group=grp,
                    location_en=loc_en,
                    location_zh=loc_zh,
                    chance=None,
                )
            ],
        )
        tags = ["archgun"]
        if grp and grp not in tags:
            tags.append(grp)
        out.append(
            GearRecord(
                slug=slug,
                name_en=name_en,
                name_zh=name_zh,
                kind="weapon",
                weapon_slot="archgun",
                icon_category="rifle",
                mastery_req=int(mr_req),
                wiki_title=name_en,
                wiki_url=f"https://wiki.warframe.com/w/{urllib.parse.quote(name_en.replace(' ', '_'))}",
                components=[comp],
                source_tags=tags,
                primary_source_zh="空战武器",
                primary_source_en="Archgun",
                primary_source_color="#22D3EE",
            )
        )
    return out


_ARCANE_SLOT_META: Dict[str, Tuple[str, str, str]] = {
    "warframe": ("战甲赋能", "Warframe", "#A78BFA"),
    "primary": ("主武器赋能", "Primary", "#60A5FA"),
    "secondary": ("副武器赋能", "Secondary", "#38BDF8"),
    "melee": ("近战赋能", "Melee", "#F97316"),
    "operator_amp": ("指挥官/增幅器", "Operator / Amp", "#F5C542"),
    "kitgun_zaw": ("组合枪/Zaw", "Kitgun / Zaw", "#34D399"),
}

_BUNDLED_ARCANES_CACHE: Optional[List[GearRecord]] = None

# Offline-safe official Simplified Chinese fallback map for Arcane drop enemies/bosses/missions
# (aligned 1:1 with DE PublicExport `dict.zh.json`; merged under live `en_to_zh` when available).
_ARCANE_DROP_EN_TO_ZH_FALLBACK: Dict[str, str] = {
    "void angel": "虚空天使",
    "ravenous void angel": "贪婪虚空天使",
    "thrax centurion": "凶魂百夫长",
    "thrax legatus": "凶魂副将",
    "eidolon teralyst": "夜灵兆力使",
    "eidolon gantulyst": "夜灵巨力使",
    "eidolon hydrolyst": "夜灵水力使",
    "angst": "焦虑",
    "malice": "怨恨",
    "mania": "躁狂",
    "misery": "苦难",
    "torment": "折磨",
    "violence": "暴力",
    "mocking whisper": "嘲讽低语",
    "scathing whisper": "尖刻低语",
    "the fragmented suzerain": "接肢宗主",
    "scaldra screamer": "炽蛇军尖啸者",
    "h-09 apex": "H-09 王者",
    "h-09 efervon tank": "H-09 艾弗旺坦克",
    "sister of parvos": "帕尔沃斯的姐妹",
    "sisters of parvos": "帕尔沃斯的姐妹",
    "entrati netracell coffer": "英择谛衰退室宝箱",
    "exterminate: scaldra": "歼灭：炽蛇军",
    "exterminate: techrot": "歼灭：科腐者",
    "antivirus bounty": "杀毒赏金",
    "defender": "防卫者",
    "guardian": "守护者",
    # Railjack Proxima nodes (aligned 1:1 with DE PublicExport `dict.zh.json`)
    "mammon's prospect": "诱惑之景",
    "khufu envoy": "胡夫之遣",
    "scoria's angel": "火山石天使号",
    "the kuva wytch": "赤毒女巫号",
    "erato": "深情之域",
    "vesper strait": "维斯珀峡道",
}

_CACHED_LOCAL_ARCANE_EN_TO_ZH: Optional[Dict[str, str]] = None


def _get_arcane_en_to_zh_map(en_to_zh: Optional[Dict[str, str]] = None) -> Dict[str, str]:
    """Return merged `en_to_zh` dictionary for Arcane drop localization without blocking on network."""
    global _CACHED_LOCAL_ARCANE_EN_TO_ZH
    if en_to_zh:
        merged = dict(_ARCANE_DROP_EN_TO_ZH_FALLBACK)
        merged.update(en_to_zh)
        return merged

    if _CACHED_LOCAL_ARCANE_EN_TO_ZH is None:
        merged = dict(_ARCANE_DROP_EN_TO_ZH_FALLBACK)
        try:
            # Opportunistically read already-cached local PublicExport dicts (no network calls)
            pe_dir = get_data_dir() / "public_export"
            p_en = pe_dir / "dict.en.json"
            p_zh = pe_dir / "dict.zh.json"
            if p_en.is_file() and p_zh.is_file():
                d_en = json.loads(p_en.read_text(encoding="utf-8"))
                d_zh = json.loads(p_zh.read_text(encoding="utf-8"))
                if isinstance(d_en, dict) and isinstance(d_zh, dict):
                    rev = build_en_to_zh_map(dict_en=d_en, dict_zh=d_zh)
                    merged.update(rev)
        except Exception:
            pass
        _CACHED_LOCAL_ARCANE_EN_TO_ZH = merged
    return _CACHED_LOCAL_ARCANE_EN_TO_ZH


def localize_arcane_drop_location(
    raw_location: str,
    *,
    sol_by_en: Optional[Dict[str, Tuple[str, str]]] = None,
    en_to_zh: Optional[Dict[str, str]] = None,
) -> str:
    """Translate an Arcane drop `location` string into Simplified Chinese via `en_to_zh` + node rules."""
    loc = str(raw_location or "").strip()
    if not loc:
        return ""
    sol_map = sol_by_en
    if sol_map is None:
        _, _, _, _, sol_map = _load_local_dictionaries()
    rev_map = _get_arcane_en_to_zh_map(en_to_zh)
    zh = dedup_rotation_label(_localize_node_string(loc, sol_map, rev_map))
    return zh or loc


def load_bundled_arcane_records(
    *,
    sol_by_en: Optional[Dict[str, Tuple[str, str]]] = None,
    en_to_zh: Optional[Dict[str, str]] = None,
) -> List[GearRecord]:
    """Load official bilingual Arcane catalog from bundled `data/arcanes_catalog.json` (cached in memory)."""
    global _BUNDLED_ARCANES_CACHE
    if _BUNDLED_ARCANES_CACHE is not None and sol_by_en is None and en_to_zh is None:
        return list(_BUNDLED_ARCANES_CACHE)

    import sys

    candidates: List[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(Path(meipass) / "data" / "arcanes_catalog.json")
    candidates.append(Path(__file__).resolve().parent.parent / "data" / "arcanes_catalog.json")
    rp = resolve_data_file("arcanes_catalog.json")
    if rp is not None:
        candidates.insert(0, rp)

    raw_list: List[Dict[str, Any]] = []
    for p in candidates:
        if p.is_file():
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("arcanes"), list):
                    raw_list = data["arcanes"]
                    break
            except Exception:
                continue

    sol_map = sol_by_en
    if sol_map is None:
        _, _, _, _, sol_map = _load_local_dictionaries()
    rev_map = _get_arcane_en_to_zh_map(en_to_zh)

    out: List[GearRecord] = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        name_en = str(item.get("name_en") or "").strip()
        if not name_en:
            continue
        name_zh = str(item.get("name_zh") or name_en).strip()
        slug = str(item.get("slug") or re.sub(r"[^a-z0-9]+", "_", name_en.lower()).strip("_"))
        slot = str(item.get("slot") or "warframe").strip().lower()
        sub_zh, sub_en, badge_col = _ARCANE_SLOT_META.get(slot, ("赋能", "Arcane", "#A78BFA"))
        stats_zh = str(item.get("stats_zh") or item.get("stats_en") or "").strip()
        stats_en = str(item.get("stats_en") or stats_zh).strip()

        comps: List[GearComponent] = []
        if stats_zh or stats_en:
            comps.append(
                GearComponent(
                    name_en="Stats",
                    name_zh="属性",
                    sources=[
                        GearDropSource(
                            group="special",
                            location_en=stats_en,
                            location_zh=stats_zh,
                            chance=None,
                        )
                    ],
                )
            )
        drop_sources: List[GearDropSource] = []
        for dr in (item.get("drops") or []):
            if not isinstance(dr, dict):
                continue
            loc = str(dr.get("location") or "").strip()
            if not loc:
                continue
            ch = dr.get("chance")
            ch_f = float(ch) if ch is not None else None
            loc_zh = localize_arcane_drop_location(loc, sol_by_en=sol_map, en_to_zh=rev_map)
            drop_sources.append(
                GearDropSource(
                    group="mission",
                    location_en=loc,
                    location_zh=loc_zh,
                    chance=ch_f,
                )
            )
        if not drop_sources:
            drop_sources.append(
                GearDropSource(
                    group="syndicate",
                    location_en="Loid Arcane Dissolution (Sanctum Anatomica) / Syndicate / Event Offerings",
                    location_zh="解剖圣所 · 洛德赋能分解包 / 集团声望兑换或活动商店",
                    chance=None,
                )
            )
        comps.append(GearComponent(name_en="Acquisition", name_zh="获取途径", sources=drop_sources))

        out.append(
            GearRecord(
                slug=slug,
                name_en=name_en,
                name_zh=name_zh,
                kind="arcane",
                weapon_slot=slot,
                icon_category="arcane",
                mastery_req=0,
                tradable=True,
                wm_slug=slug,
                wiki_title=name_en,
                wiki_url=f"https://wiki.warframe.com/w/{urllib.parse.quote(name_en.replace(' ', '_'))}",
                components=comps,
                source_tags=[slot],
                primary_source_zh=sub_zh,
                primary_source_en=sub_en,
                primary_source_color=badge_col,
            )
        )
    _BUNDLED_ARCANES_CACHE = out
    return list(out)


# Curated Wiki-verified fallback acquisition sources for non-Prime Warframes & Weapons whose
# upstream WFCD/browse.wf drop tables are empty (direct credit market items, Nightwave weapons,
# Baro Ki'Teer rotations, Invasion weapons, Anniversary Dex, quest-only gear, Duviri/Tau gear).
# Format: name_en.lower() -> List[(comp_en, comp_zh, group, loc_en, loc_zh)]
_CURATED_GEAR_FALLBACKS: Dict[str, List[Tuple[str, str, str, str, str]]] = {
    # --- Warframes (3) ---
    "brysko": [
        ("Blueprint", "总图", "quest", "Tau Main Quest / Takkatamma (Lastbloom Lounge)", "主线任务《桃源 (Tau)》奖励 / 焚市休息室 · Takkatamma 声望补购"),
        ("Neuroptics", "头部神经光元", "bounty", "Tau · Fornax Alliance Bounties", "Tau · 焚市联盟赏金轮换掉落"),
        ("Chassis", "机体", "bounty", "Tau · Fornax Alliance Bounties", "Tau · 焚市联盟赏金轮换掉落"),
        ("Systems", "系统", "bounty", "Tau · Fornax Alliance Bounties", "Tau · 焚市联盟赏金轮换掉落"),
    ],
    "excalibur umbra": [
        ("Acquisition", "成品获取", "quest", "The Sacrifice Quest (Built Warframe)", "主线任务《牺牲》自动获得成品（无需铸造部件）"),
    ],
    "kullervo": [
        ("Blueprint", "总图", "special", "Duviri · Acrithis (Kullervo's Bane from Kullervo's Hold)", "双衍王境 · 言录使兑换（击败库勒沃的牢房典狱长获得「库勒沃的灾厄」）"),
        ("Neuroptics", "头部神经光元", "special", "Duviri · Acrithis (Kullervo's Bane)", "双衍王境 · 言录使（库勒沃的灾厄兑换）"),
        ("Chassis", "机体", "special", "Duviri · Acrithis (Kullervo's Bane)", "双衍王境 · 言录使（库勒沃的灾厄兑换）"),
        ("Systems", "系统", "special", "Duviri · Acrithis (Kullervo's Bane)", "双衍王境 · 言录使（库勒沃的灾厄兑换）"),
    ],
    # --- Quest / Special / Event / Duviri / 1999 / Tau Weapons (8) ---
    "skiajati": [("Acquisition", "成品获取", "quest", "The Sacrifice Quest (Built Weapon)", "主线任务《牺牲》自动获得成品")],
    "paracesis": [("Blueprint", "总图", "quest", "Chimera Prologue Quest", "主线任务《奇美拉序言》奖励蓝图")],
    "grimoire": [("Acquisition", "成品获取", "quest", "Whispers in the Walls Quest (Built Weapon)", "主线任务《墙中低语》自动获得成品")],
    "cinta": [
        ("Blueprint", "总图", "special", "Duviri · Enigma Gyrum (Owl Puzzles)", "双衍王境 · 猫头鹰谜题（解谜箱掉落）"),
        ("Grip", "握把", "special", "Duviri · Enigma Gyrum (Owl Puzzles)", "双衍王境 · 猫头鹰谜题（解谜箱掉落）"),
        ("Lower Limb", "下弓臂", "special", "Duviri · Enigma Gyrum (Owl Puzzles)", "双衍王境 · 猫头鹰谜题（解谜箱掉落）"),
        ("Upper Limb", "上弓臂", "special", "Duviri · Enigma Gyrum (Owl Puzzles)", "双衍王境 · 猫头鹰谜题（解谜箱掉落）"),
        ("String", "弓弦", "special", "Duviri · Enigma Gyrum (Owl Puzzles)", "双衍王境 · 猫头鹰谜题（解谜箱掉落）"),
    ],
    "rauta": [("Blueprint", "总图", "special", "Duviri · Acrithis (Kullervo's Bane)", "双衍王境 · 言录使（库勒沃的灾厄兑换）")],
    "opticor vandal": [("Acquisition", "成品获取", "special", "Orb Vallis · Thermia Fractures Event (100 Points)", "金星奥布山谷 · 热美亚裂缝活动（累计 100 分直接奖励成品）")],
    "dual coda torxica": [("Acquisition", "成品获取", "nemesis", "1999 · Höllvania Central Mall · Eleanor (10 Live Heartcells)", "1999 · 霍瓦尼亚中央商场 · 埃莉诺（10 活体心细胞轮换兑换）")],
    "haalvu": [("Acquisition", "获取途径", "special", "TennoCon Promotional Drop / Future Vendor Return", "TennoCon 限时活动/掉宝武器（后续随虚空商人或活动返场）")],
}

# Market direct credit-purchase built weapons (no blueprint crafting required)
for _mk_wep in (
    "braton", "lato", "sicarus",
    "mk1-bo", "mk1-braton", "mk1-furax", "mk1-furis", "mk1-kunai", "mk1-paris", "mk1-strun",
):
    _CURATED_GEAR_FALLBACKS[_mk_wep] = [
        ("Acquisition", "成品直购", "shop", "In-Game Market (Direct Credits Purchase)", "游戏内商店（星币直接购买成品，无需铸造）")
    ]

# Nightwave Cred Offerings rotating weapon blueprints
for _nw_wep in (
    "ceramic dagger", "dark dagger", "dark sword", "glaive",
    "heat dagger", "heat sword", "jaw sword", "pangolin sword", "plasma sword",
):
    _CURATED_GEAR_FALLBACKS[_nw_wep] = [
        ("Blueprint", "总图", "shop", "Nightwave Cred Offerings (50 Creds Rotation)", "午夜电波 · 贡品商店轮换兑换（50 午夜电波代币）")
    ]

# Baro Ki'Teer rotating weapons
for _baro_wep in (
    "glaxion vandal", "halikar wraith", "machete wraith", "mara detron",
    "prova vandal", "quanta vandal", "supra vandal", "vastilok",
    "vericres", "viper wraith", "vulkar wraith",
):
    _CURATED_GEAR_FALLBACKS[_baro_wep] = [
        ("Acquisition", "成品获取", "shop", "Baro Ki'Teer (Void Trader Rotation)", "虚空商人 Baro Ki'Teer 周期轮换售卖")
    ]

# Star Chart Invasion rotating weapons (blueprint + parts)
for _inv_wep in (
    "dera vandal", "karak wraith", "latron wraith", "sheev",
    "snipetron vandal", "strun wraith", "twin vipers wraith",
):
    _CURATED_GEAR_FALLBACKS[_inv_wep] = [
        ("Acquisition", "蓝图与部件", "mission", "Star Chart Invasions (Rotating Reward)", "星图入侵任务轮换奖励（完成 3 次支持对应派系获取蓝图及部件）")
    ]

# Warframe Anniversary Dex weapons
for _dex_wep in ("dex dakra", "dex furis", "dex nikana", "dex sybaris"):
    _CURATED_GEAR_FALLBACKS[_dex_wep] = [
        ("Acquisition", "成品获取", "special", "Warframe Anniversary Event Alerts (Annual)", "Warframe 周年庆典限时警报免费赠送（每年春季返场）")
    ]


# Per-part fallbacks for Warframes whose Blueprint has a source while Neuroptics/Chassis/Systems are empty
# Format: warframe_en_lower -> {part_key_lower: (group, loc_en, loc_zh, chance, rotation)}
_WARFRAME_PART_FALLBACKS: Dict[str, Dict[str, Tuple[str, str, str, Optional[float], str]]] = {
    "grendel": {
        "neuroptics": (
            "special",
            "Europa · Grendel Neuroptics Locator Mission (Defense, no Mods; Locator from Arbitration Honors for 25 Vitus Essence)",
            "欧罗巴 · 仲裁定位器任务（防御 · 无 Mod 限制，100% 必掉；定位器于仲裁荣誉商店以 25 精粹兑换）",
            100.0,
            "",
        ),
        "chassis": (
            "special",
            "Europa · Grendel Chassis Locator Mission (Excavation, no Mods; Locator from Arbitration Honors for 25 Vitus Essence)",
            "欧罗巴 · 仲裁定位器任务（挖掘 · 无 Mod 限制，100% 必掉；定位器于仲裁荣誉商店以 25 精粹兑换）",
            100.0,
            "",
        ),
        "systems": (
            "special",
            "Europa · Grendel Systems Locator Mission (Survival, no Mods; Locator from Arbitration Honors for 25 Vitus Essence)",
            "欧罗巴 · 仲裁定位器任务（生存 · 无 Mod 限制，100% 必掉；定位器于仲裁荣誉商店以 25 精粹兑换）",
            100.0,
            "",
        ),
    },
    "protea": {
        "neuroptics": (
            "mission",
            "Granum Void (Normal · Granum Crown) · Rotation C",
            "格拉努虚空（普通 · 格拉努硬币）· C 轮",
            11.11,
            "C",
        ),
        "chassis": (
            "mission",
            "Extended Granum Void (Exemplar Granum Crown) · Rotation C",
            "格拉努虚空（扩展 · 典范格拉努硬币）· C 轮",
            11.11,
            "C",
        ),
        "systems": (
            "mission",
            "Nightmare Granum Void (Zenith Granum Crown) · Rotation C",
            "格拉努虚空（噩梦 · 最高级格拉努硬币）· C 轮",
            11.11,
            "C",
        ),
    },
    "vauban": {
        "neuroptics": (
            "shop",
            "Nightwave Cred Offerings (25 Creds)",
            "午夜电波 · 贡品商店常驻兑换（25 午夜电波代币）",
            None,
            "",
        ),
        "chassis": (
            "shop",
            "Nightwave Cred Offerings (25 Creds)",
            "午夜电波 · 贡品商店常驻兑换（25 午夜电波代币）",
            None,
            "",
        ),
        "systems": (
            "shop",
            "Nightwave Cred Offerings (25 Creds)",
            "午夜电波 · 贡品商店常驻兑换（25 午夜电波代币）",
            None,
            "",
        ),
    },
}


def _apply_curated_gear_fallbacks(rec: GearRecord) -> bool:
    """Idempotently populate Wiki-verified sources for gear records or empty Warframe sub-parts."""
    changed = False
    en_low = (rec.name_en or "").strip().lower()

    # 1. Normalize legacy combined Bounty/Syndicate badge strings from older cache files
    if rec.primary_source_zh in ("赏金/声望", "声望/赏金"):
        rec.primary_source_zh = "赏金"
        rec.primary_source_en = "Bounty"
        changed = True

    # 2. Fill missing Warframe sub-part sources (e.g. Grendel / Protea / Vauban Neuroptics/Chassis/Systems)
    part_map = _WARFRAME_PART_FALLBACKS.get(en_low) if rec.kind == "warframe" else None
    if part_map and rec.components:
        for comp in rec.components:
            if comp.sources:
                continue
            c_low = (comp.name_en or "").strip().lower()
            for p_key, (grp, loc_en, loc_zh, ch, rot) in part_map.items():
                if p_key in c_low:
                    comp.sources = [
                        GearDropSource(group=grp, location_en=loc_en, location_zh=loc_zh, chance=ch, rotation=rot)
                    ]
                    changed = True
                    break

    if any(bool(c.sources) for c in (rec.components or [])):
        return changed
    entries = _CURATED_GEAR_FALLBACKS.get(en_low)
    if not entries:
        return changed
    rec.components = [
        GearComponent(
            name_en=c_en,
            name_zh=c_zh,
            item_count=1,
            sources=[GearDropSource(group=grp, location_en=loc_en, location_zh=loc_zh, chance=None)],
        )
        for c_en, c_zh, grp, loc_en, loc_zh in entries
    ]
    tags, p_zh, p_en, p_col = _compute_tags_and_primary_badge(rec.kind, rec.weapon_slot, rec.components)
    rec.source_tags = tags
    rec.primary_source_zh = p_zh
    rec.primary_source_en = p_en
    rec.primary_source_color = p_col
    return True


# ---------------------------------------------------------------------------
# Repository Singleton (Runtime-first Cache + Zero-Restart `reload()`)
# ---------------------------------------------------------------------------

class GearDropRepository:
    """Thread-safe singleton managing non-Prime Warframe & Weapon acquisition cache & search."""

    _instance: Optional["GearDropRepository"] = None
    _instance_lock = threading.Lock()

    def __init__(self, cache_path: Optional[Path] = None) -> None:
        self._lock = threading.RLock()
        self._cache_path = Path(cache_path) if cache_path else (get_data_dir() / GEAR_DROPS_CACHE_FILENAME)
        self._records: List[GearRecord] = []
        self._by_slug: Dict[str, GearRecord] = {}
        self._by_norm: Dict[str, GearRecord] = {}
        self._fetched_at: float = 0.0
        self._loaded_from_disk: bool = False

    @classmethod
    def instance(cls) -> "GearDropRepository":
        with cls._instance_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def _rebuild_indices_locked(self) -> None:
        self._by_slug.clear()
        self._by_norm.clear()
        for r in self._records:
            if r.slug:
                self._by_slug[r.slug.lower()] = r
            if r.wm_slug:
                self._by_slug[r.wm_slug.lower()] = r
            self._by_norm[_norm_key(r.name_en)] = r
            if r.name_zh:
                self._by_norm[_norm_key(r.name_zh)] = r

    def reload(self) -> int:
        """Zero-restart hot reload: clear in-memory Gear & Arcane indices and reload from disk cache."""
        global _BUNDLED_ARCANES_CACHE, _CACHED_LOCAL_ARCANE_EN_TO_ZH
        with self._lock:
            _BUNDLED_ARCANES_CACHE = None
            _CACHED_LOCAL_ARCANE_EN_TO_ZH = None
            self._records = []
            self._by_slug.clear()
            self._by_norm.clear()
            self._fetched_at = 0.0
            self._loaded_from_disk = False
            self.load_cache()
            return len(self._records)

    def load_cache(self) -> bool:
        with self._lock:
            self._loaded_from_disk = True
            target = self._cache_path
            if not target.is_file():
                resolved = resolve_data_file(GEAR_DROPS_CACHE_FILENAME)
                if resolved is None:
                    return False
                target = resolved
            try:
                raw = json.loads(target.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    return False
                if int(raw.get("schema_version") or 0) != GEAR_DROPS_CACHE_SCHEMA_VERSION:
                    return False
                recs = [GearRecord.from_dict(x) for x in (raw.get("gear") or []) if isinstance(x, dict)]
                if not recs:
                    return False
                for r in recs:
                    _apply_curated_gear_fallbacks(r)
                if len(recs) >= 20 and not any(r.kind == "weapon" and r.weapon_slot == "archgun" for r in recs):
                    existing_w = {r.slug for r in recs if r.kind == "weapon"}
                    for ag_rec in build_curated_archgun_records():
                        if ag_rec.slug not in existing_w:
                            recs.append(ag_rec)
                if not any(r.kind == "companion" for r in recs):
                    recs.extend(build_curated_companion_records())
                if not any(r.kind == "arcane" for r in recs):
                    recs.extend(load_bundled_arcane_records())
                else:
                    # Re-localize stale cached Arcane drop locations that still hold raw English
                    _sol_map_lazy: Optional[Dict[str, Tuple[str, str]]] = None
                    _rev_map_lazy: Optional[Dict[str, str]] = None
                    for r in recs:
                        if r.kind != "arcane":
                            continue
                        for comp in r.components:
                            if comp.name_en != "Acquisition":
                                continue
                            for src in comp.sources:
                                if src.location_en and (
                                    not src.location_zh
                                    or src.location_zh == src.location_en
                                ):
                                    if _sol_map_lazy is None:
                                        _, _, _, _, _sol_map_lazy = _load_local_dictionaries()
                                        _rev_map_lazy = _get_arcane_en_to_zh_map()
                                    src.location_zh = localize_arcane_drop_location(
                                        src.location_en,
                                        sol_by_en=_sol_map_lazy,
                                        en_to_zh=_rev_map_lazy,
                                    )
                self._records = recs
                self._fetched_at = float(raw.get("fetched_at") or 0.0)
                self._rebuild_indices_locked()
                return True
            except Exception:
                return False

    def is_cache_stale(self) -> bool:
        with self._lock:
            if not self._records:
                return True
            return (time.time() - self._fetched_at) >= GEAR_DROPS_CACHE_MAX_AGE_SEC

    def refresh_from_network(
        self,
        *,
        fetcher: Optional[Callable[[str, int], Any]] = None,
        timeout: int = GEAR_HTTP_TIMEOUT_SEC,
    ) -> List[GearRecord]:
        """Fetch WFCD Warframes/Primary/Secondary/Melee + browse.wf dicts and rebuild cache."""
        get_fn = fetcher or _http_get_json
        last_exc: Optional[Exception] = None

        def _fetch_wfcd_list(filename: str) -> List[Dict[str, Any]]:
            nonlocal last_exc
            for base in (WFCD_FASTLY_BASE, WFCD_CDN_BASE, WFCD_RAW_BASE):
                try:
                    res = get_fn(f"{base}/{filename}", timeout)
                    if isinstance(res, list) and res:
                        return res
                except Exception as exc:
                    last_exc = exc
            return []

        wf_raw = _fetch_wfcd_list("Warframes.json")
        pri_raw = _fetch_wfcd_list("Primary.json")
        sec_raw = _fetch_wfcd_list("Secondary.json")
        mel_raw = _fetch_wfcd_list("Melee.json")

        if not (wf_raw or pri_raw or sec_raw or mel_raw):
            raise RuntimeError(f"Failed to fetch Gear catalog from WFCD: {last_exc}")

        def _fetch_drop_data(filename: str) -> Optional[Any]:
            for base in (DROP_DATA_FASTLY_BASE, DROP_DATA_CDN_BASE, DROP_DATA_PRIMARY_BASE, DROP_DATA_FALLBACK_BASE):
                try:
                    res = get_fn(f"{base}/{filename}", timeout)
                    if isinstance(res, (dict, list)) and res:
                        return res
                except Exception:
                    pass
            return None

        export_client = get_public_export_client()
        browse_payloads: Dict[str, Any] = {}
        for url, key in (
            (EXPORT_DICT_EN_URL, "dict_en"),
            (EXPORT_DICT_ZH_URL, "dict_zh"),
            (EXPORT_WARFRAMES_URL, "wf"),
            (EXPORT_WEAPONS_URL, "wp"),
            (EXPORT_RECIPES_URL, "recipes"),
            (EXPORT_REWARDS_URL, "rewards"),
            (EXPORT_REGIONS_URL, "regions"),
            (EXPORT_SYNDICATES_URL, "syndicates"),
            (EXPORT_VENDORS_URL, "vendors"),
            (EXPORT_DOJO_RECIPES_URL, "dojo"),
            (EXPORT_ENEMIES_URL, "enemies"),
        ):
            payload = export_client.get_table_safe(url, timeout=timeout, fetcher=fetcher)
            if isinstance(payload, dict):
                browse_payloads[key] = payload

        bp_locations = _fetch_drop_data("blueprintLocations.json")
        mission_rewards = _fetch_drop_data("missionRewards.json")

        records = build_gear_catalog_from_sources(
            wfcd_warframes=wf_raw,
            wfcd_primary=pri_raw,
            wfcd_secondary=sec_raw,
            wfcd_melee=mel_raw,
            browse_warframes=browse_payloads.get("wf"),
            browse_weapons=browse_payloads.get("wp"),
            browse_recipes=browse_payloads.get("recipes"),
            browse_rewards=browse_payloads.get("rewards"),
            browse_regions=browse_payloads.get("regions"),
            browse_syndicates=browse_payloads.get("syndicates"),
            browse_vendors=browse_payloads.get("vendors"),
            browse_dojo_recipes=browse_payloads.get("dojo"),
            browse_enemies=browse_payloads.get("enemies"),
            browse_dict_en=browse_payloads.get("dict_en"),
            browse_dict_zh=browse_payloads.get("dict_zh"),
            wfcd_blueprint_locations=bp_locations,
            wfcd_mission_rewards=mission_rewards,
        )
        now = time.time()
        with self._lock:
            self._records = records
            self._fetched_at = now
            self._loaded_from_disk = True
            self._rebuild_indices_locked()
            try:
                _atomic_write_json(
                    self._cache_path,
                    {
                        "schema_version": GEAR_DROPS_CACHE_SCHEMA_VERSION,
                        "fetched_at": now,
                        "gear": [r.to_dict() for r in self._records],
                    },
                )
            except Exception:
                pass
            return list(self._records)

    def set_records_for_testing(self, records: Sequence[GearRecord]) -> None:
        with self._lock:
            self._records = list(records)
            self._fetched_at = time.time()
            self._loaded_from_disk = True
            self._rebuild_indices_locked()

    def list_gear(self, kind: Optional[str] = None) -> List[GearRecord]:
        with self._lock:
            if not self._loaded_from_disk:
                self.load_cache()
            if kind == "companion":
                comps = [r for r in self._records if r.kind == "companion"]
                return comps if comps else build_curated_companion_records()
            if kind == "arcane":
                arcs = [r for r in self._records if r.kind == "arcane"]
                return arcs if arcs else load_bundled_arcane_records()
            if kind in ("warframe", "weapon"):
                res = [r for r in self._records if r.kind == kind]
                if kind == "weapon" and not self._records:
                    return build_curated_archgun_records()
                return res
            if not self._records:
                return build_curated_companion_records() + load_bundled_arcane_records()
            return list(self._records)

    def get_gear(self, name_or_slug: str) -> Optional[GearRecord]:
        q = str(name_or_slug or "").strip()
        if not q:
            return None
        with self._lock:
            if not self._loaded_from_disk:
                self.load_cache()
            if q.lower() in self._by_slug:
                return self._by_slug[q.lower()]
            return self._by_norm.get(_norm_key(q))

    def search_gear(self, query: str, *, kind: Optional[str] = None, limit: int = 50) -> List[GearRecord]:
        q = str(query or "").strip().lower()
        with self._lock:
            if not self._loaded_from_disk:
                self.load_cache()
            pool = [r for r in self._records if (not kind or r.kind == kind)]
            if not q:
                return pool[:limit]
            tokens = [tok for tok in q.split() if tok]
            scored: List[Tuple[int, str, GearRecord]] = []
            for r in pool:
                en_l = r.name_en.lower()
                zh_l = r.name_zh.lower()
                blob = f"{zh_l} {en_l} {r.slug} {r.primary_source_zh.lower()} {r.primary_source_en.lower()}"
                if not all(tok in blob for tok in tokens):
                    continue
                if en_l == q or zh_l == q:
                    score = 0
                elif en_l.startswith(q) or zh_l.startswith(q):
                    score = 1
                else:
                    score = 2
                scored.append((score, en_l, r))
            scored.sort(key=lambda x: (x[0], x[1]))
            return [x[2] for x in scored[:limit]]
