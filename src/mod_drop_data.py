"""Warframe Mod Drop & Acquisition Source Engine (`src/mod_drop_data.py`).

Architecture:
  - Pure stdlib networking (`urllib.request` + `gzip` + `json`), zero extra dependencies.
  - Primary data: `WFCD/warframe-items` `Mods.json` (jsDelivr CDN first, GitHub Raw fallback)
    + `WFCD/warframe-drop-data` `modLocations.json`.
  - Local enrichment: `data/wm_items_dict.json` (CN names, WM tradable slugs, thumbs),
    `data/baro_catalog.json` (Baro Ki'Teer catalog), and `data/sol_nodes.json` (CN star chart nodes).
  - Smart 4-tier source grouping & ranking:
      1. `shop`: Fixed Vendors (Baro Ki'Teer with live WorldState highlight, Arbitrations Honors,
         Syndicates, Cephalon Simaris, Open-World/Zariman/Sanctum/1999/Duviri shops).
      2. `special`: Orokin Vaults (4K Corrupted), Nightmare Mode, Spy Vaults, Lua Halls of Ascension,
         Open-World Bounties.
      3. `mission`: Star Chart mission rotation drops (Top 5 by drop rate desc).
      4. `enemy`: Enemy kill drops (Top 5 by drop rate desc, filtering ultra-low noise).
  - Atomic local cache: `get_data_dir() / "mod_drops_cache.json"`.
"""

from __future__ import annotations

import gzip
import json
import os
import re
import sys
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

BROWSE_WF_EXPORT_BASE = "https://browse.wf/warframe-public-export-plus"
EXPORT_UPGRADES_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportUpgrades.json"
EXPORT_REWARDS_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportRewards.json"
EXPORT_REGIONS_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportRegions.json"
EXPORT_SYNDICATES_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportSyndicates.json"
EXPORT_ENEMIES_URL = f"{BROWSE_WF_EXPORT_BASE}/ExportEnemies.json"
EXPORT_DICT_ZH_URL = f"{BROWSE_WF_EXPORT_BASE}/dict.zh.json"
EXPORT_DICT_EN_URL = f"{BROWSE_WF_EXPORT_BASE}/dict.en.json"

WFCD_MODS_FASTLY_URL = "https://fastly.jsdelivr.net/gh/WFCD/warframe-items@master/data/json/Mods.json"
WFCD_MODS_CDN_URL = "https://cdn.jsdelivr.net/gh/WFCD/warframe-items@master/data/json/Mods.json"
WFCD_MODS_RAW_URL = "https://raw.githubusercontent.com/WFCD/warframe-items/master/data/json/Mods.json"
WFCD_MOD_LOCATIONS_URLS = (
    "https://fastly.jsdelivr.net/gh/WFCD/warframe-drop-data@gh-pages/data/modLocations.json",
    "https://cdn.jsdelivr.net/gh/WFCD/warframe-drop-data@gh-pages/data/modLocations.json",
    "https://drops.warframestat.us/data/modLocations.json",
    "https://raw.githubusercontent.com/WFCD/warframe-drop-data/gh-pages/data/modLocations.json",
)
WFCD_MOD_LOCATIONS_URL = WFCD_MOD_LOCATIONS_URLS[0]
WIKI_API_URL = "https://wiki.warframe.com/api.php"

MOD_DROPS_CACHE_FILENAME = "mod_drops_cache.json"
MOD_DROPS_CACHE_SCHEMA_VERSION = 6
MOD_DROPS_CACHE_MAX_AGE_SEC = 7 * 86400  # 7 days
MOD_HTTP_TIMEOUT_SEC = 18

MOD_GROUP_ORDER: Tuple[str, ...] = ("shop", "special", "mission", "enemy")
MOD_GROUP_META: Dict[str, Tuple[str, str, str]] = {
    "shop": ("固定商店 / 兑换", "Fixed Vendors / Shops", "#F5C542"),
    "special": ("特殊机制 / 赏金 / 密室", "Special / Bounties / Vaults", "#38BDF8"),
    "mission": ("星图任务轮次（Top 5）", "Mission Rotations (Top 5)", "#34D399"),
    "enemy": ("敌人击杀掉落（Top 5）", "Enemy Drops (Top 5)", "#94A3B8"),
}

# Known Arbitration Honors (Arbiters of Hexis) vendor mods that WFCD leaves with empty `drops`
_ARBITRATION_SHOP_MODS: Set[str] = {
    "rolling guard",
    "preparation",
    "aerial ace",
    "vigorous swap",
    "cautious shot",
    "power donation",
    "sharpshooter",
    "mending shot",
    "combat discipline",
    "swift momentum",
    "aerodynamic",
    "shepherd",
    "melee guidance",
    "galvanized chamber",
    "galvanized hell",
    "galvanized diffusion",
    "galvanized aptitude",
    "galvanized savvy",
    "galvanized shot",
    "galvanized scope",
    "galvanized acceleration",
    "galvanized crosshairs",
    "galvanized steel",
    "galvanized elementalist",
    "galvanized reflex",
}

# Known Nightwave Cred Offerings permanent Aura / Mod shop items (name_en.lower() -> Cred cost)
_NIGHTWAVE_CRED_SHOP_MODS: Dict[str, int] = {
    "corrosive projection": 20,
    "energy siphon": 20,
    "steel charge": 20,
    "rejuvenation": 20,
    "shield disruption": 20,
    "enemy radar": 20,
    "loot detector": 20,
    "physique": 20,
    "rifle amp": 20,
    "pistol scavenger": 20,
    "rifle scavenger": 20,
    "shotgun scavenger": 20,
    "sniper scavenger": 20,
    "sprint boost": 20,
    "dead eye": 20,
    "emp aura": 20,
    "holster amp": 20,
    "infested impedance": 20,
    "speed holster": 20,
    "brief respite": 20,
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
    "Cambion Drift": "魔胎之境",
    "Orb Vallis": "奥布山谷",
    "Plains of Eidolon": "夜灵平野",
    "Cetus": "希图斯",
    "Fortuna": "福尔图娜",
    "Necralisk": "殁世幽都",
    "Tau": "Tau",
    "Perita": "佩里塔",
    "Fornax": "熔城",
    "Dark Refractory, Deimos": "暗影折射室 · 火卫二",
    "Earth Proxima": "地球比邻星域",
    "Venus Proxima": "金星比邻星域",
    "Saturn Proxima": "土星比邻星域",
    "Neptune Proxima": "海王星比邻星域",
    "Pluto Proxima": "冥王星比邻星域",
    "Veil Proxima": "面纱比邻星域",
}
_PLANET_ZH_LOWER: Dict[str, str] = {k.lower(): v for k, v in _PLANET_ZH.items()}

_MISSION_ZH: Dict[str, str] = {
    "Spy": "间谍",
    "Intel": "间谍",
    "Capture": "捕获",
    "Survival": "生存",
    "Defense": "防御",
    "Interception": "拦截",
    "Territory": "拦截",
    "Excavation": "挖掘",
    "Excavate": "挖掘",
    "Disruption": "中断",
    "Artifact": "中断",
    "Exterminate": "歼灭",
    "Extermination": "歼灭",
    "Sabotage": "破坏",
    "Orokin Sabotage": "奥罗金破坏",
    "Rescue": "救援",
    "Mobile Defense": "移动防御",
    "Assassinate": "刺杀",
    "Assassination": "刺杀",
    "Bounty": "赏金",
    "Alchemy": "元素转换",
    "Void Cascade": "虚空覆涌",
    "Void Flood": "虚空洪流",
    "Void Armageddon": "虚空决战",
    "Armageddon": "虚空决战",
    "Mirror Defense": "镜像防御",
    "Sanctuary Onslaught": "圣殿突袭",
    "Elite Sanctuary Onslaught": "精英圣殿突袭",
    "Arbitrations": "仲裁",
    "Harvest": "采收花粉",
    "Convoy": "护送车队",
    "Convoy Defense": "护送车队",
    "Tau War": "佩里塔远征",
    "Caches": "隐藏储藏箱",
    "Defection": "叛逃",
    "Evacuation": "叛逃",
    "Arena": "竞技场",
    "Pursuit": "追击",
    "Rush": "突袭",
    "Hijack": "劫持",
    "Retrieval": "劫持",
    "Assault": "强袭",
    "Hive": "清巢",
    "Salvage": "回收",
    "Purify": "感染者资源回收",
    "Infested Salvage": "感染者资源回收",
    "Skirmish": "前哨战",
    "Volatile": "暴烈",
    "Orphix": "奥菲斯",
    "Railjack": "航道星舰",
    "Conclave": "武形秘仪",
    "Pvp": "武形秘仪",
    "Endless Duviri": "无尽回廊",
    "The Circuit": "无尽回廊",
    "Ascension": "飞升",
    "Shrine Defense": "神龛防御",
    "Free Roam": "自由漫游",
    "Normal": "普通",
    "Hard": "钢铁之路",
    "Steel Path": "钢铁之路",
}
_MISSION_ZH_LOWER: Dict[str, str] = {k.lower(): v for k, v in _MISSION_ZH.items()}

_SYNDICATE_ZH: Dict[str, str] = {
    "conclave": "武形秘仪",
    "steel meridian": "钢铁防线",
    "arbiters of hexis": "均衡仲裁者",
    "cephalon suda": "中枢苏达",
    "the perrin sequence": "佩兰数列",
    "perrin sequence": "佩兰数列",
    "red veil": "血色面纱",
    "new loka": "新世间",
    "ostron": "希图斯",
    "the quills": "夜羽",
    "quills": "夜羽",
    "solaris united": "索拉里斯联盟",
    "vox solaris": "索拉里斯之声",
    "ventkids": "通风小子",
    "entrati": "英择谛",
    "necraloid": "殁世械灵",
    "the holdfasts": "坚守者",
    "holdfasts": "坚守者",
    "cavia": "科维兽",
    "the hex": "六人组",
    "hex": "六人组",
    "kahl's garrison": "卡尔驻军",
    "cephalon simaris": "中枢西玛里斯",
    "baro ki'teer": "虚空商人 Baro Ki'Teer",
    "nightwave": "午夜电波",
    "perita vanguard": "佩里塔先锋",
    "tau": "Tau 集团",
    "operational supply": "行动补给",
}

_SYNDICATE_NPC_ZH: Dict[str, str] = {
    "father": "父亲",
    "son": "儿子",
    "mother": "母亲",
    "daughter": "女儿",
    "otak": "奥塔克",
    "loid": "洛德",
    "hok": "霍克",
    "fisher hai-luk": "渔夫海露",
    "master teasonai": "驯兽师提索奈",
    "old man suumbaat": "老头苏姆巴特",
    "nakak": "纳卡克",
    "rude zuud": "粗鲁祖德",
    "the business": "商业",
    "legs": "双腿",
    "smokefinger": "烟指",
    "ticker": "蒂克",
    "little duck": "小鸭",
    "cavalero": "卡瓦莱罗",
    "chipper": "奇珀",
    "bird 3": "三号鸟",
    "eleanor": "埃莉诺",
    "acrithis": "阿克里提斯",
    "teshin": "泰辛",
}

_SYNDICATE_RANK_ZH: Dict[str, str] = {
    # Conclave
    "neutral": "中立",
    "mistral": "疾风",
    "whirlwind": "旋风",
    "tempest": "风暴",
    "hurricane": "飓风",
    "typhoon": "台风",
    # Steel Meridian
    "brave": "勇敢",
    "valiant": "英勇",
    "defender": "保卫者",
    "guardian": "守护者",
    "protector": "守护者",
    "general": "将军",
    # Arbiters of Hexis
    "principled": "原则者",
    "authentic": "真实者",
    "lawful": "守法者",
    "crusader": "十字军",
    "maxim": "格言者",
    # Cephalon Suda
    "competent": "称职者",
    "intriguing": "有趣者",
    "intelligent": "智慧者",
    "wise": "智者",
    "genius": "天才",
    # Perrin Sequence
    "associate": "合伙人",
    "senior associate": "高级合伙人",
    "executive": "执行官",
    "senior executive": "高级执行官",
    "partner": "搭档",
    # Red Veil
    "respected": "受尊敬者",
    "honored": "荣誉者",
    "esteemed": "备受推崇者",
    "revered": "受敬仰者",
    "exalted": "崇高者",
    # New Loka
    "humane": "仁爱者",
    "bountiful": "丰饶者",
    "benevolent": "慈善者",
    "pure": "纯粹者",
    "flawless": "无瑕者",
    # Ostron
    "offworlder": "外来者",
    "visitor": "访客",
    "trusted": "受信任者",
    "surah": "苏拉",
    "kin": "亲人",
    # The Quills
    "mote": "微尘",
    "observer": "观察者",
    "adherent": "追随者",
    "instrument": "工具",
    "architect": "建筑师",
    # Solaris United / Vox Solaris
    "outworlder": "外来者",
    "rapscallion": "淘气鬼",
    "doer": "实干家",
    "cove": "伙伴",
    "old mate": "老伙计",
    "operative": "特工",
    "agent": "代理",
    "hand": "帮手",
    "shadow": "暗影",
    # Ventkids
    "glinty": "闪亮",
    "whozit": "无名小卒",
    "proper felon": "正牌恶棍",
    "primo": "老大",
    "logical": "靠谱",
    # Entrati / NecraLoid
    "stranger": "陌生人",
    "acquaintance": "熟人",
    "friend": "朋友",
    "family": "家人",
    "clearance agnesis": "权限：阿格尼西斯",
    "clearance modus": "权限：莫杜斯",
    "clearance odima": "权限：奥迪玛",
    # Holdfasts
    "watcher": "守望者",
    "fallen": "陨落者",
    "seraph": "炽天使",
    "angel": "天使",
    # Cavia
    "assistant": "助手",
    "researcher": "研究员",
    "colleague": "同事",
    "scholar": "学者",
    "illuminate": "启蒙者",
    # The Hex
    "fresh slice": "新人",
    "2-for-1": "搭档",
    "hot & fresh": "熟客",
    "pizza party": "核心成员",
    # Kahl's Garrison
    "camp": "营地",
    "encampment": "营寨",
    "fort": "堡垒",
    "settlement": "据点",
    "home": "家园",
}

