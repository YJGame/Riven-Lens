"""Warframe Arbitration schedule client, S/A/B/C/D efficiency rating map, and server-time alignment.

Data source: `https://browse.wf/arbys.txt` (deterministic hourly `<unix_epoch>,<SolNode>` schedule).

Design guarantees:
  - Pure stdlib networking (`urllib.request`, `email.utils`, `json`, `bisect`), zero extra dependencies.
  - All network I/O is designed to run inside a background `QThread` (never called on the Qt GUI thread).
  - Server-time alignment & real-time validation via HTTP `Date` header (`clock_offset_sec`), protecting
    against local Windows system clock drift and validating strict hourly slot boundaries.
  - Built-in 88-node Arbitration metadata + community-meta S / A / B / C / D efficiency tier dictionary,
    with automatic mission-type fallback for future DE Star Chart additions.
  - Atomic local disk cache (`data/arbitration_cache.json`) for instant load & offline resilience.
"""

from __future__ import annotations

import bisect
import email.utils
import json
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from src.data_updater import get_data_dir
from src.dummy_proof import format_friendly_network_error
from src.worldstate_client import localize_faction, localize_mission_type

ARBITRATION_SCHEDULE_URL = "https://browse.wf/arbys.txt"
DEFAULT_ARBITRATION_CACHE_FILENAME = "arbitration_cache.json"
DEFAULT_SLOT_DURATION_SEC = 3600
CLOCK_SKEW_WARN_THRESHOLD_SEC = 5.0
CACHE_FRESH_TTL_SEC = 6 * 3600  # Schedule covers years; refresh silently at most every 6h unless user clicks Refresh

TIER_ORDER: Tuple[str, ...] = ("S", "A", "B", "C", "D")

TIER_META: Dict[str, Dict[str, str]] = {
    "S": {
        "bg": "#D97706",
        "border": "#F59E0B",
        "fg": "#FFFFFF",
        "label_zh": "S 级 · 神图速刷",
        "label_en": "S Tier · Top Meta",
        "desc_zh": "紧凑小图防御/拦截/洪流，刷怪密度极高，生命精华与赤毒效率天花板。",
        "desc_en": "Compact top-meta Defense / Interception / Void Cascade with peak Vitus Essence per hour.",
    },
    "A": {
        "bg": "#7C3AED",
        "border": "#A855F7",
        "fg": "#FFFFFF",
        "label_zh": "A 级 · 高效推荐",
        "label_en": "A Tier · High Efficiency",
        "desc_zh": "较快小中型防御、黑暗地带挖掘、中断或元素转换，刷精华体验优秀。",
        "desc_en": "Fast Defense, Dark Sector Excavation, Disruption, or Alchemy with strong Vitus rates.",
    },
    "B": {
        "bg": "#0284C7",
        "border": "#38BDF8",
        "fg": "#FFFFFF",
        "label_zh": "B 级 · 常规可用",
        "label_en": "B Tier · Solid",
        "desc_zh": "地形偏大或常规挖掘/资源回收，组队可刷但略慢于 S/A 神图。",
        "desc_en": "Larger tilesets, standard Excavation, or Infested Salvage — playable but below S/A pace.",
    },
    "C": {
        "bg": "#475569",
        "border": "#64748B",
        "fg": "#F8FAFC",
        "label_zh": "C 级 · 效率偏低",
        "label_en": "C Tier · Slow",
        "desc_zh": "生存/镜像防御/虚空决战等固定时长任务，每轮 5 分钟，单位时间收益较低。",
        "desc_en": "Time-gated Survival / Mirror Defense / Void Armageddon (~5m/rotation, lower Vitus/hr).",
    },
    "D": {
        "bg": "#991B1B",
        "border": "#EF4444",
        "fg": "#FFFFFF",
        "label_zh": "D 级 · 不推荐",
        "label_en": "D Tier · Skip",
        "desc_zh": "天王星四点换位超大防御或叛逃护送任务，节奏极慢且易卡怪，建议跳过等下轮。",
        "desc_en": "Massive Uranus multi-point Defense or Defection escorts — very slow, best skipped.",
    },
}


@dataclass(frozen=True)
class ArbitrationNodeMeta:
    """Static metadata + efficiency rating for a Star Chart Arbitration node."""

    node_code: str
    node_en: str
    node_zh: str
    planet_en: str
    planet_zh: str
    mission_type: str
    faction: str
    tier: str
    is_dark_sector: bool = False
    reason_zh: str = ""
    reason_en: str = ""

    def display_node(self, lang: str = "zh_CN") -> str:
        if lang in ("zh_CN", "zh_TW"):
            return f"{self.node_zh} ({self.planet_zh})"
        return f"{self.node_en} ({self.planet_en})"

    def display_mission(self, lang: str = "zh_CN") -> str:
        base = localize_mission_type(self.mission_type, lang)
        if self.is_dark_sector:
            return f"黑暗地带·{base}" if lang in ("zh_CN", "zh_TW") else f"Dark Sector {base}"
        return base

    def display_faction(self, lang: str = "zh_CN") -> str:
        return localize_faction(self.faction, lang)


