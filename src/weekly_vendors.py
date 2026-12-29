"""Weekly / Daily Warframe endgame trackers: Circuit, Descendia, 1999 Calendar,
Coda & Tenet Valence % rotations, and Weekly-Limited Vendor Claim Tracker.

All network requests (official Warframe Wiki live Coda/Tenet % & Descendia reward tables)
are designed to run strictly inside a background `QThread` (e.g. `WorldstateFetchWorker`).
"""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from src.data_updater import get_data_dir
from src.io_utils import resolve_user_config_path

WIKI_API_URL = "https://wiki.warframe.com/api.php"
WIKI_FETCH_TIMEOUT_SEC = 8
DEFAULT_WEEKLY_CLAIMS_FILENAME = "weekly_vendor_claims.json"


def get_weekly_claims_path() -> Path:
    return resolve_user_config_path(DEFAULT_WEEKLY_CLAIMS_FILENAME)

# Deterministic official rotation epochs (UTC)
WEEKLY_RESET_EPOCH_UTC = datetime(2015, 12, 21, 0, 0, 0, tzinfo=timezone.utc)   # Monday 00:00 UTC (7d)
BIRD3_SHARD_EPOCH_UTC = datetime(2022, 9, 12, 0, 0, 0, tzinfo=timezone.utc)    # Monday 00:00 UTC (3-week loop: Crimson -> Azure -> Amber)
CODA_BATCH_EPOCH_UTC = datetime(2025, 3, 18, 0, 0, 0, tzinfo=timezone.utc)      # Batch A/B (8d loop, 4d/batch)
TENET_GLAST_EPOCH_UTC = datetime(2015, 12, 3, 0, 0, 0, tzinfo=timezone.utc)     # Ergo Glast (4d loop)

# Official Bird 3 weekly Archon Shard 3-week rotation (2022-09-12 index 0=Azure, 1=Amber, 2=Crimson -> Crimson->Azure->Amber)
BIRD3_SHARD_CYCLE: Tuple[str, ...] = ("azure", "amber", "crimson")
BIRD3_SHARD_LABELS: Dict[str, Tuple[str, str]] = {
    "crimson": ("赤红执刑官源力石", "Crimson Archon Shard"),
    "azure": ("蔚蓝执刑官源力石", "Azure Archon Shard"),
    "amber": ("琥珀执刑官源力石", "Amber Archon Shard"),
}

# Official Coda weapon batches (Eleanor, Höllvania Central Mall)
CODA_BATCH_A: Tuple[str, ...] = (
    "Coda Hema",
    "Coda Sporothrix",
    "Coda Catabolyst",
    "Coda Pox",
    "Dual Coda Torxica",
    "Coda Mire",
    "Coda Motovore",
)
CODA_BATCH_B: Tuple[str, ...] = (
    "Coda Bassocyst",
    "Coda Bubonico",
    "Coda Synapse",
    "Coda Tysis",
    "Coda Caustacyst",
    "Coda Hirudo",
    "Coda Pathocyst",
)
TENET_GLAST_WEAPONS: Tuple[str, ...] = (
    "Tenet Ferrox",
    "Tenet Grigori",
    "Tenet Livia",
    "Tenet Exec",
    "Tenet Agendus",
)

# Official Simplified Chinese names for all 14 Coda + 5 Tenet vendor weapons
VALENCE_WEAPON_ZH: Dict[str, str] = {
    "coda hema": "终幕·血肢",
    "coda sporothrix": "终幕·孢丝感染枪",
    "coda catabolyst": "终幕·异化者",
    "coda pox": "终幕·脓痘",
    "dual coda torxica": "终幕·孢蚀双枪",
    "coda mire": "终幕·米尔",
    "coda motovore": "终幕·噬轮",
    "coda bassocyst": "终幕·低音爆囊",
    "coda bubonico": "终幕·横痃重炮",
    "coda synapse": "终幕·突触生化枪",
    "coda tysis": "终幕·啐沫者",
    "coda caustacyst": "终幕·灼蚀变体镰",
    "coda hirudo": "终幕·蚂蟥",
    "coda pathocyst": "终幕·病囊飞刃",
    "tenet ferrox": "信条·铁晶磁轨炮",
    "tenet grigori": "信条·格里高利",
    "tenet livia": "信条·莉薇娅",
    "tenet exec": "信条·枢密",
    "tenet agendus": "信条·集议",
}

# Element Chinese names + badge colors
ELEMENT_META: Dict[str, Tuple[str, str, str]] = {
    "impact": ("冲击", "#64748B", "#FFFFFF"),
    "heat": ("火焰", "#EA580C", "#FFFFFF"),
    "cold": ("冰冻", "#0284C7", "#FFFFFF"),
    "electricity": ("电击", "#7C3AED", "#FFFFFF"),
    "electric": ("电击", "#7C3AED", "#FFFFFF"),
    "toxin": ("毒素", "#16A34A", "#FFFFFF"),
    "magnetic": ("磁力", "#2563EB", "#FFFFFF"),
    "radiation": ("辐射", "#CA8A04", "#0B0F19"),
}

# Official Warframe Chinese names (for Duviri Normal Circuit 3-frame rotation)
WARFRAME_ZH: Dict[str, str] = {
    "excalibur": "Excalibur (圣剑)",
    "trinity": "Trinity (奶妈)",
    "ember": "Ember (火鸡)",
    "loki": "Loki (洛基)",
    "mag": "Mag (磁力)",
    "rhino": "Rhino (犀牛)",
    "ash": "Ash (灰烬)",
    "frost": "Frost (冰队)",
    "nyx": "Nyx (灵能)",
    "saryn": "Saryn (毒妈)",
    "vauban": "Vauban (工程)",
    "nova": "Nova (诺娃)",
    "nekros": "Nekros (摸尸)",
    "valkyr": "Valkyr (瓦尔基里)",
    "oberon": "Oberon (奥伯)",
    "hydroid": "Hydroid (水男)",
    "mirage": "Mirage (小丑)",
    "limbo": "Limbo (灵薄狱)",
    "mesa": "Mesa (女枪)",
    "chroma": "Chroma (龙甲)",
    "atlas": "Atlas (土甲)",
    "ivara": "Ivara (弓妹)",
    "inaros": "Inaros (沙甲)",
    "titania": "Titania (蝶妹)",
    "nidus": "Nidus (蛆甲)",
    "octavia": "Octavia (音妈)",
    "harrow": "Harrow (主教)",
    "gara": "Gara (玻璃甲)",
    "khora": "Khora (猫甲)",
    "revenant": "Revenant (不死鸟)",
    "garuda": "Garuda (血妈)",
    "baruuk": "Baruuk (武僧)",
    "hildryn": "Hildryn (盾姐)",
}

# Normal Duviri Circuit Warframe farming difficulty tiers (hard -> easy: gold -> silver -> bronze)
WARFRAME_FARM_TIER: Dict[str, str] = {
    # Gold: Hardest / most tedious normal farm
    "ash": "gold",
    "harrow": "gold",
    "khora": "gold",
    "ivara": "gold",
    "nidus": "gold",
    "mesa": "gold",
    "trinity": "gold",
    "baruuk": "gold",
    "hildryn": "gold",
    "octavia": "gold",
    "saryn": "gold",
    "nekros": "gold",
    # Silver: Medium difficulty / quest or syndicate farm
    "atlas": "silver",
    "chroma": "silver",
    "garuda": "silver",
    "gara": "silver",
    "limbo": "silver",
    "mirage": "silver",
    "titania": "silver",
    "vauban": "silver",
    "nova": "silver",
    "revenant": "silver",
    "hydroid": "silver",
    "oberon": "silver",
    # Bronze: Easiest / quick star-chart boss farm
    "excalibur": "bronze",
    "mag": "bronze",
    "frost": "bronze",
    "rhino": "bronze",
    "ember": "bronze",
    "loki": "bronze",
    "nyx": "bronze",
    "valkyr": "bronze",
    "inaros": "bronze",
}

# Steel Path Circuit Incarnon Genesis popularity tiers (high -> low: rainbow -> gold -> silver -> bronze -> gray)
INCARNON_POPULARITY_TIER: Dict[str, str] = {
    # Rainbow: Top meta S+ must-pick weapons
    "torid": "rainbow",
    "burston": "rainbow",
    "dualtoxocyst": "rainbow",
    "latron": "rainbow",
    "magistar": "rainbow",
    "dualichor": "rainbow",
    "strun": "rainbow",
    "ceramicdagger": "rainbow",
    "furis": "rainbow",
    "hate": "rainbow",
    "boar": "rainbow",
    "okina": "rainbow",
    "namisolo": "rainbow",
    # Gold: S-tier popular strong picks
    "lex": "gold",
    "braton": "gold",
    "miter": "gold",
    "sicarus": "gold",
    "dread": "gold",
    "angstrum": "gold",
    "boltor": "gold",
    "paris": "gold",
    "vasto": "gold",
    "sybaris": "gold",
    "atomos": "gold",
    # Silver: A-tier solid picks
    "soma": "silver",
    "skana": "silver",
    "bo": "silver",
    "despair": "silver",
    "furax": "silver",
    "anku": "silver",
    "dera": "silver",
    "gorgon": "silver",
    # Bronze: B-tier niche / fun picks
    "bronco": "bronze",
    "kunai": "bronze",
    "gammacor": "bronze",
    "ackandbrunt": "bronze",
    "ack&brunt": "bronze",
    "cestra": "bronze",
    # Gray: C-tier lower priority
    "lato": "gray",
    "zylok": "gray",
    "sibear": "gray",
}