_CONCLAVE_MODE_ZH: Dict[str, str] = {
    "annihilation": "歼夺",
    "team annihilation": "团队歼夺",
    "cephalon capture": "中枢争夺",
    "lunaro": "月动球",
    "variant annihilation": "变体歼夺",
    "variant team annihilation": "变体团队歼夺",
    "variant cephalon capture": "变体中枢争夺",
}

_NORM_RE = re.compile(r"[^a-z0-9\u4e00-\u9fff]+")
_ROT_RE = re.compile(r"Rotation\s+([ABC])", re.IGNORECASE)
_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_ENDLESS_TIER_RE = re.compile(
    r"^(?:Duviri/)?Endless:\s*Tier\s+(\d+)\s*\(([^)]+)\)$",
    re.IGNORECASE,
)
_ENDLESS_REPEAT_RE = re.compile(
    r"^(?:Duviri/)?Endless:\s*Repeated\s+Rewards\s*\(([^)]+)\)$",
    re.IGNORECASE,
)
_DUP_ROT_RE = re.compile(r"(\s*[·•]?\s*([ABC])\s*轮)\s*[·•]\s*\[\2\]")
_EN_SUFFIX_ZH: Dict[str, str] = {
    "capture": "捕获",
    "normal": "普通",
    "hard": "钢铁之路",
    "steel path": "钢铁之路",
    "ascension mode": "飞升模式",
    "ascension mode steel path": "飞升模式 · 钢铁之路",
}


def _norm_key(text: str) -> str:
    return _NORM_RE.sub("", str(text or "").strip().lower())


def _resolve_static_file(filename: str) -> Optional[Path]:
    return resolve_data_file(filename)


def _atomic_write_json(path: Path, payload: Dict[str, Any]) -> None:
    atomic_write_json(path, payload, compact=True)


def _http_get_json(url: str, timeout: int = MOD_HTTP_TIMEOUT_SEC) -> Any:
    return http_get_json(url, timeout=timeout)


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------

@dataclass
class ModDropSource:
    """One acquisition channel for a Mod."""

    group: str  # shop | special | mission | enemy
    location_en: str
    location_zh: str = ""
    chance: Optional[float] = None  # percentage 0..100
    rotation: str = ""
    note_zh: str = ""
    note_en: str = ""
    baro_live: bool = False

    def display_location(self, lang: str = "zh_CN") -> str:
        is_zh = lang in ("zh_CN", "zh_TW")
        if not is_zh:
            return self.location_en or self.location_zh
        loc = self.location_zh or self.location_en
        if loc and (
            not _CJK_RE.search(loc)
            or any(tok in loc for tok in ("Rewards", "Requiem ", "Orb Vallis -", "Fomorian Sabotage"))
        ):
            loc = _localize_node_string(self.location_en or loc, {}, None)
        return loc

    def to_dict(self) -> Dict[str, Any]:
        return {
            "g": self.group,
            "en": self.location_en,
            "zh": self.location_zh,
            "ch": round(self.chance, 2) if self.chance is not None else None,
            "rot": self.rotation,
            "nz": self.note_zh,
            "ne": self.note_en,
        }

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "ModDropSource":
        ch = raw.get("ch")
        return cls(
            group=str(raw.get("g") or "enemy"),
            location_en=str(raw.get("en") or ""),
            location_zh=str(raw.get("zh") or ""),
            chance=float(ch) if isinstance(ch, (int, float)) else None,
            rotation=str(raw.get("rot") or ""),
            note_zh=str(raw.get("nz") or ""),
            note_en=str(raw.get("ne") or ""),
        )


@dataclass
class ModRecord:
    """Complete Mod metadata + smart-ranked acquisition sources."""

    name_en: str
    name_zh: str
    slug: str
    mod_type: str = "Mod"
    polarity: str = ""
    rarity: str = "Common"
    tradable: bool = True
    wm_slug: str = ""  # Non-empty only when matched in warframe.market catalog
    thumb: str = ""
    wiki_title: str = ""
    wiki_url: str = ""
    baro_candidate: bool = False
    sources: List[ModDropSource] = field(default_factory=list)
    drain: int = 0
    stats_zh: str = ""
    stats_en: str = ""
    is_conclave: bool = False
    unique_name: str = ""

    def __post_init__(self) -> None:
        if self.name_en:
            ov = _OFFICIAL_MOD_ZH_OVERRIDES.get(self.name_en.strip().lower())
            if ov:
                self.name_zh = ov

    def display_name(self, lang: str = "zh_CN") -> str:
        is_zh = lang in ("zh_CN", "zh_TW")
        return (self.name_zh or self.name_en) if is_zh else (self.name_en or self.name_zh)

    def grouped_sources(self, *, baro_live: bool = False) -> Dict[str, List[ModDropSource]]:
        """Group & rank sources into `shop`, `special`, `mission` (Top 5), `enemy` (Top 5)."""
        buckets: Dict[str, List[ModDropSource]] = {g: [] for g in MOD_GROUP_ORDER}
        has_baro_row = False
        for s in self.sources:
            copied = ModDropSource(
                group=s.group,
                location_en=s.location_en,
                location_zh=s.location_zh,
                chance=s.chance,
                rotation=s.rotation,
                note_zh=s.note_zh,
                note_en=s.note_en,
                baro_live=False,
            )
            if copied.group == "shop" and ("baro" in copied.location_en.lower() or "虚空商人" in copied.location_zh):
                has_baro_row = True
                if baro_live:
                    copied.baro_live = True
            buckets.setdefault(copied.group, []).append(copied)

        if baro_live and not has_baro_row:
            buckets["shop"].insert(
                0,
                ModDropSource(
                    group="shop",
                    location_en="Baro Ki'Teer (Void Trader)",
                    location_zh="虚空商人 Baro Ki'Teer",
                    chance=100.0,
                    baro_live=True,
                ),
            )

        # Deduplicate each group strictly after localization by (display_zh, rotation)
        for g in MOD_GROUP_ORDER:
            buckets[g] = _dedup_mod_sources(buckets[g])

        # Sort each group cleanly
        buckets["shop"].sort(key=lambda x: (0 if x.baro_live else 1, -(x.chance or 0.0), x.location_en))
        buckets["special"].sort(key=lambda x: (-(x.chance or 0.0), x.location_en))
        buckets["special"] = buckets["special"][:8]

        buckets["mission"].sort(key=lambda x: (-(x.chance or 0.0), x.location_en))
        buckets["mission"] = buckets["mission"][:5]

        # Filter ultra-low enemy drop noise (< 0.05%) if higher-chance enemy drops exist
        enemies = sorted(buckets["enemy"], key=lambda x: (-(x.chance or 0.0), x.location_en))
        meaningful_enemies = [e for e in enemies if (e.chance or 0.0) >= 0.05]
        buckets["enemy"] = (meaningful_enemies or enemies)[:5]
        return buckets

    def top_summary_lines(self, *, lang: str = "zh_CN", baro_live: bool = False, limit: int = 3) -> List[str]:
        """Return concise Top-N acquisition lines for quick preview in Wishlist search dialog."""
        grouped = self.grouped_sources(baro_live=baro_live)
        lines: List[str] = []
        is_zh = lang in ("zh_CN", "zh_TW")
        for g in MOD_GROUP_ORDER:
            for s in grouped.get(g) or []:
                loc = s.display_location(lang)
                if s.baro_live:
                    prefix = "🔥 奸商本期在售 · " if is_zh else "🔥 Baro Live · "
                    lines.append(f"{prefix}{loc}")
                elif s.chance is not None and s.chance > 0 and s.chance < 100.0:
                    lines.append(f"{loc} ({s.chance:.2g}%)")
                else:
                    lines.append(loc)
                if len(lines) >= limit:
                    return lines
        return lines

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "en": self.name_en,
            "zh": self.name_zh,
            "sl": self.slug,
            "tp": self.mod_type,
            "pol": self.polarity,
            "rar": self.rarity,
            "tr": self.tradable,
            "wm": self.wm_slug,
            "th": self.thumb,
            "wt": self.wiki_title,
            "wu": self.wiki_url,
            "bc": self.baro_candidate,
            "sr": [s.to_dict() for s in self.sources],
        }
        if self.drain > 0:
            out["dr"] = int(self.drain)
        if self.stats_zh:
            out["sz"] = self.stats_zh
        if self.stats_en:
            out["se"] = self.stats_en
        if self.is_conclave:
            out["pvp"] = True
        if self.unique_name:
            out["un"] = self.unique_name
        return out

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "ModRecord":
        en_name = str(raw.get("en") or "")
        en_low = en_name.strip().lower()
        zh_name = _OFFICIAL_MOD_ZH_OVERRIDES.get(en_low) or str(raw.get("zh") or "")
        mod_type = str(raw.get("tp") or "Mod")
        polarity = str(raw.get("pol") or "")
        if en_low in _RAILJACK_BATTLE_MODS:
            if not mod_type or mod_type.lower() == "mod":
                mod_type = "Railjack Battle Mod"
            if not polarity:
                polarity = "Universal"
        elif "transmute core" in en_low and (not mod_type or mod_type.lower() == "mod"):
            mod_type = "Transmute Core"
        return cls(
            name_en=en_name,
            name_zh=zh_name,
            slug=str(raw.get("sl") or ""),
            mod_type=mod_type,
            polarity=polarity,
            rarity=str(raw.get("rar") or "Common"),
            tradable=bool(raw.get("tr", True)),
            wm_slug=str(raw.get("wm") or ""),
            thumb=str(raw.get("th") or ""),
            wiki_title=str(raw.get("wt") or ""),
            wiki_url=str(raw.get("wu") or ""),
            baro_candidate=bool(raw.get("bc", False)),
            sources=[ModDropSource.from_dict(s) for s in (raw.get("sr") or []) if isinstance(s, dict)],
            drain=int(raw.get("dr") or 0),
            stats_zh=str(raw.get("sz") or ""),
            stats_en=str(raw.get("se") or ""),
            is_conclave=bool(raw.get("pvp", False)),
            unique_name=str(raw.get("un") or ""),
        )


# Railjack Battle Mods (Plexus Battle Avionics) — official WFCD polarity is Universal, type is Plexus/Railjack Battle
_RAILJACK_BATTLE_MODS: Set[str] = {
    "blackout pulse",
    "countermeasures",
    "munitions vortex",
    "particle ram",
    "phoenix blaze",
    "seeker volley",
    "shatter burst",
    "tether",
    "void hole",
}

# Official DE PublicExport live zh_CN names for newly added Mods where upstream WM/WFCD dicts lagged behind
_OFFICIAL_MOD_ZH_OVERRIDES: Dict[str, str] = {
    "caustic barillet": "腐蚀性弹鼓",
    "caustic bloodlust": "腐蚀嗜血",
    "caustic fortuity": "腐蚀巧合",
    "caustic induction": "腐蚀感应",
    "caustic ruinate": "腐蚀毁灭",
    "caustic severity": "腐蚀威厉",
    "caustic span": "腐蚀跨度",
    "crack shot": "神准射手",
    "sensate claws": "感知利爪",
    "sensate edge": "感知刃缘",
    "sensate rounds": "感知弹头",
    "sensate shell": "感知弹壳",
}


# ---------------------------------------------------------------------------
# Pure Classification & Localization Helpers
# ---------------------------------------------------------------------------

_TAG_STRIP_RE = re.compile(r"<[^>]+>")


def build_en_to_zh_reverse_dict(
    dict_en: Optional[Dict[str, str]] = None,
    dict_zh: Optional[Dict[str, str]] = None,
    *,
    export_enemies: Optional[Dict[str, Any]] = None,
    export_regions: Optional[Dict[str, Any]] = None,
    export_syndicates: Optional[Dict[str, Any]] = None,
) -> Dict[str, str]:
    """Delegate English -> Simplified Chinese alignment to `src.public_export_client.build_en_to_zh_map`."""
    return build_en_to_zh_map(
        dict_en,
        dict_zh,
        export_enemies=export_enemies,
        export_regions=export_regions,
        export_syndicates=export_syndicates,
    )


def dedup_rotation_label(text: str) -> str:
    """Clean duplicate rotation tags like `噩梦任务 B 轮 · [B]` -> `噩梦任务 · B 轮`."""
    s = str(text or "").strip()
    if not s:
        return s
    s = _DUP_ROT_RE.sub(lambda m: f" · {m.group(2)} 轮", s)
    # Normalize `噩梦任务 B 轮` -> `噩梦任务 · B 轮` if needed when no separator precedes it
    s = re.sub(r"([^\s·•])\s+([ABC])\s*轮$", r"\1 · \2 轮", s)
    return s


_ENEMY_PREFIX_ZH: Dict[str, str] = {
    "elite": "精英",
    "eximus": "卓越者",
    "asteroid": "小行星",
    "bladeswarm": "刃群",
    "kosma": "科斯玛",
    "gyre": "回旋",
    "exo": "外宇",
    "orm": "奥穆",
    "taro": "塔罗",
    "axio": "阿克西奥",
    "vorac": "沃拉克",
    "vapos": "瓦波斯",
    "juno": "朱诺",
    "kuva": "赤毒",
    "tusk": "巨牙",
    "drekar": "德雷卡",
    "frontier": "前线",
    "arid": "干旱",
    "sump": "沼坑",
    "drowner": "溺渊",
    "bloodfrenzy": "血狂",
    "alliance": "同盟",
}