def _n(
    code: str,
    node_en: str,
    planet_en: str,
    planet_zh: str,
    mission_type: str,
    faction: str,
    tier: str,
    *,
    node_zh: Optional[str] = None,
    dark: bool = False,
    rzh: str = "",
    ren: str = "",
) -> Tuple[str, ArbitrationNodeMeta]:
    return (
        code,
        ArbitrationNodeMeta(
            node_code=code,
            node_en=node_en,
            node_zh=node_zh or node_en,
            planet_en=planet_en,
            planet_zh=planet_zh,
            mission_type=mission_type,
            faction=faction,
            tier=tier,
            is_dark_sector=dark,
            reason_zh=rzh,
            reason_en=ren,
        ),
    )


# Built-in 88-node Arbitration metadata & community-meta S / A / B / C / D efficiency dictionary
ARBITRATION_NODE_DB: Dict[str, ArbitrationNodeMeta] = dict(
    [
        # ---- S Tier (16 top-meta compact Defense / Interception / Void Cascade nodes) ----
        _n("SolNode149", "Casta", "Ceres", "谷神星", "Defense", "Grineer", "S", rzh="谷神星紧凑小图防御 · 公认生命精华效率榜首神图", ren="Compact Ceres Defense — #1 Vitus Essence farm"),
        _n("SolNode147", "Cinxia", "Ceres", "谷神星", "Interception", "Grineer", "S", rzh="谷神星小图拦截 · 刷怪集中，顶尖速刷神图", ren="Compact Ceres Interception — top-tier Vitus farm"),
        _n("SolNode224", "Odin", "Mercury", "水星", "Interception", "Grineer", "S", rzh="水星紧凑拦截 · 低起手等级+高刷新密度", ren="Compact Mercury Interception — top Vitus rate"),
        _n("ClanNode22", "Seimeni", "Ceres", "谷神星", "Defense", "Infested", "S", dark=True, rzh="谷神星黑暗地带小图防御 · 高密度近战怪速刷极快", ren="Ceres Dark Sector Defense — ultra-fast Infested waves"),
        _n("ClanNode8", "Kadesh", "Mars", "火星", "Defense", "Infested", "S", dark=True, rzh="火星黑暗地带小图防御 · 地形方正无死角", ren="Mars Dark Sector Defense — tight open tile"),
        _n("SolNode195", "Hydron", "Sedna", "赛德娜", "Defense", "Grineer", "S", rzh="赛德娜经典小图防御 · 刷新极快、全图火力覆盖", ren="Classic compact Sedna Defense — fast clear"),
        _n("SolNode42", "Helene", "Saturn", "土星", "Defense", "Grineer", "S", rzh="土星紧凑小图防御（同 Hydron 地形）· 极高效率", ren="Compact Saturn Defense (Hydron tile) — fast waves"),
        _n("SolNode211", "Ose", "Europa", "欧罗巴", "Interception", "Corpus", "S", rzh="欧罗巴小图拦截 · 视野通透、无人机刷新极密", ren="Compact Europa Interception — dense drone spawns"),
        _n("SolNode23", "Cytherean", "Venus", "金星", "Interception", "Corpus", "S", rzh="金星紧凑拦截 · 占点近且输出覆盖顺畅", ren="Compact Venus Interception — tight capture points"),
        _n("SolNode172", "Xini", "Eris", "阋神星", "Interception", "Infested", "S", rzh="阋神星四点紧凑拦截 · 极易控场与高频刷怪", ren="Tight Eris Interception — effortless full-map control"),
        _n("SolNode25", "Callisto", "Jupiter", "木星", "Interception", "Corpus", "S", rzh="木星开阔拦截 · 刷怪流畅，高效轮换", ren="Open Jupiter Interception — steady high drone density"),
        _n("SolNode43", "Cerberus", "Pluto", "冥王星", "Interception", "Corpus", "S", rzh="冥王星高刷拦截 · 单位时间精华产量高", ren="High-spawn Pluto Interception — strong Vitus yield"),
        _n("SolNode18", "Rhea", "Saturn", "土星", "Interception", "Grineer", "S", rzh="土星拦截 · 刷怪密度高，适合速刷队伍", ren="Saturn Interception — high spawn rate for squads"),
        _n("SolNode185", "Berehynia", "Sedna", "赛德娜", "Interception", "Grineer", "S", rzh="赛德娜开阔拦截 · 视野极佳、清怪迅速", ren="Open Sedna Interception — clear sightlines"),
        _n("SolNode412", "Mithra", "Void", "虚空", "Interception", "Orokin", "S", rzh="虚空紧凑拦截 · 顺带产出虚空掉落，效率出色", ren="Compact Void Interception — fast rotations"),
        _n("SolNode232", "Tuvul Commons", "Zariman", "扎里曼", "Void Cascade", "Crossfire", "S", node_zh="涂沃主厅", rzh="扎里曼虚空洪流 · 极速轮换 + 赋能双收益神图", ren="Zariman Void Cascade — rapid rotations + Arcanes"),
        # ---- A Tier (27 high-efficiency Defense / Dark Sector Excavation / Disruption / Flood / Alchemy) ----
        _n("ClanNode24", "Sechura", "Pluto", "冥王星", "Defense", "Infested", "A", dark=True, rzh="冥王星黑暗地带防御 · Infested 冲锋清怪快", ren="Pluto Dark Sector Defense — fast Infested rush"),
        _n("ClanNode4", "Sinai", "Jupiter", "木星", "Defense", "Infested", "A", dark=True, rzh="木星黑暗地带防御 · 视野开阔效率高", ren="Jupiter Dark Sector Defense — fast wave pace"),
        _n("ClanNode2", "Coba", "Earth", "地球", "Defense", "Infested", "A", dark=True, rzh="地球黑暗地带防御 · 小图易守高效", ren="Earth Dark Sector Defense — compact and quick"),
        _n("ClanNode0", "Romula", "Venus", "金星", "Defense", "Infested", "A", dark=True, rzh="金星黑暗地带防御 · 刷怪连贯效率佳", ren="Venus Dark Sector Defense — steady fast waves"),
        _n("ClanNode18", "Akkad", "Eris", "阋神星", "Defense", "Infested", "A", dark=True, rzh="阋神星经典黑暗地带防御 · 刷怪集中省心", ren="Classic Eris Dark Sector Defense — clustered spawns"),
        _n("SolNode164", "Kala-azar", "Eris", "阋神星", "Defense", "Infested", "A", rzh="阋神星小图防御 · 与 Akkad 同地形，清怪高效", ren="Eris Infested Defense (Akkad tile) — rapid waves"),
        _n("SolNode130", "Lares", "Mercury", "水星", "Defense", "Grineer", "A", rzh="水星小图防御 · 路线短，组队清怪极顺", ren="Compact Mercury Defense — short enemy paths"),
        _n("SolNode46", "Spear", "Mars", "火星", "Defense", "Grineer", "A", rzh="火星露天防御 · 视野开阔、清怪快", ren="Open Mars Defense — strong sightlines"),
        _n("SolNode26", "Lith", "Earth", "地球", "Defense", "Grineer", "A", rzh="地球常规小图防御 · 节奏流畅", ren="Earth Defense — smooth and compact"),
        _n("SolNode125", "Io", "Jupiter", "木星", "Defense", "Corpus", "A", rzh="木星小图防御 · 视野佳、波次推进迅速", ren="Jupiter Defense — open central platform"),
        _n("SolNode22", "Tessera", "Venus", "金星", "Defense", "Corpus", "A", rzh="金星防御 · 地形规整效率高", ren="Venus Defense — clean layout"),
        _n("SettlementNode11", "Gulliver", "Phobos", "火卫一", "Defense", "Corpus", "A", rzh="火卫一防御 · 中小图清怪节奏快", ren="Phobos Defense — quick wave clears"),
        _n("SolNode402", "Taranis", "Void", "虚空", "Defense", "Orokin", "A", rzh="虚空防御 · 四向刷怪清晰，激光塔辅助清怪", ren="Void Defense — predictable four-lane spawns"),
        _n("SolNode408", "Belenus", "Void", "虚空", "Defense", "Orokin", "A", rzh="虚空高阶防御 · 地形紧凑效率优秀", ren="High-tier Void Defense — compact layout"),
        _n("SolNode106", "Alator", "Mars", "火星", "Interception", "Grineer", "A", rzh="火星拦截 · 视野良好，刷精华效率优秀", ren="Mars Interception — solid Vitus pace"),
        _n("SolNode85", "Gaia", "Earth", "地球", "Interception", "Grineer", "A", rzh="地球拦截 · 点位适中、容易全图控场", ren="Earth Interception — comfortable map control"),
        _n("ClanNode25", "Hieracon", "Pluto", "冥王星", "Excavation", "Infested", "A", dark=True, rzh="冥王星黑暗地带挖掘 · 双挖节奏快，内融核心丰厚", ren="Pluto Dark Sector Excavation — fast dual-excavator runs"),
        _n("ClanNode7", "Cholistan", "Europa", "欧罗巴", "Excavation", "Infested", "A", dark=True, rzh="欧罗巴黑暗地带挖掘 · 电池怪充足，双挖高效", ren="Europa Dark Sector Excavation — fast rotation pace"),
        _n("ClanNode3", "Tikal", "Earth", "地球", "Excavation", "Infested", "A", dark=True, rzh="地球黑暗地带挖掘 · 节奏流畅、内融核心产出稳", ren="Earth Dark Sector Excavation — solid Endo + Vitus"),
        _n("SolNode308", "Apollo", "Lua", "月球", "Disruption", "Corpus", "A", rzh="月球中断 · 高速轮换 + 顺带产出后纪遗物", ren="Lua Disruption — rapid rotations + Axi Relics"),
        _n("ClanNode16", "Ur", "Uranus", "天王星", "Disruption", "Infested", "A", dark=True, rzh="天王星黑暗地带中断 · 地形紧凑推进极快", ren="Uranus Dark Sector Disruption — fast conduit clears"),
        _n("SolNode30", "Olympus", "Mars", "火星", "Disruption", "Grineer", "A", rzh="火星中断 · 节奏可控、单刷组队均高效", ren="Mars Disruption — strong solo or squad pace"),
        _n("SolNode177", "Kappa", "Sedna", "赛德娜", "Disruption", "Grineer", "A", rzh="赛德娜中断 · 轮换迅速，高效稳定", ren="Sedna Disruption — fast reliable rotations"),
        _n("SolNode118", "Laomedeia", "Neptune", "海王星", "Disruption", "Corpus", "A", rzh="海王星中断 · 轮换节奏快", ren="Neptune Disruption — quick conduit pace"),
        _n("SolNode87", "Ganymede", "Jupiter", "木星", "Disruption", "Corpus", "A", rzh="木星中断 · 刷怪连贯、轮换较快", ren="Jupiter Disruption — fast rotations"),
        _n("SolNode230", "Everview Arc", "Zariman", "扎里曼", "Void Flood", "Crossfire", "A", node_zh="永视弧域", rzh="扎里曼虚空覆涌 · 机动清裂口极快，轮换紧凑", ren="Zariman Void Flood — fast mobile rotations"),
        _n("SolNode718", "Cambire", "Deimos", "火卫二", "Alchemy", "The Murmur", "A", node_zh="异化区", rzh="解剖圣所元素转换 · 组队丢瓶推进快、刷怪密", ren="Sanctum Alchemy — dense Murmur spawns"),
        # ---- B Tier (14 medium/larger Defense, standard Excavation, Infested Salvage) ----
        _n("ClanNode15", "Sangeru", "Sedna", "赛德娜", "Defense", "Infested", "B", dark=True, rzh="赛德娜黑暗地带防御 · 地形稍大，偶尔卡怪", ren="Sedna Dark Sector Defense — larger tile"),
        _n("ClanNode6", "Larzac", "Europa", "欧罗巴", "Defense", "Infested", "B", dark=True, rzh="欧罗巴冰原黑暗地带防御 · 路径略绕", ren="Europa Dark Sector Defense — winding paths"),
        _n("SolNode72", "Outer Terminus", "Pluto", "冥王星", "Defense", "Corpus", "B", rzh="冥王星大型防御 · 刷怪点较远，略慢于小图", ren="Pluto Defense — spread-out spawns"),
        _n("SolNode212", "Paimon", "Europa", "欧罗巴", "Defense", "Corpus", "B", rzh="欧罗巴冰原防御 · 地形偏大且路线曲折", ren="Europa Defense — large snow tileset"),
        _n("SolNode17", "Proteus", "Neptune", "海王星", "Defense", "Corpus", "B", rzh="海王星船坞防御 · 中大型地形，速度中等", ren="Neptune Corpus Ship Defense — medium pace"),
        _n("SolNode707", "Hyf", "Deimos", "火卫二", "Defense", "Infested", "B", rzh="火卫二遗迹防御 · 中等地形，节奏适中", ren="Deimos Derelict Defense — moderate pace"),
        _n("SolNode305", "Stöfler", "Lua", "月球", "Defense", "Grineer", "B", rzh="月球多层塌陷防御 · 地形切换略拖节奏", ren="Lua multi-floor Defense — slower transitions"),
        _n("SolNode64", "Umbriel", "Uranus", "天王星", "Interception", "Grineer", "B", rzh="天王星海底拦截 · 地图偏大、点位分散", ren="Uranus Interception — spread-out points"),
        _n("SolNode39", "Everest", "Earth", "地球", "Excavation", "Grineer", "B", rzh="地球常规挖掘 · 依赖电池怪刷新，效率中等", ren="Earth Excavation — battery-spawn dependent"),
        _n("SolNode16", "Augustus", "Mars", "火星", "Excavation", "Grineer", "B", rzh="火星挖掘 · 组队双挖可用，略逊黑暗地带", ren="Mars Excavation — playable with squad"),
        _n("SolNode101", "Kiliken", "Venus", "金星", "Excavation", "Corpus", "B", rzh="金星挖掘 · 常规双挖节奏", ren="Venus Excavation — standard pace"),
        _n("SolNode216", "Valefor", "Europa", "欧罗巴", "Excavation", "Corpus", "B", rzh="欧罗巴挖掘 · 冰原通道较长", ren="Europa Excavation — longer travel"),
        _n("SolNode6", "Despina", "Neptune", "海王星", "Excavation", "Corpus", "B", rzh="海王星挖掘 · 常规挖掘效率", ren="Neptune Excavation — standard pace"),
        _n("SolNode167", "Oestrus", "Eris", "阋神星", "Infested Salvage", "Infested", "B", rzh="阋神星资源回收 · 小图但破译时长相对固定", ren="Eris Infested Salvage — fixed decryption timer"),
        # ---- C Tier (27 time-gated Survivals, Mirror Defense, Void Armageddon) ----
        _n("SolNode409", "Mot", "Void", "虚空", "Survival", "Orokin", "C", rzh="虚空生存 · 固定 5 分钟/轮，适合挂机但不及 S/A 速刷", ren="Void Survival — fixed 5m/rotation"),
        _n("SolNode405", "Ani", "Void", "虚空", "Survival", "Orokin", "C", rzh="虚空生存 · 固定 5 分钟/轮，效率偏低", ren="Void Survival — fixed 5m/rotation"),
        _n("SolNode146", "Draco", "Ceres", "谷神星", "Survival", "Grineer", "C", rzh="谷神星生存 · 固定 5 分钟/轮", ren="Ceres Survival — fixed 5m/rotation"),
        _n("SolNode100", "Elara", "Jupiter", "木星", "Survival", "Corpus", "C", rzh="木星生存 · 固定 5 分钟/轮", ren="Jupiter Survival — fixed 5m/rotation"),
        _n("SolNode123", "V Prime", "Venus", "金星", "Survival", "Corpus", "C", rzh="金星生存 · 固定 5 分钟/轮", ren="Venus Survival — fixed 5m/rotation"),
        _n("SolNode166", "Nimus", "Eris", "阋神星", "Survival", "Infested", "C", rzh="阋神星生存 · 固定 5 分钟/轮", ren="Eris Survival — fixed 5m/rotation"),
        _n("SolNode187", "Selkie", "Sedna", "赛德娜", "Survival", "Grineer", "C", rzh="赛德娜生存 · 固定 5 分钟/轮", ren="Sedna Survival — fixed 5m/rotation"),
        _n("SolNode302", "Tycho", "Lua", "月球", "Survival", "Corpus", "C", rzh="月球生存 · 固定 5 分钟/轮", ren="Lua Survival — fixed 5m/rotation"),
        _n("SolNode309", "Yuvarium", "Lua", "月球", "Survival", "Orokin", "C", rzh="月球合相生存 · 固定 5 分钟/轮", ren="Lua Conjunction Survival — fixed 5m/rotation"),
        _n("SolNode711", "Terrorem", "Deimos", "火卫二", "Survival", "Infested", "C", rzh="火卫二遗迹生存 · 固定 5 分钟/轮", ren="Deimos Survival — fixed 5m/rotation"),
        _n("SolNode81", "Palus", "Pluto", "冥王星", "Survival", "Corpus", "C", rzh="冥王星生存 · 固定 5 分钟/轮", ren="Pluto Survival — fixed 5m/rotation"),
        _n("SolNode94", "Apollodorus", "Mercury", "水星", "Survival", "Infested", "C", rzh="水星生存 · 固定 5 分钟/轮", ren="Mercury Survival — fixed 5m/rotation"),
        _n("SolNode96", "Titan", "Saturn", "土星", "Survival", "Grineer", "C", rzh="土星生存 · 固定 5 分钟/轮", ren="Saturn Survival — fixed 5m/rotation"),
        _n("SettlementNode3", "Stickney", "Phobos", "火卫一", "Survival", "Corpus", "C", rzh="火卫一生存 · 固定 5 分钟/轮", ren="Phobos Survival — fixed 5m/rotation"),
        _n("ClanNode1", "Malva", "Venus", "金星", "Survival", "Infested", "C", dark=True, rzh="金星黑暗地带生存 · 固定 5 分钟/轮", ren="Venus Dark Sector Survival — fixed 5m/rotation"),
        _n("ClanNode5", "Cameria", "Jupiter", "木星", "Survival", "Infested", "C", dark=True, rzh="木星黑暗地带生存 · 固定 5 分钟/轮", ren="Jupiter Dark Sector Survival — fixed 5m/rotation"),
        _n("ClanNode9", "Wahiba", "Mars", "火星", "Survival", "Infested", "C", dark=True, rzh="火星黑暗地带生存 · 固定 5 分钟/轮", ren="Mars Dark Sector Survival — fixed 5m/rotation"),
        _n("ClanNode11", "Zeugma", "Phobos", "火卫一", "Survival", "Infested", "C", dark=True, rzh="火卫一黑暗地带生存 · 固定 5 分钟/轮", ren="Phobos Dark Sector Survival — fixed 5m/rotation"),
        _n("ClanNode13", "Piscinas", "Saturn", "土星", "Survival", "Infested", "C", dark=True, rzh="土星黑暗地带生存 · 固定 5 分钟/轮", ren="Saturn Dark Sector Survival — fixed 5m/rotation"),
        _n("ClanNode14", "Amarna", "Sedna", "赛德娜", "Survival", "Infested", "C", dark=True, rzh="赛德娜黑暗地带生存 · 固定 5 分钟/轮", ren="Sedna Dark Sector Survival — fixed 5m/rotation"),
        _n("ClanNode17", "Assur", "Uranus", "天王星", "Survival", "Infested", "C", dark=True, rzh="天王星黑暗地带生存 · 固定 5 分钟/轮", ren="Uranus Dark Sector Survival — fixed 5m/rotation"),
        _n("ClanNode19", "Zabala", "Eris", "阋神星", "Survival", "Infested", "C", dark=True, rzh="阋神星黑暗地带生存 · 固定 5 分钟/轮", ren="Eris Dark Sector Survival — fixed 5m/rotation"),
        _n("ClanNode21", "Kelashin", "Neptune", "海王星", "Survival", "Infested", "C", dark=True, rzh="海王星黑暗地带生存 · 固定 5 分钟/轮", ren="Neptune Dark Sector Survival — fixed 5m/rotation"),
        _n("ClanNode23", "Gabii", "Ceres", "谷神星", "Survival", "Infested", "C", dark=True, rzh="谷神星黑暗地带生存 · 固定 5 分钟/轮", ren="Ceres Dark Sector Survival — fixed 5m/rotation"),
        _n("SolNode450", "Tyana Pass", "Mars", "火星", "Mirror Defense", "Crossfire", "C", node_zh="提亚纳通道", rzh="火星镜像防御 · 固定计时轮换，顺带刷晶体可用", ren="Mars Mirror Defense — fixed timer"),
        _n("SolNode719", "Munio", "Deimos", "火卫二", "Mirror Defense", "The Murmur", "C", node_zh="墓垒", rzh="解剖圣所镜像防御 · 固定计时轮换", ren="Sanctum Mirror Defense — fixed timer"),
        _n("SolNode233", "Oro Works", "Zariman", "扎里曼", "Void Armageddon", "Crossfire", "C", node_zh="奥金工场", rzh="扎里曼虚空决战 · 跑图与波次耗时偏长", ren="Zariman Void Armageddon — slower wave pace"),
        # ---- D Tier (4 slowest nodes: Uranus multi-point Defense & Defection) ----
        _n("SolNode122", "Stephano", "Uranus", "天王星", "Defense", "Grineer", "D", rzh="天王星四点换位超大防御 · 公认最慢防御图，建议跳过", ren="Uranus 4-point Defense — slowest Defense tile, skip"),
        _n("ClanNode10", "Memphis", "Phobos", "火卫一", "Defection", "Infested", "D", dark=True, rzh="火卫一叛逃护送 · AI 寻路极慢且耗时，强烈不推荐", ren="Phobos Defection — very slow escort AI, skip"),
        _n("ClanNode12", "Caracol", "Saturn", "土星", "Defection", "Infested", "D", dark=True, rzh="土星叛逃护送 · 节奏极慢，建议等下一轮", ren="Saturn Defection — very slow escort AI, skip"),
        _n("ClanNode20", "Yursa", "Neptune", "海王星", "Defection", "Infested", "D", dark=True, rzh="海王星叛逃护送 · 效率垫底，建议跳过", ren="Neptune Defection — bottom-tier efficiency, skip"),
    ]
)