# Numeric farming difficulty scores (higher = harder to farm; ranks each 3-frame week into Gold/Silver/Bronze)
WARFRAME_FARM_SCORE: Dict[str, int] = {
    "ash": 98,
    "harrow": 96,
    "khora": 95,
    "ivara": 94,
    "hildryn": 93,
    "mesa": 92,
    "nidus": 90,
    "saryn": 88,
    "baruuk": 86,
    "trinity": 85,
    "oberon": 84,
    "octavia": 78,
    "atlas": 68,
    "garuda": 66,
    "revenant": 64,
    "nekros": 62,
    "chroma": 60,
    "mirage": 58,
    "limbo": 56,
    "vauban": 55,
    "titania": 54,
    "gara": 52,
    "nova": 48,
    "hydroid": 46,
    "loki": 45,
    "nyx": 42,
    "inaros": 36,
    "ember": 35,
    "frost": 30,
    "valkyr": 28,
    "mag": 25,
    "excalibur": 20,
    "rhino": 15,
}

# Numeric Steel Path Incarnon Genesis community popularity scores (ranks each 5-item week 1..5 -> rainbow..gray)
INCARNON_POPULARITY_SCORE: Dict[str, int] = {
    "torid": 100,
    "burston": 98,
    "dualtoxocyst": 97,
    "magistar": 96,
    "latron": 95,
    "hate": 94,
    "dualichor": 93,
    "okina": 93,
    "furis": 92,
    "namisolo": 91,
    "boar": 91,
    "ceramicdagger": 90,
    "strun": 89,
    "sicarus": 88,
    "braton": 85,
    "lex": 84,
    "dread": 83,
    "miter": 82,
    "angstrum": 81,
    "sybaris": 80,
    "vasto": 79,
    "paris": 76,
    "boltor": 72,
    "atomos": 70,
    "anku": 68,
    "soma": 66,
    "skana": 64,
    "despair": 62,
    "dera": 60,
    "furax": 58,
    "gorgon": 52,
    "lato": 48,
    "bo": 46,
    "gammacor": 44,
    "ackandbrunt": 42,
    "ack&brunt": 42,
    "bronco": 40,
    "zylok": 38,
    "cestra": 36,
    "kunai": 34,
    "sibear": 28,
}


def _warframe_farm_score(name: str) -> int:
    raw = (name or "").strip().lower()
    if not raw:
        return 0
    base = raw.split("(", 1)[0].strip()
    if base in WARFRAME_FARM_SCORE:
        return WARFRAME_FARM_SCORE[base]
    for k, score in WARFRAME_FARM_SCORE.items():
        if k in raw:
            return score
    return 50


def _incarnon_popularity_score(name: str) -> int:
    raw = (name or "").strip()
    if not raw:
        return 0
    compact = re.sub(r"[\s_\-&]+", "", raw).lower()
    if compact in INCARNON_POPULARITY_SCORE:
        return INCARNON_POPULARITY_SCORE[compact]
    for key, (zh_nm, en_nm) in CIRCUIT_INCARNON_ZH.items():
        if raw == zh_nm or raw.lower() == en_nm.lower() or zh_nm in raw:
            norm_k = re.sub(r"[\s_\-&]+", "", key).lower()
            return INCARNON_POPULARITY_SCORE.get(norm_k, INCARNON_POPULARITY_SCORE.get(key, 50))
    return 50


def rank_circuit_warframes(frames: Sequence[str]) -> List[str]:
    """Rank weekly Duviri Normal Circuit Warframes by farming difficulty: High=gold, Mid=silver, Low=bronze."""
    n = len(frames)
    if n == 0:
        return []
    tiers_by_rank = ("gold", "silver", "bronze")
    order = sorted(range(n), key=lambda i: (-_warframe_farm_score(frames[i]), i))
    result = ["bronze"] * n
    for rank_idx, orig_idx in enumerate(order):
        result[orig_idx] = tiers_by_rank[min(rank_idx, len(tiers_by_rank) - 1)]
    return result


def rank_circuit_incarnons(incarnons: Sequence[str]) -> List[str]:
    """Rank weekly Steel Path Circuit Incarnon Genesis adapters 1..5 -> rainbow, gold, silver, bronze, gray."""
    n = len(incarnons)
    if n == 0:
        return []
    tiers_by_rank = ("rainbow", "gold", "silver", "bronze", "gray")
    order = sorted(range(n), key=lambda i: (-_incarnon_popularity_score(incarnons[i]), i))
    result = ["gray"] * n
    for rank_idx, orig_idx in enumerate(order):
        result[orig_idx] = tiers_by_rank[min(rank_idx, len(tiers_by_rank) - 1)]
    return result


def get_warframe_farm_tier(name: str) -> str:
    """Return `'gold' | 'silver' | 'bronze'` farming difficulty tier for a Duviri Circuit Warframe."""
    raw = (name or "").strip().lower()
    if not raw:
        return "bronze"
    # Handle formatted names like "Excalibur (圣剑)" -> "excalibur"
    base = raw.split("(", 1)[0].strip()
    if base in WARFRAME_FARM_TIER:
        return WARFRAME_FARM_TIER[base]
    for k, tier in WARFRAME_FARM_TIER.items():
        if k in raw:
            return tier
    return "silver"


def get_incarnon_popularity_tier(name: str) -> str:
    """Return `'rainbow' | 'gold' | 'silver' | 'bronze' | 'gray'` popularity tier for a Circuit Incarnon."""
    raw = (name or "").strip()
    if not raw:
        return "gray"
    compact = re.sub(r"[\s_\-&]+", "", raw).lower()
    if compact in INCARNON_POPULARITY_TIER:
        return INCARNON_POPULARITY_TIER[compact]
    # Also support matching localized Chinese display names back to canonical Incarnon keys
    for key, (zh_nm, en_nm) in CIRCUIT_INCARNON_ZH.items():
        if raw == zh_nm or raw.lower() == en_nm.lower() or zh_nm in raw:
            norm_k = re.sub(r"[\s_\-&]+", "", key).lower()
            return INCARNON_POPULARITY_TIER.get(norm_k, INCARNON_POPULARITY_TIER.get(key, "silver"))
    return "silver"

# CamelCase / compact Incarnon keys from `duviriCycle.choices` -> canonical Chinese + English
CIRCUIT_INCARNON_ZH: Dict[str, Tuple[str, str]] = {
    "torid": ("托里德", "Torid"),
    "dualtoxocyst": ("双子毒囊", "Dual Toxocyst"),
    "dualichor": ("恶脓双斧", "Dual Ichor"),
    "miter": ("米特尔", "Miter"),
    "atomos": ("原子矿融炮", "Atomos"),
    "braton": ("布莱顿", "Braton"),
    "lato": ("拉托", "Lato"),
    "skana": ("空刃", "Skana"),
    "paris": ("帕里斯", "Paris"),
    "kunai": ("苦无", "Kunai"),
    "boar": ("野猪", "Boar"),
    "gammacor": ("咖玛腕甲枪", "Gammacor"),
    "angstrum": ("安格斯壮", "Angstrum"),
    "gorgon": ("蛇发女妖", "Gorgon"),
    "anku": ("安库", "Anku"),
    "bo": ("玻之杖", "Bo"),
    "latron": ("拉特昂", "Latron"),
    "furis": ("盗贼", "Furis"),
    "furax": ("弗拉克斯", "Furax"),
    "strun": ("斯特朗", "Strun"),
    "lex": ("雷克斯", "Lex"),
    "magistar": ("执法者", "Magistar"),
    "boltor": ("螺钉步枪", "Boltor"),
    "bronco": ("野马", "Bronco"),
    "ceramicdagger": ("陶瓷匕首", "Ceramic Dagger"),
    "burston": ("伯斯顿", "Burston"),
    "soma": ("月神", "Soma"),
    "vasto": ("瓦斯托", "Vasto"),
    "namisolo": ("海波单剑", "Nami Solo"),
    "dread": ("恐惧", "Dread"),
    "despair": ("绝望", "Despair"),
    "hate": ("憎恨", "Hate"),
    "zylok": ("宰洛克", "Zylok"),
    "sibear": ("西伯利亚冰锤", "Sibear"),
    "ackandbrunt": ("认知&冲击", "Ack & Brunt"),
    "ack&brunt": ("认知&冲击", "Ack & Brunt"),
    "dera": ("德拉", "Dera"),
    "sybaris": ("席芭莉丝", "Sybaris"),
    "cestra": ("锡斯特", "Cestra"),
    "sicarus": ("暗杀者", "Sicarus"),
    "okina": ("翁", "Okina"),
    # Week 9 (2026 Incarnon Genesis wave)
    "vectis": ("守望者", "Vectis"),
    "stug": ("史特克", "Stug"),
    "ballistica": ("布里斯提卡", "Ballistica"),
    "destreza": ("技巧之剑", "Destreza"),
    "obex": ("奥比克斯", "Obex"),
}

CALENDAR_SEASON_ZH: Dict[str, str] = {
    "spring": "春季 (1999)",
    "summer": "夏季 (1999)",
    "fall": "秋季 (1999)",
    "autumn": "秋季 (1999)",
    "winter": "冬季 (1999)",
}