_ENEMY_UNIT_ZH: Dict[str, str] = {
    "crewship": "战舰",
    "cannon battery": "炮台",
    "raknoid": "蛛形机",
    "basilisk": "蛇妖战机",
    "fighter": "战机",
    "cutter": "拦截机",
    "flak": "高射炮机",
    "outrider": "先行者",
    "ramsled": "冲锋艇",
    "taktis": "战术机",
    "weaver": "织网机",
    "harpi": "鹰身女妖",
    "gox": "戈克斯",
    "captor": "捕获者",
    "cataphract": "铁甲骑兵",
    "grenadier": "掷弹兵",
    "bailiff": "执达员",
    "crewman": "船员",
    "machinist": "机械师",
    "hyena": "鬣狗",
    "sister": "姐妹",
    "expired": "腐朽者",
    "brachiolyst": "臂使",
    "clotholyst": "线轴使",
    "raknolyst": "蛛行使",
    "alkonost": "神鸟使",
    "soldato": "士兵",
    "aerofolis": "搬投使（翼叶）",
    "aeroglabe": "搬投使（翼刃）",
    "aerospira": "搬投使（翼旋）",
    "stevidact": "搬投使",
    "kubrow": "野生库伯",
    "kavat": "野生库娃",
    "breacher moa": "破门恐鸟",
    "ancient mutalist": "异融远古者",
    "apex membroid": "顶尖膜体",
}


def _dedup_mod_sources(sources: List[ModDropSource]) -> List[ModDropSource]:
    """Deduplicate sources strictly AFTER localization by `(group, localized_label, rotation)`."""
    merged: Dict[Tuple[str, str, str], ModDropSource] = {}
    order: List[Tuple[str, str, str]] = []
    for s in sources:
        zh_clean = dedup_rotation_label(s.location_zh or s.location_en)
        if zh_clean != s.location_zh and s.location_zh:
            s.location_zh = zh_clean
        key = (s.group, _norm_key(zh_clean), (s.rotation or "").upper())
        prev = merged.get(key)
        if prev is None:
            merged[key] = s
            order.append(key)
        else:
            prev_ch = prev.chance if prev.chance is not None else -1.0
            cur_ch = s.chance if s.chance is not None else -1.0
            prev_cjk = bool(_CJK_RE.search(prev.location_zh or ""))
            cur_cjk = bool(_CJK_RE.search(s.location_zh or ""))
            if (s.baro_live and not prev.baro_live) or (
                prev.baro_live == s.baro_live
                and ((cur_ch > prev_ch) or (cur_ch == prev_ch and cur_cjk and not prev_cjk))
            ):
                merged[key] = s
    return [merged[k] for k in order]


def _translate_compound_enemy_name(name: str, rev: Dict[str, str]) -> Optional[str]:
    """Split-word fallback for compound enemy names (e.g. `Bladeswarm Cannon Battery` -> `刃群炮台`)."""
    tokens = [t for t in str(name or "").strip().split() if t]
    if len(tokens) < 2:
        return None

    # Handle optional trailing `Eximus`
    trailing_zh = ""
    if tokens[-1].lower() == "eximus" and len(tokens) >= 2:
        trailing_zh = _ENEMY_PREFIX_ZH["eximus"]
        tokens = tokens[:-1]
        if not tokens:
            return trailing_zh
        rem = " ".join(tokens)
        direct_rem = rev.get(rem.lower()) or _ENEMY_UNIT_ZH.get(rem.lower())
        if direct_rem and _CJK_RE.search(direct_rem):
            return f"{direct_rem}{trailing_zh}"
        if len(tokens) < 2:
            return None

    def _lookup_unit(unit_key: str) -> Optional[str]:
        hit = _ENEMY_UNIT_ZH.get(unit_key)
        if hit:
            return hit
        rev_hit = rev.get(unit_key)
        if rev_hit and _CJK_RE.search(rev_hit):
            return rev_hit
        return None

    def _lookup_prefix(pref_tokens: Sequence[str]) -> Optional[str]:
        full_p = " ".join(pref_tokens).lower()
        if full_p in _ENEMY_PREFIX_ZH:
            return _ENEMY_PREFIX_ZH[full_p]
        rev_full = rev.get(full_p)
        if rev_full and _CJK_RE.search(rev_full):
            return rev_full
        parts_zh: List[str] = []
        for tok in pref_tokens:
            tl = tok.lower()
            p_hit = _ENEMY_PREFIX_ZH.get(tl) or _ENEMY_UNIT_ZH.get(tl)
            if not p_hit:
                rv = rev.get(tl)
                if rv and _CJK_RE.search(rv):
                    p_hit = rv
            if not p_hit:
                return None
            parts_zh.append(p_hit)
        return "".join(parts_zh)

    # Prefer longest unit match first (e.g. "cannon battery" before "battery")
    for split_idx in range(1, len(tokens)):
        unit_str = " ".join(tokens[split_idx:]).lower()
        unit_zh = _lookup_unit(unit_str)
        if not unit_zh:
            continue
        pref_zh = _lookup_prefix(tokens[:split_idx])
        if pref_zh:
            return f"{pref_zh}{unit_zh}{trailing_zh}"
    return None


def _translate_enemy_name(
    raw_name: str,
    en_to_zh: Optional[Dict[str, str]] = None,
    dict_zh: Optional[Dict[str, str]] = None,
) -> str:
    """Translate an enemy name (stripping `<FACTION>` tags & extra whitespace, supporting
    `/Lotus/Language/...` keys, parenthetical suffixes, and compound prefix+unit fallback).
    """
    raw = str(raw_name or "").strip()
    if not raw:
        return ""
    rev = en_to_zh or {}

    if raw.startswith("/Lotus/Language/"):
        if dict_zh and raw in dict_zh and dict_zh[raw]:
            return str(dict_zh[raw]).strip()
        hit = rev.get(raw.lower())
        if hit:
            return hit

    name = re.sub(r"\s+", " ", _TAG_STRIP_RE.sub("", raw)).strip()
    if not name:
        return raw

    direct = rev.get(name.lower())
    if direct:
        return direct

    # Handle parenthetical suffix like `Eidolon Gantulyst (Capture)` or `Angst (Level 0 - 100)`
    m = re.match(r"^(.+?)\s*\(([^)]+)\)$", name)
    if m:
        base = m.group(1).strip()
        suf = m.group(2).strip()
        base_zh = rev.get(base.lower()) or _translate_compound_enemy_name(base, rev) or base
        m_lvl = re.match(r"^Level\s+(\d+\s*-\s*\d+)$", suf, re.IGNORECASE)
        if m_lvl:
            suf_zh = f"等级 {m_lvl.group(1)}"
        else:
            suf_zh = _EN_SUFFIX_ZH.get(suf.lower()) or rev.get(suf.lower(), suf)
        if base_zh != base or suf_zh != suf:
            return f"{base_zh}（{suf_zh}）"

    compound = _translate_compound_enemy_name(name, rev)
    if compound:
        return compound

    return name


def _translate_syndicate_string(loc: str, en_to_zh: Optional[Dict[str, str]] = None) -> Optional[str]:
    """Translate `Syndicate (NPC), Rank` or `Syndicate, Rank` strings into Simplified Chinese."""
    rev = en_to_zh or {}
    # Split optional `, Rank`
    if "," in loc:
        left, right = [p.strip() for p in loc.split(",", 1)]
    else:
        left, right = loc.strip(), ""

    # Parse optional `(NPC)` inside left
    npc_zh = ""
    m_npc = re.match(r"^(.+?)\s*\(([^)]+)\)$", left)
    if m_npc:
        syn_raw = m_npc.group(1).strip()
        npc_raw = m_npc.group(2).strip()
        npc_zh = _SYNDICATE_NPC_ZH.get(npc_raw.lower()) or rev.get(npc_raw.lower(), npc_raw)
    else:
        syn_raw = left

    syn_key = syn_raw.lower()
    syn_zh = _SYNDICATE_ZH.get(syn_key)
    if not syn_zh:
        return None

    head = f"{syn_zh} ({npc_zh})" if npc_zh else syn_zh
    if not right:
        return head

    rank_low = right.lower()
    if rank_low.startswith("complete "):
        quest_en = right[9:].strip()
        quest_zh = rev.get(quest_en.lower(), quest_en)
        return f"{head} · 完成《{quest_zh}》"
    rank_zh = _SYNDICATE_RANK_ZH.get(rank_low) or rev.get(rank_low, right)
    return f"{head} · {rank_zh}"


def _translate_endless_circuit(loc: str) -> Optional[str]:
    """Translate Duviri Endless Circuit strings like `Endless: Tier 1 (Normal)`."""
    has_duviri = loc.lower().startswith("duviri/")
    m_tier = _ENDLESS_TIER_RE.match(loc)
    if m_tier:
        tier = m_tier.group(1)
        diff_raw = m_tier.group(2).strip().lower()
        diff_zh = "钢铁之路" if diff_raw in ("hard", "steel path") else ("普通" if diff_raw == "normal" else m_tier.group(2).strip())
        prefix = "双衍王境 · " if has_duviri else ""
        return f"{prefix}无尽回廊 · 第 {tier} 阶（{diff_zh}）"

    m_rep = _ENDLESS_REPEAT_RE.match(loc)
    if m_rep:
        diff_raw = m_rep.group(1).strip().lower()
        diff_zh = "钢铁之路" if diff_raw in ("hard", "steel path") else ("普通" if diff_raw == "normal" else m_rep.group(1).strip())
        prefix = "双衍王境 · " if has_duviri else ""
        return f"{prefix}无尽回廊 · 循环奖励（{diff_zh}）"

    low = loc.lower()
    if low.startswith("duviriendless"):
        diff_zh = "钢铁之路" if "hard" in low or "steel" in low else "普通"
        return f"双衍王境 · 无尽回廊奖励（{diff_zh}）"
    return None