MISSION_FALLBACK_TIER: Dict[str, str] = {
    "Interception": "A",
    "Defense": "B",
    "Void Cascade": "S",
    "Disruption": "A",
    "Excavation": "B",
    "Void Flood": "A",
    "Alchemy": "A",
    "Infested Salvage": "B",
    "Survival": "C",
    "Mirror Defense": "C",
    "Void Armageddon": "C",
    "Defection": "D",
}


def resolve_arbitration_node(node_code: str) -> ArbitrationNodeMeta:
    """Look up built-in metadata + S/A/B/C/D efficiency rating for an `arbys.txt` node code."""
    key = (node_code or "").strip()
    meta = ARBITRATION_NODE_DB.get(key)
    if meta is not None:
        return meta
    return ArbitrationNodeMeta(
        node_code=key or "Unknown",
        node_en=key or "Unknown Node",
        node_zh=key or "未知节点",
        planet_en="Origin System",
        planet_zh="始源星系",
        mission_type="Endless",
        faction="",
        tier="B",
        reason_zh="新增星图节点（默认 B 级）",
        reason_en="New Star Chart node (default B tier)",
    )


@dataclass
class ArbitrationEntry:
    start_ts: int
    end_ts: int
    node_code: str
    meta: ArbitrationNodeMeta

    @property
    def start_utc(self) -> datetime:
        return datetime.fromtimestamp(self.start_ts, tz=timezone.utc)

    @property
    def end_utc(self) -> datetime:
        return datetime.fromtimestamp(self.end_ts, tz=timezone.utc)

    @property
    def tier(self) -> str:
        return self.meta.tier