CALENDAR_REWARD_ZH: Dict[str, str] = {
    "3 day affinity booster": "3 天经验值加成",
    "3 day resource booster": "3 天资源数量加成",
    "3 day resource drop chance booster": "3 天资源掉落几率加成",
    "3 day mod drop chance booster": "3 天 Mod 掉落几率加成",
    "3 day credit booster": "3 天星币加成",
    "orokin catalyst blueprint": "奥罗金催化剂蓝图",
    "orokin catalyst": "奥罗金催化剂",
    "orokin reactor blueprint": "奥罗金反应堆蓝图",
    "orokin reactor": "奥罗金反应堆",
    "forma blueprint": "福马蓝图",
    "forma": "福马",
    "omni forma blueprint": "全能福马蓝图",
    "aura forma blueprint": "光环福马蓝图",
    "weapon primary arcane unlocker": "主要武器赋能槽连接器",
    "weapon secondary arcane unlocker": "次要武器赋能槽连接器",
    "weapon melee arcane unlocker": "近战武器赋能槽连接器",
    "exilus adapter": "战甲特殊功能器",
    "exilus adapter blueprint": "战甲特殊功能器蓝图",
    "exilus warframe adapter": "战甲特殊功能槽连接器",
    "exilus weapon adapter": "武器特殊功能槽连接器",
    "arcane enhancements": "1999 赋能随机包",
    "arcane enhancements: double pack": "1999 赋能双倍包",
    "crimson archon shard": "深红执刑官源力石",
    "amber archon shard": "琥珀执刑官源力石",
    "azure archon shard": "蔚蓝执刑官源力石",
    "emerald archon shard": "翠绿执刑官源力石",
    "topaz archon shard": "黄玉执刑官源力石",
    "violet archon shard": "紫晶执刑官源力石",
    "archon crystal red": "深红执刑官源力石",
    "archon crystal yellow": "琥珀执刑官源力石",
    "archon crystal blue": "蔚蓝执刑官源力石",
    "archon crystal green": "翠绿执刑官源力石",
    "archon crystal orange": "黄玉执刑官源力石",
    "archon crystal violet": "紫晶执刑官源力石",
    "archon crystal red mythic": "陶融深红执刑官源力石",
    "archon crystal yellow mythic": "陶融琥珀执刑官源力石",
    "archon crystal blue mythic": "陶融蔚蓝执刑官源力石",
    "archon crystal green mythic": "陶融翠绿执刑官源力石",
    "archon crystal orange mythic": "陶融黄玉执刑官源力石",
    "archon crystal violet mythic": "陶融紫晶执刑官源力石",
    "riven": "未开裂罅 Mod",
    "riven mod": "裂罅 Mod",
    "riven pack": "裂罅 Mod 包",
    "veiled riven cipher": "裂罅破解器",
    "riven cipher": "裂罅破解器",
    "vosfor": "荧尘",
    "vosfor cache": "荧尘储藏箱",
    "vosfor pack": "荧尘储藏箱",
}

DESCENDIA_MISSION_ZH: Dict[str, str] = {
    "DT_SHRINE_DEFENSE": "神龛防御",
    "DT_LOOT_CREATURES": "战利品生物",
    "DT_ALCHEMY": "元素转换",
    "DT_COLLECTION": "收集",
    "DT_EXCAVATION": "挖掘",
    "DT_EXTERMINATE": "歼灭",
    "DT_EXTERMINATION": "歼灭",
    "DT_SURVIVAL": "生存",
    "DT_DEFENSE": "防御",
    "DT_INTERCEPTION": "拦截",
    "DT_MOBILE_INTERCEPTION": "移动拦截",
    "DT_DISRUPTION": "中断",
    "DT_HIVE": "清巢",
    "DT_ASSASSINATION": "刺杀",
    "DT_PROTOFRAME": "原型战甲圣所 / 首领",
    "DT_CAPTURE": "捕获",
    "DT_MIRROR_DEFENSE": "镜像防御",
    "DT_VOID_CASCADE": "虚空洪流",
    "DT_VOID_FLOOD": "虚空覆涌",
    "DT_PRESURE_GAUGE": "压力计",
    "DT_PRESSURE_GAUGE": "压力计",
    "DT_SABOTAGE_HIVE": "破坏：清巢",
    "DT_SABOTAGE_DEFENSE": "破坏防御",
    "DT_LOOT": "战利品掠夺",
    "DT_BOSS": "首领战",
    "DT_MIMICS": "拟态者突袭",
    "DT_BREAK_TARGETS": "摧毁目标",
    "DT_INFESTED_SALVAGE": "感染者回收",
}

DESCENDIA_CHALLENGE_ZH: Dict[str, str] = {
    "securityspin": "安全激光旋转",
    "basiclootcreatures": "基础战利品生物",
    "headshotsonly": "仅限弱点爆头",
    "ncdarkness": "极暗环境",
    "verytoxic": "剧毒弥漫",
    "toxicfire": "毒火交加",
    "wisp": "玛丽圣所（祝福选择）",
    "harrow": "里昂圣所（祝福选择）",
    "devil": "罗阿斯首领战（炼狱底层）",
    "fireandice": "冰火两重天",
    "vampyricliminus": "吸血幽魂",
    "shockingleech": "电击吸取",
    "glassmaker": "玻璃匠琉璃化",
    "rocketsonly": "仅限火箭筒",
    "basicloot": "基础战利品",
    "hyenapack": "鬣狗群首领",
    "grenadesonly": "仅限手雷",
    "basicmimics": "拟态者突袭",
    "fierytrailrollers": "烈焰滚球",
    "minefield": "雷区",
    "laserlimbo": "激光迷阵",
    "weakpointhorde": "弱点尸潮",
    "frictionless": "无摩擦地面",
    "gigantism": "巨化症",
    "solsfury": "烈阳之怒",
    "solbanished": "烈阳放逐",
}


# ---- Data Models ----

@dataclass
class CircuitInfo:
    normal_frames: List[str] = field(default_factory=list)
    steel_path_incarnons: List[str] = field(default_factory=list)
    expiry_utc: Optional[datetime] = None
    normal_frames_en: List[str] = field(default_factory=list)
    steel_path_incarnons_en: List[str] = field(default_factory=list)


@dataclass
class DescendiaFloor:
    index: int
    mission_type: str
    challenge: str = ""
    normal_reward: str = ""
    steel_path_reward: str = ""


@dataclass
class DescendiaInfo:
    expiry_utc: Optional[datetime] = None
    total_floors: int = 21
    floors: List[DescendiaFloor] = field(default_factory=list)
    normal_rewards_summary: List[str] = field(default_factory=list)
    steel_path_rewards_summary: List[str] = field(default_factory=list)
    is_live_rewards: bool = False


@dataclass
class CalendarEventItem:
    event_type: str  # "To Do" | "Big Prize!" | "Override"
    title: str
    description: str = ""
    reward: str = ""


@dataclass
class CalendarDay:
    date_str: str
    events: List[CalendarEventItem] = field(default_factory=list)


@dataclass
class CalendarInfo:
    season: str = ""
    year_iteration: int = 0
    expiry_utc: Optional[datetime] = None
    days: List[CalendarDay] = field(default_factory=list)


@dataclass
class ValenceWeaponOffer:
    weapon_en: str
    weapon_zh: str
    element_en: str = ""
    element_zh: str = ""
    element_bg: str = "#475569"
    element_fg: str = "#FFFFFF"
    bonus_pct: Optional[float] = None


@dataclass
class ValenceShopRotation:
    shop_key: str  # "coda" | "tenet"
    vendor_zh: str
    vendor_en: str
    batch_label_zh: str = ""
    batch_label_en: str = ""
    expiry_utc: Optional[datetime] = None
    weapons: List[ValenceWeaponOffer] = field(default_factory=list)
    has_live_pct: bool = False


@dataclass
class WeeklyVendorItem:
    item_id: str
    vendor_key: str
    vendor_zh: str
    vendor_en: str
    location_zh: str
    location_en: str
    item_zh: str
    item_en: str
    cost_zh: str
    cost_en: str
    limit_zh: str
    limit_en: str


# ---- Deterministic Timers ----