def _localize_node_string(
    raw_loc: str,
    sol_by_en: Dict[str, Tuple[str, str]],
    en_to_zh: Optional[Dict[str, str]] = None,
) -> str:
    """Translate WFCD / browse.wf location strings into clean Simplified Chinese."""
    loc = str(raw_loc or "").strip()
    if not loc:
        return ""
    rev = en_to_zh or {}
    low = loc.lower()

    if "derelict vault" in low or "orokin vault" in low:
        return "奥罗金宝库（龙钥）"
    if "nightmare" in low:
        m_rot = _ROT_RE.search(loc)
        rot_s = f" · {m_rot.group(1).upper()} 轮" if m_rot else ""
        return f"噩梦任务{rot_s}"
    if "arbitration" in low:
        m_rot = _ROT_RE.search(loc)
        rot_s = f" · {m_rot.group(1).upper()} 轮" if m_rot else ""
        return f"仲裁任务{rot_s}"
    if "nightwave" in low:
        return "午夜电波 · 贡品商店兑换"
    if "baro" in low or "void trader" in low:
        return "虚空商人 Baro Ki'Teer"

    # Endless Circuit (`Endless: Tier X (Normal / Steel Path)` or `Duviri/Endless: ...`)
    endless_zh = _translate_endless_circuit(loc)
    if endless_zh:
        return endless_zh

    # Duviri Static Undercroft Portal (+ optional Steel Path / Hard)
    if "static undercroft portal" in low:
        sp_zh = "（钢铁之路）" if ("steel path" in low or "(hard)" in low) else ""
        return f"双衍王境 · 固定地穴传送门{sp_zh}"

    # Deep / Temporal Archimedea Rewards
    m_arch = re.match(
        r"^(Deep|Temporal)\s+Archimedea\s+(Silver|Gold|Legendary)\s+Rewards$",
        loc,
        re.IGNORECASE,
    )
    if m_arch:
        arch_zh = "深层科研" if m_arch.group(1).lower() == "deep" else "时光科研"
        tier_zh = {"silver": "白银", "gold": "黄金", "legendary": "传说"}.get(
            m_arch.group(2).lower(), m_arch.group(2)
        )
        return f"{arch_zh} · {tier_zh}奖励"

    # The Descendia: Infernum floors
    if low.startswith("the descendia:"):
        sp_flag = "steel path" in low or "(hard)" in low
        m_d20 = re.search(r"infernum\s+(\d+)\s+triple\s+arcane\s+rewards", low)
        if m_d20:
            sp_s = " · 钢铁之路" if sp_flag else ""
            return f"沉沦之地 · 炼狱第 {m_d20.group(1)} 层（三倍赋能奖励{sp_s}）"
        m_dm = re.search(r"infernum\s+(\d+)\s+and\s+(\d+)\s+arcane\s+rewards", low)
        if m_dm:
            sp_s = " · 钢铁之路" if sp_flag else ""
            return f"沉沦之地 · 炼狱第 {m_dm.group(1)} / {m_dm.group(2)} 层（赋能奖励{sp_s}）"
        m_d1 = re.search(r"infernum\s+(\d+)", low)
        if m_d1:
            sp_s = "（钢铁之路）" if sp_flag else ""
            return f"沉沦之地 · 炼狱第 {m_d1.group(1)} 层赋能奖励{sp_s}"
        return f"沉沦之地 · 赋能奖励{'（钢铁之路）' if sp_flag else ''}"

    # Syndicate, Rank (`Conclave, Mistral`, `Entrati (Son), Friend`, `Cephalon Simaris, ...`)
    if "/" not in loc:
        syn_zh = _translate_syndicate_string(loc, rev)
        if syn_zh:
            return syn_zh
    if "cephalon simaris" in low:
        return "中枢西玛里斯声望商店"

    # Extract rotation suffix if present
    rot_s = ""
    m_rot = _ROT_RE.search(loc)
    if m_rot:
        rot_s = f" · {m_rot.group(1).upper()} 轮"
        loc = re.sub(r",?\s*Rotation\s+[ABC]", "", loc, flags=re.IGNORECASE).strip()

    low_clean = loc.lower()
    if low_clean.startswith("nokko:"):
        sp_zh = "（钢铁之路）" if ("steel path" in low_clean or "(hard)" in low_clean) else ""
        bounty_body = re.sub(r"\s*\((?:steel path|hard|normal)\)\s*", "", loc[6:], flags=re.IGNORECASE).strip()
        bounty_body = re.sub(r"\s+rewards$", "", bounty_body, flags=re.IGNORECASE).strip()
        nokko_map = {
            "corporate restructuring": "企业重组",
            "critter liberation": "生物解放",
            "weed the gardens": "清理花园",
        }
        b_zh = nokko_map.get(bounty_body.lower()) or rev.get(bounty_body.lower(), bounty_body)
        return f"Nokko 赏金 · {b_zh}{sp_zh}{rot_s}"
    if low_clean == "elite sanctuary onslaught":
        return f"精英圣殿突袭{rot_s}"
    if low_clean == "sanctuary onslaught":
        return f"圣殿突袭{rot_s}"
    if low_clean == "sorties":
        return "突击任务"
    if "granum void" in low_clean:
        return f"格拉努虚空{rot_s}"
    if low_clean in ("the index", "index"):
        return f"指数之场{rot_s}"
    if low_clean == "rathuum":
        return f"拉图姆竞技场{rot_s}"
    if low_clean == "fomorian sabotage":
        return f"巨人战舰破坏{rot_s}"
    if low_clean == "infestedlichbountyrewards":
        return f"霍瓦尼亚 · 终幕赏金{rot_s}"
    m_vb = re.match(r"^vaultbountytier([abc])table([abc])rewards$", low_clean)
    if m_vb:
        tier_num = {"a": "1", "b": "2", "c": "3"}[m_vb.group(1)]
        tbl_u = m_vb.group(2).upper()
        return f"火卫二 · 隔离库赏金 T{tier_num}（表 {tbl_u}）{rot_s}"
    m_gb = re.match(r"^ghoulbountytable([abc])rewards$", low_clean)
    if m_gb:
        tbl_u = m_gb.group(1).upper()
        return f"夜灵平野 · 尸鬼净化赏金（表 {tbl_u}）{rot_s}"
    if low_clean == "orb vallis - enrichment labs enemies":
        return "奥布山谷 · 浓缩实验室敌人"
    if low_clean == "orb vallis - spaceport enemies":
        return "奥布山谷 · 航天港敌人"
    if low_clean == "orb vallis - temple of profit enemies":
        return "奥布山谷 · 利润神庙敌人"
    m_req_rel = re.match(
        r"^requiem\s+(i|ii|iii|iv|v|eterna|undefined)\s+relic(?:\s*\((intact|exceptional|flawless|radiant)\))?$",
        low_clean,
    )
    if m_req_rel:
        code_raw = m_req_rel.group(1).upper()
        ref_raw = (m_req_rel.group(2) or "").lower()
        ref_zh = {
            "intact": "（完整）",
            "exceptional": "（优良）",
            "flawless": "（无瑕）",
            "radiant": "（光辉）",
        }.get(ref_raw, "")
        base_zh = "安魂遗物" if code_raw == "UNDEFINED" else f"安魂 {code_raw} 遗物"
        return f"{base_zh}{ref_zh}"

    # Translate Planet/Node (Mode) pattern
    if "/" in loc:
        planet_part, rest = loc.split("/", 1)
        p_raw = planet_part.strip()
        planet_zh = _PLANET_ZH_LOWER.get(p_raw.lower()) or rev.get(p_raw.lower(), p_raw)
        # Check for `(Mode)`
        m_mode = re.search(r"\(([^)]+)\)", rest)
        node_en = rest.split("(", 1)[0].strip()
        sol_hit = sol_by_en.get(_norm_key(f"{p_raw}:{node_en}")) or sol_by_en.get(_norm_key(node_en))
        sol_zh = sol_hit[0] if (sol_hit and sol_hit[0]) else ""
        if sol_zh and _CJK_RE.search(sol_zh):
            node_zh = sol_zh
        else:
            node_zh = (
                {"antivirus bounty": "杀毒赏金"}.get(node_en.lower())
                or _CONCLAVE_MODE_ZH.get(node_en.lower())
                or _PLANET_ZH_LOWER.get(node_en.lower())
                or rev.get(node_en.lower())
                or sol_zh
                or node_en
            )
        mode_zh = ""
        if m_mode:
            mode_raw = m_mode.group(1).strip()
            mode_low = mode_raw.lower()
            m_iso = re.match(
                r"^Level\s+(\d+\s*-\s*\d+)\s+(Arcana\s+)?Isolation\s+Vault$",
                mode_raw,
                re.IGNORECASE,
            )
            if m_iso:
                iso_kind = "奥秘隔离库" if m_iso.group(2) else "隔离库"
                mode_zh = f"等级 {m_iso.group(1)} {iso_kind}"
            elif "bounty" in mode_low:
                mode_zh = "赏金"
            else:
                mode_zh = _MISSION_ZH_LOWER.get(mode_low) or rev.get(mode_low, mode_raw)
        if mode_zh and mode_zh != node_zh:
            return f"{planet_zh} · {node_zh} ({mode_zh}){rot_s}"
        return f"{planet_zh} · {node_zh}{rot_s}"

    # Fallback: try enemy/general dict translation
    translated = _translate_enemy_name(loc, rev)
    return f"{translated}{rot_s}"


def classify_mod_drop_location(
    raw_location: str,
    chance: Optional[float],
    sol_by_en: Optional[Dict[str, Tuple[str, str]]] = None,
    en_to_zh: Optional[Dict[str, str]] = None,
) -> ModDropSource:
    """Classify a single WFCD drop location into `shop` / `special` / `mission` / `enemy`."""
    loc = str(raw_location or "").strip()
    low = loc.lower()
    rot_m = _ROT_RE.search(loc)
    rot = rot_m.group(1).upper() if rot_m else ""
    sol_map = sol_by_en or {}
    rev_map = en_to_zh or {}

    # 1. Fixed Shop / Vendor
    shop_tokens = (
        "baro",
        "void trader",
        "cephalon simaris",
        "syndicate",
        "steel meridian",
        "arbiters of hexis",
        "cephalon suda",
        "perrin sequence",
        "red veil",
        "new loka",
        "conclave",
        "tenshin",
        "teshin",
        "ostron",
        "solaris",
        "vox solaris",
        "ventkids",
        "entrati",
        "necraloid",
        "holdfasts",
        "cavalero",
        "cavia",
        "bird 3",
        "the hex",
        "eleanor",
        "acrithis",
        "chipper",
        "kahl",
        "little duck",
        "quill",
        "nakak",
        "nightwave",
    )
    if any(tok in low for tok in shop_tokens):
        return ModDropSource(
            group="shop",
            location_en=loc,
            location_zh=_localize_node_string(loc, sol_map, rev_map),
            chance=chance,
            rotation=rot,
        )

    # 2. Special Mechanisms (Vaults / Nightmare / Spy / Lua Drift / Bounties / Arbitrations / Circuit)
    special_tokens = (
        "derelict vault",
        "orokin vault",
        "nightmare",
        "(spy)",
        "spy,",
        "bounty",
        "hall of ascension",
        "lua",
        "arbitration",
        "sanctuary onslaught",
        "duviri",
        "endless: tier",
        "endless: repeated",
        "granum void",
        "index",
        "rathuum",
        "eidolon",
        "profit-taker",
        "exploiter",
        "circuit",
        "sorties",
    )
    if any(tok in low for tok in special_tokens):
        return ModDropSource(
            group="special",
            location_en=loc,
            location_zh=_localize_node_string(loc, sol_map, rev_map),
            chance=chance,
            rotation=rot,
        )

    # 3. Star Chart Mission Rotation
    if "/" in loc or rot or any(
        m.lower() in low
        for m in (
            "survival",
            "defense",
            "interception",
            "excavation",
            "excavate",
            "disruption",
            "sabotage",
            "rescue",
            "capture",
            "exterminate",
            "assassinate",
            "salvage",
            "alchemy",
            "cascade",
            "flood",
        )
    ):
        return ModDropSource(
            group="mission",
            location_en=loc,
            location_zh=_localize_node_string(loc, sol_map, rev_map),
            chance=chance,
            rotation=rot,
        )

    # 4. Enemy Drop
    return ModDropSource(
        group="enemy",
        location_en=loc,
        location_zh=_translate_enemy_name(loc, rev_map),
        chance=chance,
        rotation="",
    )


# ---------------------------------------------------------------------------
# Local Dictionary Loaders
# ---------------------------------------------------------------------------

def _load_wm_mod_index() -> Tuple[
    Dict[str, Tuple[str, str, str]],
    Dict[str, Tuple[str, str, str]],
    List[Tuple[str, str, str, str]],
]:
    """Load `(by_norm_en, by_slug, wm_mod_rows)` from `data/wm_items_dict.json`.

    `wm_mod_rows` contains `(slug, en_name, zh_name, thumb)` for every item tagged as `mod`
    (excluding veiled Rivens) so brand-new Mods (e.g. Tau Mods) are always searchable even
    before upstream drop tables catch up.
    """
    by_en: Dict[str, Tuple[str, str, str]] = {}
    by_slug: Dict[str, Tuple[str, str, str]] = {}
    mod_rows: List[Tuple[str, str, str, str]] = []
    path = _resolve_static_file("wm_items_dict.json")
    if path is None:
        return by_en, by_slug, mod_rows
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        rows = raw.get("items", raw) if isinstance(raw, dict) else raw
        if isinstance(rows, list):
            for r in rows:
                if isinstance(r, list) and len(r) >= 4:
                    slug = str(r[1] or "").strip().lower()
                    en = str(r[2] or "").strip()
                    zh = str(r[3] or "").strip()
                    thumb = str(r[5] or "").strip() if len(r) > 5 else ""
                    cat = str(r[6] or "").strip().lower() if len(r) > 6 else ""
                    if slug and en:
                        val = (slug, zh, thumb)
                        by_en[_norm_key(en)] = val
                        by_slug[slug] = val
                        if cat == "mod" and "riven" not in slug and "veiled" not in slug:
                            mod_rows.append((slug, en, zh, thumb))
    except Exception:
        pass
    return by_en, by_slug, mod_rows


def _load_baro_mod_keys() -> Tuple[Set[str], Dict[str, str]]:
    """Return `(norm_en_set, norm_en_to_zh)` from `data/baro_catalog.json`."""
    keys: Set[str] = set()
    zh_map: Dict[str, str] = {}
    path = _resolve_static_file("baro_catalog.json")
    if path is None:
        return keys, zh_map
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        zh_ov = raw.get("zh_overrides") if isinstance(raw, dict) else {}
        if isinstance(zh_ov, dict):
            for en_k, zh_v in zh_ov.items():
                nk = _norm_key(en_k)
                if nk:
                    keys.add(nk)
                    if zh_v:
                        zh_map[nk] = str(zh_v)
    except Exception:
        pass
    return keys, zh_map


def _load_sol_nodes_en_map() -> Dict[str, Tuple[str, str]]:
    out: Dict[str, Tuple[str, str]] = {}
    path = _resolve_static_file("sol_nodes.json")
    if path is None:
        return out
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            for vals in raw.values():
                if isinstance(vals, list) and len(vals) >= 3:
                    # sol_nodes.json format: [name_en, name_zh, planet_en, ...]
                    n_en, n_zh, p_en = str(vals[0] or ""), str(vals[1] or ""), str(vals[2] or "")
                    if n_en and p_en:
                        pair = (n_zh or n_en, _PLANET_ZH.get(p_en, p_en))
                        out[_norm_key(f"{p_en}:{n_en}")] = pair
                        if n_zh and _CJK_RE.search(n_zh):
                            out.setdefault(_norm_key(n_en), pair)
    except Exception:
        pass
    return out


# ---------------------------------------------------------------------------
# browse.wf Official Public Export Helpers & Wiki On-Demand Summary
# ---------------------------------------------------------------------------

def _strip_store_prefix(unique_name: str) -> str:
    s = str(unique_name or "").strip()
    if "/StoreItems/" in s:
        return s.replace("/StoreItems/", "/", 1)
    return s


def _resolve_export_label(raw_key: str, lang_dict: Dict[str, str]) -> str:
    s = str(raw_key or "").strip()
    if not s:
        return ""
    if s in lang_dict:
        return str(lang_dict[s] or "").strip()
    if s.startswith("/"):
        return ""
    return s


_EXCLUDED_MOD_TYPE_EXACT: Set[str] = {
    "focus way",
    "focus",
    "focus_way",
    "arcane",
    "arcanes",
    "arcane enhancement",
    "transmutation",
    "transmutation mod",
    "transmute core",
    "intrinsic",
    "intrinsics",
    "railjack intrinsic",
    "duviri intrinsic",
    "mod set mod",
    "ability",
    "skill",
    "decree",
    "helminth",
    "emblem",
    "sigil",
    "skin",
    "skins",
}

_EXCLUDED_MOD_TYPE_SUBSTRINGS: Tuple[str, ...] = (
    "focus",
    "arcane",
    "intrinsic",
    "transmut",
)