@dataclass
class ArbitrationSchedule:
    """Parsed full hourly schedule from `browse.wf/arbys.txt` with server clock-offset calibration."""

    slots: List[Tuple[int, str]]  # Sorted ascending [(start_unix_sec, node_code), ...]
    fetched_at_utc: datetime
    clock_offset_sec: float = 0.0  # (server_utc - local_utc) measured from HTTP Date header
    server_time_verified: bool = False
    from_cache: bool = False
    source_url: str = ARBITRATION_SCHEDULE_URL

    def age_minutes(self, now: Optional[datetime] = None) -> float:
        ref = now or datetime.now(tz=timezone.utc)
        return max(0.0, (ref - self.fetched_at_utc).total_seconds() / 60.0)


@dataclass
class ArbitrationWindow:
    """Real-time aligned current Arbitration + upcoming schedule + next S-tier forecast."""

    aligned_now_utc: datetime
    clock_offset_sec: float
    server_time_verified: bool
    alignment_ok: bool
    alignment_warning_zh: str = ""
    alignment_warning_en: str = ""
    current: Optional[ArbitrationEntry] = None
    upcoming: List[ArbitrationEntry] = field(default_factory=list)
    next_s_tier: Optional[ArbitrationEntry] = None
    next_sa_tier: Optional[ArbitrationEntry] = None

    def current_progress(self, now_utc: Optional[datetime] = None) -> float:
        if self.current is None:
            return 0.0
        ref = (now_utc or datetime.now(tz=timezone.utc)) + timedelta(seconds=self.clock_offset_sec)
        total = max(1.0, float(self.current.end_ts - self.current.start_ts))
        elapsed = (ref.timestamp() - float(self.current.start_ts))
        return max(0.0, min(1.0, elapsed / total))