def current_weekly_reset_key(now: Optional[datetime] = None) -> str:
    """Return ISO date `YYYY-MM-DD` of the active Monday 00:00 UTC reset week."""
    ref = now or datetime.now(tz=timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    elapsed_sec = (ref - WEEKLY_RESET_EPOCH_UTC).total_seconds()
    week_idx = int(elapsed_sec // 604800)
    week_start = WEEKLY_RESET_EPOCH_UTC + timedelta(days=week_idx * 7)
    return week_start.strftime("%Y-%m-%d")


def compute_next_weekly_reset_utc(now: Optional[datetime] = None) -> datetime:
    """Return the exact next Monday 00:00:00 UTC timestamp."""
    ref = now or datetime.now(tz=timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    elapsed_sec = (ref - WEEKLY_RESET_EPOCH_UTC).total_seconds()
    week_idx = int(elapsed_sec // 604800)
    return WEEKLY_RESET_EPOCH_UTC + timedelta(days=(week_idx + 1) * 7)


def compute_coda_batch_and_expiry(now: Optional[datetime] = None) -> Tuple[str, datetime]:
    """Return `('A' | 'B', expiry_utc)` for Eleanor's 4-day Coda weapon batch cycle."""
    ref = now or datetime.now(tz=timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    elapsed_sec = (ref - CODA_BATCH_EPOCH_UTC).total_seconds()
    slot_sec = 4 * 86400
    slot_idx = int(elapsed_sec // slot_sec)
    batch = "A" if (slot_idx % 2 == 0) else "B"
    expiry = CODA_BATCH_EPOCH_UTC + timedelta(seconds=(slot_idx + 1) * slot_sec)
    return batch, expiry


def compute_tenet_expiry(now: Optional[datetime] = None) -> datetime:
    """Return next 4-day Ergo Glast Tenet weapon valence reset timestamp (UTC)."""
    ref = now or datetime.now(tz=timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    elapsed_sec = (ref - TENET_GLAST_EPOCH_UTC).total_seconds()
    slot_sec = 4 * 86400
    slot_idx = int(elapsed_sec // slot_sec)
    return TENET_GLAST_EPOCH_UTC + timedelta(seconds=(slot_idx + 1) * slot_sec)


def compute_bird3_shard_key(
    now: Optional[datetime] = None,
    *,
    wiki_shard_key: str = "",
) -> str:
    """Return Bird 3's active weekly Archon Shard key (`crimson` | `azure` | `amber`).

    Follows the official 3-week fixed cycle (`Crimson -> Azure -> Amber`) anchored to
    `2022-09-12 00:00 UTC` (index 0=Azure, 1=Amber, 2=Crimson), preferring a verified
    Wiki-parsed shard key when supplied.
    """
    wk = (wiki_shard_key or "").strip().lower()
    if wk in BIRD3_SHARD_LABELS:
        return wk
    ref = now or datetime.now(tz=timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    week_idx = int((ref - BIRD3_SHARD_EPOCH_UTC).total_seconds() // 604800)
    return BIRD3_SHARD_CYCLE[week_idx % 3]


def parse_wiki_bird3_shard(wikitext: str, *, now: Optional[datetime] = None) -> str:
    """Parse Bird 3's weekly Archon Shard rotation anchor & index mapping from Wiki `Bird_3`."""
    if not wikitext:
        return ""
    ref = now or datetime.now(tz=timezone.utc)
    if ref.tzinfo is None:
        ref = ref.replace(tzinfo=timezone.utc)
    epoch = BIRD3_SHARD_EPOCH_UTC
    m_ep = re.search(r"RotatingRewardsIndex[^\n]*?(\d{4})-(\d{1,2})-(\d{1,2})", wikitext)
    if m_ep:
        try:
            epoch = datetime(int(m_ep.group(1)), int(m_ep.group(2)), int(m_ep.group(3)), tzinfo=timezone.utc)
        except Exception:
            epoch = BIRD3_SHARD_EPOCH_UTC
    idx_map: Dict[int, str] = {}
    for m in re.finditer(
        r"(Azure|Amber|Crimson)\s*Archon\s*Shard[^\n]*?RotatingRewardsIndex[^\n]*?\|\s*(\d)\s*\|",
        wikitext,
        re.IGNORECASE,
    ):
        idx_map[int(m.group(2))] = m.group(1).lower()
    week_idx = int((ref - epoch).total_seconds() // 604800) % 3
    if week_idx in idx_map:
        return idx_map[week_idx]
    return BIRD3_SHARD_CYCLE[week_idx]


# ---- Localization Helpers ----

def localize_warframe_name(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt or lang not in ("zh_CN", "zh_TW"):
        return txt
    return WARFRAME_ZH.get(txt.lower(), txt)


_EXTRA_WEAPON_ZH_CACHE: Optional[Dict[str, str]] = None


def _lookup_extra_weapon_zh(compact_key: str) -> str:
    """Lazy fallback lookup from bundled `weapons_db.json` / `gear_drops_cache.json` for future Incarnon waves."""
    global _EXTRA_WEAPON_ZH_CACHE
    if _EXTRA_WEAPON_ZH_CACHE is None:
        mapping: Dict[str, str] = {}
        try:
            from src.gear_drop_data import GearDropRepository

            repo = GearDropRepository()
            repo.load_cache()
            for rec in getattr(repo, "_records", ()):
                en = str(getattr(rec, "name_en", "") or "").strip()
                zh = str(getattr(rec, "name_zh", "") or "").strip()
                if en and zh and zh.lower() != en.lower():
                    ck = re.sub(r"[\s_-]+", "", en).lower()
                    mapping.setdefault(ck, zh)
        except Exception:
            pass
        _EXTRA_WEAPON_ZH_CACHE = mapping
    return _EXTRA_WEAPON_ZH_CACHE.get(compact_key, "")


def localize_circuit_incarnon(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt:
        return ""
    compact = re.sub(r"[\s_-]+", "", txt).lower()
    ent = CIRCUIT_INCARNON_ZH.get(compact)
    if ent is not None:
        return ent[0] if lang in ("zh_CN", "zh_TW") else ent[1]
    if lang in ("zh_CN", "zh_TW"):
        extra_zh = _lookup_extra_weapon_zh(compact)
        if extra_zh:
            return extra_zh
    # Split camelCase fallback for English readability (e.g. "DualToxocyst" -> "Dual Toxocyst")
    spaced = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", txt)
    return spaced


def localize_valence_weapon(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt or lang not in ("zh_CN", "zh_TW"):
        return txt
    return VALENCE_WEAPON_ZH.get(txt.lower(), txt)


def resolve_element_style(raw_elem: str, lang: str = "zh_CN") -> Tuple[str, str, str]:
    """Return `(localized_name, bg_hex, fg_hex)` for a valence element."""
    key = (raw_elem or "").strip().lower()
    if key in ELEMENT_META:
        zh, bg, fg = ELEMENT_META[key]
        disp = zh if lang in ("zh_CN", "zh_TW") else raw_elem.strip().capitalize()
        return disp, bg, fg
    return (raw_elem or "-").strip(), "#475569", "#FFFFFF"


def localize_calendar_season(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt:
        return "1999 日历" if lang in ("zh_CN", "zh_TW") else "1999 Calendar"
    if lang in ("zh_CN", "zh_TW"):
        return CALENDAR_SEASON_ZH.get(txt.lower(), f"{txt} (1999)")
    return f"{txt.capitalize()} (1999)"


def localize_calendar_reward(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt or lang not in ("zh_CN", "zh_TW"):
        return txt
    low = txt.lower()
    if low in CALENDAR_REWARD_ZH:
        return CALENDAR_REWARD_ZH[low]
    # Handle "6,000 Endo" / "2000 x Kuva" / "200x Vosfor"
    m_kuva = re.match(r"^([\d,]+)\s*x?\s+kuva$", low)
    if m_kuva:
        return f"{m_kuva.group(1)} 赤毒"
    m_endo = re.match(r"^([\d,]+)\s*x?\s+endo$", low)
    if m_endo:
        return f"{m_endo.group(1)} 内融核心"
    m_vos = re.match(r"^([\d,]+)\s*x?\s+vosfor$", low)
    if m_vos:
        return f"{m_vos.group(1)} 荧尘"
    m_cred = re.match(r"^([\d,]+)\s*x?\s+credits$", low)
    if m_cred:
        return f"{m_cred.group(1)} 星币"
    return txt


def localize_descendia_mission(type_key: str, lang: str = "zh_CN") -> str:
    norm = re.sub(r"\s+", "", (type_key or "")).upper()
    if lang in ("zh_CN", "zh_TW") and norm in DESCENDIA_MISSION_ZH:
        return DESCENDIA_MISSION_ZH[norm]
    if norm.startswith("DT_"):
        return norm[3:].replace("_", " ").title()
    return (type_key or "").strip() or ("未知任务" if lang in ("zh_CN", "zh_TW") else "Unknown")


def localize_descendia_challenge(raw: str, lang: str = "zh_CN") -> str:
    txt = (raw or "").strip()
    if not txt:
        return ""
    if lang in ("zh_CN", "zh_TW"):
        compact = re.sub(r"[^a-zA-Z0-9]+", "", txt).lower()
        if compact in DESCENDIA_CHALLENGE_ZH:
            return DESCENDIA_CHALLENGE_ZH[compact]
    return re.sub(r"\bN\s*C_\s*", "", txt).strip()


# ---- Official Warframe Wiki Live Parser (Coda %, Tenet %, Descendia Rewards) ----

_WIKI_VALENCE_ROW_RE = re.compile(
    r"<tr>\s*<td>\s*(?:\{\{Weapon\|([^}|]+)(?:\|[^}]*)?\}\}|([^<]+?))\s*</td>\s*"
    r"<td>\s*\{\{D\|([^}|]+)(?:\|[^}]*)?\}\}\s*</td>\s*"
    r"<td>\s*\{\{ValenceBonusPercentageColor\|([0-9]+(?:\.[0-9]+)?)\}\}\s*</td>\s*</tr>",
    re.IGNORECASE,
)


def parse_wiki_valence_rows(wikitext: str) -> List[Dict[str, Any]]:
    """Extract `[{weapon, element, pct}, ...]` from official Warframe Wiki Coda / Tenet tables."""
    rows: List[Dict[str, Any]] = []
    for m in _WIKI_VALENCE_ROW_RE.finditer(wikitext or ""):
        weapon = (m.group(1) or m.group(2) or "").strip()
        element = (m.group(3) or "").strip()
        try:
            pct = float(m.group(4))
        except Exception:
            pct = None
        if weapon:
            rows.append({"weapon": weapon, "element": element, "pct": pct})
    return rows


def _clean_wiki_markup(text: str) -> str:
    s = (text or "").strip()
    if not s:
        return ""
    s = re.sub(
        r"\{\{(?:Resource|M|Weapon|Item|Mod|D|Arcane|Warframe|Icon|Link|Focus|Ability)\|([^}|]+)(?:\|[^}]*)?\}\}",
        r"\1",
        s,
        flags=re.IGNORECASE,
    )
    # Catch any remaining single-value template like {{Foo|Bar}} -> Bar
    s = re.sub(r"\{\{[A-Za-z0-9 _-]+\|([^}|]+)(?:\|[^}]*)?\}\}", r"\1", s)
    s = re.sub(r"\[\[(?:[^|\]]+\|)?([^\]]+)\]\]", r"\1", s)
    s = re.sub(r"''+", "", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def parse_wiki_descendia_meta(wikitext: str) -> Tuple[Optional[datetime], bool]:
    """Return `(week_of_utc, is_marked_outdated)` from the Descendia Wiki table header."""
    if not wikitext:
        return None, True
    idx = wikitext.find("Normal Reward")
    if idx < 0:
        return None, True
    header = wikitext[max(0, idx - 600) : idx + 200]
    marked_stale = bool(re.search(r"\{\{\s*UpdateMe\b", header, re.IGNORECASE))
    m = re.search(r"Week\s+Of\s*:\s*(\d{1,2})/(\d{1,2})/(\d{4})", header, re.IGNORECASE)
    if not m:
        m = re.search(r"This\s+Week's\s+Missions\s*\(\s*(\d{1,2})/(\d{1,2})/(\d{4})\s*\)", header, re.IGNORECASE)
    if not m:
        return None, marked_stale
    try:
        dt = datetime(int(m.group(3)), int(m.group(1)), int(m.group(2)), tzinfo=timezone.utc)
        return dt, marked_stale
    except Exception:
        return None, marked_stale


def parse_wiki_descendia_rewards(
    wikitext: str,
    *,
    expected_week_utc: Optional[datetime] = None,
) -> Dict[int, Tuple[str, str]]:
    """Extract `{floor_idx: (normal_reward, sp_reward)}` from the active Descendia Wiki table.

    When `expected_week_utc` is supplied, stale Wiki tables (marked `{{UpdateMe}}` or whose
    `Week Of:` date is >6 days away from `expected_week_utc`) are rejected so outdated
    previous-week drops are never displayed as this week's in-game rewards.
    """
    out: Dict[int, Tuple[str, str]] = {}
    if not wikitext:
        return out
    idx = wikitext.find("Normal Reward")
    if idx < 0:
        return out
    if expected_week_utc is not None:
        wk_dt, marked_stale = parse_wiki_descendia_meta(wikitext)
        if marked_stale:
            return out
        if wk_dt is not None and abs((expected_week_utc - wk_dt).total_seconds()) > 6 * 86400:
            return out
    table_chunk = wikitext[idx : idx + 6000]
    end_idx = table_chunk.find("|}")
    if end_idx > 0:
        table_chunk = table_chunk[:end_idx]
    for block in table_chunk.split("|-"):
        cells: List[str] = []
        for ln in block.splitlines():
            s = ln.strip()
            if not s.startswith("|") or s.startswith("|}"):
                continue
            for part in s[1:].split("||"):
                cells.append(part.strip())
        if len(cells) >= 6 and cells[0].isdigit():
            fl = int(cells[0])
            norm_r = _clean_wiki_markup(cells[4])
            sp_r = _clean_wiki_markup(cells[5])
            if norm_r or sp_r:
                out[fl] = (norm_r, sp_r)
    return out


ACRITHIS_OFFERING_META: Dict[str, Tuple[str, str, int]] = {
    # canonical_key_lower -> (zh_name, en_name, pathos_clamp_cost)
    "orokin reactor": ("奥罗金反应堆蓝图", "Orokin Reactor Blueprint", 20),
    "orokin catalyst": ("奥罗金催化剂蓝图", "Orokin Catalyst Blueprint", 20),
    "exilus warframe adapter": ("战甲特殊功能槽连接器", "Exilus Warframe Adapter", 20),
    "exilus weapon adapter": ("武器特殊功能槽连接器", "Exilus Weapon Adapter", 20),
    "primary arcane adapter": ("主要武器赋能槽连接器", "Primary Arcane Adapter", 25),
    "secondary arcane adapter": ("次要武器赋能槽连接器", "Secondary Arcane Adapter", 25),
    "forma": ("福马蓝图", "Forma Blueprint", 10),
    "melee riven mod": ("近战裂罅 Mod", "Melee Riven Mod", 15),
    "pistol riven mod": ("手枪裂罅 Mod", "Pistol Riven Mod", 15),
    "rifle riven mod": ("步枪裂罅 Mod", "Rifle Riven Mod", 15),
    "kitgun riven mod": ("组合枪裂罅 Mod", "Kitgun Riven Mod", 15),
    "zaw riven mod": ("Zaw 裂罅 Mod", "Zaw Riven Mod", 15),
    "shotgun riven mod": ("霰弹枪裂罅 Mod", "Shotgun Riven Mod", 15),
    "companion weapon riven mod": ("同伴武器裂罅 Mod", "Companion Weapon Riven Mod", 20),
    "10,000 kuva": ("10,000 赤毒", "10,000 Kuva", 10),
}


def parse_wiki_acrithis_offerings(
    wikitext: str,
    *,
    expected_week_utc: Optional[datetime] = None,
) -> List[str]:
    """Parse live weekly Acrithis items from `Acrithis/Current Offerings`.

    Returns `[]` if `AcrithisObserved` is missing or does NOT belong to `expected_week_utc`'s
    Monday 00:00 UTC reset week (so stale previous-week wares are never displayed).
    """
    if not wikitext:
        return []
    m_obs = re.search(r"\{\{\s*#vardefine\s*:\s*AcrithisObserved\s*\|\s*([^}]+?)\s*\}\}", wikitext, re.IGNORECASE)
    if not m_obs:
        return []
    obs_raw = m_obs.group(1).strip()
    obs_dt: Optional[datetime] = None
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            obs_dt = datetime.strptime(obs_raw, fmt).replace(tzinfo=timezone.utc)
            break
        except ValueError:
            continue
    if obs_dt is None:
        return []
    ref_dt = expected_week_utc or datetime.now(tz=timezone.utc)
    if current_weekly_reset_key(obs_dt) != current_weekly_reset_key(ref_dt):
        return []

    items: List[str] = []
    for idx in range(1, 8):
        m_it = re.search(
            rf"\{{\{{\s*#vardefine\s*:\s*AcrithisItem{idx}\s*\|\s*([^}}]+?)\s*\}}\}}",
            wikitext,
            re.IGNORECASE,
        )
        if m_it:
            val = m_it.group(1).strip()
            if val:
                items.append(val)
    return items


TAU_RESOURCE_ZH: Dict[str, str] = {
    "chips": "筹码",
    "hive-drowned core": "巢溺核心",
    "sentient vitalizer": "Sentient 活化剂",
    "distilled lashali": "提纯拉沙利",
    "hydraulystic fluid": "液力流体",
    "lastbloom signet": "末绽印记",
    "universal amniotika": "通用羊水",
    "chimeric distillate": "嵌合馏出物",
}

NATAHGASA_OFFERING_META: Dict[str, Tuple[str, str]] = {
    "omni forma": ("全能 Forma", "Omni Forma"),
    "umbra forma": ("暗影 Forma", "Umbra Forma"),
    "forma": ("福马", "Forma"),
    "archon shard": ("执刑官源力石", "Archon Shard"),
    "tauforged archon shard": ("陶融执刑官源力石", "Tauforged Archon Shard"),
    "crimson archon shard": ("深红执刑官源力石", "Crimson Archon Shard"),
    "azure archon shard": ("蔚蓝执刑官源力石", "Azure Archon Shard"),
    "amber archon shard": ("琥珀执刑官源力石", "Amber Archon Shard"),
    "emerald archon shard": ("翠绿执刑官源力石", "Emerald Archon Shard"),
    "topaz archon shard": ("黄玉执刑官源力石", "Topaz Archon Shard"),
    "violet archon shard": ("紫晶执刑官源力石", "Violet Archon Shard"),
    "tauforged crimson archon shard": ("陶融深红执刑官源力石", "Tauforged Crimson Archon Shard"),
    "tauforged azure archon shard": ("陶融蔚蓝执刑官源力石", "Tauforged Azure Archon Shard"),
    "tauforged amber archon shard": ("陶融琥珀执刑官源力石", "Tauforged Amber Archon Shard"),
    "tauforged emerald archon shard": ("陶融翠绿执刑官源力石", "Tauforged Emerald Archon Shard"),
    "tauforged topaz archon shard": ("陶融黄玉执刑官源力石", "Tauforged Topaz Archon Shard"),
    "tauforged violet archon shard": ("陶融紫晶执刑官源力石", "Tauforged Violet Archon Shard"),
    "riven splicer": ("裂罅熔接器", "Riven Splicer"),
    "veiled riven cipher": ("裂罅破解器", "Veiled Riven Cipher"),
    "riven cipher": ("裂罅破解器", "Riven Cipher"),
    "archgun arcane adapter": ("空战武器赋能槽连接器", "Archgun Arcane Adapter"),
    "exilus weapon adapter": ("武器特殊功能槽连接器", "Exilus Weapon Adapter"),
    "exilus warframe adapter": ("战甲特殊功能槽连接器", "Exilus Warframe Adapter"),
    "3-day mod drop chance booster": ("3 天 Mod 掉落几率加成", "3-Day Mod Drop Chance Booster"),
    "3 day mod drop chance booster": ("3 天 Mod 掉落几率加成", "3-Day Mod Drop Chance Booster"),
    "mod drop chance booster": ("3 天 Mod 掉落几率加成", "3-Day Mod Drop Chance Booster"),
    "3-day affinity booster": ("3 天经验值加成", "3-Day Affinity Booster"),
    "3 day affinity booster": ("3 天经验值加成", "3-Day Affinity Booster"),
    "3-day resource booster": ("3 天资源数量加成", "3-Day Resource Booster"),
    "3 day resource booster": ("3 天资源数量加成", "3-Day Resource Booster"),
    "3-day resource drop chance booster": ("3 天资源掉落几率加成", "3-Day Resource Drop Chance Booster"),
    "3 day resource drop chance booster": ("3 天资源掉落几率加成", "3-Day Resource Drop Chance Booster"),
    "3-day credit booster": ("3 天星币加成", "3-Day Credit Booster"),
    "3 day credit booster": ("3 天星币加成", "3-Day Credit Booster"),
    "vosfor cache": ("荧尘储藏箱", "Vosfor Cache"),
    "vosfor": ("荧尘", "Vosfor"),
    "kuva": ("赤毒", "Kuva"),
}


def _localize_natahgasa_item_name(raw_name: str) -> Tuple[str, str]:
    """Translate a Natahgasa Wiki offering display name (including `5 X 20000 Kuva` / `5 X Vosfor Cache`)."""
    txt = str(raw_name or "").strip()
    if not txt:
        return "", ""
    low = txt.lower()
    meta = NATAHGASA_OFFERING_META.get(low)
    if meta is not None:
        return meta
    # Handle "5 X 20000 Kuva" -> "20,000 赤毒 ×5（共 100,000 赤毒）"
    m_kuva = re.match(r"^(\d+)\s*[x×]\s*([\d,]+)\s+kuva$", low, re.IGNORECASE)
    if m_kuva:
        cnt = int(m_kuva.group(1))
        amt = int(m_kuva.group(2).replace(",", ""))
        total = cnt * amt
        return (
            f"{amt:,} 赤毒 ×{cnt}（共 {total:,} 赤毒）",
            f"{amt:,} Kuva ×{cnt} ({total:,} total)",
        )
    # Handle "5 X Vosfor Cache" -> "荧尘储藏箱 ×5"
    m_mult = re.match(r"^(\d+)\s*[x×]\s+(.+)$", txt, re.IGNORECASE)
    if m_mult:
        cnt = int(m_mult.group(1))
        base = m_mult.group(2).strip()
        b_zh, b_en = NATAHGASA_OFFERING_META.get(base.lower(), (base, base))
        return f"{b_zh} ×{cnt}", f"{b_en} ×{cnt}"
    return txt, txt


def _format_natahgasa_cost(
    currency1: str,
    cost1: str,
    currency2: str = "",
    cost2: str = "",
) -> Tuple[str, str]:
    """Format single or dual Tau resource costs in Chinese and English."""
    parts_zh: List[str] = []
    parts_en: List[str] = []
    for cur, amt in ((currency1, cost1), (currency2, cost2)):
        c_clean = str(cur or "").strip()
        a_clean = str(amt or "").strip()
        if not c_clean:
            continue
        c_zh = TAU_RESOURCE_ZH.get(c_clean.lower(), c_clean)
        try:
            a_fmt = f"{int(a_clean.replace(',', '')):,}"
        except ValueError:
            a_fmt = a_clean
        if a_fmt:
            parts_zh.append(f"{a_fmt} {c_zh}")
            parts_en.append(f"{a_fmt} {c_clean}")
        else:
            parts_zh.append(c_zh)
            parts_en.append(c_clean)
    if not parts_zh:
        return "Tau 区域资源", "Tau Resources"
    return " + ".join(parts_zh), " + ".join(parts_en)


def _parse_natahgasa_updated_date(raw_date: str, ref_dt: datetime) -> Optional[datetime]:
    """Parse Wiki updated date such as `December, 21st`, `December 21, 2026`, or `2026-12-21`."""
    cleaned = re.sub(r"(\d+)(?:st|nd|rd|th)\b", r"\1", (raw_date or "").strip(), flags=re.IGNORECASE)
    cleaned = re.sub(r",\s*", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return None
    for fmt in ("%B %d %Y", "%b %d %Y", "%Y-%m-%d", "%m/%d/%Y"):
        try:
            return datetime.strptime(cleaned, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    # Month + day without year (e.g. "December 21") -> pick nearest year to `ref_dt`
    for fmt in ("%B %d", "%b %d"):
        try:
            md = datetime.strptime(cleaned, fmt)
            candidates = []
            for yr in (ref_dt.year - 1, ref_dt.year, ref_dt.year + 1):
                try:
                    cand = datetime(yr, md.month, md.day, tzinfo=timezone.utc)
                    candidates.append((abs((cand - ref_dt).total_seconds()), cand))
                except ValueError:
                    continue
            if candidates:
                candidates.sort(key=lambda x: x[0])
                return candidates[0][1]
        except ValueError:
            continue
    return None


def parse_wiki_natahgasa_offerings(
    wikitext: str,
    *,
    expected_week_utc: Optional[datetime] = None,
) -> List[Dict[str, str]]:
    """Parse live weekly Natahgasa items from Wiki `Natahgasa` (`{{OfferingsBox|...}}`).

    Returns `[]` when the rotation date is missing or stale (outside `expected_week_utc`'s
    Monday 00:00 UTC reset week) so previous-week wares are never displayed.
    """
    if not wikitext:
        return []
    ref_dt = expected_week_utc or datetime.now(tz=timezone.utc)

    # 1. Verify the rotation's Updated date belongs to the current weekly reset window
    obs_dt: Optional[datetime] = None
    m_upd = re.search(
        r"Weekly\s+Rotation\s*[-–—]\s*Updated\s+([^\n|<]+)",
        wikitext,
        re.IGNORECASE,
    )
    if m_upd:
        obs_dt = _parse_natahgasa_updated_date(m_upd.group(1), ref_dt)
    else:
        m_var = re.search(
            r"\{\{\s*#vardefine\s*:\s*NatahgasaObserved\s*\|\s*([^}]+?)\s*\}\}",
            wikitext,
            re.IGNORECASE,
        )
        if m_var:
            obs_dt = _parse_natahgasa_updated_date(m_var.group(1), ref_dt)
    if obs_dt is None:
        return []
    if current_weekly_reset_key(obs_dt) != current_weekly_reset_key(ref_dt):
        return []

    # 2. Extract `{{OfferingsBox|icon|link|display|currency1|cost1|currency2=...|cost2=...}}`
    results: List[Dict[str, str]] = []
    for m_box in re.finditer(r"\{\{\s*OfferingsBox\s*\|([^}]+)\}\}", wikitext, re.IGNORECASE):
        raw_params = [p.strip() for p in m_box.group(1).split("|")]
        pos_args: List[str] = []
        kw_args: Dict[str, str] = {}
        for p in raw_params:
            if "=" in p:
                k, v = p.split("=", 1)
                kw_args[k.strip().lower()] = v.strip()
            else:
                pos_args.append(p)
        # Positional layout: [0]=icon, [1]=link_name, [2]=display_name, [3]=currency1, [4]=cost1
        if len(pos_args) < 3:
            continue
        display_name = pos_args[2] or pos_args[1]
        if not display_name:
            continue
        cur1 = pos_args[3] if len(pos_args) >= 4 else ""
        cost1 = pos_args[4] if len(pos_args) >= 5 else ""
        cur2 = kw_args.get("currency2", "")
        cost2 = kw_args.get("cost2", "")
        cost_zh, cost_en = _format_natahgasa_cost(cur1, cost1, cur2, cost2)
        results.append(
            {
                "name": display_name,
                "cost_zh": cost_zh,
                "cost_en": cost_en,
            }
        )
    return results


def fetch_wiki_weekly_extras(
    *,
    timeout: int = WIKI_FETCH_TIMEOUT_SEC,
    fetcher: Optional[Callable[[str, int], Dict[str, Any]]] = None,
    expected_week_utc: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Single batched Wiki API request fetching live Coda %, Tenet %, Acrithis & Bird 3 shard."""
    q = urllib.parse.urlencode(
        {
            "action": "query",
            "titles": "Coda_Weapons|Tenet_Weapons|Acrithis/Current_Offerings|Natahgasa|Bird_3",
            "prop": "revisions",
            "rvprop": "content",
            "rvslots": "main",
            "format": "json",
        }
    )
    url = f"{WIKI_API_URL}?{q}"

    def _default_get(u: str, to: int) -> Dict[str, Any]:
        req = urllib.request.Request(u, headers={"User-Agent": "Riven-Lens/3.0", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=to) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    data = (fetcher or _default_get)(url, timeout)
    pages = (data.get("query") or {}).get("pages") if isinstance(data, dict) else {}
    coda_rows: List[Dict[str, Any]] = []
    tenet_rows: List[Dict[str, Any]] = []
    desc_rewards: Dict[str, List[str]] = {}
    acrithis_items: List[str] = []
    natahgasa_items: List[Dict[str, str]] = []
    bird3_shard = ""
    ref_week = expected_week_utc or datetime.now(tz=timezone.utc)
    if isinstance(pages, dict):
        for p in pages.values():
            if not isinstance(p, dict):
                continue
            title = str(p.get("title") or "")
            revs = p.get("revisions") or []
            txt = ((revs[0].get("slots") or {}).get("main") or {}).get("*") if revs and isinstance(revs[0], dict) else ""
            if "Coda" in title:
                coda_rows = parse_wiki_valence_rows(txt)
            elif "Tenet" in title:
                tenet_rows = parse_wiki_valence_rows(txt)
            elif "Descendia" in title:
                for fl, pair in parse_wiki_descendia_rewards(txt, expected_week_utc=ref_week).items():
                    desc_rewards[str(fl)] = [pair[0], pair[1]]
            elif "Acrithis" in title:
                acrithis_items = parse_wiki_acrithis_offerings(txt, expected_week_utc=ref_week)
            elif "Natahgasa" in title:
                natahgasa_items = parse_wiki_natahgasa_offerings(txt, expected_week_utc=ref_week)
            elif "Bird 3" in title or "Bird_3" in title:
                bird3_shard = parse_wiki_bird3_shard(txt, now=ref_week)
    return {
        "coda": coda_rows,
        "tenet": tenet_rows,
        "descendia_rewards": desc_rewards,
        "acrithis_items": acrithis_items,
        "natahgasa_items": natahgasa_items,
        "bird3_shard": bird3_shard,
    }


def build_coda_and_tenet_rotations(
    wiki_extras: Optional[Dict[str, Any]],
    *,
    lang: str = "zh_CN",
    now: Optional[datetime] = None,
) -> Tuple[ValenceShopRotation, ValenceShopRotation]:
    """Construct Coda (Eleanor) & Tenet (Ergo Glast) shop rotations with live `%` when available."""
    batch, coda_exp = compute_coda_batch_and_expiry(now)
    tenet_exp = compute_tenet_expiry(now)

    raw_coda = (wiki_extras or {}).get("coda") if isinstance(wiki_extras, dict) else None
    raw_tenet = (wiki_extras or {}).get("tenet") if isinstance(wiki_extras, dict) else None

    # Build Coda offers (prefer live wiki rows filtered to the active A/B batch;
    # fall back to deterministic Batch A/B roster when offline)
    coda_weapons: List[ValenceWeaponOffer] = []
    coda_live = False
    active_roster = CODA_BATCH_A if batch == "A" else CODA_BATCH_B
    active_roster_low = {w.lower() for w in active_roster}
    if isinstance(raw_coda, list) and raw_coda:
        valid_coda = [row for row in raw_coda if isinstance(row, dict)]
        # Wiki wikitext embeds both Batch A and Batch B inside an `#ifeq`; keep only the active batch
        # when both batches are present (preserve small test lists as-is).
        if len(valid_coda) > len(active_roster):
            filtered_coda = [
                row for row in valid_coda
                if str(row.get("weapon") or "").strip().lower() in active_roster_low
            ]
            use_coda_rows = filtered_coda or valid_coda
        else:
            use_coda_rows = valid_coda
        coda_live = bool(use_coda_rows)
        for row in use_coda_rows:
            w_en = str(row.get("weapon") or "").strip()
            if not w_en:
                continue
            el_en = str(row.get("element") or "").strip()
            el_disp, el_bg, el_fg = resolve_element_style(el_en, lang)
            pct = row.get("pct")
            try:
                pct_val = float(pct) if pct is not None and str(pct).strip() != "" else None
            except (TypeError, ValueError):
                pct_val = None
            coda_weapons.append(
                ValenceWeaponOffer(
                    weapon_en=w_en,
                    weapon_zh=localize_valence_weapon(w_en, "zh_CN"),
                    element_en=el_en,
                    element_zh=el_disp,
                    element_bg=el_bg,
                    element_fg=el_fg,
                    bonus_pct=pct_val,
                )
            )
    else:
        for w_en in active_roster:
            coda_weapons.append(
                ValenceWeaponOffer(
                    weapon_en=w_en,
                    weapon_zh=localize_valence_weapon(w_en, "zh_CN"),
                )
            )

    coda_rot = ValenceShopRotation(
        shop_key="coda",
        vendor_zh="埃莉诺 · 终幕武器（霍瓦尼亚商场 · 10 活体心肌细胞）",
        vendor_en="Eleanor · Coda Weapons (Höllvania Mall · 10 Live Heartcells)",
        batch_label_zh=f"当前 {batch} 组",
        batch_label_en=f"Batch {batch}",
        expiry_utc=coda_exp,
        weapons=coda_weapons,
        has_live_pct=coda_live,
    )

    # Build Tenet offers (prefer live wiki rows; fall back to Ergo Glast's 5-weapon roster)
    tenet_weapons: List[ValenceWeaponOffer] = []
    tenet_live = False
    if isinstance(raw_tenet, list) and raw_tenet:
        valid_tenet = [row for row in raw_tenet if isinstance(row, dict)]
        tenet_live = bool(valid_tenet)
        for row in valid_tenet:
            w_en = str(row.get("weapon") or "").strip()
            if not w_en:
                continue
            el_en = str(row.get("element") or "").strip()
            el_disp, el_bg, el_fg = resolve_element_style(el_en, lang)
            pct = row.get("pct")
            try:
                pct_val = float(pct) if pct is not None and str(pct).strip() != "" else None
            except (TypeError, ValueError):
                pct_val = None
            tenet_weapons.append(
                ValenceWeaponOffer(
                    weapon_en=w_en,
                    weapon_zh=localize_valence_weapon(w_en, "zh_CN"),
                    element_en=el_en,
                    element_zh=el_disp,
                    element_bg=el_bg,
                    element_fg=el_fg,
                    bonus_pct=pct_val,
                )
            )
    else:
        for w_en in TENET_GLAST_WEAPONS:
            tenet_weapons.append(
                ValenceWeaponOffer(
                    weapon_en=w_en,
                    weapon_zh=localize_valence_weapon(w_en, "zh_CN"),
                )
            )

    tenet_rot = ValenceShopRotation(
        shop_key="tenet",
        vendor_zh="佩兰数列 · 信条武器（中继站 · 40 堕落全息密钥）",
        vendor_en="Ergo Glast · Tenet Weapons (Relay · 40 Corrupted Holokeys)",
        expiry_utc=tenet_exp,
        weapons=tenet_weapons,
        has_live_pct=tenet_live,
    )
    return coda_rot, tenet_rot


# ---- Complete Official Weekly-Limited Vendor Exchanges ----

def build_weekly_vendor_items(
    *,
    teshin_reward_zh: str = "",
    teshin_reward_en: str = "",
    teshin_cost: int = 0,
    acrithis_items: Optional[Sequence[str]] = None,
    natahgasa_items: Optional[Sequence[Any]] = None,
    bird3_shard_key: str = "",
) -> List[WeeklyVendorItem]:
    """Return all official Warframe weekly-limited vendor exchanges (reset Monday 00:00 UTC)."""
    t_zh = teshin_reward_zh or "本周钢铁之路精选奖励"
    t_en = teshin_reward_en or "Weekly Featured Steel Path Honor"
    t_cost_zh = f"{teshin_cost} 钢铁精华" if teshin_cost > 0 else "钢铁精华"
    t_cost_en = f"{teshin_cost} Steel Essence" if teshin_cost > 0 else "Steel Essence"
    b3_key = compute_bird3_shard_key(wiki_shard_key=bird3_shard_key)
    b3_zh, b3_en = BIRD3_SHARD_LABELS.get(b3_key, ("执刑官源力石", "Archon Shard"))

    items: List[WeeklyVendorItem] = [
        # 1. Iron Wake · Palladino (钢铁守望)
        WeeklyVendorItem("ironwake_riven", "ironwake", "钢铁守望 · 帕拉迪诺", "Iron Wake · Palladino", "地球 · 钢铁守望", "Earth · Iron Wake", "未开裂罅 Mod ×2", "Veiled Riven Mod ×2", "10 裂罅碎片/张", "10 Riven Slivers ea", "限 2 次/周", "2 / week"),
        WeeklyVendorItem("ironwake_cipher", "ironwake", "钢铁守望 · 帕拉迪诺", "Iron Wake · Palladino", "地球 · 钢铁守望", "Earth · Iron Wake", "裂罅破解器", "Riven Cipher", "20 裂罅碎片", "20 Riven Slivers", "限 1 次/周", "1 / week"),
        WeeklyVendorItem("ironwake_kuva", "ironwake", "钢铁守望 · 帕拉迪诺", "Iron Wake · Palladino", "地球 · 钢铁守望", "Earth · Iron Wake", "35,000 赤毒", "35,000 Kuva", "10 裂罅碎片", "10 Riven Slivers", "限 1 次/周", "1 / week"),
        WeeklyVendorItem("ironwake_credits", "ironwake", "钢铁守望 · 帕拉迪诺", "Iron Wake · Palladino", "地球 · 钢铁守望", "Earth · Iron Wake", "150,000 星币", "150,000 Credits", "5 裂罅碎片", "5 Riven Slivers", "限 1 次/周", "1 / week"),
        WeeklyVendorItem("ironwake_endo", "ironwake", "钢铁守望 · 帕拉迪诺", "Iron Wake · Palladino", "地球 · 钢铁守望", "Earth · Iron Wake", "6,000 内融核心", "6,000 Endo", "5 裂罅碎片", "5 Riven Slivers", "限 1 次/周", "1 / week"),
    ]

    # 2. Acrithis (言录使) — ONLY show live verified current-week rotating items;
    # if unupdated, UI displays a clean `未更新` card with zero placeholder items.
    live_ac = [str(x).strip() for x in (acrithis_items or []) if str(x).strip()]
    if live_ac:
        for idx, raw_name in enumerate(live_ac, start=1):
            meta = ACRITHIS_OFFERING_META.get(raw_name.lower())
            if meta is not None:
                zh_nm, en_nm, clamps = meta
            else:
                zh_nm, en_nm, clamps = raw_name, raw_name, 20
            items.append(
                WeeklyVendorItem(
                    f"acrithis_rot_{idx}",
                    "acrithis",
                    "言录使",
                    "Acrithis",
                    "双衍王境 / 居住舱",
                    "Duviri / Dormizone",
                    zh_nm,
                    en_nm,
                    f"{clamps} 苦栓",
                    f"{clamps} Pathos Clamps",
                    "限 1 次/周",
                    "1 / week",
                )
            )
        items.append(
            WeeklyVendorItem("acrithis_kuva_husk", "acrithis", "言录使", "Acrithis", "双衍王境 / 居住舱", "Duviri / Dormizone", "14,000 赤毒 ×3（共 42,000 赤毒）", "14,000 Kuva ×3 (42,000 total)", "25 蜘蛛壳/次", "25 Scuttler Husks ea", "限 3 次/周", "3 / week")
        )

    items.extend(
        [
            # 3. Archimedean Yonta (扬塔)
            WeeklyVendorItem("yonta_kuva", "yonta", "扬塔", "Archimedean Yonta", "扎里曼 · 羽化之穹", "Zariman · Chrysalith", "35,000 赤毒", "35,000 Kuva", "5 虚空羽翎·羽冠", "5 Voidplume Pinions", "限 1 次/周", "1 / week"),
            # 4. Bird 3 (鸟三 — weekly Crimson -> Azure -> Amber Archon Shard rotation)
            WeeklyVendorItem("bird3_shard", "bird3", "鸟三", "Bird 3", "火卫二 · 解剖圣所", "Deimos · Sanctum Anatomica", b3_zh, b3_en, "30,000 科维兽声望", "30,000 Cavia Standing", "限 1 次/周", "1 / week"),
            # 5. Cephalon Melica (中枢梅利卡)
            WeeklyVendorItem("melica_kuva", "melica", "中枢梅利卡", "Cephalon Melica", "尤万峰 / 扎里曼", "Yuvan Peak / Zariman", "10,500 赤毒 ×4（共 42,000 赤毒）", "10,500 Kuva ×4 (42,000 total)", "150 熵能赤毒/次", "150 Entropic Kuva ea", "限 4 次/周", "4 / week"),
            # 6. Teshin (泰辛 · 钢铁之路荣誉)
            WeeklyVendorItem("teshin_featured", "teshin", "泰辛 · 钢铁之路", "Teshin (Steel Path Honors)", "任意中继站", "Any Relay", t_zh, t_en, t_cost_zh, t_cost_en, "限 1 次/周", "1 / week"),
            WeeklyVendorItem("teshin_cipher", "teshin", "泰辛 · 钢铁之路", "Teshin (Steel Path Honors)", "任意中继站", "Any Relay", "裂罅破解器", "Riven Cipher", "20 钢铁精华", "20 Steel Essence", "限 1 次/周", "1 / week"),
            WeeklyVendorItem("teshin_kuva", "teshin", "泰辛 · 钢铁之路", "Teshin (Steel Path Honors)", "任意中继站", "Any Relay", "10,000 赤毒 ×25（共 250,000 赤毒）", "10,000 Kuva ×25 (250,000 total)", "15 钢铁精华/次", "15 Steel Essence ea", "限 25 次/周", "25 / week"),
            # 7. Flare (弗莱尔 · 1999)
            WeeklyVendorItem("flare_kuva", "flare", "弗莱尔", "Flare", "1999 · 霍瓦尼亚中央商场", "1999 · Höllvania Mall", "14,000 赤毒 ×3（共 42,000 赤毒）", "14,000 Kuva ×3 (42,000 total)", "100 跳动心弦/次", "100 Beating Heartstrings ea", "限 3 次/周", "3 / week"),
            # 8. Nightcap (夜帽 · 福尔图纳)
            WeeklyVendorItem("nightcap_kuva", "nightcap", "夜帽", "Nightcap", "金星 · 福尔图纳", "Venus · Fortuna", "14,000 赤毒 ×3（共 42,000 赤毒）", "14,000 Kuva ×3 (42,000 total)", "75 铁离石/次", "75 Fergolyte ea", "限 3 次/周", "3 / week"),
            # 9. Aspirant Zorba (见习生佐巴 · 中继站)
            WeeklyVendorItem("zorba_kuva", "zorba", "见习生佐巴", "Aspirant Zorba", "中继站", "Relays", "6,000 赤毒 ×7（共 42,000 赤毒）", "6,000 Kuva ×7 (42,000 total)", "500 墨痕/次", "500 Atramentum ea", "限 7 次/周", "7 / week"),
            # 10. Hunhow (浑郝 · 庞蒂斯塔)
            WeeklyVendorItem("hunhow_kuva", "hunhow", "浑郝", "Hunhow", "庞蒂斯塔", "Pontis Tower", "17,000 赤毒 ×3（共 51,000 赤毒）", "17,000 Kuva ×3 (51,000 total)", "35 猩红天赋 + 35 翠绿天赋/次", "35 Crimson + 35 Emerald Talents ea", "限 3 次/周", "3 / week"),
            # 11. Catulast (卡图拉斯特 · 世界播种器绿洲 — 3 independent weekly Aya bundles, 450 Distilled Lashali total)
            WeeklyVendorItem(
                "catulast_aya_5",
                "catulast",
                "世界播种器绿洲 · 卡图拉斯特",
                "World-Seeder Oasis · Catulast",
                "Tau · 佩里塔 · 世界播种器绿洲",
                "Tau · Perita · World-Seeder Oasis",
                "阿耶精华 ×5",
                "Aya ×5",
                "提纯拉沙利 ×待核实（3档共450）",
                "Distilled Lashali ×TBD (450 total)",
                "限 1 次/周",
                "1 / week",
            ),
            WeeklyVendorItem(
                "catulast_aya_10",
                "catulast",
                "世界播种器绿洲 · 卡图拉斯特",
                "World-Seeder Oasis · Catulast",
                "Tau · 佩里塔 · 世界播种器绿洲",
                "Tau · Perita · World-Seeder Oasis",
                "阿耶精华 ×10",
                "Aya ×10",
                "提纯拉沙利 ×待核实（3档共450）",
                "Distilled Lashali ×TBD (450 total)",
                "限 1 次/周",
                "1 / week",
            ),
            WeeklyVendorItem(
                "catulast_aya_15",
                "catulast",
                "世界播种器绿洲 · 卡图拉斯特",
                "World-Seeder Oasis · Catulast",
                "Tau · 佩里塔 · 世界播种器绿洲",
                "Tau · Perita · World-Seeder Oasis",
                "阿耶精华 ×15",
                "Aya ×15",
                "提纯拉沙利 ×待核实（3档共450）",
                "Distilled Lashali ×TBD (450 total)",
                "限 1 次/周",
                "1 / week",
            ),
        ]
    )

    # 12. Natahgasa (娜塔喀萨 · Tau 终局周常商店) — ONLY show live fetched current-week items;
    # when upstream/Wiki has no current-week rotation data, omit Natahgasa cleanly.
    for idx, entry in enumerate(natahgasa_items or [], start=1):
        if isinstance(entry, dict):
            raw_name = str(entry.get("name") or "").strip()
            cost_zh = str(entry.get("cost_zh") or "").strip() or "Tau 区域资源"
            cost_en = str(entry.get("cost_en") or "").strip() or "Tau Resources"
        else:
            raw_name = str(entry or "").strip()
            cost_zh, cost_en = "Tau 区域资源", "Tau Resources"
        if not raw_name:
            continue
        zh_nm, en_nm = _localize_natahgasa_item_name(raw_name)
        items.append(
            WeeklyVendorItem(
                f"natahgasa_rot_{idx}",
                "natahgasa",
                "娜塔喀萨 · 周常商店",
                "Natahgasa · Weekly Shop",
                "Tau · 娜塔喀萨（需焚市联盟 5 级）",
                "Tau · Natahgasa (Fornax Alliance Rank 5)",
                zh_nm,
                en_nm,
                cost_zh,
                cost_en,
                "限 1 次/周",
                "1 / week",
            )
        )

    return items


# ---- Persisted Weekly Claim Store (auto-resets every Monday 00:00 UTC) ----

class WeeklyVendorClaimStore:
    """Persists claimed weekly vendor item IDs keyed by Monday UTC reset week."""

    def __init__(self, path: Optional[str | Path] = None) -> None:
        self._path: Optional[Path] = Path(path) if path is not None else None
        self._week_key: str = ""
        self._claimed: set[str] = set()
        self._load()

    def _load(self) -> None:
        if self._path is None or not self._path.is_file():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._week_key = str(raw.get("week_key") or "").strip()
                items = raw.get("claimed_ids")
                if isinstance(items, list):
                    self._claimed = {str(x).strip() for x in items if str(x).strip()}
        except Exception:
            self._week_key = ""
            self._claimed = set()

    def _save(self) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps(
                    {"week_key": self._week_key, "claimed_ids": sorted(self._claimed)},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            tmp.replace(self._path)
        except Exception:
            pass

    def _ensure_week(self, week_key: Optional[str] = None) -> str:
        cur = week_key or current_weekly_reset_key()
        if self._week_key != cur:
            self._week_key = cur
            self._claimed.clear()
            self._save()
        return cur

    def is_claimed(self, item_id: str, *, week_key: Optional[str] = None) -> bool:
        self._ensure_week(week_key)
        return item_id in self._claimed

    def claimed_ids(self, *, week_key: Optional[str] = None) -> set[str]:
        self._ensure_week(week_key)
        return set(self._claimed)

    def mark_claimed(self, item_id: str, *, week_key: Optional[str] = None) -> None:
        self._ensure_week(week_key)
        self._claimed.add(item_id)
        self._save()

    def unmark_claimed(self, item_id: str, *, week_key: Optional[str] = None) -> None:
        self._ensure_week(week_key)
        self._claimed.discard(item_id)
        self._save()

    def reset_week(self, *, week_key: Optional[str] = None) -> None:
        self._week_key = week_key or current_weekly_reset_key()
        self._claimed.clear()
        self._save()


DEFAULT_TASK_COMPLETIONS_FILENAME = "worldstate_completed_tasks.json"


def get_task_completions_path() -> Path:
    return resolve_user_config_path(DEFAULT_TASK_COMPLETIONS_FILENAME)


class WorldstateTaskCompletionStore:
    """Persists completed Daily/Weekly/Nightwave/Alert/Invasion task IDs with automatic UTC expiry."""

    def __init__(self, path: Optional[str | Path] = None) -> None:
        self._path: Optional[Path] = Path(path) if path is not None else None
        self._entries: Dict[str, str] = {}  # task_key -> expiry ISO-8601 UTC string
        self._load()

    @staticmethod
    def _parse_iso(raw: str) -> Optional[datetime]:
        s = (raw or "").strip()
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

    def _load(self) -> None:
        if self._path is None or not self._path.is_file():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                comp = raw.get("completed")
                if isinstance(comp, dict):
                    self._entries = {
                        str(k).strip(): str(v or "").strip()
                        for k, v in comp.items()
                        if str(k).strip()
                    }
        except Exception:
            self._entries = {}

    def _save(self) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(
                json.dumps({"completed": dict(sorted(self._entries.items()))}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            tmp.replace(self._path)
        except Exception:
            pass

    def prune_expired(self, *, now: Optional[datetime] = None) -> int:
        ref = now or datetime.now(tz=timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        removed = 0
        for key in list(self._entries.keys()):
            exp = self._parse_iso(self._entries[key])
            if exp is not None and exp <= ref:
                self._entries.pop(key, None)
                removed += 1
        if removed > 0:
            self._save()
        return removed

    def is_completed(self, task_key: str, *, now: Optional[datetime] = None) -> bool:
        key = str(task_key or "").strip()
        if not key or key not in self._entries:
            return False
        exp = self._parse_iso(self._entries[key])
        if exp is not None:
            ref = now or datetime.now(tz=timezone.utc)
            if ref.tzinfo is None:
                ref = ref.replace(tzinfo=timezone.utc)
            if exp <= ref:
                self._entries.pop(key, None)
                self._save()
                return False
        return True

    def completed_ids(self, *, now: Optional[datetime] = None) -> set[str]:
        self.prune_expired(now=now)
        return set(self._entries.keys())

    def mark_completed(
        self,
        task_key: str,
        *,
        expiry_utc: Optional[datetime] = None,
        now: Optional[datetime] = None,
    ) -> None:
        key = str(task_key or "").strip()
        if not key:
            return
        ref = now or datetime.now(tz=timezone.utc)
        if ref.tzinfo is None:
            ref = ref.replace(tzinfo=timezone.utc)
        exp = expiry_utc
        if exp is None:
            exp = ref + timedelta(days=7)
        elif exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        else:
            exp = exp.astimezone(timezone.utc)
        self._entries[key] = exp.strftime("%Y-%m-%dT%H:%M:%SZ")
        self._save()

    def unmark_completed(self, task_key: str) -> None:
        key = str(task_key or "").strip()
        if key in self._entries:
            self._entries.pop(key, None)
            self._save()

    def clear_all(self) -> None:
        self._entries.clear()
        self._save()