_EXCLUDED_MOD_UID_TOKENS: Tuple[str, ...] = (
    "/lotus/upgrades/focus/",
    "/focus/",
    "/intrinsics/",
    "/intrinsic/",
    "/transmutation",
    "transmutecore",
    "/decrees/",
    "/abilities/",
    "riven",
    "randomized",
    "flawed",
    "fusioncore",
    "cosmeticenhancer",
    "arcane",
    "/beginner/",
    "modfuser",
)


_EXCLUDED_MOD_NAMES_LOWER: Set[str] = {
    "arbiters of hexis augment mod",
    "cephalon suda augment mod",
    "new loka augment mod",
    "red veil augment mod",
    "steel meridian augment mod",
    "the perrin sequence augment mod",
    "grendel chassis locator",
    "grendel neuroptics locator",
    "grendel systems locator",
    "sampleantiqueupgrade",
    "unfused artifact",
    "equilibrium (steam pinnacle pack)",
    # Unreleased / datamined / ChinaFrame-only Primed Mods (never released on global build)
    "primed blunderbuss",
    "primed charged chamber",
    "primed electrified barrel",
    "primed fast deflection",
    "primed streamline",
    # Unreleased / deprecated legacy test Mods present in ExportUpgrades without live acquisition
    "air martial",
    "augmented sonar",
    "cannonade",
    "fizzbang flourish",
    "harrowed hook",
    "necramech stamina",
    "resilient focus",
    "soaring truth",
}


def _is_excluded_mod_name(name_en: str) -> bool:
    return (name_en or "").strip().lower() in _EXCLUDED_MOD_NAMES_LOWER


def _is_excluded_mod_type(mod_type: str, category: str = "") -> bool:
    """Return True if `mod_type` or `category` denotes a non-Mod upgrade (Focus Way, Arcane, Intrinsic, etc.)."""
    for raw in (mod_type, category):
        low = str(raw or "").strip().lower()
        if not low:
            continue
        if low in _EXCLUDED_MOD_TYPE_EXACT:
            return True
        if any(tok in low for tok in _EXCLUDED_MOD_TYPE_SUBSTRINGS):
            return True
    return False


def _is_excluded_mod_uid(uid: str) -> bool:
    low_uid = str(uid or "").strip().lower()
    if not low_uid:
        return False
    return any(tok in low_uid for tok in _EXCLUDED_MOD_UID_TOKENS)


def _is_valid_export_mod(uid: str, meta: Dict[str, Any], name_en: str) -> bool:
    if not name_en:
        return False
    if _is_excluded_mod_uid(uid):
        return False
    mod_type = str(meta.get("type") or "").strip()
    category = str(meta.get("category") or "").strip()
    if _is_excluded_mod_type(mod_type, category):
        return False
    has_mod_attrs = any(
        meta.get(k) not in (None, "", [], {})
        for k in ("polarity", "type", "baseDrain", "fusionLimit", "compatName", "levelStats")
    )
    if not has_mod_attrs:
        return False
    low_en = name_en.lower()
    if low_en.startswith("flawed ") or "riven mod" in low_en or "transmute core" in low_en:
        return False
    return True


def _is_valid_wfcd_mod(m: Dict[str, Any]) -> bool:
    name_en = str(m.get("name") or "").strip()
    if not name_en:
        return False
    uid = str(m.get("uniqueName") or "").strip()
    if _is_excluded_mod_uid(uid):
        return False
    mod_type = str(m.get("type") or "").strip()
    category = str(m.get("category") or "").strip()
    if _is_excluded_mod_type(mod_type, category):
        return False
    has_mod_attrs = any(
        m.get(k) not in (None, "", [], {})
        for k in ("polarity", "type", "baseDrain", "fusionLimit", "compatName", "levelStats", "drops")
    )
    if not has_mod_attrs:
        return False
    low_en = name_en.lower()
    if low_en.startswith("flawed ") or "riven mod" in low_en or "transmute core" in low_en:
        return False
    return True


def _extract_browse_wf_catalog(
    *,
    browse_upgrades: Optional[Dict[str, Any]] = None,
    browse_rewards: Optional[Dict[str, Any]] = None,
    browse_regions: Optional[Dict[str, Any]] = None,
    browse_syndicates: Optional[Dict[str, Any]] = None,
    browse_dict_en: Optional[Dict[str, str]] = None,
    browse_dict_zh: Optional[Dict[str, str]] = None,
    sol_by_en: Optional[Dict[str, Tuple[str, str]]] = None,
) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, List[ModDropSource]]]:
    """Parse DE official `browse.wf` exports into `(mods_by_nk, sources_by_nk)`."""
    dict_en = browse_dict_en or {}
    dict_zh = browse_dict_zh or {}
    sol_map = sol_by_en or {}

    mods_by_nk: Dict[str, Dict[str, Any]] = {}
    uid_to_nk: Dict[str, str] = {}
    sources_by_nk: Dict[str, List[ModDropSource]] = {}

    if not isinstance(browse_upgrades, dict) or not browse_upgrades:
        return mods_by_nk, sources_by_nk

    for uid, meta in browse_upgrades.items():
        if not isinstance(meta, dict):
            continue
        name_key = str(meta.get("name") or "").strip()
        name_en = _resolve_export_label(name_key, dict_en)
        if not _is_valid_export_mod(uid, meta, name_en):
            continue
        nk = _norm_key(name_en)
        if not nk:
            continue
        name_zh = _resolve_export_label(name_key, dict_zh)
        uid_to_nk[uid] = nk
        if nk not in mods_by_nk:
            mods_by_nk[nk] = {
                "name_en": name_en,
                "name_zh": name_zh,
                "type": str(meta.get("type") or "Mod").strip() or "Mod",
                "polarity": str(meta.get("polarity") or "").strip(),
                "rarity": str(meta.get("rarity") or "Common").strip().title(),
            }
        elif not mods_by_nk[nk]["name_zh"] and name_zh:
            mods_by_nk[nk]["name_zh"] = name_zh

    # 1. Syndicate / Vendor offerings (`ExportSyndicates.json`)
    if isinstance(browse_syndicates, dict):
        for syn_key, syn_obj in browse_syndicates.items():
            if not isinstance(syn_obj, dict) or "RadioLegion" in str(syn_key):
                continue
            favours = syn_obj.get("favours") or []
            if not isinstance(favours, list) or not favours:
                continue
            syn_name_key = str(syn_obj.get("name") or "").strip()
            syn_en = _resolve_export_label(syn_name_key, dict_en) or str(syn_key)
            syn_zh = _SYNDICATE_ZH.get(syn_en.lower()) or _resolve_export_label(syn_name_key, dict_zh) or syn_en
            for fav in favours:
                if not isinstance(fav, dict):
                    continue
                store_item = _strip_store_prefix(str(fav.get("storeItem") or ""))
                nk = uid_to_nk.get(store_item)
                if not nk:
                    continue
                standing = int(fav.get("standingCost") or 0)
                credits = int(fav.get("creditsCost") or 0)
                if standing > 0:
                    loc_zh = f"{syn_zh}声望商店（{standing:,} 声望）"
                    loc_en = f"{syn_en} Syndicate ({standing:,} Standing)"
                elif credits > 0:
                    loc_zh = f"{syn_zh}商店（{credits:,} 星币）"
                    loc_en = f"{syn_en} Shop ({credits:,} Credits)"
                else:
                    loc_zh = f"{syn_zh}声望商店"
                    loc_en = f"{syn_en} Syndicate"
                sources_by_nk.setdefault(nk, []).append(
                    ModDropSource(
                        group="shop",
                        location_en=loc_en,
                        location_zh=loc_zh,
                        chance=100.0,
                    )
                )

    # 2. Region reward manifests (`ExportRegions.json` + `ExportRewards.json`)
    manifest_to_nodes: Dict[str, List[Tuple[str, str]]] = {}
    if isinstance(browse_regions, dict):
        for _node_id, reg in browse_regions.items():
            if not isinstance(reg, dict):
                continue
            manifests = reg.get("rewardManifests") or []
            if not isinstance(manifests, list) or not manifests:
                continue
            node_en = _resolve_export_label(str(reg.get("name") or ""), dict_en)
            node_zh = _resolve_export_label(str(reg.get("name") or ""), dict_zh) or node_en
            sys_en = _resolve_export_label(str(reg.get("systemName") or ""), dict_en)
            sys_zh = _resolve_export_label(str(reg.get("systemName") or ""), dict_zh) or _PLANET_ZH.get(sys_en, sys_en)
            mt_raw = str(reg.get("missionType") or "").replace("MT_", "").replace("_", " ").strip().title()
            mt_zh = _MISSION_ZH_LOWER.get(mt_raw.lower(), mt_raw)
            if not node_en:
                continue
            loc_en = f"{sys_en}/{node_en} ({mt_raw})" if sys_en and mt_raw else f"{sys_en}/{node_en}".strip("/")
            loc_zh = f"{sys_zh} · {node_zh} ({mt_zh})" if sys_zh and mt_zh else f"{sys_zh} · {node_zh}".strip(" ·")
            for mf in manifests:
                if isinstance(mf, str) and mf:
                    manifest_to_nodes.setdefault(mf, []).append((loc_en, loc_zh))

    rot_names = ("A", "B", "C")
    if isinstance(browse_rewards, dict):
        for mf_key, tiers in browse_rewards.items():
            if not isinstance(tiers, list):
                continue
            nodes = manifest_to_nodes.get(mf_key) or []
            multi_rot = len(tiers) > 1
            for tier_idx, entries in enumerate(tiers):
                if not isinstance(entries, list):
                    continue
                rot = rot_names[tier_idx] if (multi_rot and tier_idx < len(rot_names)) else ""
                for ent in entries:
                    if not isinstance(ent, dict):
                        continue
                    item_uid = _strip_store_prefix(str(ent.get("type") or ""))
                    nk = uid_to_nk.get(item_uid)
                    if not nk:
                        continue
                    prob = ent.get("probability")
                    ch_val = round(float(prob) * 100.0, 2) if isinstance(prob, (int, float)) else None
                    if nodes:
                        for loc_en, loc_zh in nodes[:3]:
                            full_en = f"{loc_en}, Rotation {rot}" if rot else loc_en
                            src = classify_mod_drop_location(full_en, ch_val, sol_map)
                            src.location_zh = f"{loc_zh} · {rot} 轮" if rot else loc_zh
                            sources_by_nk.setdefault(nk, []).append(src)
                    else:
                        mf_short = str(mf_key).rsplit("/", 1)[-1]
                        low_mf = mf_key.lower()
                        if any(tok in low_mf for tok in ("tau", "perita", "bounty", "sanctum", "1999", "zariman", "duviri", "hex", "cavia")):
                            full_en = f"{mf_short}, Rotation {rot}" if rot else mf_short
                            src = classify_mod_drop_location(full_en, ch_val, sol_map)
                            if "tau" in low_mf or "perita" in low_mf:
                                src.group = "mission"
                                src.location_zh = f"Tau · 佩里塔任务 ({mf_short})" + (f" · {rot} 轮" if rot else "")
                            sources_by_nk.setdefault(nk, []).append(src)

    return mods_by_nk, sources_by_nk


def fetch_mod_wiki_summary(
    wiki_title: str,
    *,
    timeout: int = 6,
    fetcher: Optional[Callable[[str, int], Any]] = None,
) -> Optional[str]:
    """Fetch a concise plain-text intro extract from `wiki.warframe.com/api.php` on demand."""
    title = str(wiki_title or "").strip()
    if not title:
        return None
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "prop": "extracts",
            "exintro": "1",
            "explaintext": "1",
            "redirects": "1",
            "titles": title,
            "format": "json",
        }
    )
    url = f"{WIKI_API_URL}?{params}"
    get_fn = fetcher or _http_get_json
    try:
        payload = get_fn(url, timeout)
        pages = (payload.get("query") or {}).get("pages") if isinstance(payload, dict) else None
        if not isinstance(pages, dict):
            return None
        for pid, pdata in pages.items():
            if str(pid) == "-1" or not isinstance(pdata, dict):
                continue
            extract = str(pdata.get("extract") or "").strip()
            if extract:
                # Keep first 2 concise sentences / <= 260 chars
                extract = re.sub(r"\s+", " ", extract).strip()
                if len(extract) > 260:
                    extract = extract[:257].rstrip() + "..."
                return extract
    except Exception:
        return None
    return None


# ---------------------------------------------------------------------------
# Builder & Repository Singleton
# ---------------------------------------------------------------------------