def parse_arbys_text(raw_text: str) -> List[Tuple[int, str]]:
    """Parse `<unix_timestamp>,<SolNode>` lines from `browse.wf/arbys.txt` into sorted unique slots."""
    by_ts: Dict[int, str] = {}
    for line in (raw_text or "").splitlines():
        s = line.strip()
        if not s or "," not in s:
            continue
        ts_part, node_part = s.split(",", 1)
        ts_str = ts_part.strip()
        node_code = node_part.strip()
        if not node_code:
            continue
        try:
            ts_val = int(ts_str)
        except ValueError:
            continue
        if ts_val <= 0:
            continue
        by_ts[ts_val] = node_code
    return sorted(by_ts.items(), key=lambda x: x[0])


def _default_cache_path(cache_path: Optional[str | Path] = None) -> Path:
    if cache_path is not None:
        return Path(cache_path)
    return get_data_dir() / DEFAULT_ARBITRATION_CACHE_FILENAME


def save_cached_arbitration(schedule: ArbitrationSchedule, cache_path: Optional[str | Path] = None) -> None:
    p = _default_cache_path(cache_path)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "fetched_at_utc": schedule.fetched_at_utc.isoformat(),
            "clock_offset_sec": round(float(schedule.clock_offset_sec), 3),
            "server_time_verified": bool(schedule.server_time_verified),
            "source_url": schedule.source_url,
            "slots": schedule.slots,
        }
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(p)
    except Exception:
        pass


def load_cached_arbitration(cache_path: Optional[str | Path] = None) -> Optional[ArbitrationSchedule]:
    p = _default_cache_path(cache_path)
    if not p.is_file():
        return None
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return None
        raw_slots = raw.get("slots")
        if not isinstance(raw_slots, list) or not raw_slots:
            return None
        slots: List[Tuple[int, str]] = []
        for item in raw_slots:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                slots.append((int(item[0]), str(item[1]).strip()))
        if not slots:
            return None
        slots.sort(key=lambda x: x[0])
        fetched_iso = str(raw.get("fetched_at_utc") or "")
        try:
            fetched_dt = datetime.fromisoformat(fetched_iso.replace("Z", "+00:00"))
            if fetched_dt.tzinfo is None:
                fetched_dt = fetched_dt.replace(tzinfo=timezone.utc)
            fetched_dt = fetched_dt.astimezone(timezone.utc)
        except Exception:
            fetched_dt = datetime.fromtimestamp(p.stat().st_mtime, tz=timezone.utc)
        return ArbitrationSchedule(
            slots=slots,
            fetched_at_utc=fetched_dt,
            clock_offset_sec=float(raw.get("clock_offset_sec") or 0.0),
            server_time_verified=bool(raw.get("server_time_verified", False)),
            from_cache=True,
            source_url=str(raw.get("source_url") or ARBITRATION_SCHEDULE_URL),
        )
    except Exception:
        return None