# Curated Tau node + enemy drop guidance (name_en.lower() -> [(location_zh, location_en, chance), ...])
_TAU_CURATED_MOD_DROPS: Dict[str, List[Tuple[str, str, Optional[float]]]] = {
    # 蛛行使 -> 长者绣园
    "sensate barrel": [("Tau · 长者绣园（蛛行使 · 银 / 空战曲翼 Tau）", "Tau - Elder's Garden (Raknolyst)", 0.13)],
    "sensate shot": [("Tau · 长者绣园（蛛行使 · 银 / 手枪 Tau）", "Tau - Elder's Garden (Raknolyst)", 0.13)],
    "death sender": [("Tau · 长者绣园（蛛行使 · 金 / 霰弹枪 怜悯之击弱点）", "Tau - Elder's Garden (Raknolyst)", 0.02)],
    "crack shot": [("Tau · 长者绣园（蛛行使 · 金 / 手枪 冰+弱点）", "Tau - Elder's Garden (Raknolyst)", 0.02)],
    # 线轴使 -> 休息室
    "sensate strike": [("Tau · 休息室（线轴使 · 银 / 近战 Tau）", "Tau - Parlor (Clotholyst)", 0.13)],
    "sensate rounds": [("Tau · 休息室（线轴使 · 银 / 步枪 Tau）", "Tau - Parlor (Clotholyst)", 0.13)],
    "exploitation": [("Tau · 休息室（线轴使 · 金 / 步枪 怜悯之击弱点）", "Tau - Parlor (Clotholyst)", 0.02)],
    "final mercy": [("Tau · 休息室（线轴使 · 金 / 手枪 怜悯之击弱点）", "Tau - Parlor (Clotholyst)", 0.02)],
    "focus fire": [("Tau · 休息室（线轴使 · 金 / 步枪 电+弱点）", "Tau - Parlor (Clotholyst)", 0.02)],
    # 搬投使 -> 万生巢
    "sensate edge": [("Tau · 万生巢（搬投使 · 银 / 空战近战 Tau）", "Tau - Brood Nest (Stevidact)", 0.13)],
    "sensate shell": [("Tau · 万生巢（搬投使 · 银 / 霰弹 Tau）", "Tau - Brood Nest (Stevidact)", 0.13)],
    "point attraction": [("Tau · 万生巢（搬投使 · 金 / 霰弹枪）", "Tau - Brood Nest (Stevidact)", 0.02)],
    "overkill": [("Tau · 万生巢（搬投使 · 金 / 霰弹枪 毒+弱点）", "Tau - Brood Nest (Stevidact)", 0.02)],
    # 三节点通用金卡：感知之爪（同伴爪子 Tau）
    "sensate claws": [
        ("Tau · 长者绣园（蛛行使 · 金 / 同伴爪子 Tau）", "Tau - Elder's Garden (Raknolyst)", 0.02),
        ("Tau · 休息室（线轴使 · 金 / 同伴爪子 Tau）", "Tau - Parlor (Clotholyst)", 0.02),
        ("Tau · 万生巢（搬投使 · 金 / 同伴爪子 Tau）", "Tau - Brood Nest (Stevidact)", 0.02),
    ],
}

# Curated Wiki-verified fallback sources for Mods whose upstream drop tables are empty
# (Lua Drift trials, Thermia Amalgam milestones, Companion precept/conservation mods,
# Nightwave exclusive weapon augments, Railjack battle mods, Syndicate/Quest mods).
# Format: name_en.lower() -> (group, loc_zh, loc_en, chance)
_CURATED_MOD_FALLBACKS: Dict[str, Tuple[str, str, str, Optional[float]]] = {
    "oull": ("special", "击败赤毒玄骸 / 帕尔沃斯的姐妹（25% 概率掉落）", "Kuva Lich / Sister of Parvos Vanquish (25%)", 25.0),
    "split flights": ("shop", "虚空商人 Baro Ki'Teer 周期轮换售卖", "Baro Ki'Teer (Void Trader Rotation)", 100.0),
    "amanata pressure": ("shop", "地球希图斯 · 祭坛防御 (Koumei) 商店兑换", "Earth · Cetus · Shrine Defense (Koumei Vendor)", 100.0),
    "higasa serration": ("shop", "地球希图斯 · 祭坛防御 (Koumei) 商店兑换", "Earth · Cetus · Shrine Defense (Koumei Vendor)", 100.0),
    "mountain's edge": ("special", "双衍王境 · 制作「日&月」自动附赠 / 言录使", "Duviri · Sun & Moon Craft / Acrithis", 100.0),
    "repair kit": ("special", "木星 · 毒气城隐藏实验室 / 合体体掉落", "Jupiter · Gas City Secret Labs / Amalgams", None),
    "necramech stamina": ("shop", "火卫二 · 殁世械灵声望商店（10,000 声望）", "Deimos · Necraloid Syndicate (10,000 Standing)", 100.0),
    "magnetic might": ("special", "1999 · 霍瓦尼亚赏金 / 1999 敌方单位掉落", "1999 · Höllvania Bounties / Enemies", None),
    "energizing shot": ("shop", "仲裁商店（中继站均衡仲裁者 · 生息精华兑换）", "Arbitrations Honors (Vitus Essence)", 100.0),
}
for _m in ("agility drift", "coaction drift", "cunning drift", "endurance drift", "power drift", "speed drift", "stealth drift"):
    _CURATED_MOD_FALLBACKS[_m] = ("special", "月球 · 晋升大厅挑战密室（100% 必掉）", "Lua · Halls of Ascension Challenge Room (100%)", 100.0)
for _m in ("amalgam barrel diffusion", "amalgam organ shatter", "amalgam serration", "amalgam shotgun barrage"):
    _CURATED_MOD_FALLBACKS[_m] = ("special", "金星奥布山谷 · 热美亚裂缝活动（25/50/75/100 积分奖励）", "Orb Vallis · Thermia Fractures Event Milestone", 100.0)
for _m in ("madurai transmute core", "naramon transmute core", "vazarin transmute core"):
    _CURATED_MOD_FALLBACKS[_m] = ("shop", "中枢西玛里斯声望商店（5,000 声望）", "Cephalon Simaris Offerings (5,000 Standing)", 100.0)
for _m in (
    "assassin posture", "balanced posture", "elusive posture", "frenzied posture", "persistent posture", "protector posture",
    "brute conditioning", "disabling conditioning", "precision conditioning",
    "burning claws", "chilling claws", "sepsis claws", "shocking claws",
    "loyal retriever", "prosperous retriever", "resourceful retriever",
    "cull the weak", "magnetic strike", "immunity resistance",
):
    _CURATED_MOD_FALLBACKS[_m] = ("shop", "开放世界保育商人（希图斯驯兽师 / 福尔图纳商人 / 火卫二儿子）标签兑换", "Conservation Vendors (Master Teasonai / The Business / Son)", 100.0)
for _m in (
    "aerial prospectus", "focused prospectus", "synergized prospectus",
    "diversified denial", "evasive denial", "reflex denial",
    "equilibrium audit", "null audit", "repo audit",
):
    _CURATED_MOD_FALLBACKS[_m] = ("special", "击败帕尔沃斯的姐妹获得机械狗时随组件自动附赠", "Sister of Parvos Hound Acquisition (Included Precept)", 100.0)
for _m in (
    "anti-grav grenade", "blast shield", "hard engage", "security override",
    "shockwave actuators", "stasis field", "tractor beam", "whiplash mine",
):
    _CURATED_MOD_FALLBACKS[_m] = ("shop", "金星福尔图纳 · Legs 组装对应型号恐鸟自动附赠", "Fortuna · Legs MOA Assembly (Included Precept)", 100.0)
for _m in (
    "acidic spittle", "anabolic pollination", "crescent charge", "crescent devolution",
    "endoparasitic vector", "iatric mycelium", "infectious bite", "panzer devolution",
    "paralytic spores", "sly devolution", "survival instinct", "viral quills",
):
    _CURATED_MOD_FALLBACKS[_m] = ("shop", "火卫二 · 儿子复活对应狐帕菲拉 / 扑猎达赛自动附赠", "Deimos · Son Vulpaphyla / Predasite Revivification", 100.0)
for _m in (
    "arc coil", "auto omni", "calculated shot", "cordon", "electro pulse", "investigator",
    "molecular conversion", "scan aquatic lifeforms", "scan matter", "targeting receptor", "vacuum",
):
    _CURATED_MOD_FALLBACKS[_m] = ("special", "制造 / 领取对应守护时自动附赠", "Sentinel Blueprint Craft (Included Precept)", 100.0)
for _m in (
    "bell ringer", "bloodthirst", "draining bite", "helminth ferocity",
    "neutralize", "proboscis", "retrieve", "trample", "transfusion",
):
    _CURATED_MOD_FALLBACKS[_m] = ("special", "孵化对应品种库狛 / 库娃 / 海尔敏斯冲锋者自动附赠", "Companion Incubation (Kubrow / Kavat / Helminth Charger)", 100.0)
for _m in (
    "biotic rounds", "burning hate", "bursting mass", "clip delegation", "combat reload",
    "critical mutation", "critical precision", "deadly maneuvers", "dizzying rounds",
    "dreadful killshot", "efficient beams", "eximus advantage", "exposing harpoon",
    "leaded gas", "metamorphic magazine", "meticulous aim", "napalm grenades",
    "necrophagic vigor", "overpressured rounds", "pain points", "photon overcharge",
    "range advantage", "sentient barrage", "sentient surge", "spontaneous singularity",
    "unseen dread", "vile discharge", "volatile variant", "wild frenzy", "dreamer's bond",
):
    _CURATED_MOD_FALLBACKS[_m] = ("shop", "午夜电波 · 等级奖励 / 贡品商店轮换兑换", "Nightwave Rewards / Cred Offerings Rotation", 100.0)
for _m in (
    "blackout pulse", "countermeasures", "munitions vortex", "particle ram",
    "phoenix blaze", "seeker volley", "shatter burst", "tether", "void hole",
):
    _CURATED_MOD_FALLBACKS[_m] = ("mission", "九重天比邻星任务 / 敌方战机与精英舰艇掉落", "Railjack Proxima Missions / Enemy Fighters", None)
for _m in (
    "afterburner", "cold snap", "energy field", "blazing glory", "brood's oversurge",
    "cold front", "gaseous quake", "gastroparesis", "infernum", "redline barrage",
    "undying rampage", "augmented sonar",
):
    _CURATED_MOD_FALLBACKS[_m] = ("shop", "六大集团声望商店（25,000 声望兑换）", "Syndicate Offerings (25,000 Standing)", 100.0)
for _m in (
    "mark of the beast", "combo fury", "combo killer", "counterbalance",
    "precision strike", "sentient incision", "truth's flame", "velox conclusion",
    "prototype shock coils", "air martial", "fizzbang flourish", "harrowed hook",
    "mentor's legacy", "resilient focus", "soaring truth",
):
    _CURATED_MOD_FALLBACKS[_m] = ("special", "特殊活动 / 集团或任务奖励获取（可点击直达 Wiki 查看）", "Special Event / Syndicate / Mission Reward (see Wiki)", None)

_CURATED_MOD_ZH_OVERRIDES: Dict[str, str] = {
    "kinbound hornet strike": "胞绊 黄蜂螫刺",
    "kinbound gunslinger": "胞绊 神枪手",
}
for _km in ("kinbound hornet strike", "kinbound gunslinger"):
    _CURATED_MOD_FALLBACKS[_km] = (
        "special",
        "完成系列任务《碧玉之影：星宿》收件箱奖励（暗影极性 · 丢失可在中枢西玛里斯声望商店兑换）",
        "Quest: Jade Shadows: Constellations inbox reward (Umbra Polarity / Cephalon Simaris replacement)",
        100.0,
    )

_GENERIC_MOD_FALLBACK_ZH = "特殊活动 / 集团或任务奖励获取（可点击直达 Wiki 查看）"


def _apply_curated_mod_fallback(rec: ModRecord) -> bool:
    """Idempotently fill Wiki-verified CN name & fallback source for Mods with missing upstream localization/drops."""
    low_en = (rec.name_en or "").strip().lower()
    changed = False
    zh_ov = _CURATED_MOD_ZH_OVERRIDES.get(low_en)
    if zh_ov and (not rec.name_zh or rec.name_zh.strip().lower() == low_en):
        rec.name_zh = zh_ov
        changed = True
    entry = _CURATED_MOD_FALLBACKS.get(low_en)
    if not entry:
        return changed
    grp, loc_zh, loc_en, ch_val = entry
    if not rec.sources:
        rec.sources.append(ModDropSource(group=grp, location_en=loc_en, location_zh=loc_zh, chance=ch_val))
        return True
    # Upgrade stale generic placeholder when a specific curated acquisition entry is now available
    if loc_zh != _GENERIC_MOD_FALLBACK_ZH and len(rec.sources) == 1 and rec.sources[0].location_zh == _GENERIC_MOD_FALLBACK_ZH:
        rec.sources[0] = ModDropSource(group=grp, location_en=loc_en, location_zh=loc_zh, chance=ch_val)
        return True
    return changed


def _inject_known_fixed_shops(name_en: str, nk: str, baro_keys: Set[str], sources: List[ModDropSource], seen_locs: Set[str]) -> bool:
    """Attach known fixed vendor sources (Baro, Arbitration Honors, Nightwave Cred Offerings) & curated Tau nodes."""
    low_en = name_en.lower()
    is_baro = (nk in baro_keys) or low_en.startswith("primed ")
    if is_baro and "baro" not in seen_locs:
        sources.append(
            ModDropSource(
                group="shop",
                location_en="Baro Ki'Teer (Void Trader)",
                location_zh="虚空商人 Baro Ki'Teer",
                chance=100.0,
            )
        )
        seen_locs.add("baro")

    if low_en in _ARBITRATION_SHOP_MODS and "arbitration_shop" not in seen_locs:
        sources.append(
            ModDropSource(
                group="shop",
                location_en="Arbitrations Honors (20 Vitus Essence)",
                location_zh="仲裁商店（20 生息精华兑换 · 中继站仲裁者）",
                chance=100.0,
            )
        )
        seen_locs.add("arbitration_shop")

    nw_cost = _NIGHTWAVE_CRED_SHOP_MODS.get(low_en)
    if nw_cost is not None and "nightwave_cred_shop" not in seen_locs:
        sources.append(
            ModDropSource(
                group="shop",
                location_en=f"Nightwave Cred Offerings ({nw_cost} Creds)",
                location_zh=f"午夜电波 · 贡品商店兑换（{nw_cost} 午夜电波代币）",
                chance=100.0,
            )
        )
        seen_locs.add("nightwave_cred_shop")

    tau_entries = _TAU_CURATED_MOD_DROPS.get(low_en)
    if tau_entries:
        for loc_zh, loc_en, ch_val in tau_entries:
            loc_key = _norm_key(loc_en)
            if loc_key not in seen_locs:
                sources.append(
                    ModDropSource(
                        group="special",
                        location_en=loc_en,
                        location_zh=loc_zh,
                        chance=ch_val,
                    )
                )
                seen_locs.add(loc_key)

    return is_baro