def _default_http_fetch_arbys(url: str, timeout: int) -> Tuple[str, Optional[datetime]]:
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Riven-Lens/3.0 (Warframe Arbitration Viewer)",
            "Accept": "text/plain, */*",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw_text = resp.read().decode("utf-8", errors="replace")
        date_hdr = resp.headers.get("Date")
        server_utc: Optional[datetime] = None
        if date_hdr:
            try:
                parsed = email.utils.parsedate_to_datetime(date_hdr)
                if parsed.tzinfo is None:
                    parsed = parsed.replace(tzinfo=timezone.utc)
                server_utc = parsed.astimezone(timezone.utc)
            except Exception:
                server_utc = None
        return raw_text, server_utc


def fetch_arbitration_schedule(
    *,
    url: str = ARBITRATION_SCHEDULE_URL,
    cache_path: Optional[str | Path] = None,
    timeout: int = 12,
    fetcher: Optional[Callable[[str, int], Tuple[str, Optional[datetime]]]] = None,
    lang: str = "zh_CN",
) -> ArbitrationSchedule:
    """Fetch & parse `browse.wf/arbys.txt` with HTTP `Date` server-time alignment + disk cache."""
    fetch_fn = fetcher or _default_http_fetch_arbys
    try:
        local_before = time.time()
        raw_text, server_utc = fetch_fn(url, timeout)
        local_after = time.time()
        local_mid = (local_before + local_after) / 2.0

        slots = parse_arbys_text(raw_text)
        if not slots:
            raise ValueError("Empty arbitration schedule received from arbys.txt")

        clock_offset = 0.0
        verified = False
        if server_utc is not None:
            clock_offset = server_utc.timestamp() - local_mid
            verified = True

        sched = ArbitrationSchedule(
            slots=slots,
            fetched_at_utc=datetime.fromtimestamp(local_after, tz=timezone.utc),
            clock_offset_sec=clock_offset,
            server_time_verified=verified,
            from_cache=False,
            source_url=url,
        )
        save_cached_arbitration(sched, cache_path=cache_path)
        return sched
    except Exception as exc:
        svc = (
            "仲裁排期源 (browse.wf/arbys.txt)"
            if lang in ("zh_CN", "zh_TW")
            else "Arbitration schedule (browse.wf/arbys.txt)"
        )
        friendly = format_friendly_network_error(
            exc,
            service=svc,
            lang=lang,
        )
        raise RuntimeError(friendly) from exc