def build_mod_catalog_from_sources(
    *,
    wfcd_mods: Sequence[Dict[str, Any]] = (),
    wfcd_mod_locations: Optional[Sequence[Dict[str, Any]]] = None,
    browse_upgrades: Optional[Dict[str, Any]] = None,
    browse_rewards: Optional[Dict[str, Any]] = None,
    browse_regions: Optional[Dict[str, Any]] = None,
    browse_syndicates: Optional[Dict[str, Any]] = None,
    browse_enemies: Optional[Dict[str, Any]] = None,
    browse_dict_en: Optional[Dict[str, str]] = None,
    browse_dict_zh: Optional[Dict[str, str]] = None,
    en_to_zh: Optional[Dict[str, str]] = None,
    include_wm_fallback: bool = True,
) -> List[ModRecord]:
    """Assemble full `List[ModRecord]` merging `browse.wf` official export + WFCD + WM local dict."""
    wm_by_en, _wm_by_slug, wm_mod_rows = _load_wm_mod_index()
    baro_keys, baro_zh = _load_baro_mod_keys()
    sol_by_en = _load_sol_nodes_en_map()

    rev_en_to_zh = build_en_to_zh_reverse_dict(
        browse_dict_en,
        browse_dict_zh,
        export_enemies=browse_enemies,
        export_regions=browse_regions,
        export_syndicates=browse_syndicates,
    )
    if en_to_zh:
        for ek, zv in en_to_zh.items():
            if ek and zv:
                rev_en_to_zh[str(ek).strip().lower()] = str(zv).strip()

    browse_mods, browse_sources = _extract_browse_wf_catalog(
        browse_upgrades=browse_upgrades,
        browse_rewards=browse_rewards,
        browse_regions=browse_regions,
        browse_syndicates=browse_syndicates,
        browse_dict_en=browse_dict_en,
        browse_dict_zh=browse_dict_zh,
        sol_by_en=sol_by_en,
    )

    # Index extra enemy drops from WFCD modLocations.json
    extra_enemies: Dict[str, List[Tuple[str, float]]] = {}
    for entry in wfcd_mod_locations or []:
        if not isinstance(entry, dict):
            continue
        mname = str(entry.get("modName") or "").strip()
        if not mname:
            continue
        nk = _norm_key(mname)
        for en_obj in entry.get("enemies") or []:
            if not isinstance(en_obj, dict):
                continue
            ename = str(en_obj.get("enemyName") or "").strip()
            ch = float(en_obj.get("chance") or 0.0)
            if ename:
                extra_enemies.setdefault(nk, []).append((ename, ch))

    # Index WFCD mods by normalized English name so browse.wf & WFCD merge cleanly
    wfcd_by_nk: Dict[str, Dict[str, Any]] = {}
    for m in wfcd_mods or ():
        if not isinstance(m, dict) or not _is_valid_wfcd_mod(m):
            continue
        name_en = str(m.get("name") or "").strip()
        nk = _norm_key(name_en)
        if nk and nk not in wfcd_by_nk:
            wfcd_by_nk[nk] = m

    ordered_nks: List[str] = []
    seen_nk: Set[str] = set()
    for nk in list(browse_mods.keys()) + list(wfcd_by_nk.keys()):
        if nk not in seen_nk:
            seen_nk.add(nk)
            ordered_nks.append(nk)

    records: List[ModRecord] = []

    for nk in ordered_nks:
        bm = browse_mods.get(nk)
        wm_m = wfcd_by_nk.get(nk)
        name_en = str((bm or {}).get("name_en") or (wm_m or {}).get("name") or "").strip()
        if not name_en:
            continue

        wm_hit = wm_by_en.get(nk)
        wm_slug = wm_hit[0] if wm_hit else ""
        name_zh = (
            (wm_hit[1] if wm_hit and wm_hit[1] else "")
            or str((bm or {}).get("name_zh") or "")
            or baro_zh.get(nk, "")
            or name_en
        )
        thumb = wm_hit[2] if wm_hit else ""
        slug = wm_slug or re.sub(r"[^a-z0-9]+", "_", name_en.lower()).strip("_")

        mod_type = str((wm_m or {}).get("type") or (bm or {}).get("type") or "Mod").strip()
        polarity = str((wm_m or {}).get("polarity") or (bm or {}).get("polarity") or "").strip()
        en_low = name_en.strip().lower()
        if en_low in _RAILJACK_BATTLE_MODS:
            if not mod_type or mod_type.lower() == "mod":
                mod_type = "Railjack Battle Mod"
            if not polarity:
                polarity = "Universal"
        elif "transmute core" in en_low and (not mod_type or mod_type.lower() == "mod"):
            mod_type = "Transmute Core"
        rarity = str((wm_m or {}).get("rarity") or (bm or {}).get("rarity") or "Common").strip()
        tradable = bool((wm_m or {}).get("tradable", bool(wm_slug)))
        wiki_title = name_en
        wiki_url = f"https://wiki.warframe.com/w/{urllib.parse.quote(name_en.replace(' ', '_'))}"

        sources: List[ModDropSource] = []
        seen_locs: Set[str] = set()

        # 1. Fixed known vendors (Baro, Arbitration Honors, Nightwave Cred Offerings)
        is_baro = _inject_known_fixed_shops(name_en, nk, baro_keys, sources, seen_locs)

        # 2. DE official `browse.wf` syndicate & mission sources
        for b_src in browse_sources.get(nk) or []:
            lk = _norm_key(b_src.location_en or b_src.location_zh)
            if lk and lk not in seen_locs:
                seen_locs.add(lk)
                sources.append(b_src)

        # 3. WFCD `drops` array (Vaults / Nightmare / Bounties / Spy / Enemies)
        for d in (wm_m or {}).get("drops") or []:
            if not isinstance(d, dict):
                continue
            loc_raw = str(d.get("location") or "").strip()
            if not loc_raw:
                continue
            lk = _norm_key(loc_raw)
            if lk in seen_locs:
                continue
            seen_locs.add(lk)
            ch_raw = d.get("chance")
            ch_val: Optional[float] = None
            if isinstance(ch_raw, (int, float)):
                # WFCD warframe-items `chance` is already expressed as a percentage (e.g. 0.67 = 0.67%, 12.18 = 12.18%)
                ch_val = round(float(ch_raw), 2)
            sources.append(classify_mod_drop_location(loc_raw, ch_val, sol_by_en, rev_en_to_zh))

        # 4. Supplement enemy drops from modLocations.json if not already present
        for ename, ech in extra_enemies.get(nk) or []:
            lk = _norm_key(ename)
            if lk in seen_locs:
                continue
            seen_locs.add(lk)
            sources.append(
                ModDropSource(
                    group="enemy",
                    location_en=ename,
                    location_zh=_translate_enemy_name(ename, rev_en_to_zh, browse_dict_zh),
                    chance=round(ech, 2) if ech > 0 else None,
                )
            )

        sources = _dedup_mod_sources(sources)
        rec = ModRecord(
            name_en=name_en,
            name_zh=name_zh,
            slug=slug,
            mod_type=mod_type,
            polarity=polarity,
            rarity=rarity,
            tradable=tradable,
            wm_slug=wm_slug,
            thumb=thumb,
            wiki_title=wiki_title,
            wiki_url=wiki_url,
            baro_candidate=is_baro,
            sources=sources,
        )
        grouped = rec.grouped_sources(baro_live=False)
        rec.sources = [s for g in MOD_GROUP_ORDER for s in grouped[g]]
        records.append(rec)

    # 5. Include newly released WM Mods (e.g. Tau Mods like Caustic Span / 腐蚀剑风) even before upstream drop tables update
    if include_wm_fallback:
        for wm_slug, en_name, zh_name, thumb in wm_mod_rows:
            nk = _norm_key(en_name)
            if not nk or nk in seen_nk:
                continue
            seen_nk.add(nk)
            sources = []
            seen_locs = set()
            is_baro = _inject_known_fixed_shops(en_name, nk, baro_keys, sources, seen_locs)
            sources = _dedup_mod_sources(sources)
            rec = ModRecord(
                name_en=en_name,
                name_zh=zh_name or en_name,
                slug=wm_slug,
                mod_type="Mod",
                polarity="",
                rarity="Rare",
                tradable=True,
                wm_slug=wm_slug,
                thumb=thumb,
                wiki_title=en_name,
                wiki_url=f"https://wiki.warframe.com/w/{urllib.parse.quote(en_name.replace(' ', '_'))}",
                baro_candidate=is_baro,
                sources=sources,
            )
            grouped = rec.grouped_sources(baro_live=False)
            rec.sources = [s for g in MOD_GROUP_ORDER for s in grouped[g]]
            records.append(rec)

    records = [r for r in records if not _is_excluded_mod_name(r.name_en)]
    for r in records:
        _apply_curated_mod_fallback(r)
    records.sort(key=lambda r: r.name_en.lower())
    return records


class ModDropRepository:
    """Thread-safe singleton managing Mod drop cache, Baro live overlay, & CN/EN search."""

    _instance: Optional["ModDropRepository"] = None
    _instance_lock = threading.Lock()

    def __init__(self, cache_path: Optional[Path] = None) -> None:
        self._lock = threading.RLock()
        self._cache_path = Path(cache_path) if cache_path else (get_data_dir() / MOD_DROPS_CACHE_FILENAME)
        self._records: List[ModRecord] = []
        self._by_slug: Dict[str, ModRecord] = {}
        self._by_norm: Dict[str, ModRecord] = {}
        self._fetched_at: float = 0.0
        self._loaded_from_disk: bool = False
        self._cache_needs_upgrade: bool = False
        self._baro_live_keys: Set[str] = set()
        self._en_to_zh: Dict[str, str] = {}

    @classmethod
    def instance(cls) -> "ModDropRepository":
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

    def _enrich_records_with_local_fixed_shops_and_wm(self, recs: List[ModRecord]) -> List[ModRecord]:
        """Ensure Nightwave/Arbitration fixed shops, WM Mod fallback entries, & CN localization are up to date."""
        baro_keys, _baro_zh = _load_baro_mod_keys()
        _wm_by_en, _wm_by_slug, wm_mod_rows = _load_wm_mod_index()
        sol_by_en = _load_sol_nodes_en_map()
        seen_nk: Set[str] = set()
        for r in recs:
            nk = _norm_key(r.name_en)
            if nk:
                seen_nk.add(nk)
            for s in r.sources:
                if s.location_zh:
                    s.location_zh = s.location_zh.replace("Ostron声望商店", "希图斯声望商店").replace(
                        "中枢 Simaris声望商店", "中枢西玛里斯声望商店"
                    )
                if s.location_en and s.group in ("shop", "special", "mission"):
                    if not (s.location_zh and any(k in s.location_zh for k in ("声望商店", "仲裁商店", "午夜电波"))):
                        re_loc = _localize_node_string(s.location_en, sol_by_en)
                        if re_loc and re_loc != s.location_en:
                            s.location_zh = dedup_rotation_label(re_loc)
                        elif s.location_zh:
                            s.location_zh = dedup_rotation_label(s.location_zh)
                elif s.group == "enemy" and s.location_en:
                    if not s.location_zh or s.location_zh == s.location_en:
                        s.location_zh = _translate_enemy_name(s.location_en, self._en_to_zh)
                elif s.location_zh:
                    s.location_zh = dedup_rotation_label(s.location_zh)
            seen_locs = {_norm_key(s.location_en or s.location_zh) for s in r.sources}
            if any("baro" in (s.location_en or "").lower() for s in r.sources):
                seen_locs.add("baro")
            if any("arbitration" in (s.location_en or "").lower() and s.group == "shop" for s in r.sources):
                seen_locs.add("arbitration_shop")
            if any("nightwave" in (s.location_en or "").lower() for s in r.sources):
                seen_locs.add("nightwave_cred_shop")
            before = len(r.sources)
            _inject_known_fixed_shops(r.name_en, nk, baro_keys, r.sources, seen_locs)
            if len(r.sources) != before:
                grouped = r.grouped_sources(baro_live=False)
                r.sources = [s for g in MOD_GROUP_ORDER for s in grouped[g]]

        for wm_slug, en_name, zh_name, thumb in wm_mod_rows:
            nk = _norm_key(en_name)
            if not nk or nk in seen_nk:
                continue
            seen_nk.add(nk)
            sources: List[ModDropSource] = []
            seen_locs_w: Set[str] = set()
            is_baro = _inject_known_fixed_shops(en_name, nk, baro_keys, sources, seen_locs_w)
            recs.append(
                ModRecord(
                    name_en=en_name,
                    name_zh=zh_name or en_name,
                    slug=wm_slug,
                    mod_type="Mod",
                    polarity="",
                    rarity="Rare",
                    tradable=True,
                    wm_slug=wm_slug,
                    thumb=thumb,
                    wiki_title=en_name,
                    wiki_url=f"https://wiki.warframe.com/w/{urllib.parse.quote(en_name.replace(' ', '_'))}",
                    baro_candidate=is_baro,
                    sources=sources,
                )
            )
        recs.sort(key=lambda r: r.name_en.lower())
        return recs

    def reload(self) -> int:
        """Zero-restart hot reload: clear in-memory Mod indices and reload from disk cache + WM dict."""
        with self._lock:
            self._records = []
            self._by_slug.clear()
            self._by_norm.clear()
            self._fetched_at = 0.0
            self._loaded_from_disk = False
            self._cache_needs_upgrade = False
            self._en_to_zh.clear()
            self.load_cache()
            cnt = len(self._records)
        # Keep Local Build Optimizer Mod pools automatically synced with Mod Codex on reload
        try:
            from src.build_optimizer import reload_optimizer_catalog

            reload_optimizer_catalog()
        except Exception:
            pass
        return cnt

    def load_cache(self) -> bool:
        with self._lock:
            self._loaded_from_disk = True
            if not self._cache_path.is_file():
                return False
            try:
                raw = json.loads(self._cache_path.read_text(encoding="utf-8"))
                if not isinstance(raw, dict):
                    return False
                schema_ver = int(raw.get("schema_version") or 0)
                if schema_ver not in (2, 3, 4, 5, MOD_DROPS_CACHE_SCHEMA_VERSION):
                    return False
                cached_en_to_zh = raw.get("en_to_zh")
                if isinstance(cached_en_to_zh, dict):
                    self._en_to_zh = {
                        str(k).strip().lower(): str(v).strip()
                        for k, v in cached_en_to_zh.items()
                        if k and v
                    }
                else:
                    self._en_to_zh = {}
                recs = [
                    r
                    for x in (raw.get("mods") or [])
                    if isinstance(x, dict)
                    for r in (ModRecord.from_dict(x),)
                    if not _is_excluded_mod_type(r.mod_type) and not _is_excluded_mod_name(r.name_en)
                ]
                if not recs:
                    return False
                sol_by_en = _load_sol_nodes_en_map()
                for r in recs:
                    for s in r.sources:
                        if s.group == "enemy" and s.location_en:
                            if not s.location_zh or not _CJK_RE.search(s.location_zh):
                                s.location_zh = _translate_enemy_name(s.location_en, self._en_to_zh)
                        elif s.group in ("mission", "special") and s.location_en:
                            if s.location_zh and any(
                                f"({v})" in s.location_zh for v in ("Excavate", "Assassinate", "Salvage", "Artifact", "Retrieval", "Purify")
                            ):
                                s.location_zh = dedup_rotation_label(
                                    _localize_node_string(s.location_en, sol_by_en, self._en_to_zh)
                                )
                    tau_entries = _TAU_CURATED_MOD_DROPS.get(r.name_en.lower())
                    if tau_entries:
                        seen_tau = {_norm_key(s.location_en or s.location_zh) for s in r.sources}
                        added_tau = False
                        for loc_zh, loc_en, ch_val in tau_entries:
                            lk = _norm_key(loc_en)
                            if lk not in seen_tau:
                                r.sources.append(
                                    ModDropSource(
                                        group="special",
                                        location_en=loc_en,
                                        location_zh=loc_zh,
                                        chance=ch_val,
                                    )
                                )
                                seen_tau.add(lk)
                                added_tau = True
                        if added_tau:
                            grouped = r.grouped_sources(baro_live=False)
                            r.sources = [s for g in MOD_GROUP_ORDER for s in grouped[g]]
                    _apply_curated_mod_fallback(r)
                    r.sources = _dedup_mod_sources(r.sources)
                if schema_ver < MOD_DROPS_CACHE_SCHEMA_VERSION:
                    recs = self._enrich_records_with_local_fixed_shops_and_wm(recs)
                    self._cache_needs_upgrade = True
                else:
                    self._cache_needs_upgrade = False
                self._records = recs
                self._fetched_at = float(raw.get("fetched_at") or 0.0)
                self._rebuild_indices_locked()
                return True
            except Exception:
                return False

    def is_cache_stale(self) -> bool:
        with self._lock:
            if not self._records or self._cache_needs_upgrade:
                return True
            return (time.time() - self._fetched_at) >= MOD_DROPS_CACHE_MAX_AGE_SEC

    def refresh_from_network(
        self,
        *,
        fetcher: Optional[Callable[[str, int], Any]] = None,
        timeout: int = MOD_HTTP_TIMEOUT_SEC,
    ) -> List[ModRecord]:
        """Fetch DE official `browse.wf` exports + WFCD `Mods.json` & `modLocations.json`."""
        get_fn = fetcher or _http_get_json
        last_exc: Optional[Exception] = None

        # 1. Primary official export (`browse.wf/warframe-public-export-plus/`) via shared session client
        export_client = get_public_export_client()
        browse_upgrades: Optional[Dict[str, Any]] = None
        browse_rewards: Optional[Dict[str, Any]] = None
        browse_regions: Optional[Dict[str, Any]] = None
        browse_syndicates: Optional[Dict[str, Any]] = None
        browse_enemies: Optional[Dict[str, Any]] = None
        browse_dict_en: Optional[Dict[str, str]] = None
        browse_dict_zh: Optional[Dict[str, str]] = None
        try:
            upg = export_client.get_table(EXPORT_UPGRADES_URL, timeout=timeout, fetcher=fetcher)
            if isinstance(upg, dict) and upg:
                browse_upgrades = upg
        except Exception as exc:
            last_exc = exc

        for attr_url, target_name in (
            (EXPORT_DICT_EN_URL, "dict_en"),
            (EXPORT_DICT_ZH_URL, "dict_zh"),
            (EXPORT_ENEMIES_URL, "enemies"),
            (EXPORT_SYNDICATES_URL, "syndicates"),
            (EXPORT_REGIONS_URL, "regions"),
            (EXPORT_REWARDS_URL, "rewards"),
        ):
            if target_name in ("syndicates", "regions", "rewards") and not browse_upgrades:
                continue
            payload = export_client.get_table_safe(attr_url, timeout=timeout, fetcher=fetcher)
            if isinstance(payload, dict):
                if target_name == "dict_en":
                    browse_dict_en = payload
                elif target_name == "dict_zh":
                    browse_dict_zh = payload
                elif target_name == "enemies":
                    browse_enemies = payload
                elif target_name == "syndicates":
                    browse_syndicates = payload
                elif target_name == "regions":
                    browse_regions = payload
                elif target_name == "rewards":
                    browse_rewards = payload

        # 2. Supplementary WFCD `Mods.json` + `modLocations.json` (Vaults / Nightmare / Enemies)
        mods_raw: List[Dict[str, Any]] = []
        for url in (WFCD_MODS_FASTLY_URL, WFCD_MODS_CDN_URL, WFCD_MODS_RAW_URL):
            try:
                res = get_fn(url, timeout)
                if isinstance(res, list) and res:
                    mods_raw = res
                    break
            except Exception as exc:
                last_exc = exc

        if not browse_upgrades and not mods_raw:
            raise RuntimeError(f"Failed to fetch Mod catalog from browse.wf and WFCD: {last_exc}")

        mod_locs_list: List[Dict[str, Any]] = []
        for ml_url in WFCD_MOD_LOCATIONS_URLS:
            try:
                ml = get_fn(ml_url, timeout)
                if isinstance(ml, dict) and isinstance(ml.get("modLocations"), list):
                    mod_locs_list = ml["modLocations"]
                    break
            except Exception:
                continue

        full_rev = build_en_to_zh_reverse_dict(
            browse_dict_en,
            browse_dict_zh,
            export_enemies=browse_enemies,
            export_regions=browse_regions,
            export_syndicates=browse_syndicates,
        )
        records = build_mod_catalog_from_sources(
            wfcd_mods=mods_raw,
            wfcd_mod_locations=mod_locs_list,
            browse_upgrades=browse_upgrades,
            browse_rewards=browse_rewards,
            browse_regions=browse_regions,
            browse_syndicates=browse_syndicates,
            browse_enemies=browse_enemies,
            browse_dict_en=browse_dict_en,
            browse_dict_zh=browse_dict_zh,
        )
        # Persist a compact en->zh subset (all ExportEnemies names + enemy drop names in records)
        compact_en_to_zh: Dict[str, str] = {}
        if isinstance(browse_enemies, dict) and browse_dict_en and browse_dict_zh:
            for bucket_name in ("avatars", "agents"):
                bucket = browse_enemies.get(bucket_name)
                vals = bucket.values() if isinstance(bucket, dict) else (bucket if isinstance(bucket, list) else ())
                for av in vals:
                    if not isinstance(av, dict):
                        continue
                    lk = str(av.get("name") or "").strip()
                    ev = re.sub(r"\s+", " ", _TAG_STRIP_RE.sub("", str(browse_dict_en.get(lk) or ""))).strip().lower()
                    zv = re.sub(r"\s+", " ", _TAG_STRIP_RE.sub("", str(browse_dict_zh.get(lk) or ""))).strip()
                    if ev and zv:
                        compact_en_to_zh[ev] = zv
        for rec in records:
            for src in rec.sources:
                if src.group == "enemy" and src.location_en:
                    clean_k = re.sub(r"\s+", " ", _TAG_STRIP_RE.sub("", src.location_en)).strip().lower()
                    if clean_k in full_rev:
                        compact_en_to_zh[clean_k] = full_rev[clean_k]
                    m_p = re.match(r"^(.+?)\s*\([^)]+\)$", clean_k)
                    if m_p:
                        base_k = m_p.group(1).strip()
                        if base_k in full_rev:
                            compact_en_to_zh[base_k] = full_rev[base_k]

        now = time.time()
        with self._lock:
            self._records = records
            self._fetched_at = now
            self._loaded_from_disk = True
            self._cache_needs_upgrade = False
            self._en_to_zh = compact_en_to_zh
            self._rebuild_indices_locked()
            try:
                _atomic_write_json(
                    self._cache_path,
                    {
                        "schema_version": MOD_DROPS_CACHE_SCHEMA_VERSION,
                        "fetched_at": now,
                        "en_to_zh": compact_en_to_zh,
                        "mods": [r.to_dict() for r in self._records],
                    },
                )
            except Exception:
                pass
            return list(self._records)

    def set_records_for_testing(self, records: Sequence[ModRecord]) -> None:
        with self._lock:
            self._records = list(records)
            self._fetched_at = time.time()
            self._loaded_from_disk = True
            self._rebuild_indices_locked()

    def apply_worldstate_overlay(self, snapshot: Any) -> None:
        """Record live Baro Ki'Teer inventory keys for instant `🔥 奸商本期在售` highlighting."""
        live_keys: Set[str] = set()
        if snapshot is not None:
            vt = getattr(snapshot, "void_trader", None)
            if vt is not None and (getattr(vt, "is_active", False) or getattr(vt, "active", False)):
                for b_it in getattr(vt, "inventory", None) or []:
                    b_name = str(getattr(b_it, "item", "") or "")
                    b_uid = str(getattr(b_it, "unique_name", "") or "")
                    if b_name:
                        live_keys.add(_norm_key(b_name))
                    if b_uid:
                        live_keys.add(_norm_key(b_uid.rsplit("/", 1)[-1]))
        with self._lock:
            self._baro_live_keys = live_keys

    def is_baro_live(self, rec: ModRecord) -> bool:
        with self._lock:
            if not self._baro_live_keys:
                return False
            return (
                _norm_key(rec.name_en) in self._baro_live_keys
                or (bool(rec.name_zh) and _norm_key(rec.name_zh) in self._baro_live_keys)
            )

    def list_mods(self) -> List[ModRecord]:
        with self._lock:
            if not self._loaded_from_disk:
                self.load_cache()
            return list(self._records)

    def get_mod(self, mod_name_or_slug: str) -> Optional[ModRecord]:
        q = str(mod_name_or_slug or "").strip()
        if not q:
            return None
        with self._lock:
            if not self._loaded_from_disk:
                self.load_cache()
            if q.lower() in self._by_slug:
                return self._by_slug[q.lower()]
            return self._by_norm.get(_norm_key(q))

    def search_mods(self, query: str, *, limit: int = 20) -> List[ModRecord]:
        """Fuzzy CN/EN search across all Mods (tradable & non-tradable)."""
        q = str(query or "").strip().lower()
        with self._lock:
            if not self._loaded_from_disk:
                self.load_cache()
            if not q:
                return self._records[:limit]
            tokens = [tok for tok in q.split() if tok]
            scored: List[Tuple[int, str, ModRecord]] = []
            for r in self._records:
                en_l = r.name_en.lower()
                zh_l = r.name_zh.lower()
                extra_tags = " 暗影 umbral umbra" if en_l in ("kinbound hornet strike", "kinbound gunslinger") else ""
                blob = f"{zh_l} {en_l} {r.slug}{extra_tags}"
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

    def get_mod_sources(self, mod_name_or_slug: str) -> Optional[Dict[str, Any]]:
        """Return structured acquisition sources, category, tradable/WM slug, & Wiki info."""
        rec = self.get_mod(mod_name_or_slug)
        if rec is None:
            return None
        baro_live = self.is_baro_live(rec)
        grouped = rec.grouped_sources(baro_live=baro_live)
        return {
            "record": rec,
            "grouped_sources": grouped,
            "top_summary_zh": rec.top_summary_lines(lang="zh_CN", baro_live=baro_live, limit=3),
            "top_summary_en": rec.top_summary_lines(lang="en_US", baro_live=baro_live, limit=3),
            "mod_type": rec.mod_type,
            "tradable": rec.tradable,
            "wm_slug": rec.wm_slug,
            "wiki_title": rec.wiki_title,
            "wiki_url": rec.wiki_url,
            "baro_live": baro_live,
        }


# Module-level convenience wrappers
def search_mods(query: str, *, limit: int = 20) -> List[ModRecord]:
    return ModDropRepository.instance().search_mods(query, limit=limit)


def get_mod_sources(mod_name_or_slug: str) -> Optional[Dict[str, Any]]:
    return ModDropRepository.instance().get_mod_sources(mod_name_or_slug)