def resolve_arbitration_window(
    schedule: ArbitrationSchedule,
    *,
    now_utc: Optional[datetime] = None,
    upcoming_hours: int = 24,
    forecast_max_hours: int = 168,
) -> ArbitrationWindow:
    """Align local clock against server offset, verify active hourly slot, and project upcoming schedule."""
    raw_now = now_utc or datetime.now(tz=timezone.utc)
    if raw_now.tzinfo is None:
        raw_now = raw_now.replace(tzinfo=timezone.utc)
    aligned_ts = raw_now.timestamp() + float(schedule.clock_offset_sec)
    aligned_dt = datetime.fromtimestamp(aligned_ts, tz=timezone.utc)

    slots = schedule.slots
    if not slots:
        return ArbitrationWindow(
            aligned_now_utc=aligned_dt,
            clock_offset_sec=schedule.clock_offset_sec,
            server_time_verified=schedule.server_time_verified,
            alignment_ok=False,
            alignment_warning_zh="仲裁排期数据为空，请点击刷新重试。",
            alignment_warning_en="Arbitration schedule is empty. Click Refresh to retry.",
        )

    timestamps = [s[0] for s in slots]
    idx = bisect.bisect_right(timestamps, int(aligned_ts)) - 1

    def _make_entry(i: int) -> ArbitrationEntry:
        st, code = slots[i]
        # Each Arbitration slot is strictly 3600s; use next slot start only if contiguous (<= 7200s)
        if i + 1 < len(slots) and 1800 <= (slots[i + 1][0] - st) <= 7200:
            en = slots[i + 1][0]
        else:
            en = st + DEFAULT_SLOT_DURATION_SEC
        return ArbitrationEntry(
            start_ts=st,
            end_ts=en,
            node_code=code,
            meta=resolve_arbitration_node(code),
        )

    current: Optional[ArbitrationEntry] = None
    alignment_ok = True
    warn_zh = ""
    warn_en = ""

    if 0 <= idx < len(slots):
        cand = _make_entry(idx)
        if cand.start_ts <= aligned_ts < cand.end_ts:
            current = cand
        else:
            alignment_ok = False
            warn_zh = "当前时间超出排期表有效范围，请检查本机系统日期或点击刷新更新排期。"
            warn_en = "Current time is outside the schedule range. Check your system clock or click Refresh."
    else:
        alignment_ok = False
        warn_zh = "当前时间早于或超出排期表有效范围，请检查本机系统日期或点击刷新。"
        warn_en = "Current time is outside the schedule range. Check your system clock or click Refresh."

    if alignment_ok and schedule.server_time_verified and abs(schedule.clock_offset_sec) >= CLOCK_SKEW_WARN_THRESHOLD_SEC:
        off_s = int(round(schedule.clock_offset_sec))
        sign = "+" if off_s > 0 else ""
        warn_zh = f"检测到本机系统时钟与服务器偏差 {sign}{off_s} 秒，已自动按服务器时间校准对齐。"
        warn_en = f"Local system clock differs from server by {sign}{off_s}s — auto-aligned to server time."

    # Upcoming hourly slots
    start_next_idx = (idx + 1) if current is not None else max(0, idx + 1)
    upcoming_cap = max(1, int(upcoming_hours))
    upcoming: List[ArbitrationEntry] = []
    for j in range(start_next_idx, min(len(slots), start_next_idx + upcoming_cap)):
        upcoming.append(_make_entry(j))

    # Nearest upcoming S-tier and S/A-tier forecast (scanning up to `forecast_max_hours`)
    next_s: Optional[ArbitrationEntry] = None
    next_sa: Optional[ArbitrationEntry] = None
    scan_end = min(len(slots), start_next_idx + max(upcoming_cap, int(forecast_max_hours)))
    for j in range(start_next_idx, scan_end):
        ent = _make_entry(j)
        if next_sa is None and ent.tier in ("S", "A"):
            next_sa = ent
        if next_s is None and ent.tier == "S":
            next_s = ent
            break

    return ArbitrationWindow(
        aligned_now_utc=aligned_dt,
        clock_offset_sec=schedule.clock_offset_sec,
        server_time_verified=schedule.server_time_verified,
        alignment_ok=alignment_ok,
        alignment_warning_zh=warn_zh,
        alignment_warning_en=warn_en,
        current=current,
        upcoming=upcoming,
        next_s_tier=next_s,
        next_sa_tier=next_sa,
    )
