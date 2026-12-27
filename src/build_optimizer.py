"""Pure-Python Riven-Aware Local Build Optimizer for 裂罅透镜 (Riven Lens).

Given an OCR-scanned & evaluated Riven Mod (fixed in slot 8), searches the
weapon class's curated mod + arcane pool using greedy lookahead + coordinate
descent (<30ms offline) to find the highest-synergy 7 mods + 1 arcane:
  - Properly models Warframe multiplier buckets & diminishing returns
    (Primary/Secondary Merciless +360% / Condition Overload base-damage dilution,
    Galvanized Multishot, Blood Rush / Crit Delay, multi-tier crit math).
  - Properly models elemental merging between Riven elements and Mod elements
    (e.g. Riven +Toxin + 1 Cold mod = Viral, freeing a slot; built-in Riven Viral
    + 1 Heat mod = Viral+Heat; Melee Electricity + Melee Influence AoE scaling).
  - Properly models Zariman Non-Crit Devouring Attrition (`2000%` non-crit proc),
    automatically ejecting Crit Chance/Damage mods for `Laetum`/`Phenmor`/`Felarx`.
  - Every mod & arcane ID is verified 1:1 against `https://wfsim.app` share links,
    enabling one-click export of the exact optimized build + Riven into WFSim.
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from src.evaluator import RivenEvaluation
from src.riven_parser import POSITIVE_ONLY_COMPOUND_ELEMENTS

SCENARIO_STEEL_PATH = "steel_path_grineer"
SCENARIO_GENERAL = "general_all_factions"
SCENARIO_BOSS_DIRECT = "boss_direct_dps"

SCENARIO_KEYS: Tuple[str, ...] = (
    SCENARIO_STEEL_PATH,
    SCENARIO_GENERAL,
    SCENARIO_BOSS_DIRECT,
)

# Hot Meta Build Archetypes (strictly filtered per weapon — inapplicable archetypes never shown!)
ARCHETYPE_AUTO = "auto"
ARCHETYPE_STANDARD = "standard_crit"
ARCHETYPE_STATUS_DOT = "status_dot"
ARCHETYPE_INCARNON_META = "incarnon_meta"
ARCHETYPE_NON_CRIT = "non_crit_devour"
ARCHETYPE_MELEE_INFLUENCE = "melee_influence"
ARCHETYPE_HEAVY_ATTACK = "heavy_attack"
ARCHETYPE_HEAVY_SLAM = "heavy_slam"

ARCHETYPE_LABELS_ZH: Dict[str, str] = {
    ARCHETYPE_AUTO: "自动热门流派",
    ARCHETYPE_STANDARD: "常规双暴直伤",
    ARCHETYPE_STATUS_DOT: "触发异常直伤流",
    ARCHETYPE_INCARNON_META: "灵化热门流派",
    ARCHETYPE_NON_CRIT: "灵化非暴吞噬流",
    ARCHETYPE_MELEE_INFLUENCE: "近战侵染清图流",
    ARCHETYPE_HEAVY_ATTACK: "近战重击爆发流",
    ARCHETYPE_HEAVY_SLAM: "近战重击震地流",
}
ARCHETYPE_LABELS_EN: Dict[str, str] = {
    ARCHETYPE_AUTO: "Auto Meta",
    ARCHETYPE_STANDARD: "Standard Crit",
    ARCHETYPE_STATUS_DOT: "Status / DoT Meta",
    ARCHETYPE_INCARNON_META: "Incarnon Meta",
    ARCHETYPE_NON_CRIT: "Non-Crit Devouring",
    ARCHETYPE_MELEE_INFLUENCE: "Melee Influence AoE",
    ARCHETYPE_HEAVY_ATTACK: "Heavy Attack",
    ARCHETYPE_HEAVY_SLAM: "Heavy Slam",
}

# Progenitor Valence (效价加成) for Kuva (赤毒) / Tenet (信条) / Coda (终幕) adversary weapons
PROGENITOR_ELEMENTS: Tuple[str, ...] = (
    "toxin",
    "heat",
    "cold",
    "electricity",
    "magnetic",
    "radiation",
    "impact",
)
PROGENITOR_LABELS_ZH: Dict[str, str] = {
    "toxin": "毒素",
    "heat": "火焰",
    "cold": "冰冻",
    "electricity": "电击",
    "magnetic": "磁力",
    "radiation": "辐射",
    "impact": "冲击",
}
PROGENITOR_LABELS_EN: Dict[str, str] = {
    "toxin": "Toxin",
    "heat": "Heat",
    "cold": "Cold",
    "electricity": "Electricity",
    "magnetic": "Magnetic",
    "radiation": "Radiation",
    "impact": "Impact",
}

# Hot meta Progenitor Valence element defaults for Kuva / Tenet / Coda weapons
_META_PROGENITOR_DEFAULTS: Dict[str, str] = {
    # Kuva Primary / Secondary / Melee / Arch-Gun
    "kuva_bramma": "toxin",
    "kuva_zarr": "toxin",
    "kuva_tonkor": "toxin",
    "kuva_hek": "toxin",
    "kuva_sobek": "toxin",
    "kuva_kohm": "heat",
    "kuva_ogris": "heat",
    "kuva_chakkhurr": "toxin",
    "kuva_hind": "toxin",
    "kuva_karak": "toxin",
    "kuva_quartakk": "toxin",
    "kuva_drakgoon": "toxin",
    "kuva_nukor": "magnetic",
    "kuva_brakk": "heat",
    "kuva_kraken": "toxin",
    "kuva_seer": "magnetic",
    "kuva_twin_stubbas": "heat",
    "kuva_shildeg": "electricity",
    "kuva_ghoulsaw": "electricity",
    "kuva_grattler": "toxin",
    "kuva_ayanga": "toxin",
    # Tenet Primary / Secondary / Melee
    "tenet_arca_plasmor": "magnetic",
    "tenet_envoy": "toxin",
    "tenet_glaxion": "magnetic",
    "tenet_flux_rifle": "heat",
    "tenet_ferrox": "toxin",
    "tenet_tetra": "toxin",
    "tenet_cycron": "magnetic",
    "tenet_detron": "magnetic",
    "tenet_plinx": "toxin",
    "tenet_diplos": "toxin",
    "tenet_spirex": "heat",
    "tenet_agendus": "electricity",
    "tenet_exec": "electricity",
    "tenet_grigori": "electricity",
    "tenet_livia": "electricity",
    # Coda Primary / Secondary / Melee
    "coda_bassocyst": "magnetic",
    "coda_bubonico": "magnetic",
    "coda_hema": "heat",
    "coda_sporothrix": "heat",
    "coda_synapse": "heat",
    "coda_catabolyst": "magnetic",
    "coda_tysis": "magnetic",
    "coda_pox": "heat",
    "coda_pathocyst": "electricity",
    "coda_mire": "electricity",
    "coda_hirudo": "electricity",
    "coda_caustacyst": "electricity",
    "coda_motovore": "impact",
}

_HEAVY_META_WEAPONS = frozenset(
    {
        "glaive", "glaive_prime", "xoris", "falcor", "cerata", "orvius", "pathocyst", "coda_pathocyst",
        "ceramic_dagger", "stropha", "redeemer", "redeemer_prime", "corufell", "syam", "azothane",
        "edun", "pennant", "quassus", "quassus_prime", "harmony", "hate", "reaper_prime",
    }
)
_GLAIVE_SLUGS = frozenset(
    {"glaive", "glaive_prime", "xoris", "falcor", "cerata", "orvius", "pathocyst", "coda_pathocyst", "kestrel", "halikar", "halikar_wraith"}
)
_SLAM_META_WEAPONS = frozenset(
    {
        "sampotes", "arca_titron", "magistar", "sancti_magistar", "fragor_prime", "wolf_sledge", "exec", "tenet_exec",
    }
)
# Only these 3 Zariman weapons have the +2000% Non-Crit Devouring/Overwhelming Attrition evolution!
_ZARIMAN_NON_CRIT_FAMILIES = frozenset({"phenmor", "laetum", "felarx"})
# Authoritative complete list of ALL Incarnon weapons in Warframe (45 Circuit Genesis + Zariman/Sanctum originals)
_ALL_INCARNON_FAMILIES = frozenset(
    {
        # Original Incarnon weapons
        "phenmor", "laetum", "felarx", "innodem", "praedos", "onos", "ruvox", "thalys",
        # All 45 Circuit Incarnon Genesis weapon families (verified against WFCD Misc.json)
        "ack_and_brunt", "ack_brunt", "angstrum", "anku", "atomos", "ballistica", "bo", "boar",
        "boltor", "braton", "bronco", "burston", "ceramic_dagger", "cestra", "dera", "despair",
        "destreza", "dread", "dual_ichor", "dual_toxocyst", "furax", "furis", "gammacor", "gorgon",
        "hate", "kunai", "lato", "latron", "lex", "magistar", "miter", "nami_solo", "obex",
        "okina", "paris", "sibear", "sicarus", "skana", "soma", "strun", "stug", "sybaris",
        "torid", "vasto", "vectis", "zylok",
    }
)
_INCARNON_GUN_SLUGS = _ALL_INCARNON_FAMILIES
_HEAVY_CORE_MOD_IDS = frozenset(
    {
        "killing_blow", "amalgam_organ_shatter", "sacrificial_steel", "galvanized_reflex",
        "corrupt_charge", "reflex_coil", "focus_radon", "focus_energy", "seismic_wave",
        "primed_pressure_point", "sacrificial_pressure", "primed_fever_strike", "primed_smite_grineer",
        "shocking_touch", "voltaic_strike", "virulent_scourge", "vicious_frost", "volcanic_edge",
        "primed_reach", "condition_overload", "galvanized_steel", "gladiator_might", "organ_shatter",
        "volatile_quick_return", "power_throw",
    }
)


@dataclass(frozen=True)
class ModDef:
    """One candidate Warframe Mod with WFSim-compatible ID and combat bucket stats."""

    id: str
    name_zh: str
    name_en: str
    exclusive_group: str = ""
    damage: float = 0.0
    multishot: float = 0.0
    crit_chance: float = 0.0
    crit_damage: float = 0.0
    fire_rate: float = 0.0
    status_chance: float = 0.0
    status_damage: float = 0.0
    faction: float = 0.0
    weakpoint: float = 0.0
    punch_through: float = 0.0
    range_m: float = 0.0
    reload: float = 0.0
    initial_combo: float = 0.0
    heavy_dmg: float = 0.0
    slam_dmg: float = 0.0
    element: Optional[str] = None  # "toxin" | "cold" | "heat" | "electricity" | "radiation" | "magnetic" | ...
    element_value: float = 0.0
    ips_type: str = ""             # "impact" | "puncture" | "slash" | ""
    ips_value: float = 0.0
    co_per_status: float = 0.0     # Galvanized Aptitude/Savvy/Shot or Condition Overload
    blood_rush_cc: float = 0.0     # Blood Rush at 12x combo
    weeping_sc: float = 0.0        # Weeping Wounds at 12x combo
    hunter_munitions: bool = False
    is_bane: bool = False
    is_exilus: bool = False
    compat_weapon: str = ""
    optimizer_core: bool = True
    stat_display_zh: str = ""
    stat_display_en: str = ""
    raw_stats_zh: Tuple[str, ...] = ()
    raw_stats_en: Tuple[str, ...] = ()


@dataclass(frozen=True)
class ArcaneDef:
    """One candidate Weapon Arcane with WFSim-compatible ID and combat bonuses."""

    id: str
    name_zh: str
    name_en: str
    damage: float = 0.0
    multishot: float = 0.0
    crit_damage: float = 0.0
    crit_chance: float = 0.0
    weakpoint: float = 0.0
    reload: float = 0.0
    status_chance: float = 0.0
    corrosive_bonus: float = 0.0
    heat_bonus: float = 0.0
    influence_aoe: bool = False
    afflictions_bonus: bool = False
    optimizer_core: bool = True
    desc_zh: str = ""
    desc_en: str = ""


# ---- Curated Mod Pools (100% verified WFSim share IDs) ----

RIFLE_MODS: Tuple[ModDef, ...] = (
    ModDef("galvanized_chamber", "镀层 分裂膛室", "Galvanized Chamber", exclusive_group="ms", multishot=2.30),
    ModDef("critical_delay", "关键延迟", "Critical Delay", exclusive_group="cc", crit_chance=2.00, fire_rate=-0.20),
    ModDef("point_strike", "致命一击", "Point Strike", exclusive_group="cc", crit_chance=1.50),
    ModDef("vital_sense", "弱点感应", "Vital Sense", exclusive_group="cd", crit_damage=1.20),
    ModDef("hammer_shot", "重锤射击", "Hammer Shot", crit_damage=0.60, status_chance=0.80),
    ModDef("bladed_rounds", "尖刃弹头", "Bladed Rounds", crit_damage=1.20),
    ModDef("galvanized_scope", "镀层 氩晶瞄具", "Galvanized Scope", crit_chance=3.20),
    ModDef("serration", "膛线", "Serration", exclusive_group="base_dmg", damage=1.65),
    ModDef("amalgam_serration", "并合 膛线", "Amalgam Serration", exclusive_group="base_dmg", damage=1.55),
    ModDef("galvanized_aptitude", "镀层 步枪才能", "Galvanized Aptitude", status_chance=0.80, co_per_status=0.80),
    ModDef("vile_acceleration", "卑劣加速", "Vile Acceleration", exclusive_group="fr", fire_rate=0.90, damage=-0.15),
    ModDef("primed_shred", "撕裂 Prime", "Primed Shred", exclusive_group="fr", fire_rate=0.55, punch_through=2.2),
    ModDef("speed_trigger", "灵敏扳机", "Speed Trigger", exclusive_group="fr", fire_rate=0.60),
    ModDef("hunter_munitions", "猎人 战备", "Hunter Munitions", hunter_munitions=True),
    ModDef("rifle_elementalist", "步枪元素师", "Rifle Elementalist", status_damage=0.90, punch_through=0.6),
    ModDef("malignant_force", "致命火力", "Malignant Force", exclusive_group="tox60", element="toxin", element_value=0.60, status_chance=0.60),
    ModDef("infected_clip", "污染弹匣", "Infected Clip", exclusive_group="tox90", element="toxin", element_value=0.90),
    ModDef("rime_rounds", "白霜弹头", "Rime Rounds", exclusive_group="cold60", element="cold", element_value=0.60, status_chance=0.60),
    ModDef("primed_cryo_rounds", "低温弹头 Prime", "Primed Cryo Rounds", exclusive_group="cold90", element="cold", element_value=1.65),
    ModDef("hellfire", "地狱火", "Hellfire", exclusive_group="heat90", element="heat", element_value=0.90),
    ModDef("thermite_rounds", "铝热焊弹", "Thermite Rounds", exclusive_group="heat60", element="heat", element_value=0.60, status_chance=0.60),
    ModDef("high_voltage", "高压电流", "High Voltage", exclusive_group="elec60", element="electricity", element_value=0.60, status_chance=0.60),
    ModDef("stormbringer", "暴风使者", "Stormbringer", exclusive_group="elec90", element="electricity", element_value=0.90),
    ModDef("primed_bane_of_grineer", "灭亡 Grineer Prime", "Primed Bane of Grineer", exclusive_group="bane", faction=0.55, is_bane=True),
    ModDef("vigilante_armaments", "私法 军备", "Vigilante Armaments", multishot=0.60),
    ModDef("primed_fast_hands", "爆发装填 Prime", "Primed Fast Hands", reload=0.55),
    ModDef("caustic_induction", "腐蚀感应", "Caustic Induction", element="corrosive", element_value=0.60, fire_rate=0.40, raw_stats_zh=("+60% 腐蚀伤害", "+40% 射速"), raw_stats_en=("+60% Corrosive", "+40% Fire Rate")),
    ModDef("sensate_rounds", "感知弹头", "Sensate Rounds", element="tau", element_value=0.90, raw_stats_zh=("+90% Tau 伤害",), raw_stats_en=("+90% Tau",)),
    ModDef("focus_fire", "集中火力", "Focus Fire", weakpoint=1.80, element="electricity", element_value=0.60, raw_stats_zh=("+180% 弱点伤害", "+60% 电击伤害"), raw_stats_en=("+180% Weak Point Damage", "+60% Electricity")),
    ModDef("exploitation", "乘虚而入", "Exploitation", stat_display_zh="对可怜悯之击敌人 +300% 弱点伤害", stat_display_en="+300% Weak Point DMG vs Mercy-open enemies", raw_stats_zh=("对可怜悯之击敌人 +300% 弱点伤害",), raw_stats_en=("+300% Weak Point Damage against enemies open to Mercy Kills",)),
    ModDef("nightwatch_napalm", "夜巡燃烧弹", "Nightwatch Napalm", compat_weapon="ogris", optimizer_core=True, stat_display_zh="火箭扩散为拥有 90% 爆炸范围的燃烧弹，造成 30% 伤害并持续 6 秒。", stat_display_en="Rockets disperse napalm, inflicting 30% damage over 6s across 90% of the explosion area."),
)

SHOTGUN_MODS: Tuple[ModDef, ...] = (
    ModDef("galvanized_hell", "镀层 地狱弹膛", "Galvanized Hell", exclusive_group="ms", multishot=2.30),
    ModDef("critical_deceleration", "降速暴击", "Critical Deceleration", exclusive_group="cc", crit_chance=2.00, fire_rate=-0.20),
    ModDef("blunderbuss", "雷筒", "Blunderbuss", exclusive_group="cc", crit_chance=0.90),
    ModDef("primed_ravage", "破灭 Prime", "Primed Ravage", exclusive_group="cd", crit_damage=1.10),
    ModDef("primed_point_blank", "抵近射击 Prime", "Primed Point Blank", exclusive_group="base_dmg", damage=1.65),
    ModDef("galvanized_savvy", "镀层 通晓霰弹枪", "Galvanized Savvy", status_chance=0.80, co_per_status=0.80),
    ModDef("shotgun_barrage", "霰弹弹幕", "Shotgun Barrage", exclusive_group="fr", fire_rate=0.90),
    ModDef("shotgun_elementalist", "霰弹枪元素师", "Shotgun Elementalist", status_damage=0.90),
    ModDef("toxic_barrage", "毒素弹幕", "Toxic Barrage", exclusive_group="tox60", element="toxin", element_value=0.60, status_chance=0.60),
    ModDef("contagious_spread", "传染蔓延", "Contagious Spread", exclusive_group="tox90", element="toxin", element_value=0.90),
    ModDef("chilling_reload", "激冷装填", "Chilling Reload", exclusive_group="cold_util", element="cold", element_value=0.60, reload=0.40),
    ModDef("frigid_blast", "冰冷疾风", "Frigid Blast", exclusive_group="cold60", element="cold", element_value=0.60, status_chance=0.60),
    ModDef("primed_chilling_grasp", "急冻控场 Prime", "Primed Chilling Grasp", exclusive_group="cold90", element="cold", element_value=1.65),
    ModDef("incendiary_coat", "燃烧外壳", "Incendiary Coat", exclusive_group="heat90", element="heat", element_value=0.90),
    ModDef("scattering_inferno", "炼狱轰击", "Scattering Inferno", exclusive_group="heat60", element="heat", element_value=0.60, status_chance=0.60),
    ModDef("blaze", "烈焰", "Blaze", damage=0.60, element="heat", element_value=0.60),
    ModDef("shell_shock", "电冲弹药", "Shell Shock", exclusive_group="elec60", element="electricity", element_value=0.60, status_chance=0.60),
    ModDef("primed_charged_shell", "充电弹头 Prime", "Primed Charged Shell", exclusive_group="elec90", element="electricity", element_value=1.65),
    ModDef("primed_cleanse_grineer", "净化 Grineer Prime", "Primed Cleanse Grineer", exclusive_group="bane", faction=0.55, is_bane=True),
    ModDef("vigilante_armaments", "私法 军备", "Vigilante Armaments", multishot=0.60),
    ModDef("seeking_fury", "狂暴追猎", "Seeking Fury", punch_through=1.2, reload=0.15),
    ModDef("caustic_ruinate", "腐蚀毁灭", "Caustic Ruinate", element="corrosive", element_value=0.60, crit_damage=0.40, raw_stats_zh=("+60% 腐蚀伤害", "+40% 暴击伤害"), raw_stats_en=("+60% Corrosive", "+40% Critical Damage")),
    ModDef("sensate_shell", "感知弹壳", "Sensate Shell", element="tau", element_value=0.90, raw_stats_zh=("+90% Tau 伤害",), raw_stats_en=("+90% Tau",)),
    ModDef("overkill", "致死剂量", "Overkill", weakpoint=1.80, element="toxin", element_value=0.60, raw_stats_zh=("+180% 弱点伤害", "+60% 毒素伤害"), raw_stats_en=("+180% Weak Point Damage", "+60% Toxin")),
    ModDef("death_sender", "死亡使者", "Death Sender", stat_display_zh="对可怜悯之击敌人 +300% 弱点伤害", stat_display_en="+300% Weak Point DMG vs Mercy-open enemies", raw_stats_zh=("对可怜悯之击敌人 +300% 弱点伤害",), raw_stats_en=("+300% Weak Point Damage against enemies open to Mercy Kills",)),
    ModDef("point_attraction", "弱点吸引", "Point Attraction", stat_display_zh="弱点命中附加 2 秒虚空异常状态", stat_display_en="Weak Point hits apply Void Status (2s)", raw_stats_zh=("弱点命中附加 2 秒虚空异常状态",), raw_stats_en=("Weak Point hits apply Void Status Effect for 2s",)),
    ModDef("acid_shells", "酸液弹壳", "Acid Shells", compat_weapon="sobek", optimizer_core=True, stat_display_zh="敌人死亡时爆炸，在半径 10 米内造成 450 腐蚀伤害（+45% 敌人最大生命）。", stat_display_en="Enemies explode on death, dealing 450 Corrosive Damage (+45% Enemy Max Health) in a 10m radius."),
    ModDef("scattered_justice", "散射正义", "Scattered Justice", multishot=2.00, compat_weapon="hek", optimizer_core=True, stat_display_zh="+200% 多重射击 · +1 '正义'", stat_display_en="+200% Multishot · +1 'Justice'"),
)

PISTOL_MODS: Tuple[ModDef, ...] = (
    ModDef("galvanized_diffusion", "镀层 弹头扩散", "Galvanized Diffusion", exclusive_group="ms", multishot=2.30),
    ModDef("lethal_torrent", "致命洪流", "Lethal Torrent", multishot=0.60, fire_rate=0.60),
    ModDef("creeping_bullseye", "匍匐靶心", "Creeping Bullseye", exclusive_group="cc", crit_chance=2.00, fire_rate=-0.20),
    ModDef("primed_pistol_gambit", "手枪精通 Prime", "Primed Pistol Gambit", exclusive_group="cc", crit_chance=1.87),
    ModDef("primed_target_cracker", "弱点专精 Prime", "Primed Target Cracker", exclusive_group="cd", crit_damage=1.10),
    ModDef("galvanized_crosshairs", "镀层 液压准心", "Galvanized Crosshairs", crit_chance=3.20),
    ModDef("hornet_strike", "黄蜂螫刺", "Hornet Strike", exclusive_group="base_dmg", damage=2.20),
    ModDef("galvanized_shot", "镀层 准确射手", "Galvanized Shot", status_chance=0.80, co_per_status=0.80),
    ModDef("anemic_agility", "乏能迅敏", "Anemic Agility", exclusive_group="fr", fire_rate=0.90, damage=-0.15),
    ModDef("gunslinger", "神枪手", "Gunslinger", exclusive_group="fr", fire_rate=0.72),
    ModDef("pistol_elementalist", "手枪元素师", "Pistol Elementalist", status_damage=0.90, reload=0.30),
    ModDef("pistol_pestilence", "瘟疫手枪", "Pistol Pestilence", exclusive_group="tox60", element="toxin", element_value=0.60, status_chance=0.60),
    ModDef("pathogen_rounds", "病原弹头", "Pathogen Rounds", exclusive_group="tox90", element="toxin", element_value=0.90),
    ModDef("frostbite", "结霜侵蚀", "Frostbite", exclusive_group="cold60", element="cold", element_value=0.60, status_chance=0.60),
    ModDef("deep_freeze", "深层冷冻", "Deep Freeze", exclusive_group="cold90", element="cold", element_value=0.90),
    ModDef("primed_heated_charge", "火焰装填 Prime", "Primed Heated Charge", exclusive_group="heat90", element="heat", element_value=1.65),
    ModDef("scorch", "灼痕焦点", "Scorch", exclusive_group="heat60", element="heat", element_value=0.60, status_chance=0.60),
    ModDef("jolt", "电流震击", "Jolt", exclusive_group="elec60", element="electricity", element_value=0.60, status_chance=0.60),
    ModDef("primed_convulsion", "痉挛 Prime", "Primed Convulsion", exclusive_group="elec90", element="electricity", element_value=1.65),
    ModDef("primed_expel_grineer", "驱逐 Grineer Prime", "Primed Expel Grineer", exclusive_group="bane", faction=0.55, is_bane=True),
    ModDef("caustic_fortuity", "腐蚀巧合", "Caustic Fortuity", element="corrosive", element_value=0.60, crit_chance=0.40, raw_stats_zh=("+60% 腐蚀伤害", "+40% 暴击几率"), raw_stats_en=("+60% Corrosive", "+40% Critical Chance")),
    ModDef("sensate_shot", "感知射击", "Sensate Shot", element="tau", element_value=0.90, raw_stats_zh=("+90% Tau 伤害",), raw_stats_en=("+90% Tau",)),
    ModDef("crack_shot", "神准射手", "Crack Shot", weakpoint=1.80, element="cold", element_value=0.60, raw_stats_zh=("+180% 弱点伤害", "+60% 冰冻伤害"), raw_stats_en=("+180% Weak Point Damage", "+60% Cold")),
    ModDef("final_mercy", "最终怜悯", "Final Mercy", stat_display_zh="对可怜悯之击敌人 +300% 弱点伤害", stat_display_en="+300% Weak Point DMG vs Mercy-open enemies", raw_stats_zh=("对可怜悯之击敌人 +300% 弱点伤害",), raw_stats_en=("+300% Weak Point Damage against enemies open to Mercy Kills",)),
    ModDef("sentient_surge", "Sentient 涌动", "Sentient Surge", crit_chance=2.40, status_chance=2.40, compat_weapon="ocucor", optimizer_core=True, stat_display_zh="每个被消灭的目标都会补充 20% 的视使之触弹匣。对于每一个激活状态的卷须，触发几率和暴击几率提高 60%。", stat_display_en="Each target eliminated refills 20% of Ocucor's magazine. Status Chance and Critical Chance are increased by 60% for each Tendril active."),
    ModDef("critical_mutation", "暴击变异", "Critical Mutation", crit_chance=3.00, crit_damage=3.00, compat_weapon="catabolyst", optimizer_core=True, stat_display_zh="每击杀一个敌人，暴击几率和暴击伤害都增加 30%，最高可达 300%。当手雷爆炸击中的敌人少于 3 个时，减少 30%。", stat_display_en="Each kill increases Critical Chance and Critical Damage by 30% up to 300%. Reduce by 30% when fewer than 3 enemies are struck by the grenade explosion."),
)

MELEE_MODS: Tuple[ModDef, ...] = (
    ModDef("condition_overload", "异况超量", "Condition Overload", exclusive_group="base_dmg", co_per_status=0.80),
    ModDef("primed_pressure_point", "压迫点 Prime", "Primed Pressure Point", exclusive_group="base_dmg", damage=1.65),
    ModDef("blood_rush", "急进猛突", "Blood Rush", exclusive_group="cc", blood_rush_cc=4.40),
    ModDef("sacrificial_steel", "牺牲 斩铁", "Sacrificial Steel", exclusive_group="cc", crit_chance=2.20),
    ModDef("galvanized_steel", "镀层 斩铁", "Galvanized Steel", crit_chance=1.10, crit_damage=1.20),
    ModDef("organ_shatter", "肢解", "Organ Shatter", exclusive_group="cd", crit_damage=0.90),
    ModDef("amalgam_organ_shatter", "并合 肢解", "Amalgam Organ Shatter", exclusive_group="cd", crit_damage=0.85, heavy_dmg=0.25),
    ModDef("gladiator_might", "角斗士 威猛", "Gladiator Might", crit_damage=0.60, crit_chance=1.10),
    ModDef("weeping_wounds", "创口溃烂", "Weeping Wounds", weeping_sc=4.40),
    ModDef("berserker_fury", "嗜血 狂暴", "Berserker Fury", exclusive_group="as", fire_rate=0.70),
    ModDef("quickening", "加速", "Quickening", exclusive_group="as", fire_rate=0.40),
    ModDef("primed_fury", "狂暴 Prime", "Primed Fury", exclusive_group="as", fire_rate=0.55),
    ModDef("primed_reach", "剑风 Prime", "Primed Reach", exclusive_group="range", range_m=3.0),
    ModDef("galvanized_elementalist", "镀层 元素师", "Galvanized Elementalist", exclusive_group="elem_st", status_damage=0.80, status_chance=1.20),
    ModDef("voltaic_strike", "伏打电能", "Voltaic Strike", exclusive_group="elec60", element="electricity", element_value=0.60, status_chance=0.60),
    ModDef("shocking_touch", "电击触点", "Shocking Touch", exclusive_group="elec90", element="electricity", element_value=0.90),
    ModDef("virulent_scourge", "剧毒灾害", "Virulent Scourge", exclusive_group="tox60", element="toxin", element_value=0.60, status_chance=0.60),
    ModDef("primed_fever_strike", "热病打击 Prime", "Primed Fever Strike", exclusive_group="tox90", element="toxin", element_value=1.65),
    ModDef("vicious_frost", "蚀骨寒霜", "Vicious Frost", exclusive_group="cold60", element="cold", element_value=0.60, status_chance=0.60),
    ModDef("volcanic_edge", "爆裂刀刃", "Volcanic Edge", exclusive_group="heat60", element="heat", element_value=0.60, status_chance=0.60),
    ModDef("primed_smite_grineer", "毁灭 Grineer Prime", "Primed Smite Grineer", exclusive_group="bane", faction=0.55, is_bane=True),
    ModDef("galvanized_reflex", "镀层 增幅线圈", "Galvanized Reflex", exclusive_group="heavy_init", initial_combo=80.0),
    ModDef("killing_blow", "一击必杀", "Killing Blow", heavy_dmg=1.20),
    ModDef("seismic_wave", "震波", "Seismic Wave", slam_dmg=2.00),
    ModDef("caustic_span", "腐蚀跨度", "Caustic Span", element="corrosive", element_value=0.60, range_m=1.0, raw_stats_zh=("+60% 腐蚀伤害", "+1 攻击范围"), raw_stats_en=("+60% Corrosive", "+1 Range")),
    ModDef("sensate_strike", "感知打击", "Sensate Strike", element="tau", element_value=0.90, raw_stats_zh=("+90% Tau 伤害",), raw_stats_en=("+90% Tau",)),
    ModDef("vulcan_blitz", "火神闪电战", "Vulcan Blitz", compat_weapon="jat_kittag", optimizer_core=True, stat_display_zh="敌人死亡时爆炸，对 6 米半径内造成 300 爆炸伤害 （+60% 敌人最大生命值）", stat_display_en="Enemies explode on death, dealing 300 Blast Damage (+60% Enemy Max Health) in a 6m radius."),
)

ARCHGUN_MODS: Tuple[ModDef, ...] = (
    ModDef("primed_rubedo_lined_barrel", "红晶枪管 Prime", "Primed Rubedo-Lined Barrel", exclusive_group="base_dmg", damage=1.87),
    ModDef("primed_dual_rounds", "双重弹头 Prime", "Primed Dual Rounds", exclusive_group="ms", multishot=1.10),
    ModDef("parallax_scope", "视差瞄具", "Parallax Scope", crit_chance=1.00),
    ModDef("critical_focus", "关键焦点", "Critical Focus", crit_chance=0.60, crit_damage=0.60),
    ModDef("hollowed_bullets", "中空子弹", "Hollowed Bullets", crit_damage=0.80),
    ModDef("automatic_trigger", "自动扳机", "Automatic Trigger", fire_rate=0.60),
    ModDef("sabot_rounds", "覆壳弹药", "Sabot Rounds", damage=0.60, punch_through=3.0),
    ModDef("venomous_clip", "恶毒弹匣", "Venomous Clip", element="toxin", element_value=1.20),
    ModDef("polar_magazine", "极地弹仓", "Polar Magazine", element="cold", element_value=1.20),
    ModDef("combustion_rounds", "燃烧弹头", "Combustion Rounds", element="heat", element_value=1.20),
    ModDef("electrified_barrel", "带电枪管", "Electrified Barrel", element="electricity", element_value=1.20),
    ModDef("contamination_casing", "毒染套管", "Contamination Casing", element="toxin", element_value=0.60, status_chance=0.60),
    ModDef("hypothermic_shell", "低温外壳", "Hypothermic Shell", element="cold", element_value=0.60, status_chance=0.60),
    ModDef("magma_chamber", "熔岩弹膛", "Magma Chamber", element="heat", element_value=0.60, status_chance=0.60),
    ModDef("charged_bullets", "带电子弹", "Charged Bullets", element="electricity", element_value=0.60, status_chance=0.60),
    ModDef("caustic_barillet", "腐蚀性弹鼓", "Caustic Barillet", element="corrosive", element_value=0.60, raw_stats_zh=("+60% 腐蚀伤害", "+40% 弹药最大值"), raw_stats_en=("+60% Corrosive", "+40% Ammo Maximum")),
    ModDef("sensate_barrel", "感知枪管", "Sensate Barrel", element="tau", element_value=1.20, raw_stats_zh=("+120% Tau 伤害",), raw_stats_en=("+120% Tau",)),
)

MOD_POOLS: Dict[str, Tuple[ModDef, ...]] = {
    "rifle": RIFLE_MODS,
    "shotgun": SHOTGUN_MODS,
    "pistol": PISTOL_MODS,
    "melee": MELEE_MODS,
    "archgun": ARCHGUN_MODS,
}

ARCANE_POOLS: Dict[str, Tuple[ArcaneDef, ...]] = {
    "rifle": (
        ArcaneDef("primary_merciless", "主要·无情", "Primary Merciless", damage=3.60, reload=0.30),
        ArcaneDef("primary_deadhead", "主要·死首", "Primary Deadhead", damage=3.60, weakpoint=0.30),
        ArcaneDef("primary_frostbite", "主要·霜冻", "Primary Frostbite", crit_damage=1.20, multishot=0.90),
        ArcaneDef("primary_blight", "主要·毒侵", "Primary Blight", crit_damage=1.48, multishot=0.90),
    ),
    "shotgun": (
        ArcaneDef("primary_merciless", "主要·无情", "Primary Merciless", damage=3.60, reload=0.30),
        ArcaneDef("primary_deadhead", "主要·死首", "Primary Deadhead", damage=3.60, weakpoint=0.30),
        ArcaneDef("primary_frostbite", "主要·霜冻", "Primary Frostbite", crit_damage=1.20, multishot=0.90),
    ),
    "pistol": (
        ArcaneDef("secondary_merciless", "次要·无情", "Secondary Merciless", damage=3.60, reload=0.30),
        ArcaneDef("secondary_deadhead", "次要·死首", "Secondary Deadhead", damage=3.60, weakpoint=0.30),
        ArcaneDef("cascadia_flare", "瀑流·耀炎", "Cascadia Flare", damage=4.80),
    ),
    "melee": (
        ArcaneDef("melee_influence", "近战·侵染", "Melee Influence", influence_aoe=True),
        ArcaneDef("melee_exposure", "近战·暴露", "Melee Exposure", corrosive_bonus=2.40),
        ArcaneDef("melee_afflictions", "近战·苦痛", "Melee Afflictions", afflictions_bonus=True),
    ),
    "archgun": (),
}

_RIVEN_ELEM_MAP: Dict[str, str] = {
    "毒素伤害": "toxin",
    "冰冻伤害": "cold",
    "火焰伤害": "heat",
    "电击伤害": "electricity",
}
_RIVEN_COMPOUND_MAP: Dict[str, str] = {
    "病毒伤害": "viral",
    "腐蚀伤害": "corrosive",
    "辐射伤害": "radiation",
    "磁力伤害": "magnetic",
    "毒气伤害": "gas",
    "爆炸伤害": "blast",
}


@dataclass
class OptimizedModSlot:
    """One optimized mod slot with its marginal DPS gain."""

    mod: ModDef
    marginal_gain_pct: float


@dataclass(frozen=True)
class BuildStatSummary:
    """Aggregated combat statistics for the active build (Weapon Base + Riven + Mods + Arcane)."""

    weapon_class: str
    damage_bonus_pct: float = 0.0
    eff_damage: float = 100.0
    multishot_pct: float = 0.0
    eff_multishot: float = 1.0
    crit_chance_bonus_pct: float = 0.0
    eff_crit_chance_pct: float = 0.0
    crit_damage_bonus_pct: float = 0.0
    eff_crit_mult: float = 2.0
    fire_rate_pct: float = 0.0
    eff_fire_rate: float = 1.0
    status_chance_bonus_pct: float = 0.0
    eff_status_chance_pct: float = 0.0
    elemental_pct: float = 0.0
    element_breakdown: Tuple[Tuple[str, str, float, float], ...] = ()  # (zh, en, dmg_value, bonus_pct)
    status_damage_pct: float = 0.0
    faction_pct: float = 0.0
    range_m: float = 0.0
    eff_range_m: float = 0.0
    punch_through_m: float = 0.0
    reload_pct: float = 0.0


@dataclass
class BuildOptimizationResult:
    """Complete optimized 7-Mod + Arcane + Riven build recommendation."""

    weapon_name: str
    weapon_class: str
    scenario: str
    mods: List[OptimizedModSlot]
    arcane: Optional[ArcaneDef]
    total_dps_index: float
    riven_gain_pct: float
    active_elements_zh: List[str] = field(default_factory=list)
    active_elements_en: List[str] = field(default_factory=list)
    rationale_zh: List[str] = field(default_factory=list)
    rationale_en: List[str] = field(default_factory=list)
    delta_vs_recommended_pct: Optional[float] = None
    stat_summary: Optional[BuildStatSummary] = None
    exilus_mod: Optional[ModDef] = None
    active_archetype_id: str = ARCHETYPE_STANDARD
    active_archetype_zh: str = ""
    active_archetype_en: str = ""
    valence_element: Optional[str] = None
    valence_bonus: float = 0.0
    build_tier: str = "sp_ready"  # "starter" | "sp_ready"
    weapon_profile: str = ""      # "crit" | "status" | "rapid_fire" | "aoe" | "melee_light" | "melee_heavy"
    use_riven: bool = True
    forma_range: str = ""
    riven_replace_mod_id: str = ""
    riven_replace_hint_zh: str = ""
    riven_replace_hint_en: str = ""
    substitute_notes_zh: List[str] = field(default_factory=list)
    substitute_notes_en: List[str] = field(default_factory=list)
    wfsim_verified: bool = False
    patch_outdated: bool = False

    @property
    def mod_ids(self) -> List[str]:
        return [slot.mod.id for slot in self.mods]

    @property
    def arcane_ids(self) -> List[str]:
        return [self.arcane.id] if self.arcane is not None else []

    @property
    def exilus_mod_id(self) -> Optional[str]:
        return self.exilus_mod.id if self.exilus_mod is not None else None


# ---- Dynamic Catalog Loader (`data/optimizer_catalog.json`) ----

_CATALOG_CACHE: Optional[
    Tuple[Dict[str, Tuple[ModDef, ...]], Dict[str, Tuple[ArcaneDef, ...]], Dict[str, Dict[str, float]]]
] = None


def _resolve_catalog_path() -> Optional[Path]:
    candidates: List[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "data" / "optimizer_catalog.json")
        candidates.append(exe_dir / "_internal" / "data" / "optimizer_catalog.json")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "data" / "optimizer_catalog.json")
    candidates.append(Path(__file__).resolve().parent.parent / "data" / "optimizer_catalog.json")

    # Prefer the highest schema_version (then newest mtime / size) so stale data/ copies never shadow newer bundled catalogs
    best_path: Optional[Path] = None
    best_key: Tuple[int, float, int] = (-1, -1.0, -1)
    seen: Set[str] = set()
    for p in candidates:
        if not p.is_file():
            continue
        rp = str(p.resolve())
        if rp in seen:
            continue
        seen.add(rp)
        try:
            st = p.stat()
            head = p.read_text(encoding="utf-8", errors="ignore")[:256]
            sv = 0
            idx = head.find('"schema_version"')
            if idx >= 0:
                tail = head[idx + 16 : idx + 32]
                digits = "".join(ch for ch in tail.split(",")[0] if ch.isdigit())
                sv = int(digits) if digits else 0
            key = (sv, st.st_mtime, st.st_size)
        except Exception:
            key = (0, 0.0, 0)
        if key > best_key:
            best_key = key
            best_path = p
    return best_path


_CODEX_MOD_TYPE_TO_CLASS: Dict[str, str] = {
    "primary mod": "rifle",
    "rifle mod": "rifle",
    "bow mod": "rifle",
    "sniper mod": "rifle",
    "shotgun mod": "shotgun",
    "secondary mod": "pistol",
    "pistol mod": "pistol",
    "melee mod": "melee",
    "archgun mod": "archgun",
    "arch-gun mod": "archgun",
}

_CODEX_DYNAMIC_META_CACHE: Dict[str, Tuple[str, int, str, str]] = {}


def _parse_codex_mod_numeric_stats(stats_en: str, stats_zh: str) -> Dict[str, Any]:
    """Best-effort parser extracting standard numeric combat stats from a Codex Mod's stat text."""
    import re

    out: Dict[str, Any] = {
        "damage": 0.0,
        "multishot": 0.0,
        "crit_chance": 0.0,
        "crit_damage": 0.0,
        "fire_rate": 0.0,
        "status_chance": 0.0,
        "reload": 0.0,
        "range_m": 0.0,
        "element": "",
        "element_value": 0.0,
        "ips_type": "",
        "ips_value": 0.0,
    }
    en_s = (stats_en or "").strip()
    zh_s = (stats_zh or "").strip()
    if not en_s and not zh_s:
        return out

    elem_patterns = (
        ("corrosive", r"\+(\d+(?:\.\d+)?)%\s*corrosive", r"\+(\d+(?:\.\d+)?)%\s*腐蚀"),
        ("viral", r"\+(\d+(?:\.\d+)?)%\s*viral", r"\+(\d+(?:\.\d+)?)%\s*病毒"),
        ("radiation", r"\+(\d+(?:\.\d+)?)%\s*radiation", r"\+(\d+(?:\.\d+)?)%\s*辐射"),
        ("magnetic", r"\+(\d+(?:\.\d+)?)%\s*magnetic", r"\+(\d+(?:\.\d+)?)%\s*磁力"),
        ("gas", r"\+(\d+(?:\.\d+)?)%\s*gas(?!\s*radius\b)", r"\+(\d+(?:\.\d+)?)%\s*毒气(?!半径)"),
        ("blast", r"\+(\d+(?:\.\d+)?)%\s*blast(?!\s*radius\b)", r"\+(\d+(?:\.\d+)?)%\s*爆炸(?!半径)"),
        ("tau", r"\+(\d+(?:\.\d+)?)%\s*tau\b", r"\+(\d+(?:\.\d+)?)%\s*tau"),
        ("toxin", r"\+(\d+(?:\.\d+)?)%\s*toxin", r"\+(\d+(?:\.\d+)?)%\s*毒素"),
        ("cold", r"\+(\d+(?:\.\d+)?)%\s*cold", r"\+(\d+(?:\.\d+)?)%\s*冰冻"),
        ("heat", r"\+(\d+(?:\.\d+)?)%\s*heat", r"\+(\d+(?:\.\d+)?)%\s*火焰"),
        ("electricity", r"\+(\d+(?:\.\d+)?)%\s*electric(?:ity)?", r"\+(\d+(?:\.\d+)?)%\s*电击"),
    )
    for ek, p_en, p_zh in elem_patterns:
        m = re.search(p_en, en_s, re.I) or re.search(p_zh, zh_s, re.I)
        if m:
            out["element"] = ek
            out["element_value"] = float(m.group(1)) / 100.0
            break

    ips_patterns = (
        ("impact", r"\+(\d+(?:\.\d+)?)%\s*impact\b", r"\+(\d+(?:\.\d+)?)%\s*冲击"),
        ("puncture", r"\+(\d+(?:\.\d+)?)%\s*puncture\b", r"\+(\d+(?:\.\d+)?)%\s*穿刺"),
        ("slash", r"\+(\d+(?:\.\d+)?)%\s*slash\b", r"\+(\d+(?:\.\d+)?)%\s*切割"),
    )
    for ik, p_en, p_zh in ips_patterns:
        m = re.search(p_en, en_s, re.I) or re.search(p_zh, zh_s)
        if m:
            out["ips_type"] = ik
            out["ips_value"] = float(m.group(1)) / 100.0
            break

    stat_patterns = (
        ("multishot", r"\+(\d+(?:\.\d+)?)%\s*multishot", r"\+(\d+(?:\.\d+)?)%\s*多重射击"),
        ("crit_chance", r"\+(\d+(?:\.\d+)?)%\s*critical\s*chance", r"\+(\d+(?:\.\d+)?)%\s*暴击几率"),
        ("crit_damage", r"\+(\d+(?:\.\d+)?)%\s*critical\s*damage", r"\+(\d+(?:\.\d+)?)%\s*暴击伤害"),
        ("fire_rate", r"\+(\d+(?:\.\d+)?)%\s*(?:fire\s*rate|attack\s*speed)", r"\+(\d+(?:\.\d+)?)%\s*(?:射速|攻击速度)"),
        ("status_chance", r"\+(\d+(?:\.\d+)?)%\s*status\s*chance", r"\+(\d+(?:\.\d+)?)%\s*触发几率"),
        ("reload", r"\+(\d+(?:\.\d+)?)%\s*reload\s*speed", r"\+(\d+(?:\.\d+)?)%\s*装填速度"),
        ("range_m", r"\+(\d+(?:\.\d+)?)\s*m?\s*range", r"\+(\d+(?:\.\d+)?)\s*攻击范围"),
    )
    for sk, p_en, p_zh in stat_patterns:
        m = re.search(p_en, en_s, re.I) or re.search(p_zh, zh_s)
        if m:
            val = float(m.group(1))
            out[sk] = val if sk == "range_m" else val / 100.0

    # Generic base damage (avoid matching elemental/crit/status/Sentient damage)
    m_dmg = re.search(r"\+(\d+(?:\.\d+)?)%\s*(?:melee\s+)?damage(?!\s*to\b)", en_s, re.I) or re.search(
        r"\+(\d+(?:\.\d+)?)%\s*(?:近战)?伤害", zh_s
    )
    if m_dmg:
        out["damage"] = float(m_dmg.group(1)) / 100.0
    return out


def _is_conclave_pvp_only_mod(rec: Any) -> bool:
    """Return True if a Codex ModRecord is Conclave / PvP-only and must be excluded from PvE Build Optimizer pools."""
    if bool(getattr(rec, "is_conclave", False)) or bool(getattr(rec, "conclave", False)) or bool(getattr(rec, "pvp", False)):
        return True
    uname = str(getattr(rec, "unique_name", "") or "").strip().lower()
    if uname and any(tok in uname for tok in ("/pvpmods/", "/pvp/", "/conclave/")):
        return True
    tp_blob = f"{getattr(rec, 'mod_type', '') or ''} {getattr(rec, 'compat_name', '') or ''}".lower()
    if any(tok in tp_blob for tok in ("conclave", "pvp", "武形秘仪")):
        return True
    sources = getattr(rec, "sources", None) or []
    if sources:
        locs = [
            f"{getattr(s, 'location_en', '') or ''} {getattr(s, 'location_zh', '') or ''}".lower()
            for s in sources
        ]
        if locs and all(
            any(tok in loc for tok in ("conclave", "武形秘仪", "pvp", "cephalon capture", "annihilation", "lunaro"))
            for loc in locs
        ):
            return True
    return False


def _merge_codex_mods_into_catalog(mods_map: Dict[str, Tuple[ModDef, ...]]) -> None:
    """Sync any weapon Mods from ModDropRepository (`资料图鉴`) that are missing from `optimizer_catalog.json`."""
    global _CODEX_DYNAMIC_META_CACHE
    _CODEX_DYNAMIC_META_CACHE = {}
    try:
        from src.icon_manager import normalize_polarity_key
        from src.mod_drop_data import ModDropRepository

        recs = ModDropRepository.instance().list_mods()
    except Exception:
        return
    if not recs:
        return

    stats_table = _load_mod_stats_table()
    by_cls_lists: Dict[str, List[ModDef]] = {k: list(v) for k, v in mods_map.items()}
    # Track all curated catalog Mods across ALL classes so class-specific Mods (e.g. Shotgun-only
    # `scattered_justice` tagged as generic "Primary Mod" in Codex) never leak into `rifle`.
    all_seen_en: Set[str] = {
        " ".join((m.name_en or "").strip().split()).lower()
        for v in mods_map.values()
        for m in v
    }
    all_seen_id: Set[str] = {
        (m.id or "").strip().lower()
        for v in mods_map.values()
        for m in v
    }

    for rec in recs:
        w_cls = _CODEX_MOD_TYPE_TO_CLASS.get((rec.mod_type or "").strip().lower())
        if not w_cls or w_cls not in by_cls_lists:
            continue
        en_name = (rec.name_en or "").strip()
        if not en_name:
            continue
        en_k = " ".join(en_name.split()).lower()
        mod_id = (rec.slug or en_k.replace(" ", "_").replace("-", "_").replace("'", "")).strip().lower()

        # Skip Mods already curated in any weapon class and skip Conclave / PvP-only Mods
        if en_k in all_seen_en or mod_id in all_seen_id:
            continue
        if _is_conclave_pvp_only_mod(rec):
            continue

        # Cache dynamic polarity/drain/stats from ModRecord so newly added Codex Mods work even before mod_stats.json updates
        norm_pol = normalize_polarity_key(rec.polarity) or ""
        rec_drain = int(getattr(rec, "drain", 0) or 0)
        rec_sz = str(getattr(rec, "stats_zh", "") or "").strip()
        rec_se = str(getattr(rec, "stats_en", "") or "").strip()
        if norm_pol or rec_drain > 0 or rec_sz or rec_se:
            _CODEX_DYNAMIC_META_CACHE[en_k] = (norm_pol, rec_drain, rec_sz, rec_se)

        tbl_entry = stats_table.get(en_k) if isinstance(stats_table, dict) else None
        st_zh = rec_sz or (str(tbl_entry.get("zh") or "") if isinstance(tbl_entry, dict) else "")
        st_en = rec_se or (str(tbl_entry.get("en") or "") if isinstance(tbl_entry, dict) else "")
        parsed = _parse_codex_mod_numeric_stats(st_en, st_zh)
        compat_en_raw = str(tbl_entry.get("compat_en") or "").strip() if isinstance(tbl_entry, dict) else ""
        compat_wk = _norm_weapon_key("", compat_en_raw) if compat_en_raw else ""

        # Auto-derive mutual exclusion group for variant prefixes (Synaptic/Primed/Galvanized/Amalgam/Archon/Umbral/Sacrificial)
        import re as _re

        derived_excl = ""
        low_en = en_name.lower()
        for _vpre in (
            "kinbound ",
            "synaptic ",
            "primed ",
            "galvanized ",
            "amalgam ",
            "archon ",
            "umbral ",
            "sacrificial ",
            "flawed ",
        ):
            if low_en.startswith(_vpre) and len(low_en) > len(_vpre):
                base_slug = _re.sub(r"[^a-z0-9]+", "_", low_en[len(_vpre) :].strip()).strip("_")
                if base_slug:
                    derived_excl = base_slug
                    # If the base Mod already exists in this class without an exclusive_group, bind it too
                    for bi, bm in enumerate(by_cls_lists[w_cls]):
                        if bm.id == base_slug or _re.sub(r"[^a-z0-9]+", "_", bm.name_en.lower()).strip("_") == base_slug:
                            if bm.exclusive_group:
                                derived_excl = bm.exclusive_group
                            else:
                                from dataclasses import replace as _dc_replace

                                by_cls_lists[w_cls][bi] = _dc_replace(bm, exclusive_group=derived_excl)
                            break
                break

        by_cls_lists[w_cls].append(
            ModDef(
                id=mod_id,
                name_zh=(rec.name_zh or en_name).strip(),
                name_en=en_name,
                exclusive_group=derived_excl,
                damage=float(parsed["damage"]),
                multishot=float(parsed["multishot"]),
                crit_chance=float(parsed["crit_chance"]),
                crit_damage=float(parsed["crit_damage"]),
                fire_rate=float(parsed["fire_rate"]),
                status_chance=float(parsed["status_chance"]),
                reload=float(parsed["reload"]),
                range_m=float(parsed["range_m"]),
                element=str(parsed["element"]),
                element_value=float(parsed["element_value"]),
                ips_type=str(parsed["ips_type"]),
                ips_value=float(parsed["ips_value"]),
                compat_weapon=compat_wk,
                optimizer_core=False,
                stat_display_zh=st_zh,
                stat_display_en=st_en,
            )
        )
        all_seen_en.add(en_k)
        all_seen_id.add(mod_id)

    for k, mlist in by_cls_lists.items():
        mods_map[k] = tuple(mlist)


def _load_catalog() -> Tuple[
    Dict[str, Tuple[ModDef, ...]],
    Dict[str, Tuple[ArcaneDef, ...]],
    Dict[str, Dict[str, float]],
]:
    global _CATALOG_CACHE
    if _CATALOG_CACHE is not None:
        return _CATALOG_CACHE

    cat_path = _resolve_catalog_path()
    if cat_path is None:
        _CATALOG_CACHE = (MOD_POOLS, ARCANE_POOLS, {})
        return _CATALOG_CACHE

    try:
        raw = json.loads(cat_path.read_text(encoding="utf-8"))
        mods_map: Dict[str, Tuple[ModDef, ...]] = {}
        arcanes_map: Dict[str, Tuple[ArcaneDef, ...]] = {}
        weapons_map: Dict[str, Dict[str, float]] = {}

        raw_weapons = raw.get("weapons")
        if isinstance(raw_weapons, dict):
            for wk, wv in raw_weapons.items():
                if isinstance(wv, dict):
                    weapons_map[str(wk).lower()] = {
                        "base_damage": float(wv.get("base_damage") or 100.0),
                        "fire_rate": float(wv.get("fire_rate") or 1.0),
                        "multishot": float(wv.get("multishot") or 1.0),
                        "range_m": float(wv.get("range_m") or 0.0),
                    }

        stats_table_cat = _load_mod_stats_table()
        for cls, fallback_pool in MOD_POOLS.items():
            items = (raw.get("mods") or {}).get(cls)
            if not isinstance(items, list) or not items:
                mods_map[cls] = fallback_pool
                continue
            parsed_mods: List[ModDef] = []
            for d in items:
                if not isinstance(d, dict) or not d.get("id"):
                    continue
                en_name_d = str(d.get("name_en") or d["id"])
                cw_d = str(d.get("compat_weapon") or "").strip()
                if not cw_d:
                    te_d = stats_table_cat.get(" ".join(en_name_d.strip().split()).lower())
                    if isinstance(te_d, dict) and te_d.get("compat_en"):
                        raw_ce = str(te_d.get("compat_en") or "").strip()
                        if raw_ce.lower() not in _GENERIC_COMPAT_CLASSES:
                            cw_d = _norm_weapon_key("", raw_ce)
                if cw_d.lower() in _GENERIC_COMPAT_CLASSES:
                    cw_d = ""
                parsed_mods.append(
                    ModDef(
                        id=str(d["id"]),
                        name_zh=str(d.get("name_zh") or d["id"]),
                        name_en=en_name_d,
                        exclusive_group=str(d.get("exclusive_group") or ""),
                        damage=float(d.get("damage") or 0.0),
                        multishot=float(d.get("multishot") or 0.0),
                        crit_chance=float(d.get("crit_chance") or 0.0),
                        crit_damage=float(d.get("crit_damage") or 0.0),
                        fire_rate=float(d.get("fire_rate") or 0.0),
                        status_chance=float(d.get("status_chance") or 0.0),
                        status_damage=float(d.get("status_damage") or 0.0),
                        faction=float(d.get("faction") or 0.0),
                        weakpoint=float(d.get("weakpoint") or 0.0),
                        punch_through=float(d.get("punch_through") or 0.0),
                        range_m=float(d.get("range_m") or 0.0),
                        reload=float(d.get("reload") or 0.0),
                        initial_combo=float(d.get("initial_combo") or 0.0),
                        heavy_dmg=float(d.get("heavy_dmg") or 0.0),
                        slam_dmg=float(d.get("slam_dmg") or 0.0),
                        element=str(d["element"]) if d.get("element") else None,
                        element_value=float(d.get("element_value") or 0.0),
                        ips_type=str(d.get("ips_type") or ""),
                        ips_value=float(d.get("ips_value") or 0.0),
                        co_per_status=float(d.get("co_per_status") or 0.0),
                        blood_rush_cc=float(d.get("blood_rush_cc") or 0.0),
                        weeping_sc=float(d.get("weeping_sc") or 0.0),
                        hunter_munitions=bool(d.get("hunter_munitions")),
                        is_bane=bool(d.get("is_bane")),
                        is_exilus=bool(d.get("is_exilus")),
                        compat_weapon=cw_d,
                        optimizer_core=bool(d.get("optimizer_core", False)),
                        stat_display_zh=str(d.get("stat_display_zh") or ""),
                        stat_display_en=str(d.get("stat_display_en") or ""),
                        raw_stats_zh=tuple(str(x) for x in (d.get("raw_stats_zh") or [])),
                        raw_stats_en=tuple(str(x) for x in (d.get("raw_stats_en") or [])),
                    )
                )
            if parsed_mods:
                # Ensure built-in weapon-exclusive priority core augments (e.g. Sentient Surge, Acid Shells)
                # remain present & marked optimizer_core=True even when loading an older optimizer_catalog.json
                by_id = {m.id: i for i, m in enumerate(parsed_mods)}
                for fb_m in fallback_pool:
                    if fb_m.compat_weapon and fb_m.optimizer_core:
                        if fb_m.id in by_id:
                            parsed_mods[by_id[fb_m.id]] = fb_m
                        else:
                            parsed_mods.append(fb_m)
                mods_map[cls] = tuple(parsed_mods)
            else:
                mods_map[cls] = fallback_pool

        for cls, fallback_arcs in ARCANE_POOLS.items():
            items = (raw.get("arcanes") or {}).get(cls)
            if not isinstance(items, list):
                arcanes_map[cls] = fallback_arcs
                continue
            parsed_arcs: List[ArcaneDef] = []
            for d in items:
                if not isinstance(d, dict) or not d.get("id"):
                    continue
                parsed_arcs.append(
                    ArcaneDef(
                        id=str(d["id"]),
                        name_zh=str(d.get("name_zh") or d["id"]),
                        name_en=str(d.get("name_en") or d["id"]),
                        damage=float(d.get("damage") or 0.0),
                        multishot=float(d.get("multishot") or 0.0),
                        crit_damage=float(d.get("crit_damage") or 0.0),
                        crit_chance=float(d.get("crit_chance") or 0.0),
                        weakpoint=float(d.get("weakpoint") or 0.0),
                        reload=float(d.get("reload") or 0.0),
                        status_chance=float(d.get("status_chance") or 0.0),
                        corrosive_bonus=float(d.get("corrosive_bonus") or 0.0),
                        heat_bonus=float(d.get("heat_bonus") or 0.0),
                        influence_aoe=bool(d.get("influence_aoe")),
                        afflictions_bonus=bool(d.get("afflictions_bonus")),
                        optimizer_core=bool(d.get("optimizer_core", False)),
                        desc_zh=str(d.get("desc_zh") or ""),
                        desc_en=str(d.get("desc_en") or ""),
                    )
                )
            arcanes_map[cls] = tuple(parsed_arcs)

        _merge_codex_mods_into_catalog(mods_map)
        _CATALOG_CACHE = (mods_map, arcanes_map, weapons_map)
        return _CATALOG_CACHE
    except Exception:
        _CATALOG_CACHE = (MOD_POOLS, ARCANE_POOLS, {})
        return _CATALOG_CACHE


_MOD_STATS_INDEX_CACHE: Optional[Dict[str, Tuple[ModDef, str]]] = None
_MOD_STATS_FILE_CACHE: Optional[Dict[str, Dict[str, str]]] = None

_EXTRA_CODEX_MOD_STATS: Dict[str, Tuple[str, str]] = {
    "caustic bloodlust": ("+60% 腐蚀伤害 · +10% 攻击速度", "+60% Corrosive · +10% Attack Speed"),
    "caustic severity": ("+60% 腐蚀伤害 · +40% 近战伤害", "+60% Corrosive · +40% Melee Damage"),
    "sensate claws": ("+90% Tau 伤害", "+90% Tau Damage"),
    "sensate edge": ("+120% Tau 伤害", "+120% Tau Damage"),
}


def reload_optimizer_catalog() -> None:
    """Clear cached optimizer catalog, build rules & Codex Mod stats so updated data is reloaded on next access."""
    global _CATALOG_CACHE, _MOD_STATS_INDEX_CACHE, _MOD_STATS_FILE_CACHE
    _CATALOG_CACHE = None
    _MOD_STATS_INDEX_CACHE = None
    _MOD_STATS_FILE_CACHE = None
    try:
        from src.build_rules import BuildRulesRepository

        BuildRulesRepository.instance().reload()
    except Exception:
        pass


def _load_mod_stats_table() -> Dict[str, Dict[str, str]]:
    """Lazy-load bilingual Mod stats table, preferring the highest `schema_version` across runtime & bundled dirs."""
    global _MOD_STATS_FILE_CACHE
    if _MOD_STATS_FILE_CACHE is not None:
        return _MOD_STATS_FILE_CACHE
    import sys
    from src.data_updater import resolve_data_file
    from src.settings_manager import get_data_dir

    search_dirs: List[Path] = []
    try:
        search_dirs.append(get_data_dir())
    except Exception:
        pass
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        search_dirs.append(Path(meipass) / "data")
    search_dirs.append(Path(__file__).resolve().parent.parent / "data")

    best_score: Tuple[int, int, int] = (-1, -1, -1)
    best_table: Dict[str, Dict[str, str]] = {}
    seen_paths: set[str] = set()

    for fname_priority, fname in ((1, "mod_stats_cache.json"), (0, "mod_stats.json")):
        cand_paths: List[Path] = [d / fname for d in search_dirs]
        try:
            rp = resolve_data_file(fname)
            if rp is not None:
                cand_paths.append(rp)
        except Exception:
            pass
        for p in cand_paths:
            try:
                key = str(p.resolve()).lower()
                if key in seen_paths or not p.is_file():
                    continue
                seen_paths.add(key)
                raw = json.loads(p.read_text(encoding="utf-8"))
                st = raw.get("stats") if isinstance(raw, dict) else None
                if not isinstance(st, dict) or not st:
                    continue
                schema_ver = int(raw.get("schema_version") or 1)
                score = (schema_ver, fname_priority, len(st))
                if score > best_score:
                    best_score = score
                    best_table = st
            except Exception:
                continue
    _MOD_STATS_FILE_CACHE = best_table
    return _MOD_STATS_FILE_CACHE


POLARITY_DISPLAY: Dict[str, Tuple[str, str]] = {
    "madurai": ("V", "#F87171"),
    "vazarin": ("D", "#60A5FA"),
    "naramon": ("—", "#A78BFA"),
    "zenurik": ("=", "#34D399"),
    "unairu": ("R", "#F59E0B"),
    "umbra": ("U", "#EAB308"),
    "penjaga": ("Y", "#38BDF8"),
    "universal": ("O", "#94A3B8"),
}


def calc_effective_drain(base_drain: int, polarized: bool = False) -> int:
    """Return Warframe Mod capacity drain (halved and rounded up when slot polarity matches)."""
    d = max(0, int(base_drain))
    if not polarized or d <= 0:
        return d
    return (d + 1) // 2


def lookup_mod_polarity_and_drain(
    name_en: str,
    name_zh: str = "",
    mod_id: str = "",
) -> Tuple[str, int]:
    """Return `(polarity_key, max_rank_drain)` from DE PublicExport table or live Mod Codex with safe fallback."""
    en_k = " ".join((name_en or "").strip().split()).lower()
    if en_k:
        entry = _load_mod_stats_table().get(en_k)
        if isinstance(entry, dict):
            pol = str(entry.get("pol") or "").strip().lower()
            drain = int(entry.get("drain") or 0)
            if drain > 0:
                return pol, drain
        dyn = _CODEX_DYNAMIC_META_CACHE.get(en_k)
        if dyn is not None:
            d_pol, d_drain, _dz, _de = dyn
            if d_pol or d_drain > 0:
                return (d_pol or "madurai"), (d_drain if d_drain > 0 else 11)
    # Fallback heuristic for synthetic/test mods
    mid = (mod_id or "").strip().lower()
    if mid.startswith(("primed_", "sacrificial_", "kinbound_")):
        return ("umbra" if mid.startswith(("sacrificial_", "kinbound_")) else "madurai"), 16
    if mid.startswith("galvanized_"):
        return "madurai", 12
    if mid in ("serration", "hornet_strike", "split_chamber", "hells_chamber", "barrel_diffusion", "condition_overload"):
        return "madurai", 14
    return "madurai", 9


def lookup_mod_polarity(name_en: str, name_zh: str = "") -> str:
    """Return raw polarity key from bundled DE PublicExport table or live Mod Codex, or '' when unknown."""
    en_k = " ".join((name_en or "").strip().split()).lower()
    if en_k:
        entry = _load_mod_stats_table().get(en_k)
        if isinstance(entry, dict):
            pol = str(entry.get("pol") or "").strip().lower()
            if pol:
                return pol
        dyn = _CODEX_DYNAMIC_META_CACHE.get(en_k)
        if dyn is not None and dyn[0]:
            return dyn[0]
    return ""


_GENERIC_COMPAT_CLASSES = frozenset({
    "archgun", "arch-gun", "archmelee", "arch-melee", "archwing",
    "primary", "secondary", "rifle", "shotgun", "pistol", "melee",
    "warframe", "companion", "sentinel", "beast", "robotic", "parazon", "k-drive", "necramech",
    "空战枪械", "空战近战", "主武器", "副武器", "步枪", "霰弹枪", "手枪", "近战", "战甲", "同伴",
})


def lookup_mod_compat_weapon(name_en: str, name_zh: str = "", lang: str = "zh_CN") -> str:
    """Return exclusive weapon/warframe name for weapon/warframe-specific Mods (e.g. '海克' / 'Hek'), or ''."""
    is_zh = lang in ("zh_CN", "zh_TW")
    en_k = " ".join((name_en or "").strip().split()).lower()
    if en_k:
        entry = _load_mod_stats_table().get(en_k)
        if isinstance(entry, dict):
            raw_en = str(entry.get("compat_en") or "").strip()
            if raw_en.lower() in _GENERIC_COMPAT_CLASSES:
                return ""
            val = str(entry.get("compat_zh" if is_zh else "compat_en") or raw_en or "").strip()
            if val and val.lower() not in _GENERIC_COMPAT_CLASSES:
                return val
    return ""


def lookup_mod_stats_text(name_en: str, name_zh: str = "", lang: str = "zh_CN") -> str:
    """Return concise Mod stats for Codex display (zero network I/O, cached in memory)."""
    global _MOD_STATS_INDEX_CACHE
    is_zh = lang in ("zh_CN", "zh_TW")
    en_k = " ".join((name_en or "").strip().split()).lower()
    zh_k = "".join((name_zh or "").strip().split()).lower()

    # 1. Complete DE PublicExport bilingual stats table (covers Warframe / Weapon / Companion / Parazon / Tau)
    if en_k:
        entry = _load_mod_stats_table().get(en_k)
        if isinstance(entry, dict):
            txt = (entry.get("zh") or entry.get("en") or "") if is_zh else (entry.get("en") or entry.get("zh") or "")
            if txt:
                return txt

    # 2. Curated fallback for non-weapon Tau/Fornax mods
    if en_k in _EXTRA_CODEX_MOD_STATS:
        pair = _EXTRA_CODEX_MOD_STATS[en_k]
        return pair[0] if is_zh else pair[1]

    # 3. Weapon optimizer catalog fallback
    if _MOD_STATS_INDEX_CACHE is None:
        mods_map, _, _ = _load_catalog()
        idx: Dict[str, Tuple[ModDef, str]] = {}
        for w_cls, mlist in mods_map.items():
            for m in mlist:
                k_en = " ".join((m.name_en or "").strip().split()).lower()
                k_zh = "".join((m.name_zh or "").strip().split()).lower()
                if k_en and k_en not in idx:
                    idx[k_en] = (m, w_cls)
                if k_zh and k_zh not in idx:
                    idx[k_zh] = (m, w_cls)
        _MOD_STATS_INDEX_CACHE = idx

    hit = (_MOD_STATS_INDEX_CACHE.get(en_k) if en_k else None) or (
        _MOD_STATS_INDEX_CACHE.get(zh_k) if zh_k else None
    )
    if hit is None:
        return ""
    mod_def, w_cls = hit
    return format_mod_stats(mod_def, w_cls, lang)


def get_weapon_base_stats(
    weapon_slug: str = "",
    weapon_name_en: str = "",
    weapon_class: str = "rifle",
) -> Dict[str, float]:
    """Return real WFCD weapon base stats (`base_damage`, `fire_rate`, `multishot`, `range_m`)."""
    _, _, weapons_map = _load_catalog()
    wkey = _norm_weapon_key(weapon_slug, weapon_name_en)
    hit = weapons_map.get(wkey)
    if hit is not None:
        return hit
    # Fallback defaults by weapon class
    cls = (weapon_class or "rifle").strip().lower()
    if cls == "melee":
        return {"base_damage": 180.0, "fire_rate": 1.0, "multishot": 1.0, "range_m": 2.5}
    if cls == "shotgun":
        return {"base_damage": 300.0, "fire_rate": 2.5, "multishot": 8.0, "range_m": 0.0}
    if cls == "pistol":
        return {"base_damage": 80.0, "fire_rate": 5.0, "multishot": 1.0, "range_m": 0.0}
    return {"base_damage": 100.0, "fire_rate": 5.0, "multishot": 1.0, "range_m": 0.0}


_SUBTYPE_KEYWORDS: Dict[str, Tuple[str, ...]] = {
    "bow": (
        "bramma", "cernos", "dread", "paris", "nataruk", "daikyu", "lenz",
        "zhuge", "attica", "nagantaka", "cinta", "evensong", "artemis_bow", "bow",
    ),
    "sniper": (
        "rubico", "vectis", "lanka", "vulkar", "snipetron", "komorex",
        "sporothrix", "perigale", "vadarya",
    ),
    "glaive": (
        "glaive", "xoris", "falcor", "cerata", "orvius", "pathocyst",
        "kestrel", "halikar", "wolf_sledge",
    ),
    "tome": ("grimoire", "noctua"),
    "dagger": (
        "karyst", "ceramic_dagger", "innodem", "balla", "dark_dagger",
        "heat_dagger", "rumblejack", "sheev",
    ),
}


def _norm_weapon_key(weapon_slug: str = "", weapon_name_en: str = "") -> str:
    s = (weapon_slug or "").strip().lower()
    if s:
        return s.replace("-", "_").replace(" ", "_")
    en = (weapon_name_en or "").strip().lower().replace("&", " and ")
    return "".join(ch if ch.isalnum() else "_" for ch in en).strip("_")


def is_mod_compatible_with_weapon(
    mod: ModDef,
    *,
    weapon_slug: str = "",
    weapon_name_en: str = "",
) -> bool:
    """Return True if `mod` is universal (`compat_weapon == ''`) or matches the specified weapon."""
    cw = (mod.compat_weapon or "").strip().lower()
    if not cw or cw in _GENERIC_COMPAT_CLASSES:
        return True
    wkey = _norm_weapon_key(weapon_slug, weapon_name_en)
    if not wkey:
        return False
    if cw.startswith("subtype:"):
        st = cw.split(":", 1)[1]
        kws = _SUBTYPE_KEYWORDS.get(st, ())
        return any(kw == wkey or f"_{kw}" in wkey or f"{kw}_" in wkey for kw in kws)
    if mod.id == "scattered_justice" and wkey == "kuva_hek":
        return False
    return wkey == cw or wkey.endswith(f"_{cw}") or wkey.startswith(f"{cw}_")


def get_mod_pool(
    weapon_class: str,
    *,
    allow_bane_mods: bool = True,
    optimizer_only: bool = False,
    include_exilus: bool = False,
    weapon_slug: str = "",
    weapon_name_en: str = "",
) -> List[ModDef]:
    """Return candidate Mods for `weapon_class`, filtering weapon-exclusive Mods and Exilus Mods."""
    w_cls = (weapon_class or "rifle").strip().lower()
    mods_map, _, _ = _load_catalog()
    raw_pool = mods_map.get(w_cls, mods_map.get("rifle", RIFLE_MODS))
    has_weapon_ctx = bool((weapon_slug or "").strip() or (weapon_name_en or "").strip())
    out: List[ModDef] = []
    for m in raw_pool:
        if not include_exilus and m.is_exilus:
            continue
        if not allow_bane_mods and m.is_bane:
            continue
        if optimizer_only and not m.optimizer_core:
            continue
        if has_weapon_ctx:
            if not is_mod_compatible_with_weapon(m, weapon_slug=weapon_slug, weapon_name_en=weapon_name_en):
                continue
        elif optimizer_only and m.compat_weapon:
            continue
        out.append(m)
    return out if out else list(MOD_POOLS.get(w_cls, RIFLE_MODS))


def get_exilus_pool(
    weapon_class: str,
    *,
    weapon_slug: str = "",
    weapon_name_en: str = "",
) -> List[ModDef]:
    """Return all weapon-compatible Exilus (`is_exilus=True`) Mods for Slot #9."""
    full = get_mod_pool(
        weapon_class,
        allow_bane_mods=True,
        optimizer_only=False,
        include_exilus=True,
        weapon_slug=weapon_slug,
        weapon_name_en=weapon_name_en,
    )
    return [m for m in full if m.is_exilus]


@dataclass(frozen=True)
class WeaponVariantInfo:
    """One selectable weapon variant inside a Riven-sharing weapon family."""

    slug: str
    name_zh: str
    name_en: str
    weapon_class: str
    crit_chance: Optional[float] = None
    crit_mult: Optional[float] = None
    status_chance: Optional[float] = None
    tier_rank: int = 2
    is_adversary: bool = False


_VARIANT_FAMILY_CACHE: Optional[Tuple[Dict[str, List[WeaponVariantInfo]], Dict[str, str]]] = None

_VARIANT_SUFFIXES = ("_prime", "_wraith", "_vandal", "_umbra")
_VARIANT_PREFIXES_ALL = (
    "kuva_", "tenet_", "coda_", "prisma_", "mk1_", "vaykor_", "rakta_",
    "sancti_", "secura_", "synoid_", "telos_", "carmine_", "mara_", "dex_",
)
# Non-adversary prefixes that CAN still equip Incarnon Genesis adapters
_INCARNON_ELIGIBLE_PREFIXES = (
    "prisma_", "mk1_", "vaykor_", "rakta_", "sancti_", "secura_", "synoid_", "telos_", "carmine_", "mara_", "dex_",
)


def is_progenitor_weapon(weapon_slug: str = "", weapon_name_en: str = "") -> bool:
    """Return True if weapon is a Kuva (赤毒), Tenet (信条), or Coda (终幕) Progenitor Valence weapon."""
    wkey = _norm_weapon_key(weapon_slug, weapon_name_en)
    return wkey.startswith(("kuva_", "tenet_", "coda_"))


def get_default_progenitor_element(
    weapon_slug: str = "",
    weapon_name_en: str = "",
    weapon_class: str = "rifle",
) -> str:
    """Return the hottest meta Progenitor Valence element for a Kuva/Tenet/Coda weapon."""
    wkey = _norm_weapon_key(weapon_slug, weapon_name_en)
    if wkey in _META_PROGENITOR_DEFAULTS:
        return _META_PROGENITOR_DEFAULTS[wkey]
    cls = (weapon_class or "rifle").strip().lower()
    if cls == "melee":
        return "electricity"
    if cls == "pistol":
        return "magnetic"
    return "toxin"


def _base_family_key(slug: str, *, allow_adversary: bool = True) -> str:
    s = _norm_weapon_key(slug)
    if not s:
        return ""
    # Preserve distinct non-sharing families (Mutalist Cernos/Quanta, Dragon Nikana, Dex Dakra/Furis/Sybaris? Wait: Dex Sybaris shares Sybaris!)
    if s in ("mutalist_cernos", "mutalist_quanta", "dragon_nikana", "dex_dakra"):
        return s
    for suf in _VARIANT_SUFFIXES:
        if s.endswith(suf) and len(s) > len(suf):
            s = s[: -len(suf)]
            break
    prefixes = _VARIANT_PREFIXES_ALL if allow_adversary else _INCARNON_ELIGIBLE_PREFIXES
    for pre in prefixes:
        if s.startswith(pre) and len(s) > len(pre):
            s = s[len(pre) :]
            break
    s = s.replace("_and_", "_")
    return s.strip("_")


def is_incarnon_weapon(weapon_slug: str = "", weapon_name_en: str = "") -> bool:
    """Return True ONLY if this exact weapon/variant actually has an Incarnon / Incarnon Genesis form."""
    wkey = _norm_weapon_key(weapon_slug, weapon_name_en)
    if not wkey or is_progenitor_weapon(wkey):
        return False
    if wkey in _ALL_INCARNON_FAMILIES:
        return True
    fam = _base_family_key(wkey, allow_adversary=False)
    return fam in _ALL_INCARNON_FAMILIES


def is_zariman_non_crit_weapon(weapon_slug: str = "", weapon_name_en: str = "") -> bool:
    """Return True ONLY for Phenmor / Laetum / Felarx (+2000% Non-Crit Devouring Attrition)."""
    wkey = _norm_weapon_key(weapon_slug, weapon_name_en)
    return wkey in _ZARIMAN_NON_CRIT_FAMILIES


def _variant_tier_rank(slug: str) -> int:
    s = _norm_weapon_key(slug)
    if s.endswith("_prime") or s.startswith(("kuva_", "tenet_", "coda_")) or s.endswith("_umbra"):
        return 4
    if s.endswith(("_wraith", "_vandal")) or s.startswith(
        ("prisma_", "vaykor_", "rakta_", "sancti_", "secura_", "synoid_", "telos_", "carmine_", "mara_", "dex_")
    ):
        return 3
    if s.startswith("mk1_"):
        return 1
    return 2


def _resolve_weapons_riven_path() -> Optional[Path]:
    candidates: List[Path] = []
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.append(exe_dir / "data" / "weapons_riven.json")
        candidates.append(exe_dir / "_internal" / "data" / "weapons_riven.json")
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "data" / "weapons_riven.json")
    candidates.append(Path(__file__).resolve().parent.parent / "data" / "weapons_riven.json")
    for p in candidates:
        if p.is_file():
            return p
    return None


def _load_variant_families() -> Tuple[Dict[str, List[WeaponVariantInfo]], Dict[str, str]]:
    global _VARIANT_FAMILY_CACHE
    if _VARIANT_FAMILY_CACHE is not None:
        return _VARIANT_FAMILY_CACHE

    by_family: Dict[str, List[WeaponVariantInfo]] = {}
    slug_to_family: Dict[str, str] = {}
    path = _resolve_weapons_riven_path()
    if path is None:
        _VARIANT_FAMILY_CACHE = (by_family, slug_to_family)
        return _VARIANT_FAMILY_CACHE

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        wmap = raw.get("weapons") if isinstance(raw, dict) else {}
        if not isinstance(wmap, dict):
            _VARIANT_FAMILY_CACHE = (by_family, slug_to_family)
            return _VARIANT_FAMILY_CACHE

        # Deduplicate aliases pointing to the same slug (prefer dotted canonical ZH name like "赤毒·布拉玛")
        by_slug: Dict[str, Tuple[str, Dict[str, object]]] = {}
        for zh_name, info in wmap.items():
            if not isinstance(info, dict):
                continue
            slug = _norm_weapon_key(str(info.get("slug") or ""), str(info.get("en_name") or ""))
            if not slug:
                continue
            prev = by_slug.get(slug)
            if prev is None:
                by_slug[slug] = (str(zh_name), info)
            else:
                prev_zh, prev_info = prev
                # Strictly prefer canonical DE official ZH name (`is_canonical_riven=True`) over OCR/legacy aliases
                score_new = (
                    (100 if info.get("is_canonical_riven") else 0)
                    + (2 if "·" in zh_name else 0)
                    + (2 if "Prime" in zh_name else 0)
                    + len(zh_name)
                )
                score_old = (
                    (100 if prev_info.get("is_canonical_riven") else 0)
                    + (2 if "·" in prev_zh else 0)
                    + (2 if "Prime" in prev_zh else 0)
                    + len(prev_zh)
                )
                if score_new > score_old:
                    by_slug[slug] = (str(zh_name), info)

        # Pre-pass: record base weapon's primary class (e.g. base 'rauta' is 'shotgun' so 'rauta_prime' inherits 'shotgun' even if upstream tags it 'rifle')
        base_primary_cls: Dict[str, str] = {"rauta": "shotgun"}
        for slug, (_zh, info) in by_slug.items():
            w_cls_0 = str(info.get("riven_class") or info.get("class") or "rifle").strip().lower()
            if _variant_tier_rank(slug) == 2 and w_cls_0 in ("rifle", "shotgun"):
                fam_0 = _base_family_key(slug, allow_adversary=True)
                if fam_0:
                    base_primary_cls[fam_0] = w_cls_0

        for slug, (zh_name, info) in by_slug.items():
            w_cls = str(info.get("riven_class") or info.get("class") or "rifle").strip().lower()
            en_name = str(info.get("en_name") or slug).strip()
            fam = _base_family_key(slug, allow_adversary=True)
            if not fam:
                continue
            if w_cls in ("rifle", "shotgun") and fam in base_primary_cls:
                w_cls = base_primary_cls[fam]
            fam_key = f"{w_cls}:{fam}"
            vinfo = WeaponVariantInfo(
                slug=slug,
                name_zh=zh_name,
                name_en=en_name,
                weapon_class=w_cls,
                crit_chance=float(info["crit_chance"]) if info.get("crit_chance") is not None else None,
                crit_mult=float(info["crit_mult"]) if info.get("crit_mult") is not None else None,
                status_chance=float(info["status_chance"]) if info.get("status_chance") is not None else None,
                tier_rank=_variant_tier_rank(slug),
                is_adversary=is_progenitor_weapon(slug, en_name),
            )
            by_family.setdefault(fam_key, []).append(vinfo)
            slug_to_family[slug] = fam_key

        # Sort each family: strongest variant FIRST (Prime / Coda / Tenet / Kuva > Prisma/Wraith/Vandal/Syndicate > Base > MK1)
        for fk, vlist in by_family.items():
            vlist.sort(
                key=lambda v: (
                    -v.tier_rank,
                    -(1 if v.slug.endswith("_prime") else 0),
                    -(float(v.crit_chance or 0.0) * float(v.crit_mult or 1.5) + float(v.status_chance or 0.0)),
                    v.name_en,
                )
            )
    except Exception:
        pass

    _VARIANT_FAMILY_CACHE = (by_family, slug_to_family)
    return _VARIANT_FAMILY_CACHE


def pick_family_menu_representative(variants: Sequence[WeaponVariantInfo]) -> WeaponVariantInfo:
    """Pick the base/normal weapon as the dropdown menu representative; fall back to strongest variant only if no base exists."""
    for v in variants:
        if v.tier_rank == 2:
            return v
    return variants[0]


def get_weapon_variants(
    weapon_slug: str = "",
    weapon_name_en: str = "",
    weapon_class: str = "rifle",
) -> List[WeaponVariantInfo]:
    """Return all Riven-sharing variants of this weapon, ordered with the strongest variant FIRST."""
    by_family, slug_to_family = _load_variant_families()
    wkey = _norm_weapon_key(weapon_slug, weapon_name_en)
    if not wkey:
        return []
    fam_key = slug_to_family.get(wkey)
    if not fam_key:
        fam = _base_family_key(wkey, allow_adversary=True)
        cls = (weapon_class or "rifle").strip().lower()
        fam_key = f"{cls}:{fam}"
    variants = by_family.get(fam_key, [])
    if len(variants) <= 1:
        return list(variants)
    return list(variants)


def apply_variant_to_evaluation(ev: RivenEvaluation, variant: WeaponVariantInfo) -> RivenEvaluation:
    """Return a lightweight copy of `ev` targeting the selected upgraded `variant` (preserving Riven stats)."""
    from dataclasses import replace

    return replace(
        ev,
        weapon_name=variant.name_zh,
        weapon_name_en=variant.name_en,
        weapon_slug=variant.slug,
        weapon_class=variant.weapon_class or ev.weapon_class,
        weapon_crit_chance=variant.crit_chance if variant.crit_chance is not None else ev.weapon_crit_chance,
        weapon_crit_mult=variant.crit_mult if variant.crit_mult is not None else ev.weapon_crit_mult,
        weapon_status_chance=variant.status_chance if variant.status_chance is not None else ev.weapon_status_chance,
    )


def get_available_archetypes_for_weapon(
    weapon_class: str,
    *,
    weapon_slug: str = "",
    weapon_name_en: str = "",
    crit_chance: Optional[float] = None,
    status_chance: Optional[float] = None,
) -> List[str]:
    """Return ONLY build archetypes truly applicable to this specific weapon (never shows Incarnon on non-Incarnon!)."""
    cls = (weapon_class or "rifle").strip().lower()
    wkey = _norm_weapon_key(weapon_slug, weapon_name_en)

    if cls == "archgun":
        return [ARCHETYPE_STANDARD]

    if cls == "melee":
        opts = [ARCHETYPE_AUTO, ARCHETYPE_MELEE_INFLUENCE, ARCHETYPE_HEAVY_ATTACK]
        if wkey not in _GLAIVE_SLUGS:
            opts.append(ARCHETYPE_HEAVY_SLAM)
        opts.append(ARCHETYPE_STANDARD)
        return opts

    # Ranged guns (rifle / shotgun / pistol): strictly check Incarnon & Zariman Non-Crit eligibility!
    has_incarnon = is_incarnon_weapon(weapon_slug, weapon_name_en)
    has_non_crit = is_zariman_non_crit_weapon(weapon_slug, weapon_name_en)
    cc = float(crit_chance) if (crit_chance is not None and crit_chance > 0) else 0.22
    sc = float(status_chance) if (status_chance is not None and status_chance > 0) else 0.20
    is_status_viable = (sc >= 0.28) or (cc <= 0.16 and sc >= 0.22)

    real_opts: List[str] = []
    if has_non_crit:
        real_opts.append(ARCHETYPE_NON_CRIT)
    if has_incarnon:
        real_opts.append(ARCHETYPE_INCARNON_META)
    real_opts.append(ARCHETYPE_STANDARD)
    if is_status_viable and not has_non_crit:
        real_opts.append(ARCHETYPE_STATUS_DOT)

    if len(real_opts) <= 1:
        return real_opts
    return [ARCHETYPE_AUTO] + real_opts


def get_available_archetypes_for_class(weapon_class: str) -> List[str]:
    """Backward-compatible wrapper returning default class-level archetypes."""
    return get_available_archetypes_for_weapon(weapon_class)


def detect_meta_archetype(
    ev: RivenEvaluation,
    riven_prof: Optional[Dict[str, object]] = None,
) -> Tuple[str, str, str]:
    """Auto-detect the hottest applicable meta build archetype for this specific weapon & Riven."""
    w_cls = (ev.weapon_class or "rifle").strip().lower()
    wkey = _norm_weapon_key(ev.weapon_slug, ev.weapon_name_en)
    matched_id = (ev.matched_archetype_id or "").strip().lower()
    matched_zh = (ev.matched_archetype_name or "").strip()
    matched_en = (ev.matched_archetype_name_en or "").strip()

    if is_zariman_non_crit_weapon(ev.weapon_slug, ev.weapon_name_en) or matched_id == "non_crit_devour":
        return (
            ARCHETYPE_NON_CRIT,
            matched_zh or ARCHETYPE_LABELS_ZH[ARCHETYPE_NON_CRIT],
            matched_en or ARCHETYPE_LABELS_EN[ARCHETYPE_NON_CRIT],
        )

    if w_cls == "melee":
        r_slam = float((riven_prof or {}).get("slam_dmg", 0.0))
        r_heavy = float((riven_prof or {}).get("heavy_dmg", 0.0))
        r_ic = float((riven_prof or {}).get("initial_combo", 0.0))
        if (wkey not in _GLAIVE_SLUGS) and (matched_id == "heavy_slam" or wkey in _SLAM_META_WEAPONS or r_slam >= 0.4):
            return (
                ARCHETYPE_HEAVY_SLAM,
                matched_zh or ARCHETYPE_LABELS_ZH[ARCHETYPE_HEAVY_SLAM],
                matched_en or ARCHETYPE_LABELS_EN[ARCHETYPE_HEAVY_SLAM],
            )
        if matched_id in ("heavy_statstick", "heavy_attack") or wkey in _HEAVY_META_WEAPONS or r_heavy >= 0.35 or r_ic >= 15.0:
            return (
                ARCHETYPE_HEAVY_ATTACK,
                matched_zh or ARCHETYPE_LABELS_ZH[ARCHETYPE_HEAVY_ATTACK],
                matched_en or ARCHETYPE_LABELS_EN[ARCHETYPE_HEAVY_ATTACK],
            )
        return (
            ARCHETYPE_MELEE_INFLUENCE,
            matched_zh or ARCHETYPE_LABELS_ZH[ARCHETYPE_MELEE_INFLUENCE],
            matched_en or ARCHETYPE_LABELS_EN[ARCHETYPE_MELEE_INFLUENCE],
        )

    if is_incarnon_weapon(ev.weapon_slug, ev.weapon_name_en):
        return (
            ARCHETYPE_INCARNON_META,
            matched_zh or ARCHETYPE_LABELS_ZH[ARCHETYPE_INCARNON_META],
            matched_en or ARCHETYPE_LABELS_EN[ARCHETYPE_INCARNON_META],
        )

    cc = float(ev.weapon_crit_chance) if (ev.weapon_crit_chance and ev.weapon_crit_chance > 0) else 0.22
    sc = float(ev.weapon_status_chance) if (ev.weapon_status_chance and ev.weapon_status_chance > 0) else 0.20
    if w_cls != "archgun" and cc <= 0.15 and sc >= 0.30:
        return (
            ARCHETYPE_STATUS_DOT,
            ARCHETYPE_LABELS_ZH[ARCHETYPE_STATUS_DOT],
            ARCHETYPE_LABELS_EN[ARCHETYPE_STATUS_DOT],
        )

    return (
        ARCHETYPE_STANDARD,
        matched_zh or ARCHETYPE_LABELS_ZH[ARCHETYPE_STANDARD],
        matched_en or ARCHETYPE_LABELS_EN[ARCHETYPE_STANDARD],
    )


WEAPON_MENU_GROUPS: Tuple[Tuple[str, str, str, Tuple[Tuple[str, str, str], ...]], ...] = (
    (
        "primary", "主手武器", "Primary",
        (
            ("rifle", "步枪", "Rifle"),
            ("machine_gun", "机枪", "Machine Gun"),
            ("precision", "精准步枪", "Precision Rifle"),
            ("shotgun", "霰弹枪", "Shotgun"),
            ("beam", "光束", "Beam"),
            ("bow", "弓箭/弩", "Bow / Crossbow"),
            ("launcher", "发射器", "Launcher"),
            ("kitgun", "组合枪 / 模块化", "Kitgun (Modular)"),
            ("misc", "杂项", "Misc"),
        ),
    ),
    (
        "secondary", "副手武器", "Secondary",
        (
            ("pistol", "手枪", "Pistol"),
            ("smg", "冲锋枪", "SMG"),
            ("shotgun", "霰弹枪", "Shotgun"),
            ("beam", "光束", "Beam"),
            ("thrown", "投掷物", "Thrown"),
            ("kitgun", "组合枪 / 模块化", "Kitgun (Modular)"),
            ("misc", "杂项", "Misc"),
        ),
    ),
    (
        "melee", "近战武器", "Melee",
        (
            ("light_blade", "轻刃", "Light Blade"),
            ("fist_fan", "拳套/武扇", "Fist / Warfan"),
            ("dual_blade", "双持利刃", "Dual Blades"),
            ("scythe", "镰刀", "Scythe"),
            ("polearm_staff", "棍棒/长柄武器", "Staff / Polearm"),
            ("hammer", "锤类武器", "Hammer / Heavy"),
            ("glaive", "战刃 (投掷)", "Glaive / Thrown"),
            ("gunblade", "枪刃", "Gunblade"),
            ("sword_shield", "剑盾", "Sword & Shield"),
            ("nunchaku", "双节棍", "Nunchaku"),
            ("zaw", "Zaw / 模块化", "Zaw (Modular)"),
            ("misc", "杂项", "Misc"),
        ),
    ),
    (
        "archgun", "空战武器", "Archguns",
        (
            ("heavy_gun", "空战枪械", "Archgun"),
        ),
    ),
    (
        "warframe", "战甲", "Warframe",
        (
            ("damage", "伤害", "Damage"),
            ("cc", "群体控制", "Crowd Control"),
            ("support", "辅助", "Support"),
            ("survival", "生存", "Survival"),
            ("stealth", "偷袭", "Stealth"),
        ),
    ),
    (
        "companion", "同伴", "Companion",
        (
            ("sentinel", "守护", "Sentinel"),
            ("moa", "恐鸟", "MOA"),
            ("hound", "猎犬", "Hound"),
            ("kubrow", "库狛", "Kubrow"),
            ("kavat", "库娃", "Kavat"),
            ("vulpaphyla", "狐帕菲拉", "Vulpaphyla"),
            ("predasite", "扑猎达赛", "Predasite"),
        ),
    ),
)

_WEAPON_MENU_META_CACHE: Optional[Dict[str, Tuple[str, str, str, str]]] = None


def _load_weapon_menu_meta() -> Dict[str, Tuple[str, str, str, str]]:
    """Lazy-load `{slug: (weapon_type, trigger, unique_name, weapon_group)}` from `weapons_riven.json`."""
    global _WEAPON_MENU_META_CACHE
    if _WEAPON_MENU_META_CACHE is not None:
        return _WEAPON_MENU_META_CACHE
    meta: Dict[str, Tuple[str, str, str, str]] = {}
    try:
        from src.data_updater import resolve_data_file

        p = resolve_data_file("weapons_riven.json")
        if p is not None and p.is_file():
            raw = json.loads(p.read_text(encoding="utf-8"))
            weapons = raw.get("weapons") if isinstance(raw, dict) else None
            items = list(weapons.values()) if isinstance(weapons, dict) else (weapons if isinstance(weapons, list) else [])
            for w in items:
                if not isinstance(w, dict):
                    continue
                slug = str(w.get("slug") or "").strip().lower()
                if not slug:
                    continue
                meta[slug] = (
                    str(w.get("weapon_type") or "").strip().lower(),
                    str(w.get("trigger") or "").strip().lower(),
                    str(w.get("unique_name") or "").strip().lower(),
                    str(w.get("weapon_group") or "").strip().lower(),
                )
    except Exception:
        pass
    _WEAPON_MENU_META_CACHE = meta
    return _WEAPON_MENU_META_CACHE


_WARFRAME_ROLE_ROSTER: Tuple[Tuple[str, str, str, str], ...] = (
    # 伤害 (Damage)
    ("ember", "Ember", "Ember (火鸡)", "damage"),
    ("saryn", "Saryn", "Saryn (毒妈)", "damage"),
    ("mesa", "Mesa", "Mesa (女枪)", "damage"),
    ("volt", "Volt", "Volt (电男)", "damage"),
    ("mirage", "Mirage", "Mirage (小丑)", "damage"),
    ("equinox", "Equinox", "Equinox (阴阳)", "damage"),
    ("excalibur", "Excalibur", "Excalibur (圣剑)", "damage"),
    ("garuda", "Garuda", "Garuda (血妈)", "damage"),
    ("gauss", "Gauss", "Gauss (高斯)", "damage"),
    ("gyre", "Gyre", "Gyre (电妹)", "damage"),
    ("kullervo", "Kullervo", "Kullervo (刀哥)", "damage"),
    ("dagath", "Dagath", "Dagath (无头马)", "damage"),
    ("sevagoth", "Sevagoth", "Sevagoth (暗影)", "damage"),
    ("titania", "Titania", "Titania (蝶妹)", "damage"),
    ("xaku", "Xaku", "Xaku (骨甲)", "damage"),
    ("protea", "Protea", "Protea (茶妹)", "damage"),
    ("temple", "Temple", "Temple (摇滚)", "damage"),
    # 群体控制 (Crowd Control)
    ("vauban", "Vauban", "Vauban (工程)", "cc"),
    ("nova", "Nova", "Nova (诺娃)", "cc"),
    ("nyx", "Nyx", "Nyx (精神)", "cc"),
    ("limbo", "Limbo", "Limbo (小明)", "cc"),
    ("banshee", "Banshee", "Banshee (女妖)", "cc"),
    ("frost", "Frost", "Frost (冰男)", "cc"),
    ("gara", "Gara", "Gara (玻璃)", "cc"),
    ("hydroid", "Hydroid", "Hydroid (水男)", "cc"),
    ("khora", "Khora", "Khora (猫甲)", "cc"),
    ("mag", "Mag", "Mag (磁妹)", "cc"),
    ("zephyr", "Zephyr", "Zephyr (鸟姐)", "cc"),
    ("caliban", "Caliban", "Caliban (卡利班)", "cc"),
    ("yareli", "Yareli", "Yareli (水妹)", "cc"),
    ("qorvex", "Qorvex", "Qorvex (水泥)", "cc"),
    ("koumei", "Koumei", "Koumei (御神签)", "cc"),
    # 辅助 (Support)
    ("trinity", "Trinity", "Trinity (奶妈)", "support"),
    ("wisp", "Wisp", "Wisp (花甲)", "support"),
    ("harrow", "Harrow", "Harrow (主教)", "support"),
    ("oberon", "Oberon", "Oberon (龙王)", "support"),
    ("octavia", "Octavia", "Octavia (音妈)", "support"),
    ("citrine", "Citrine", "Citrine (宝石)", "support"),
    ("dante", "Dante", "Dante (但丁)", "support"),
    ("jade", "Jade", "Jade (翡翠)", "support"),
    ("styanax", "Styanax", "Styanax (斯巴达)", "support"),
    ("nekros", "Nekros", "Nekros (摸尸)", "support"),
    # 生存 (Survival)
    ("rhino", "Rhino", "Rhino (犀牛)", "survival"),
    ("inaros", "Inaros", "Inaros (沙甲)", "survival"),
    ("nidus", "Nidus", "Nidus (蛆甲)", "survival"),
    ("nezha", "Nezha", "Nezha (哪吒)", "survival"),
    ("revenant", "Revenant", "Revenant (夜灵)", "survival"),
    ("hildryn", "Hildryn", "Hildryn (盾姐)", "survival"),
    ("valkyr", "Valkyr", "Valkyr (瓦喵)", "survival"),
    ("atlas", "Atlas", "Atlas (土甲)", "survival"),
    ("baruuk", "Baruuk", "Baruuk (武僧)", "survival"),
    ("grendel", "Grendel", "Grendel (肥宅)", "survival"),
    ("lavos", "Lavos", "Lavos (炼金)", "survival"),
    ("wukong", "Wukong", "Wukong (悟空)", "survival"),
    ("chroma", "Chroma", "Chroma (龙甲)", "survival"),
    ("oraxia", "Oraxia", "Oraxia (蛛女)", "survival"),
    # 偷袭 (Stealth)
    ("loki", "Loki", "Loki (洛基)", "stealth"),
    ("ash", "Ash", "Ash (灰烬)", "stealth"),
    ("ivara", "Ivara", "Ivara (弓妹)", "stealth"),
    ("voruna", "Voruna", "Voruna (狼女)", "stealth"),
    ("cyte_09", "Cyte-09", "Cyte-09 (狙击手)", "stealth"),
)

_WARFRAME_ROLE_BY_SLUG: Dict[str, str] = {slug: role for slug, _en, _zh, role in _WARFRAME_ROLE_ROSTER}
_COMPANION_SUBTYPE_BY_SLUG_CACHE: Optional[Dict[str, str]] = None


def _get_companion_subtype_map() -> Dict[str, str]:
    global _COMPANION_SUBTYPE_BY_SLUG_CACHE
    if _COMPANION_SUBTYPE_BY_SLUG_CACHE is not None:
        return _COMPANION_SUBTYPE_BY_SLUG_CACHE
    mapping: Dict[str, str] = {}
    try:
        from src.gear_drop_data import build_curated_companion_records

        for rec in build_curated_companion_records():
            mapping[rec.slug] = rec.weapon_slot or "sentinel"
            mapping[f"companion:{rec.slug}"] = rec.weapon_slot or "sentinel"
    except Exception:
        pass
    _COMPANION_SUBTYPE_BY_SLUG_CACHE = mapping
    return mapping


def list_warframe_and_companion_menu_entries() -> List[WeaponVariantInfo]:
    """Return categorized Warframe & Companion entries for the Local Builder dropdown."""
    out: List[WeaponVariantInfo] = []
    known_wf_slugs: Set[str] = set()
    for slug, name_en, name_zh, _role in _WARFRAME_ROLE_ROSTER:
        known_wf_slugs.add(slug)
        out.append(
            WeaponVariantInfo(
                slug=f"warframe:{slug}",
                name_zh=name_zh,
                name_en=name_en,
                weapon_class="warframe",
                crit_chance=0.0,
                crit_mult=1.0,
                status_chance=0.0,
                tier_rank=0,
                is_adversary=False,
            )
        )
    # Include any newly added Warframes from `data/Build/` (e.g. Brysko, Uriel) not yet in static roster
    try:
        from src.player_builds_dialog import PlayerBuildRepository

        for extra_slug, extra_en, extra_zh in PlayerBuildRepository.instance().list_distinct_frame_entities():
            if extra_slug in known_wf_slugs:
                continue
            known_wf_slugs.add(extra_slug)
            out.append(
                WeaponVariantInfo(
                    slug=f"warframe:{extra_slug}",
                    name_zh=extra_zh,
                    name_en=extra_en,
                    weapon_class="warframe",
                    crit_chance=0.0,
                    crit_mult=1.0,
                    status_chance=0.0,
                    tier_rank=0,
                    is_adversary=False,
                )
            )
    except Exception:
        pass
    try:
        from src.gear_drop_data import build_curated_companion_records

        for rec in build_curated_companion_records():
            out.append(
                WeaponVariantInfo(
                    slug=f"companion:{rec.slug}",
                    name_zh=rec.name_zh,
                    name_en=rec.name_en,
                    weapon_class="companion",
                    crit_chance=0.0,
                    crit_mult=1.0,
                    status_chance=0.0,
                    tier_rank=0,
                    is_adversary=False,
                )
            )
    except Exception:
        pass
    return out


_COMPANION_WEAPON_KEYWORDS: Tuple[str, ...] = (
    "/types/sentinels/",
    "/types/friendly/pets/",
    "sentinelweapons",
    "spacemelee",
    "deconstructor",
    "verglas",
    "vulcax",
    "artax",
    "helstrum",
    "tazicor",
    "sweeper",
    "deth_machine",
    "stinger",
    "laser_rifle",
    "cryotra",
    "multron",
    "burst_laser",
    "batoten",
    "akaten",
    "lacerten",
    "vulklok",
)


def is_companion_or_sentinel_weapon(
    slug: str,
    name_en: str = "",
    weapon_class: str = "",
) -> bool:
    """Return True if the weapon belongs to a Sentinel / MOA / Hound / Companion (not player Primary/Secondary/Melee)."""
    s = (slug or "").strip().lower()
    wc = (weapon_class or "").strip().lower()
    if wc in ("warframe", "companion") or s.startswith(("warframe:", "companion:")):
        return False
    wtype, _trig, uname, wgroup = _load_weapon_menu_meta().get(s, ("", "", "", ""))
    if wgroup == "sentinel" or wtype in ("companion weapon", "sentinel", "spacemelee"):
        return True
    blob = f"{s} {(name_en or '').strip().lower()} {uname}"
    return any(k in blob for k in _COMPANION_WEAPON_KEYWORDS)


def classify_weapon_menu_bucket(
    slug: str,
    name_en: str,
    weapon_class: str,
) -> Tuple[str, str]:
    """Classify a weapon/warframe/companion into `(top_group, sub_key)` matching `WEAPON_MENU_GROUPS`."""
    s = (slug or "").strip().lower()
    en = (name_en or "").strip().lower()
    wc = (weapon_class or "rifle").strip().lower()

    if wc == "warframe" or s.startswith("warframe:"):
        clean_s = s.split(":", 1)[1] if ":" in s else s
        return ("warframe", _WARFRAME_ROLE_BY_SLUG.get(clean_s, "damage"))
    if wc == "companion" or s.startswith("companion:"):
        clean_s = s.split(":", 1)[1] if ":" in s else s
        return ("companion", _get_companion_subtype_map().get(clean_s, "sentinel"))

    if is_companion_or_sentinel_weapon(s, en, wc):
        return ("excluded", "companion_weapon")

    wtype, trig, uname, wgroup = _load_weapon_menu_meta().get(s, ("", "", "", ""))
    blob = f"{s} {en} {uname}"

    if wc == "archgun" or wtype == "arch-gun" or wgroup == "archgun":
        return ("archgun", "heavy_gun")

    if wgroup == "kitgun" or s in ("catchmoon", "gaze", "rattleguts", "sporelacer", "tombfinger", "vermisplicer"):
        if wc in ("rifle", "shotgun"):
            return ("primary", "kitgun")
        return ("secondary", "kitgun")

    if wc == "pistol" or wgroup == "secondary" or "/pistols/" in uname:
        if trig == "held" or any(k in blob for k in ("nukor", "cycron", "atomos", "spectra", "ocucor", "catabolyst", "gammacor", "embolist", "gaze")):
            return ("secondary", "beam")
        if wtype == "throwing" or any(k in blob for k in ("spira", "hikou", "kunai", "despair", "pox", "castanas", "talons", "fusilai", "cantare", "aegrit")):
            return ("secondary", "thrown")
        if wtype == "shotgun" or any(k in blob for k in ("pyrana", "bronco", "brakk", "detron", "euphona", "catchmoon", "kohmak", "kompressa", "rogga")):
            return ("secondary", "shotgun")
        if any(k in blob for k in ("grimoire", "onos", "tombfinger", "sporeacer", "epitaph", "staticor", "sonicor", "angstrum", "kulstar", "cyanex", "zakti", "zymos", "stug", "ballistica", "akarius", "scisco")):
            return ("secondary", "misc")
        if trig == "auto" or any(k in blob for k in ("afuris", "furis", "grakata", "akstiletto", "aksomati", "viper", "stubba", "akzani", "cestra", "velox", "athodai", "gremlins", "rattleguts", "toxocyst", "hystrix")):
            return ("secondary", "smg")
        return ("secondary", "pistol")

    if wc == "shotgun" or (wtype == "shotgun" and wgroup != "secondary") or "rauta" in blob:
        if trig == "held" or any(k in blob for k in ("phantasma", "convectrix", "phage")):
            return ("primary", "beam")
        return ("primary", "shotgun")

    if wc == "melee" or wgroup in ("melee", "zaw"):
        if wgroup == "zaw" or wtype == "zaw component" or "/modularmelee" in blob or s in (
            "ooltha", "dokrahm", "balla", "kronsh", "mewan", "dehtat", "rabvee", "sepfahn", "plague_kripath", "plague_keewar", "cyath"
        ):
            return ("melee", "zaw")
        if any(k in blob for k in ("shieldandsword", "swordsandboards", "silva_and_aegis", "silva_aegis", "ack_and_brunt", "sigma_and_octantis", "cobra_and_crane", "agendus", "argo_and_vel", "tak_and_lug")):
            return ("melee", "sword_shield")
        if any(k in blob for k in ("nunchaku", "nunchuck", "ninkondi", "shaku", "pulmonars")):
            return ("melee", "nunchaku")
        if any(k in blob for k in ("gunblade", "redeemer", "stropha", "sarpa", "vastilok", "corufell")):
            return ("melee", "gunblade")
        if any(k in blob for k in ("glaive", "falcor", "xoris", "cerata", "pathocyst", "orvius", "kestrel", "halikar", "wolf_sledge")):
            return ("melee", "glaive")
        if any(k in blob for k in ("assaultsaw", "ghoulsaw")):
            return ("melee", "misc")
        if any(k in blob for k in ("scythe", "reaper", "hate", "hespar", "grigori", "anku", "caustacyst", "harmony", "thalys")):
            return ("melee", "scythe")
        if any(k in blob for k in ("dual", "twin", "dex_dakra", "fang", "okina", "nami_skyla", "sun_and_moon")):
            return ("melee", "dual_blade")
        if any(k in blob for k in ("/fist", "/sparring", "/warfan", "warfan", "/claws", "/tonfa", "tonfa", "fists", "venka", "kronen", "praedos", "ohma", "boltace", "gunsen", "quassus", "arundel", "arum_spinosa", "dabormu", "rain_and_shine", "hirudo", "kogake", "obex", "furax", "tekko", "ankyros", "ripkas", "keratinos", "korrudo", "ruvox", "vericres")):
            return ("melee", "fist_fan")
        if any(k in blob for k in ("polearm", "/staff", "/whip", "trident", "korumm", "guandao", "orthos", "lesion", "cassowar", "kesheg", "serro", "sydon", "tonbo", "edun", "tipedo", "amphis", "scepter", "cadus", "lecta", "atterax", "scoliac", "spinnerex", "mios", "lacera", "jat_kusar", "dorraclave", "bo_prime", "mk1_bo")) or s == "bo":
            return ("melee", "polearm_staff")
        if any(k in blob for k in ("hammer", "heavyblade", "greatsword", "2hkatana", "twohanded", "fragor", "jat_kittag", "magistar", "sibear", "heliocor", "volnus", "shildeg", "sampotes", "arca_titron", "ekhein", "galatine", "gram", "paracesis", "scindo", "zenistar", "vitrica", "exec", "masseter", "pennant", "tatsu", "azothane", "livia")) or s == "war":
            return ("melee", "hammer")
        if any(k in blob for k in ("sword", "nikana", "katana", "dagger", "knife", "sheev", "machete", "rapier", "skana", "dakra", "broken_war", "pangolin", "krohkur", "mire", "cronus", "skiajati", "syam", "destreza", "endura", "karyst", "innodem", "rumblejack", "nami_solo", "slaytra", "kreska", "prova", "gazal")):
            return ("melee", "light_blade")
        return ("melee", "misc")

    # Primary (rifle & misc)
    if wtype == "bow" or any(k in blob for k in ("zhuge", "attica", "nagantaka", "lenz", "bramma", "nataruk", "cernos", "daikyu", "paris", "dread", "cinta", "evensong")):
        return ("primary", "bow")
    if trig == "held" or any(k in blob for k in ("ignis", "glaxion", "amprex", "quanta", "synapse", "flux_rifle", "vermisplicer")):
        return ("primary", "beam")
    if wtype == "launcher" or any(k in blob for k in ("ogris", "tonkor", "penta", "zarr", "envoy", "acceltra", "simulor", "shedu", "torid", "bubonico", "proboscis")):
        return ("primary", "launcher")
    if wtype == "sniper" or any(k in blob for k in ("latron", "sybaris", "grinlok", "veldt", "argonak", "chakkhurr", "rubico", "vectis", "lanka", "vulkar", "sporothrix", "perigale", "komorex", "snipetron", "vadarya", "opticor", "ferrox", "javlok", "scourge", "afentis")):
        return ("primary", "precision")
    if any(k in blob for k in ("soma", "supra", "gorgon", "tenora", "quellor", "trumna", "phenmor", "grakata", "baza", "gotva", "ambassador", "ax_52", "reconifex")):
        return ("primary", "machine_gun")
    return ("primary", "rifle")


_EXPLOSIVE_AOE_PRIMARY_KEYS: Tuple[str, ...] = (
    "bramma", "zarr", "ogris", "tonkor", "envoy", "penta", "lenz",
    "proboscis", "acceltra", "shedu", "bubonico", "trumna", "stahlta",
    "simulor", "corinth", "komorex",
)
_EXPLOSIVE_AOE_SECONDARY_KEYS: Tuple[str, ...] = (
    "akarius", "epitaph", "kulstar", "angstrum", "sonicor", "staticor",
    "sporeacer", "tombfinger", "kompressa", "zakti", "aegrit", "castanas", "talons",
)


def is_explosive_aoe_gun(
    weapon_slug: str,
    weapon_name_en: str,
    weapon_class: str,
) -> bool:
    """Return True for explosive AoE guns whose blast radius exceeds 5m with Firestorm / Fulmination."""
    wc = (weapon_class or "").strip().lower()
    blob = f"{weapon_slug or ''} {weapon_name_en or ''}".lower()
    if wc in ("rifle", "shotgun"):
        return any(k in blob for k in _EXPLOSIVE_AOE_PRIMARY_KEYS)
    if wc == "pistol":
        return any(k in blob for k in _EXPLOSIVE_AOE_SECONDARY_KEYS)
    return False


def is_reach_recommended_melee(
    weapon_slug: str,
    weapon_name_en: str,
    weapon_class: str,
    archetype_id: str = ARCHETYPE_STANDARD,
) -> bool:
    """Return True for regular melee weapons where Reach / Primed Reach is mandatory for feel (excludes Slam/Heavy/Glaive/Gunblade)."""
    if (weapon_class or "").strip().lower() != "melee":
        return False
    if archetype_id in (ARCHETYPE_HEAVY_ATTACK, ARCHETYPE_HEAVY_SLAM):
        return False
    if classify_weapon_menu_bucket(weapon_slug, weapon_name_en, "melee") in (("melee", "glaive"), ("melee", "gunblade")):
        return False
    return True


def categorize_weapons_for_menu(
    weapons: Sequence[WeaponVariantInfo],
    lang: str = "zh_CN",
) -> List[Tuple[str, List[Tuple[str, List[WeaponVariantInfo]]]]]:
    """Build 2-level `(top_label, [(sub_label, [WeaponVariantInfo, ...]), ...])` tree including Warframe & Companion placeholders."""
    is_zh = lang in ("zh_CN", "zh_TW")
    buckets: Dict[Tuple[str, str], List[WeaponVariantInfo]] = {}
    for w in weapons:
        bkey = classify_weapon_menu_bucket(w.slug, w.name_en, w.weapon_class)
        if bkey[0] == "excluded":
            continue
        buckets.setdefault(bkey, []).append(w)

    # Kitgun chambers can be built as BOTH Primary & Secondary: mirror them into Primary Kitgun menu too
    sec_kitguns = buckets.get(("secondary", "kitgun"), [])
    if sec_kitguns:
        pri_kitguns = buckets.setdefault(("primary", "kitgun"), [])
        pri_slugs = {w.slug for w in pri_kitguns}
        for kw in sec_kitguns:
            if kw.slug not in pri_slugs:
                pri_kitguns.append(kw)
                pri_slugs.add(kw.slug)

    tree: List[Tuple[str, List[Tuple[str, List[WeaponVariantInfo]]]]] = []
    for top_key, top_zh, top_en, subs in WEAPON_MENU_GROUPS:
        if top_key in ("warframe", "companion") and not any(buckets.get((top_key, sk)) for sk, _, _ in subs):
            continue
        top_lbl = top_zh if is_zh else top_en
        sub_list: List[Tuple[str, List[WeaponVariantInfo]]] = []
        for sub_key, sub_zh, sub_en in subs:
            sub_lbl = sub_zh if is_zh else sub_en
            sub_list.append((sub_lbl, list(buckets.get((top_key, sub_key), []))))
        tree.append((top_lbl, sub_list))
    return tree


def categorize_mods_for_menu(
    mods: Sequence[ModDef],
    weapon_class: str = "rifle",
    lang: str = "zh_CN",
) -> List[Tuple[str, List[ModDef]]]:
    """Group compatible Mods into crisp top-level categories (single Elemental, Physical IPS, Exilus, Exclusive)."""
    is_zh = lang in ("zh_CN", "zh_TW")
    is_melee = (weapon_class or "").lower() == "melee"

    buckets: Dict[str, List[ModDef]] = {
        "exclusive": [],
        "dmg_ms": [],
        "crit": [],
        "speed_range": [],
        "elemental": [],
        "physical": [],
        "status_slash": [],
        "bane": [],
        "combat_util": [],
        "exilus": [],
    }

    for m in mods:
        if m.compat_weapon:
            buckets["exclusive"].append(m)
        elif m.is_exilus:
            buckets["exilus"].append(m)
        elif m.is_bane:
            buckets["bane"].append(m)
        elif m.element:
            buckets["elemental"].append(m)
        elif m.ips_type:
            buckets["physical"].append(m)
        elif m.crit_chance or m.crit_damage or m.blood_rush_cc or m.weakpoint:
            buckets["crit"].append(m)
        elif m.damage or m.multishot or m.co_per_status:
            buckets["dmg_ms"].append(m)
        elif m.fire_rate or (is_melee and m.range_m):
            buckets["speed_range"].append(m)
        elif m.status_chance or m.status_damage or m.weeping_sc or m.hunter_munitions:
            buckets["status_slash"].append(m)
        else:
            buckets["combat_util"].append(m)

    labels_zh = {
        "exclusive": "★ 武器专属",
        "dmg_ms": "⚔ 伤害 / 多重" if not is_melee else "⚔ 基础伤害 / 异况",
        "crit": "🎯 暴击 / 爆伤",
        "speed_range": "⚡ 攻速 / 范围" if is_melee else "⚡ 射速",
        "elemental": "🧪 元素伤害",
        "physical": "🗡 物理伤害（冲/穿/切）",
        "status_slash": "🩸 触发 / 异常 / 切割",
        "bane": "🛡 派系歧视",
        "combat_util": "🔧 重击 / 震地 / 连击" if is_melee else "🔧 装填 / 穿透 / 弹药",
        "exilus": "⚙ 特殊功能（第 9 格）",
    }
    labels_en = {
        "exclusive": "★ Weapon Exclusive",
        "dmg_ms": "⚔ Damage & Multishot" if not is_melee else "⚔ Base Damage / CO",
        "crit": "🎯 Crit Chance & Damage",
        "speed_range": "⚡ Attack Speed & Range" if is_melee else "⚡ Fire Rate",
        "elemental": "🧪 Elemental Damage",
        "physical": "🗡 Physical (Impact/Puncture/Slash)",
        "status_slash": "🩸 Status & Slash",
        "bane": "🛡 Faction Bane",
        "combat_util": "🔧 Heavy / Slam / Combo" if is_melee else "🔧 Reload / Punch / Utility",
        "exilus": "⚙ Exilus (Slot #9)",
    }
    labels = labels_zh if is_zh else labels_en

    elem_sort_order = {
        "toxin": 0, "cold": 1, "heat": 2, "electricity": 3,
        "radiation": 4, "magnetic": 5, "viral": 6, "corrosive": 7, "blast": 8, "gas": 9, "tau": 10,
    }
    ips_sort_order = {"slash": 0, "puncture": 1, "impact": 2}

    ordered_keys = (
        "exclusive",
        "dmg_ms",
        "crit",
        "speed_range",
        "elemental",
        "physical",
        "status_slash",
        "bane",
        "combat_util",
        "exilus",
    )
    result: List[Tuple[str, List[ModDef]]] = []
    for k in ordered_keys:
        items = buckets[k]
        if not items:
            continue
        if k == "elemental":
            items.sort(key=lambda x: (elem_sort_order.get(x.element or "", 99), 0 if x.optimizer_core else 1, x.name_zh if is_zh else x.name_en))
        elif k == "physical":
            items.sort(key=lambda x: (ips_sort_order.get(x.ips_type, 9), -x.ips_value, x.name_zh if is_zh else x.name_en))
        else:
            items.sort(key=lambda x: (0 if x.optimizer_core else 1, x.name_zh if is_zh else x.name_en))
        result.append((labels[k], items))
    return result


def get_arcane_pool(weapon_class: str, *, optimizer_only: bool = False) -> List[ArcaneDef]:
    """Return candidate Weapon Arcanes for `weapon_class`."""
    w_cls = (weapon_class or "rifle").strip().lower()
    _, arcs_map, _ = _load_catalog()
    raw_pool = arcs_map.get(w_cls, ())
    if w_cls == "archgun" and not raw_pool:
        # Archguns can equip Primary/Secondary Weapon Arcanes in modern Warframe (e.g. Primary Crux, Cascadia Flare, Secondary Enervate)
        seen_a: Set[str] = set()
        merged_a: List[ArcaneDef] = []
        for src_cls in ("rifle", "pistol"):
            for a in arcs_map.get(src_cls, ()):
                if a.id not in seen_a:
                    seen_a.add(a.id)
                    merged_a.append(a)
        raw_pool = tuple(merged_a)
    if optimizer_only:
        core = [a for a in raw_pool if a.optimizer_core]
        return core if core else list(raw_pool)
    return list(raw_pool)


# ---- Mod Stat Formatting & Compound-Element Smart Search ----

_COMPOUND_QUERY_EXPANSION: Dict[str, Tuple[str, ...]] = {
    "腐蚀": ("toxin", "electricity", "corrosive"),
    "corrosive": ("toxin", "electricity", "corrosive"),
    "病毒": ("toxin", "cold", "viral"),
    "viral": ("toxin", "cold", "viral"),
    "辐射": ("heat", "electricity", "radiation"),
    "radiation": ("heat", "electricity", "radiation"),
    "磁力": ("cold", "electricity", "magnetic"),
    "magnetic": ("cold", "electricity", "magnetic"),
    "毒气": ("toxin", "heat", "gas"),
    "gas": ("toxin", "heat", "gas"),
    "爆炸": ("heat", "cold", "blast"),
    "blast": ("heat", "cold", "blast"),
    "tau": ("tau",),
    "毒素": ("toxin",),
    "毒": ("toxin",),
    "冰冻": ("cold",),
    "冰": ("cold",),
    "火焰": ("heat",),
    "火": ("heat",),
    "电击": ("electricity",),
    "电": ("electricity",),
}


def format_mod_stats(mod: ModDef, weapon_class: str = "rifle", lang: str = "zh_CN") -> str:
    """Format concise official in-game stat lines (with min~max conditional ranges) for Mod cards & menus."""
    is_zh = lang in ("zh_CN", "zh_TW")
    # Faction Bane mods already specify the exact faction in their name -> show pure numeric multiplier only!
    if mod.is_bane and mod.faction > 0 and not (
        mod.damage or mod.multishot or mod.crit_chance or mod.crit_damage or mod.element_value or mod.status_chance
    ):
        return f"x{1.0 + mod.faction:.2f}"
    if is_zh:
        if mod.stat_display_zh:
            return mod.stat_display_zh
        if mod.raw_stats_zh:
            return " · ".join(mod.raw_stats_zh[:2])
    else:
        if mod.stat_display_en:
            return mod.stat_display_en
        if mod.raw_stats_en:
            return " · ".join(mod.raw_stats_en[:2])

    is_melee = (weapon_class or "").lower() == "melee"
    parts: List[str] = []

    def _pct(val: float) -> str:
        p = val * 100.0
        return f"{p:+.0f}%" if abs(p - round(p)) < 0.05 else f"{p:+.1f}%"

    if mod.damage:
        parts.append(f"{_pct(mod.damage)} {'近战伤害' if is_melee else '伤害'}" if is_zh else f"{_pct(mod.damage)} Damage")
    if mod.multishot:
        parts.append(f"{_pct(mod.multishot)} 多重射击" if is_zh else f"{_pct(mod.multishot)} Multishot")
    if mod.blood_rush_cc:
        parts.append("+40%~440% 暴击几率（随连击）" if is_zh else "+40%~440% Crit Chance (Combo)")
    elif mod.crit_chance:
        parts.append(f"{_pct(mod.crit_chance)} 暴击几率" if is_zh else f"{_pct(mod.crit_chance)} Crit Chance")
    if mod.crit_damage:
        parts.append(f"{_pct(mod.crit_damage)} 暴击伤害" if is_zh else f"{_pct(mod.crit_damage)} Crit Damage")
    if mod.fire_rate:
        parts.append(
            f"{_pct(mod.fire_rate)} {'攻击速度' if is_melee else '射速'}"
            if is_zh
            else f"{_pct(mod.fire_rate)} {'Attack Speed' if is_melee else 'Fire Rate'}"
        )
    if mod.element and mod.element_value:
        el_zh = _ELEM_LABEL_ZH.get(mod.element, mod.element)
        el_en = _ELEM_LABEL_EN.get(mod.element, mod.element)
        parts.append(f"{_pct(mod.element_value)} {el_zh}伤害" if is_zh else f"{_pct(mod.element_value)} {el_en}")
    if mod.co_per_status:
        parts.append(f"每异常 {_pct(mod.co_per_status)} 伤害" if is_zh else f"{_pct(mod.co_per_status)} DMG / Status")
    if mod.weeping_sc:
        parts.append("+40%~440% 触发几率（随连击）" if is_zh else "+40%~440% Status (Combo)")
    elif mod.status_chance:
        parts.append(f"{_pct(mod.status_chance)} 触发几率" if is_zh else f"{_pct(mod.status_chance)} Status Chance")
    if mod.status_damage:
        parts.append(f"{_pct(mod.status_damage)} 异常状态伤害" if is_zh else f"{_pct(mod.status_damage)} Status DMG")
    if mod.hunter_munitions:
        parts.append("暴击 30% 几率触发切割" if is_zh else "30% Slash on Crit")
    if mod.faction:
        parts.append(f"x{1.0 + mod.faction:.2f} 阵营增伤" if is_zh else f"x{1.0 + mod.faction:.2f} Faction DMG")
    if mod.weakpoint:
        parts.append(f"{_pct(mod.weakpoint)} 弱点伤害" if is_zh else f"{_pct(mod.weakpoint)} Weak Point")
    if mod.range_m:
        parts.append(f"{mod.range_m:+.1f} 米攻击范围" if is_zh else f"{mod.range_m:+.1f}m Range")
    if mod.punch_through:
        parts.append(f"{mod.punch_through:+.1f} 米穿透" if is_zh else f"{mod.punch_through:+.1f}m Punch Through")
    if mod.reload:
        parts.append(f"{_pct(mod.reload)} 装填速度" if is_zh else f"{_pct(mod.reload)} Reload")
    if mod.initial_combo:
        parts.append(f"{mod.initial_combo:+.0f} 初始连击" if is_zh else f"{mod.initial_combo:+.0f} Initial Combo")
    if mod.heavy_dmg:
        parts.append(f"{_pct(mod.heavy_dmg)} 重击伤害" if is_zh else f"{_pct(mod.heavy_dmg)} Heavy DMG")
    if mod.slam_dmg:
        parts.append(f"{_pct(mod.slam_dmg)} 震地攻击伤害" if is_zh else f"{_pct(mod.slam_dmg)} Slam DMG")

    return " · ".join(parts[:3]) if parts else "-"


def match_mod_search(mod: ModDef, query: str, weapon_class: str = "rifle") -> bool:
    """Return True if `mod` matches user's search text (supports name, stats, & compound elements!)."""
    q = (query or "").strip().lower()
    if not q:
        return True

    tokens = [t for t in q.split() if t]
    stat_zh = format_mod_stats(mod, weapon_class, "zh_CN").lower()
    stat_en = format_mod_stats(mod, weapon_class, "en_US").lower()
    haystack = " ".join(
        [
            mod.name_zh.lower(),
            mod.name_en.lower(),
            mod.id.lower(),
            stat_zh,
            stat_en,
            " ".join(mod.raw_stats_en).lower(),
            "派系 歧视 种族" if mod.is_bane else "",
            "爆伤 暴伤" if mod.crit_damage else "",
            "暴击 双暴" if (mod.crit_chance or mod.blood_rush_cc) else "",
            "多重" if mod.multishot else "",
            "射速 攻速" if mod.fire_rate else "",
            "基伤 伤害" if (mod.damage or mod.co_per_status) else "",
            "范围" if mod.range_m else "",
            "穿透" if mod.punch_through else "",
            "触发" if (mod.status_chance or mod.weeping_sc) else "",
            "异伤 异常" if mod.status_damage else "",
            "重击" if (mod.heavy_dmg or mod.initial_combo) else "",
            "震地" if mod.slam_dmg else "",
            "切割" if mod.hunter_munitions else "",
        ]
    )

    for tok in tokens:
        if tok in haystack:
            continue
        # Compound & single element expansion (e.g. "腐蚀" -> toxin + electricity + corrosive!)
        expanded_elems = _COMPOUND_QUERY_EXPANSION.get(tok)
        if expanded_elems and mod.element in expanded_elems:
            continue
        # Also allow substring match for compound keywords like "腐" or "病"
        matched_comp = False
        if mod.element:
            for k, elems in _COMPOUND_QUERY_EXPANSION.items():
                if len(tok) >= 2 and tok in k and mod.element in elems:
                    matched_comp = True
                    break
        if not matched_comp:
            return False
    return True


def _extract_riven_profile(ev: RivenEvaluation) -> Dict[str, object]:
    """Extract numeric bucket deltas and elemental tags from the scanned Riven."""
    prof: Dict[str, object] = {
        "damage": 0.0,
        "multishot": 0.0,
        "crit_chance": 0.0,
        "crit_damage": 0.0,
        "fire_rate": 0.0,
        "status_chance": 0.0,
        "status_damage": 0.0,
        "faction": 0.0,
        "weakpoint": 0.0,
        "range_m": 0.0,
        "punch_through": 0.0,
        "reload": 0.0,
        "initial_combo": 0.0,
        "heavy_dmg": 0.0,
        "slam_dmg": 0.0,
        "elem_total": 0.0,
        "ips_total": 0.0,
        "base_elements": set(),
        "compound_elements": set(),
        "elem_values": {},
    }
    for se in ev.stat_evaluations:
        name = se.stat_name
        if se.sign == "x":
            delta = float(se.value) - 1.0
        else:
            delta = (-abs(float(se.value)) if se.is_negative else abs(float(se.value))) / 100.0

        if name == "伤害":
            prof["damage"] = float(prof["damage"]) + delta
        elif name == "多重射击":
            prof["multishot"] = float(prof["multishot"]) + delta
        elif name == "暴击几率":
            prof["crit_chance"] = float(prof["crit_chance"]) + delta
        elif name == "暴击伤害":
            prof["crit_damage"] = float(prof["crit_damage"]) + delta
        elif name in ("射速", "攻击速度"):
            prof["fire_rate"] = float(prof["fire_rate"]) + delta
        elif name == "触发几率":
            prof["status_chance"] = float(prof["status_chance"]) + delta
        elif name == "异常状态伤害":
            prof["status_damage"] = float(prof["status_damage"]) + delta
        elif name in ("对 Grineer 伤害", "对 Corpus 伤害", "对奥罗金伤害", "对炽蛇军伤害", "对科腐者伤害"):
            prof["faction"] = float(prof["faction"]) + delta * 0.70
        elif name == "对 Infested 伤害":
            prof["faction"] = float(prof["faction"]) + delta * 0.25
        elif name == "弱点伤害":
            prof["weakpoint"] = float(prof["weakpoint"]) + delta
        elif name == "弱点暴击几率":
            prof["crit_chance"] = float(prof["crit_chance"]) + delta * 0.45
        elif name == "攻击范围":
            meters = -abs(float(se.value)) if se.is_negative else abs(float(se.value))
            prof["range_m"] = float(prof["range_m"]) + meters
        elif name == "穿透":
            meters = -abs(float(se.value)) if se.is_negative else abs(float(se.value))
            prof["punch_through"] = float(prof["punch_through"]) + meters
        elif name in ("装填速度", "弹匣容量"):
            prof["reload"] = float(prof["reload"]) + delta * 0.5
        elif name == "初始连击":
            pts = -abs(float(se.value)) if se.is_negative else abs(float(se.value))
            prof["initial_combo"] = float(prof["initial_combo"]) + pts
        elif name in ("在重击时的近战伤害", "重击效率", "重击准备速度"):
            prof["heavy_dmg"] = float(prof["heavy_dmg"]) + delta
        elif name == "震地攻击伤害":
            prof["slam_dmg"] = float(prof["slam_dmg"]) + delta
        elif name in _RIVEN_ELEM_MAP:
            prof["elem_total"] = float(prof["elem_total"]) + delta
            if not se.is_negative:
                ek = _RIVEN_ELEM_MAP[name]
                prof["base_elements"].add(ek)  # type: ignore[union-attr]
                ev_map: Dict[str, float] = prof["elem_values"]  # type: ignore[assignment]
                ev_map[ek] = ev_map.get(ek, 0.0) + delta
        elif name in _RIVEN_COMPOUND_MAP and not se.is_negative:
            prof["elem_total"] = float(prof["elem_total"]) + delta
            ck = _RIVEN_COMPOUND_MAP[name]
            prof["compound_elements"].add(ck)  # type: ignore[union-attr]
            ev_map = prof["elem_values"]  # type: ignore[assignment]
            ev_map[ck] = ev_map.get(ck, 0.0) + delta
        elif name in ("冲击伤害", "穿刺伤害", "切割伤害"):
            prof["ips_total"] = float(prof["ips_total"]) + delta
    return prof


_COMPOUND_PAIRS: Tuple[Tuple[str, str, str], ...] = (
    ("toxin", "cold", "viral"),
    ("toxin", "electricity", "corrosive"),
    ("toxin", "heat", "gas"),
    ("heat", "electricity", "radiation"),
    ("cold", "electricity", "magnetic"),
    ("heat", "cold", "blast"),
)

# Physical (IPS) + Tau functional status combinations (Warframe Update 45):
# Impact + Tau -> Bind (束缚), Puncture + Tau -> Marrow (穿骨), Slash + Tau -> Rend (撕裂)
_TAU_IPS_COMPOUND_MAP: Dict[str, str] = {
    "impact": "bind",
    "puncture": "marrow",
    "slash": "rend",
}
_TAU_COMPOUND_TO_IPS: Dict[str, str] = {v: k for k, v in _TAU_IPS_COMPOUND_MAP.items()}
TAU_COMPOUND_EFFECT_ZH: Dict[str, str] = {
    "bind": "束缚（冲击+Tau：击杀聚怪 5m+1m/层）",
    "marrow": "穿骨（穿刺+Tau：伤害重定向最高 80%）",
    "rend": "撕裂（切割+Tau：击杀额外掉生命/能量球）",
}
TAU_COMPOUND_EFFECT_EN: Dict[str, str] = {
    "bind": "Bind (Impact+Tau: death pull 5m+1m/stack)",
    "marrow": "Marrow (Puncture+Tau: damage redirection up to 80%)",
    "rend": "Rend (Slash+Tau: bonus Health/Energy orb drops)",
}


_BASE_PAIR_TO_COMPOUND: Dict[frozenset[str], str] = {
    frozenset(("cold", "toxin")): "viral",
    frozenset(("electricity", "toxin")): "corrosive",
    frozenset(("electricity", "heat")): "radiation",
    frozenset(("cold", "electricity")): "magnetic",
    frozenset(("heat", "toxin")): "gas",
    frozenset(("cold", "heat")): "blast",
}


def _combine_elements_with_values(
    base_values: Dict[str, float],
    compound_values: Dict[str, float],
    *,
    prefer_influence: bool = False,
    ips_order: Sequence[Tuple[str, float]] = (),
    innate_base_element: Optional[str] = None,
    innate_base_value: float = 0.0,
    respect_slot_order: bool = False,
) -> Tuple[Set[str], Set[str], Dict[str, float]]:
    """Combine ALL Warframe element pairs completely (never leaving 2 uncombined base elements!).

    Also resolves:
    - Physical (Impact/Puncture/Slash) + Tau combinations in slot order:
      Impact+Tau -> Bind, Puncture+Tau -> Marrow, Slash+Tau -> Rend.
    - Innate / Progenitor Valence base element (`innate_base_element`):
      In Warframe, innate base element merges into an existing Mod of the SAME base element if present,
      otherwise combines LAST (slot #9) after all Mod base elements have paired among themselves.
    - When `respect_slot_order=True` (finalized / manually ordered #1-#8 slots), Mod base elements
      combine strictly left-to-right in insertion order (`base_values` key order), matching in-game Warframe.
    Returns `(compound_set, remaining_base_set, final_element_pct_map)`.
    """
    rem_vals: Dict[str, float] = {k: v for k, v in base_values.items() if v > 0}
    final_vals: Dict[str, float] = {k: v for k, v in compound_values.items() if v > 0}
    comps: Set[str] = set(final_vals.keys())

    # Physical (IPS) + Tau functional combination: binds Tau with the first IPS Mod in slot order
    if "tau" in rem_vals and ips_order:
        first_ips = next((t for t, v in ips_order if t in _TAU_IPS_COMPOUND_MAP and v > 0), "")
        if first_ips:
            tau_val = rem_vals.pop("tau")
            tau_comp = _TAU_IPS_COMPOUND_MAP[first_ips]
            ips_contrib = sum(v for t, v in ips_order if t == first_ips and v > 0) * 0.25
            comps.add(tau_comp)
            final_vals[tau_comp] = final_vals.get(tau_comp, 0.0) + tau_val + ips_contrib

    # If innate/progenitor base element already exists on a Mod, Warframe merges it at that Mod's slot
    pending_innate_el = (innate_base_element or "").strip().lower()
    pending_innate_val = float(innate_base_value or 0.0)
    if pending_innate_el in _BASE_ELEMENT_SET and pending_innate_val > 0:
        if pending_innate_el in rem_vals:
            rem_vals[pending_innate_el] += pending_innate_val
            pending_innate_el = ""
            pending_innate_val = 0.0
    else:
        pending_innate_el = ""
        pending_innate_val = 0.0

    if respect_slot_order:
        # Strict Warframe left-to-right slot pairing: pair elements in exact insertion order
        ordered_bases = [k for k in rem_vals.keys() if k in _BASE_ELEMENT_SET]
        i = 0
        while i + 1 < len(ordered_bases):
            e1, e2 = ordered_bases[i], ordered_bases[i + 1]
            comp = _BASE_PAIR_TO_COMPOUND.get(frozenset((e1, e2)))
            if comp:
                v1 = rem_vals.pop(e1)
                v2 = rem_vals.pop(e2)
                comps.add(comp)
                final_vals[comp] = final_vals.get(comp, 0.0) + v1 + v2
            i += 2
    else:
        # On Melee Influence, only reserve standalone Electricity when exactly 2 OTHER base elements
        # exist to combine with each other (total 3 base elements, e.g. Toxin+Cold -> Viral + standalone Electricity).
        # With 2 base elements (e.g. Electricity+Heat) or 4 base elements, Warframe ALWAYS fuses Electricity
        # with the leftover base element into a compound (Radiation/Corrosive/Magnetic).
        saved_elec = 0.0
        if prefer_influence and "electricity" in rem_vals and len(rem_vals) == 3:
            saved_elec = rem_vals.pop("electricity")

        for e1, e2, comp in _COMPOUND_PAIRS:
            if e1 in rem_vals and e2 in rem_vals:
                v1 = rem_vals.pop(e1)
                v2 = rem_vals.pop(e2)
                comps.add(comp)
                final_vals[comp] = final_vals.get(comp, 0.0) + v1 + v2

        if saved_elec > 0:
            rem_vals["electricity"] = saved_elec

    # Apply innate/progenitor base element LAST (slot #9): pairs with any remaining uncombined Mod base element
    if pending_innate_el and pending_innate_val > 0:
        paired_innate = False
        for e1, e2, comp in _COMPOUND_PAIRS:
            other = e2 if e1 == pending_innate_el else (e1 if e2 == pending_innate_el else "")
            if other and other in rem_vals:
                v_other = rem_vals.pop(other)
                comps.add(comp)
                final_vals[comp] = final_vals.get(comp, 0.0) + v_other + pending_innate_val
                paired_innate = True
                break
        if not paired_innate:
            rem_vals[pending_innate_el] = rem_vals.get(pending_innate_el, 0.0) + pending_innate_val

    for rk, rv in rem_vals.items():
        final_vals[rk] = final_vals.get(rk, 0.0) + rv

    return comps, set(rem_vals.keys()), final_vals


_BASE_ELEMENT_SET: frozenset[str] = frozenset(("heat", "cold", "electricity", "toxin"))


def _order_slots_by_elemental_combination(
    slot_results: List[OptimizedModSlot],
    comps: Set[str],
    rem_elems: Set[str],
) -> List[OptimizedModSlot]:
    """Reorder base-element Mod slots in-place so left-to-right Warframe fusion matches `comps` + `rem_elems`.

    Non-elemental slots and pre-combined compound/Tau Mods keep their exact marginal-gain positions.
    Base-element Mods (heat/cold/electricity/toxin) are arranged across their existing slot indices:
    1) Pairs forming each active compound element in `comps` come first (grouped together per compound),
    2) Standalone remaining base elements in `rem_elems` come after compound pairs.
    """
    base_indices: List[int] = []
    base_slots: List[OptimizedModSlot] = []
    for idx, sl in enumerate(slot_results):
        el = (sl.mod.element or "").strip().lower()
        if el in _BASE_ELEMENT_SET:
            base_indices.append(idx)
            base_slots.append(sl)
    out = list(slot_results)
    if len(base_slots) > 1:
        present_bases = {(sl.mod.element or "").strip().lower() for sl in base_slots}
        elem_rank: Dict[str, int] = {}
        rank_cursor = 0
        for e1, e2, comp in _COMPOUND_PAIRS:
            if comp in comps and e1 in present_bases and e2 in present_bases:
                if e1 not in elem_rank and e2 not in elem_rank:
                    elem_rank[e1] = rank_cursor
                    elem_rank[e2] = rank_cursor
                    rank_cursor += 1

        for sl in base_slots:
            el = (sl.mod.element or "").strip().lower()
            if el not in elem_rank:
                elem_rank[el] = rank_cursor + (1 if el in rem_elems else 0)

        ordered_base = sorted(
            base_slots,
            key=lambda sl: elem_rank.get((sl.mod.element or "").strip().lower(), rank_cursor + 2),
        )
        for idx, sl in zip(base_indices, ordered_base):
            out[idx] = sl

    # Keep paired Physical (IPS) Mod and Tau Mod adjacent whenever Bind/Marrow/Rend is active
    active_tau_comp = next((c for c in ("bind", "marrow", "rend") if c in comps), "")
    if active_tau_comp:
        target_ips = _TAU_COMPOUND_TO_IPS[active_tau_comp]
        ips_idx = next(
            (i for i, sl in enumerate(out) if (sl.mod.ips_type or "").strip().lower() == target_ips),
            -1,
        )
        tau_slots = [sl for sl in out if (sl.mod.element or "").strip().lower() == "tau"]
        if ips_idx >= 0 and tau_slots:
            non_tau = [sl for sl in out if (sl.mod.element or "").strip().lower() != "tau"]
            new_ips_idx = next(
                (i for i, sl in enumerate(non_tau) if (sl.mod.ips_type or "").strip().lower() == target_ips),
                0,
            )
            out = non_tau[: new_ips_idx + 1] + tau_slots + non_tau[new_ips_idx + 1 :]

    return out


def _combine_elements(
    base_elems: Set[str],
    compound_elems: Set[str],
    *,
    prefer_influence: bool = False,
    ips_order: Sequence[Tuple[str, float]] = (),
    innate_base_element: Optional[str] = None,
    innate_base_value: float = 0.0,
    base_order: Sequence[str] = (),
    respect_slot_order: bool = False,
) -> Tuple[Set[str], Set[str]]:
    """Simulate complete Warframe elemental combination across all 6 compound pairs + IPS+Tau + Innate slot #9."""
    if base_order:
        b_map: Dict[str, float] = {}
        for e in base_order:
            if e in base_elems and e not in b_map:
                b_map[e] = 1.0
        for e in base_elems:
            if e not in b_map:
                b_map[e] = 1.0
    else:
        b_map = {e: 1.0 for e in base_elems}
    c_map = {c: 1.0 for c in compound_elems}
    comps, rem, _ = _combine_elements_with_values(
        b_map,
        c_map,
        prefer_influence=prefer_influence,
        ips_order=ips_order,
        innate_base_element=innate_base_element,
        innate_base_value=innate_base_value,
        respect_slot_order=respect_slot_order,
    )
    return comps, rem


def _calc_effective_co_stacks(
    eff_sc: float,
    eff_ms: float,
    distinct_types: float,
    *,
    is_melee: bool,
) -> float:
    """Estimate realistic self-applied Condition Overload / Galvanized Aptitude status stacks from actual SC."""
    cap = max(1.0, min(5.0, float(distinct_types)))
    sc = max(0.0, float(eff_sc))
    hits_mult = 1.0 if is_melee else max(1.0, float(eff_ms))
    # Expected status procs over a short ~2.5-hit engagement window
    procs_window = sc * hits_mult * 2.5
    if procs_window <= 0.0:
        return 0.0
    # Smooth saturation toward `cap` distinct statuses (low SC -> ~0.8-1.5 stacks; 100%+ SC -> ~3.0-4.5 stacks)
    import math
    stacks = cap * (1.0 - math.exp(-procs_window / max(1.0, cap * 0.65)))
    return max(0.0, min(cap, stacks))


def _score_build(
    ev: RivenEvaluation,
    riven_prof: Optional[Dict[str, object]],
    mods: Sequence[ModDef],
    arcane: Optional[ArcaneDef],
    scenario: str,
    archetype_id: str = ARCHETYPE_STANDARD,
    valence_element: Optional[str] = None,
    valence_bonus: float = 0.0,
    respect_slot_order: bool = False,
) -> Tuple[float, Set[str], Set[str]]:
    """Compute realistic expected combat DPS score for `(weapon + valence + riven + mods + arcane + archetype)`."""
    is_melee = ev.weapon_class == "melee"
    is_non_crit = archetype_id == ARCHETYPE_NON_CRIT or ev.matched_archetype_id == "non_crit_devour"
    is_status_dot = archetype_id == ARCHETYPE_STATUS_DOT
    is_heavy = is_melee and archetype_id in (ARCHETYPE_HEAVY_ATTACK, ARCHETYPE_HEAVY_SLAM)
    is_slam = is_melee and archetype_id == ARCHETYPE_HEAVY_SLAM

    w_cc = float(ev.weapon_crit_chance) if (ev.weapon_crit_chance and ev.weapon_crit_chance > 0) else (0.24 if is_melee else 0.22)
    w_cd = float(ev.weapon_crit_mult) if (ev.weapon_crit_mult and ev.weapon_crit_mult > 1.0) else (2.2 if is_melee else 2.0)
    w_sc = float(ev.weapon_status_chance) if (ev.weapon_status_chance and ev.weapon_status_chance > 0) else 0.20
    if archetype_id == ARCHETYPE_INCARNON_META and not is_melee and not is_non_crit:
        from src.build_rules import BuildRulesRepository

        inc_ov = BuildRulesRepository.instance().get_incarnon_override(ev.weapon_slug, ev.weapon_name_en)
        if inc_ov:
            w_cc = max(w_cc, float(inc_ov.get("base_cc", w_cc)))
            w_cd = max(w_cd, float(inc_ov.get("base_cd", w_cd)))
            w_sc = max(w_sc, float(inc_ov.get("base_sc", w_sc)))
        else:
            # Generic Incarnon Evolution form boosts base Crit/Status
            w_cc = max(w_cc, 0.35)
            w_cd = max(w_cd, 3.0)

    val_el = (valence_element or "").strip().lower()
    val_b = max(0.0, min(0.60, float(valence_bonus or 0.0))) if val_el else 0.0

    # Base stat accumulators (include Incarnon Evo extra deltas like Overwhelming Attrition +800% DMG / Deadhead +100% weakpoint)
    _inc_d = getattr(ev, "_incarnon_extra_deltas", None)
    _inc_d = _inc_d if isinstance(_inc_d, dict) else {}
    dmg = 1.0 + float(_inc_d.get("damage", 0.0) or 0.0)
    ms = 1.0 + (float(_inc_d.get("multishot", 0.0) or 0.0) if not is_melee else 0.0)
    cc_mod = 0.0
    cd_mod = 0.0
    fr = 1.0 + float(_inc_d.get("fire_rate", 0.0) or 0.0)
    sc_mod = 0.0
    st_dmg = 1.0
    faction = 1.0
    weakpoint = 1.0 + float(_inc_d.get("weakpoint", 0.0) or 0.0) * (0.65 if scenario == SCENARIO_BOSS_DIRECT else 0.35)
    elem = 1.0
    range_m = 0.0
    punch_through = 0.0
    reload_bonus = 0.0
    init_combo = 0.0
    heavy_dmg = 0.0
    slam_dmg = 0.0
    co_per_status = 0.0
    has_hm = False

    base_elems: Set[str] = set()
    comp_elems: Set[str] = set()
    innate_val_base: Optional[str] = None
    innate_val_share: float = 0.0
    if val_el and val_b > 0:
        if val_el in ("magnetic", "radiation"):
            comp_elems.add(val_el)
        elif val_el in ("toxin", "cold", "heat", "electricity"):
            innate_val_base = val_el
            innate_val_share = val_b / (1.0 + val_b)

    if riven_prof is not None:
        dmg += float(riven_prof["damage"])
        if not is_melee:
            ms += float(riven_prof["multishot"])
        cc_mod += float(riven_prof["crit_chance"])
        cd_mod += float(riven_prof["crit_damage"])
        fr += float(riven_prof["fire_rate"])
        sc_mod += float(riven_prof["status_chance"])
        st_dmg += float(riven_prof["status_damage"])
        faction *= max(0.55, 1.0 + float(riven_prof["faction"]))
        weakpoint += float(riven_prof["weakpoint"]) * 0.45
        elem += float(riven_prof["elem_total"]) + float(riven_prof["ips_total"]) * 0.28
        range_m += float(riven_prof["range_m"])
        punch_through += float(riven_prof["punch_through"])
        reload_bonus += float(riven_prof["reload"])
        init_combo += float(riven_prof["initial_combo"])
        heavy_dmg += float(riven_prof["heavy_dmg"])
        slam_dmg += float(riven_prof["slam_dmg"])
        base_elems |= set(riven_prof["base_elements"])  # type: ignore[arg-type]
        comp_elems |= set(riven_prof["compound_elements"])  # type: ignore[arg-type]

    from src.build_rules import BuildRulesRepository

    rules = BuildRulesRepository.instance()
    ips_order: List[Tuple[str, float]] = []
    base_elem_order: List[str] = []
    for m in mods:
        dmg += m.damage
        if not is_melee:
            ms += m.multishot
        cc_eff = rules.get_conditional_crit_efficiency(m.name_en, m.name_zh, m.id) if (m.crit_chance > 0 or m.crit_damage > 0) else 1.0
        if m.id in ("galvanized_scope", "galvanized_crosshairs"):
            # Requires continuous aimed headshot kills -> realistic uptime by scenario
            hs_uptime = 0.85 if scenario == SCENARIO_BOSS_DIRECT else 0.42
            cc_mod += m.crit_chance * hs_uptime
        elif is_heavy and m.id in ("sacrificial_steel", "true_steel", "galvanized_steel", "amalgam_true_steel"):
            # Steel mods double their Crit Chance on Heavy Attacks in Warframe!
            cc_mod += m.crit_chance * 2.0 * cc_eff
        elif is_heavy and m.blood_rush_cc > 0:
            # Heavy builds spend combo frequently -> Blood Rush operates at ~4x instead of permanent 12x
            cc_mod += m.blood_rush_cc * 0.30
        else:
            cc_mod += m.crit_chance * cc_eff + m.blood_rush_cc
        cd_mod += m.crit_damage * cc_eff
        fr_eff = rules.get_fire_rate_efficiency(m.name_en, m.name_zh, m.id) if m.fire_rate > 0 else 1.0
        fr += m.fire_rate * fr_eff * (0.45 if is_heavy else 1.0)
        sc_mod += (m.status_chance + m.weeping_sc * (0.30 if is_heavy else 1.0))
        st_dmg += m.status_damage
        if m.faction:
            f_scale = 1.0 if scenario == SCENARIO_STEEL_PATH else (0.45 if scenario == SCENARIO_GENERAL else 0.70)
            faction *= 1.0 + m.faction * f_scale
        weakpoint += m.weakpoint * (0.65 if scenario == SCENARIO_BOSS_DIRECT else 0.40)
        range_m += m.range_m
        punch_through += m.punch_through
        reload_bonus += m.reload
        init_combo += m.initial_combo
        heavy_dmg += m.heavy_dmg
        slam_dmg += m.slam_dmg
        co_per_status += m.co_per_status
        if m.hunter_munitions:
            has_hm = True
        if m.element:
            if m.element in ("viral", "corrosive", "radiation", "magnetic", "gas", "blast"):
                comp_elems.add(m.element)
            else:
                base_elems.add(m.element)
                if m.element not in base_elem_order:
                    base_elem_order.append(m.element)
            elem += m.element_value
        if m.ips_value > 0:
            _ips_t = (m.ips_type or "").strip().lower()
            elem += m.ips_value * (0.14 if _ips_t == "slash" else 0.08)
            if _ips_t in _TAU_IPS_COMPOUND_MAP:
                ips_order.append((_ips_t, m.ips_value))

    # Active Mod Set Bonuses (e.g. Kinbound 2/2: +55% DMG & +33% Fire Rate; Sacrificial 2/2: +27.5% DMG & +55% CC)
    set_eval = rules.evaluate_active_mod_sets(m.id for m in mods)
    if set_eval["active_sets"]:
        dmg += float(set_eval["damage"])
        if not is_melee:
            ms += float(set_eval["multishot"])
        cc_mod += float(set_eval["crit_chance"]) * (2.0 if is_heavy else 1.0)
        cd_mod += float(set_eval["crit_damage"])
        fr += float(set_eval["fire_rate"]) * (0.45 if is_heavy else 1.0)
        sc_mod += float(set_eval["status_chance"])

    prefer_influence = bool(arcane is not None and arcane.influence_aoe and is_melee)
    flat_cc_arcane = 0.0
    if arcane is not None:
        dmg += arcane.damage
        if not is_melee:
            ms += arcane.multishot
        cd_mod += arcane.crit_damage
        if arcane.id == "secondary_enervate":
            # Secondary Enervate grants stacking +10% FLAT Crit Chance per hit (avg ~+75% flat CC across 6-big-crit cycle)
            flat_cc_arcane = 0.75
        else:
            cc_mod += arcane.crit_chance
        weakpoint += arcane.weakpoint * (0.85 if scenario == SCENARIO_BOSS_DIRECT else 0.15)
        reload_bonus += arcane.reload
        sc_mod += arcane.status_chance
        if arcane.corrosive_bonus > 0:
            elem += arcane.corrosive_bonus
            comp_elems.add("corrosive")

    # Resolve elemental combinations (including Physical IPS + Tau -> Bind/Marrow/Rend & Innate Valence last)
    comps, rem_elems = _combine_elements(
        base_elems,
        comp_elems,
        prefer_influence=prefer_influence,
        ips_order=ips_order,
        innate_base_element=innate_val_base,
        innate_base_value=innate_val_share,
        base_order=base_elem_order,
        respect_slot_order=respect_slot_order,
    )

    # Arcane conditional activation checks — require UNCOMBINED standalone element in `rem_elems`!
    # (e.g. Toxin+Cold merges into Viral -> 0 standalone Toxin/Cold procs -> 0 stacks for Blight/Frostbite!)
    if arcane is not None:
        if arcane.id == "primary_frostbite" and "cold" not in rem_elems:
            cd_mod -= arcane.crit_damage
            ms -= arcane.multishot
        elif arcane.id == "primary_blight" and "toxin" not in rem_elems:
            cd_mod -= arcane.crit_damage
            ms -= arcane.multishot
        elif arcane.id == "cascadia_flare" and "heat" not in rem_elems:
            dmg -= arcane.damage

    # Clamp multiplier floors (compute eff_sc & eff_ms before CO scaling!)
    ms = max(0.15, ms)
    fr = max(0.25, fr)
    elem = max(0.35, elem)
    st_dmg = max(0.45, st_dmg)

    # Expected status-proc rate per second (governs CO/Galvanized stacks, Viral/Heat/Corrosive & Influence uptime)
    eff_sc = max(0.0, w_sc * (1.0 + sc_mod))
    distinct_statuses = 2.0 + len(comps) + len(rem_elems)
    is_radial_aoe = (not is_melee) and is_explosive_aoe_gun(ev.weapon_slug, ev.weapon_name_en, ev.weapon_class)
    aoe_gunco_pen = 1.0
    if co_per_status > 0:
        co_stacks = _calc_effective_co_stacks(eff_sc, ms, distinct_statuses, is_melee=is_melee)
        if is_radial_aoe:
            aoe_gunco_pen = rules.get_aoe_gunco_penalty_multiplier(True)
            # Radial AoE blast damage ignores GunCO (only small direct-hit sliver benefits)
            dmg += co_per_status * co_stacks * (0.15 if aoe_gunco_pen < 1.0 else 1.0)
        else:
            dmg += co_per_status * co_stacks
    dmg = max(0.15, dmg)

    # Multi-tier expected crit multiplier (or Zariman Non-Crit Devouring 2000% formula!)
    # With Secondary Enervate (flat CC cycling), extra %CC mods yield diminished value because Enervate resets after 6 Big Crits
    eff_cc = max(0.0, w_cc * (1.0 + cc_mod * (0.45 if flat_cc_arcane > 0 else 1.0)) + flat_cc_arcane)
    eff_cd = max(1.0, w_cd * (1.0 + cd_mod))
    arc_id_s = arcane.id if arcane is not None else ""
    arc_en_s = arcane.name_en if arcane is not None else ""
    arc_zh_s = arcane.name_zh if arcane is not None else ""
    if is_non_crit:
        p_crit = min(1.0, eff_cc)
        crit_mult = (1.0 - p_crit) * 11.0 + p_crit * eff_cd
    elif rules.is_high_cd_low_cc_exception(
        w_cc, w_cd, arcane_id=arc_id_s, arcane_name_en=arc_en_s, arcane_name_zh=arc_zh_s
    ):
        # Low-CC / High-CD exception (e.g. Kuva Nukor 7% / 5.0x ONLY when paired with Secondary Enervate / flat CC):
        # preserve Crit Damage scaling when flat CC is actually supplied.
        eff_cc_flat = max(eff_cc, 0.45)
        crit_mult = 1.0 + eff_cc_flat * (eff_cd - 1.0)
    else:
        crit_mult = 1.0 + eff_cc * (eff_cd - 1.0)
        # Penalize stacking pure Crit Damage Mods on low-CC / high-CD weapons without flat-CC arcane
        no_flat_cd_mult = rules.get_pure_crit_damage_penalty_multiplier(
            w_cc, w_cd, eff_cc, arcane_id=arc_id_s, arcane_name_en=arc_en_s, arcane_name_zh=arc_zh_s
        )
        if no_flat_cd_mult < 1.0:
            for m in mods:
                if m.crit_damage > 0:
                    is_pure_cd = (
                        m.damage <= 0
                        and m.multishot <= 0
                        and m.crit_chance <= 0
                        and m.fire_rate <= 0
                        and m.status_chance <= 0
                        and m.co_per_status <= 0
                        and m.status_damage <= 0
                        and m.element_value <= 0
                        and m.faction <= 0
                        and m.heavy_dmg <= 0
                    )
                    if is_pure_cd:
                        crit_mult *= no_flat_cd_mult
                    else:
                        # Milder penalty on hybrid CD mods (e.g. Magnetic Might) so CD half isn't overvalued at 7% CC
                        crit_mult *= 0.5 + 0.5 * no_flat_cd_mult

    procs_per_sec = eff_sc * ms * fr
    proc_uptime = min(1.0, procs_per_sec / (procs_per_sec + 1.8))

    # Scenario-aware elemental & armor synergy multiplier
    elem_synergy = 1.0
    if "viral" in comps:
        # Only reward Viral when effective status chance >= 25% (avoid wasting 2 slots for paper Viral on 18% SC heavy/glaive)
        if eff_sc >= rules.get_min_viral_effective_sc():
            viral_bonus = 0.72 if scenario == SCENARIO_STEEL_PATH else (0.52 if scenario == SCENARIO_GENERAL else 0.42)
            elem_synergy *= 1.0 + viral_bonus * max(0.35, proc_uptime)
    if "corrosive" in comps:
        corr_bonus = 0.56 if scenario == SCENARIO_STEEL_PATH else (0.30 if scenario == SCENARIO_GENERAL else 0.35)
        elem_synergy *= 1.0 + corr_bonus * max(0.35, proc_uptime)
    if "magnetic" in comps:
        # 3.25x damage vs Overguard & Shields (crucial for Steel Path Eximus KPM)
        mag_bonus = 0.24 if scenario == SCENARIO_STEEL_PATH else 0.12
        elem_synergy *= 1.0 + mag_bonus * max(0.35, proc_uptime)
    if "heat" in rem_elems:
        # 50% armor strip + stacking Heat DOT scaled by status damage & faction double-dip!
        heat_armor = 0.32 if scenario == SCENARIO_STEEL_PATH else 0.16
        heat_dot = 0.24 * st_dmg * faction * max(0.30, proc_uptime)
        elem_synergy *= 1.0 + heat_armor + heat_dot
    if "blast" in comps or "gas" in comps:
        # Blast/Gas only shine alongside Viral/Corrosive/Heat armor handling; never let bare Blast beat Viral+Heat
        if "viral" in comps or "corrosive" in comps or "heat" in rem_elems:
            elem_synergy *= 1.0 + 0.16 * st_dmg * max(0.30, proc_uptime)
        else:
            elem_synergy *= 1.0 + 0.04 * max(0.30, proc_uptime)
    if "viral" in comps and "corrosive" in comps and scenario == SCENARIO_STEEL_PATH:
        # Viral (3.25x HP) + Corrosive (80% armor strip) multiplicative synergy in Steel Path
        elem_synergy *= 1.0 + 0.18 * max(0.35, proc_uptime)
    if (
        scenario == SCENARIO_STEEL_PATH
        and not is_melee
        and ("viral" not in comps)
        and ("corrosive" not in comps)
        and ("heat" not in rem_elems)
        and (comps or rem_elems)
    ):
        # Steel Path anti-brick guard: builds with ZERO Viral, ZERO Corrosive, and ZERO standalone Heat
        # (e.g. accidentally fusing Cold+Heat into bare Blast + Magnetic) suffer severe armor DR in SP!
        elem_synergy *= 0.55
    if any(tc in comps for tc in ("bind", "marrow", "rend")):
        # Physical + Tau functional status (Bind pull / Marrow redirect / Rend orbs) + CO status synergy
        elem_synergy *= 1.0 + 0.12 * max(0.30, proc_uptime)

    # Hunter Munitions (forced Slash on crit -> requires >=40% effective CC per v1.4 rules; penalize below threshold)
    if has_hm and not is_melee and not is_non_crit:
        hm_pen = rules.get_hunter_munitions_penalty_multiplier(eff_cc)
        if hm_pen < 1.0:
            elem_synergy *= hm_pen
        else:
            hm_weight = 0.34 if scenario == SCENARIO_STEEL_PATH else (0.18 if scenario == SCENARIO_GENERAL else 0.14)
            crit_uptime = min(1.0, eff_cc)
            elem_synergy *= 1.0 + hm_weight * crit_uptime * st_dmg * faction

    # Melee Influence (requires uncombined Electricity OR forced-Electricity throw weapon like Xoris/Falcor!)
    if prefer_influence:
        is_forced_elec = rules.is_forced_electric_throw_weapon(ev.weapon_slug, ev.weapon_name_en)
        if is_forced_elec:
            # Forced Electricity detonation (Xoris / Falcor): 100% Influence trigger consistency even at 18% base SC;
            # Electric mods directly amplify the forced Electric DoT AND spread across 20m!
            elec_mod_val = sum(m.element_value for m in mods if m.element == "electricity")
            elec_dot_mult = 1.0 + elec_mod_val * (0.75 if "electricity" in rem_elems else 0.15)
            inf_base = 2.60 if scenario != SCENARIO_BOSS_DIRECT else 0.45
            elem_synergy *= 1.0 + inf_base * elec_dot_mult * (0.75 + 0.30 * st_dmg)
        elif "electricity" in rem_elems:
            if is_heavy:
                inf_scale = 0.45  # Heavy/Slam builds focus on single huge hits rather than light-attack spread
            else:
                inf_scale = 3.20 if scenario != SCENARIO_BOSS_DIRECT else 0.35
            arch_boost = 1.35 if archetype_id == ARCHETYPE_MELEE_INFLUENCE else 1.0
            # Scale strictly with actual effective SC (24% SC -> ~0.18 low uptime; 70%+ SC via Weeping Wounds -> full power)
            sc_factor = min(1.0, (eff_sc / 0.70) ** 1.6) if eff_sc > 0.0 else 0.0
            inf_uptime = min(1.0, sc_factor * (0.65 + 0.35 * proc_uptime))
            elem_synergy *= 1.0 + inf_scale * arch_boost * inf_uptime * (0.75 + 0.30 * st_dmg)
        else:
            elem_synergy *= 0.85
    elif arcane is not None and arcane.afflictions_bonus and is_melee:
        elem_synergy *= 1.0 + (0.55 if is_heavy else 0.22) * st_dmg * max(0.35, proc_uptime)

    # Utility / AoE / Heavy / Sustained uptime scaling
    utility = 1.0
    if is_melee:
        want_reach = is_reach_recommended_melee(ev.weapon_slug, ev.weapon_name_en, "melee", archetype_id)
        range_w = 0.135 if (want_reach and scenario != SCENARIO_BOSS_DIRECT) else 0.02
        utility *= max(0.70, 1.0 + range_m * range_w)
        if is_heavy:
            # Heavy Attack / Slam builds multiply damage by Combo Multiplier (Initial Combo) + Heavy Wind-Up + Heavy/Slam DMG!
            combo_mult = 1.0 + min(11.0, max(0.0, init_combo) / 20.0)
            heavy_mult = 1.0 + max(0.0, heavy_dmg) * 1.15
            slam_mult = 1.0 + max(0.0, slam_dmg) * (1.35 if is_slam else 0.0)
            # Amalgam Organ Shatter / Killing Blow wind-up bonus
            windup_bonus = 1.0 + (0.35 if any(m.id in ("amalgam_organ_shatter", "killing_blow") for m in mods) else 0.0)
            utility *= combo_mult * heavy_mult * slam_mult * windup_bonus
        else:
            utility *= 1.0 + (init_combo / 80.0) * 0.06 + heavy_dmg * 0.08
        if (not is_slam) and rules.should_exclude_slam_mods(archetype_id):
            if any(rules.is_slam_only_mod(m.name_en, m.name_zh, m.id, m.slam_dmg) for m in mods):
                utility *= 0.35
        # Glaive throw detonation priority (e.g. Volatile Quick Return +3m blast radius on Glaive/Xoris/Cerata/Falcor)
        if (
            classify_weapon_menu_bucket(ev.weapon_slug, ev.weapon_name_en, "melee") == ("melee", "glaive")
            and (ev.weapon_slug or "").strip().lower() != "wolf_sledge"
        ):
            if any(rules.is_glaive_throw_priority_mod(m.name_en, m.name_zh, m.id) for m in mods):
                utility *= rules.get_glaive_throw_bonus_weight()
    else:
        utility *= 1.0 + min(3.0, max(0.0, punch_through)) * (0.06 if scenario != SCENARIO_BOSS_DIRECT else 0.015)
        utility *= max(0.82, 1.0 + reload_bonus * 0.16)
        if scenario != SCENARIO_BOSS_DIRECT and is_explosive_aoe_gun(ev.weapon_slug, ev.weapon_name_en, ev.weapon_class):
            if any(m.id in ("primed_firestorm", "primed_fulmination") for m in mods):
                utility *= 1.36  # +44% blast radius -> ~2.07x area coverage (>5m AoE feel)
            elif any(m.id in ("firestorm", "fulmination") for m in mods):
                utility *= 1.20  # +24% blast radius -> ~1.54x area coverage

    # Status Damage scaling on non-Heat/non-HM procs (boosted further in Status / DoT archetype)
    if st_dmg > 1.0 and "heat" not in rem_elems and not has_hm:
        dot_share = 0.48 if is_status_dot else (0.22 if w_sc >= 0.22 else 0.10)
        utility *= 1.0 + (st_dmg - 1.0) * dot_share * max(0.35, proc_uptime)
    if is_status_dot:
        utility *= 1.0 + 0.30 * max(0.0, proc_uptime)

    # Apply data/build_rules.json dilution, AoE-GunCO, fire-rate soft-cap, conditional-aim, melee crit-stack, and neg-accuracy penalties
    elem_mod_cnt = sum(1 for m in mods if m.element_value > 0)
    utility *= aoe_gunco_pen
    for m in mods:
        if (m.crit_chance > 0 or m.crit_damage > 0) and rules.is_conditional_crit_mod(m.name_en, m.name_zh, m.id):
            utility *= rules.get_conditional_crit_efficiency(m.name_en, m.name_zh, m.id)
        if is_non_crit and m.crit_chance > 0:
            # Non-Crit 2000% (Devouring/Devastating Attrition): penalize ANY mod with +Crit Chance (including hybrid mods like Caustic Fortuity)
            utility *= 0.35
        if (
            m.id == "heavy_warhead"
            or "投射物速度" in (m.stat_display_zh or "") and "-" in (m.stat_display_zh or "")
            or "projectile speed" in (m.stat_display_en or "").lower() and "-" in (m.stat_display_en or "")
        ):
            # Penalize negative projectile-speed mods (e.g. Heavy Warhead -50% Projectile Speed) so they never beat Primed Fulmination
            utility *= 0.65
        if rules.is_weapon_priority_augment(
            ev.weapon_slug, ev.weapon_name_en, m.name_en, m.name_zh, m.id, weapon_name_zh=ev.weapon_name or ""
        ):
            utility *= 1.85
    total_fr_bonus = max(0.0, fr - 1.0)
    utility *= rules.get_fire_rate_soft_cap_multiplier(total_fr_bonus)
    if is_melee:
        melee_stack_cc_cnt = sum(1 for m in mods if rules.is_melee_stacking_crit_mod(m.name_en, m.name_zh, m.id))
        utility *= rules.get_melee_crit_stacking_penalty_multiplier(melee_stack_cc_cnt)
    else:
        has_neg_acc = any(rules.is_negative_accuracy_damage_mod(m.name_en, m.name_zh, m.id) for m in mods)
        utility *= rules.get_negative_accuracy_damage_penalty_multiplier(
            has_neg_acc_mod=has_neg_acc,
            arcane_damage_bonus=float(arcane.damage) if arcane is not None else 0.0,
            has_gunco=(co_per_status > 0.0),
        )
    utility *= rules.get_dilution_multiplier(
        mod_ids=(m.id for m in mods),
        elemental_mod_count=elem_mod_cnt,
        arcane_damage_bonus=(float(arcane.damage) if arcane is not None else 0.0) + float(_inc_d.get("damage", 0.0) or 0.0),
        has_gunco_or_co=(co_per_status > 0.0),
        weapon_class=ev.weapon_class or "rifle",
    )

    # Progenitor Valence directly multiplies weapon base damage by (1 + valence_bonus)
    val_mult = 1.0 + val_b
    score = val_mult * dmg * ms * fr * elem * crit_mult * faction * weakpoint * elem_synergy * utility
    return score, comps, rem_elems


def compute_build_stat_summary(
    ev: RivenEvaluation,
    riven_prof: Optional[Dict[str, object]],
    mods: Sequence[ModDef],
    arcane: Optional[ArcaneDef],
    scenario: str = SCENARIO_STEEL_PATH,
    valence_element: Optional[str] = None,
    valence_bonus: float = 0.0,
    incarnon_deltas: Optional[Dict[str, float]] = None,
) -> BuildStatSummary:
    """Compute human-readable overall build stats with concrete values + percentages & per-element breakdown."""
    w_cls = (ev.weapon_class or "rifle").strip().lower()
    is_melee = w_cls == "melee"
    w_cc = float(ev.weapon_crit_chance) if (ev.weapon_crit_chance and ev.weapon_crit_chance > 0) else (0.24 if is_melee else 0.22)
    w_cd = float(ev.weapon_crit_mult) if (ev.weapon_crit_mult and ev.weapon_crit_mult > 1.0) else (2.2 if is_melee else 2.0)
    w_sc = float(ev.weapon_status_chance) if (ev.weapon_status_chance and ev.weapon_status_chance > 0) else 0.20

    inc_d = incarnon_deltas if isinstance(incarnon_deltas, dict) else {}
    base_stats = get_weapon_base_stats(ev.weapon_slug, ev.weapon_name_en, w_cls)
    val_el = (valence_element or "").strip().lower()
    val_b = max(0.0, min(0.60, float(valence_bonus or 0.0))) if val_el else 0.0
    # Kuva/Tenet/Coda Valence multiplies base weapon damage by (1 + valence_bonus); Incarnon Evo II adds flat base_dmg
    w_base_dmg = (float(base_stats.get("base_damage", 100.0)) + float(inc_d.get("base_dmg", 0.0) or 0.0)) * (1.0 + val_b)
    w_base_fr = float(base_stats.get("fire_rate", 1.0))
    w_base_ms = float(base_stats.get("multishot", 1.0))
    w_base_rng = float(base_stats.get("range_m", 2.5 if is_melee else 0.0))

    dmg = float(inc_d.get("damage", 0.0) or 0.0)
    ms = float(inc_d.get("multishot", 0.0) or 0.0) if not is_melee else 0.0
    cc_mod = 0.0
    cd_mod = 0.0
    fr = float(inc_d.get("fire_rate", 0.0) or 0.0)
    sc_mod = 0.0
    st_dmg = 0.0
    faction = 0.0
    elem = 0.0
    range_m = float(inc_d.get("range_m", 0.0) or 0.0)
    punch_through = float(inc_d.get("punch_through", 0.0) or 0.0)
    reload_b = float(inc_d.get("reload", 0.0) or 0.0)
    co_per_status = 0.0
    base_elem_vals: Dict[str, float] = {}
    comp_elem_vals: Dict[str, float] = {}

    if riven_prof is not None:
        dmg += float(riven_prof["damage"])
        if not is_melee:
            ms += float(riven_prof["multishot"])
        cc_mod += float(riven_prof["crit_chance"])
        cd_mod += float(riven_prof["crit_damage"])
        fr += float(riven_prof["fire_rate"])
        sc_mod += float(riven_prof["status_chance"])
        st_dmg += float(riven_prof["status_damage"])
        faction += float(riven_prof["faction"])
        elem += float(riven_prof["elem_total"])
        range_m += float(riven_prof["range_m"])
        punch_through += float(riven_prof["punch_through"])
        reload_b += float(riven_prof["reload"])
    ips_order_sum: List[Tuple[str, float]] = []
    for m in mods:
        dmg += m.damage
        if not is_melee:
            ms += m.multishot
        cc_mod += m.crit_chance + m.blood_rush_cc
        cd_mod += m.crit_damage
        fr += m.fire_rate
        sc_mod += m.status_chance + m.weeping_sc
        st_dmg += m.status_damage
        faction += m.faction
        range_m += m.range_m
        punch_through += m.punch_through
        reload_b += m.reload
        co_per_status += m.co_per_status
        if m.element and m.element_value > 0:
            if m.element in ("viral", "corrosive", "radiation", "magnetic", "gas", "blast"):
                comp_elem_vals[m.element] = comp_elem_vals.get(m.element, 0.0) + m.element_value
            else:
                base_elem_vals[m.element] = base_elem_vals.get(m.element, 0.0) + m.element_value
            elem += m.element_value
        if m.ips_value > 0 and (m.ips_type or "").strip().lower() in _TAU_IPS_COMPOUND_MAP:
            ips_order_sum.append(((m.ips_type or "").strip().lower(), m.ips_value))

    if riven_prof:
        r_ev: Dict[str, float] = riven_prof.get("elem_values") or {}  # type: ignore[assignment]
        for ek, val in r_ev.items():
            if val <= 0:
                continue
            if ek in ("viral", "corrosive", "radiation", "magnetic", "gas", "blast"):
                comp_elem_vals[ek] = comp_elem_vals.get(ek, 0.0) + val
            else:
                base_elem_vals[ek] = base_elem_vals.get(ek, 0.0) + val

    prefer_influence = bool(arcane is not None and arcane.influence_aoe and is_melee)
    if arcane is not None and arcane.corrosive_bonus > 0:
        elem += arcane.corrosive_bonus
        comp_elem_vals["corrosive"] = comp_elem_vals.get("corrosive", 0.0) + arcane.corrosive_bonus

    # Innate Progenitor Valence element combines LAST (after Mods & Riven) unless same base element is on a Mod
    innate_sum_el: Optional[str] = None
    innate_sum_val: float = 0.0
    if val_el and val_b > 0:
        innate_share = val_b / (1.0 + val_b)
        if val_el in ("magnetic", "radiation"):
            comp_elem_vals[val_el] = comp_elem_vals.get(val_el, 0.0) + innate_share
        elif val_el in ("toxin", "cold", "heat", "electricity"):
            innate_sum_el = val_el
            innate_sum_val = innate_share

    comps, rem_elems, final_elem_vals = _combine_elements_with_values(
        base_elem_vals,
        comp_elem_vals,
        prefer_influence=prefer_influence,
        ips_order=ips_order_sum,
        innate_base_element=innate_sum_el,
        innate_base_value=innate_sum_val,
        respect_slot_order=True,
    )

    from src.build_rules import BuildRulesRepository

    set_eval_sum = BuildRulesRepository.instance().evaluate_active_mod_sets(m.id for m in mods)
    if set_eval_sum["active_sets"]:
        dmg += float(set_eval_sum["damage"])
        if not is_melee:
            ms += float(set_eval_sum["multishot"])
        cc_mod += float(set_eval_sum["crit_chance"])
        cd_mod += float(set_eval_sum["crit_damage"])
        fr += float(set_eval_sum["fire_rate"])
        sc_mod += float(set_eval_sum["status_chance"])

    flat_cc_sum = 0.0
    if arcane is not None:
        arc_active = True
        if arcane.id == "primary_frostbite" and "cold" not in rem_elems:
            arc_active = False
        elif arcane.id == "primary_blight" and "toxin" not in rem_elems:
            arc_active = False
        elif arcane.id == "cascadia_flare" and "heat" not in rem_elems:
            arc_active = False
        if arc_active:
            dmg += arcane.damage
            if not is_melee:
                ms += arcane.multishot
            cd_mod += arcane.crit_damage
            if arcane.id == "secondary_enervate":
                flat_cc_sum = 0.75
            else:
                cc_mod += arcane.crit_chance
            sc_mod += arcane.status_chance
            reload_b += arcane.reload

    eff_ms = max(0.1, w_base_ms * max(0.15, 1.0 + ms))
    eff_fr = max(0.1, w_base_fr * max(0.25, 1.0 + fr))
    eff_rng = max(0.0, w_base_rng + range_m) if is_melee else 0.0
    eff_cc = max(0.0, w_cc * (1.0 + cc_mod) + flat_cc_sum) * 100.0
    eff_cd = max(1.0, w_cd * (1.0 + cd_mod))
    eff_sc_ratio = max(0.0, w_sc * (1.0 + sc_mod))
    eff_sc = eff_sc_ratio * 100.0

    distinct_statuses = 2.0 + len(comps) + len(rem_elems)
    if co_per_status > 0:
        co_stacks = _calc_effective_co_stacks(eff_sc_ratio, eff_ms, distinct_statuses, is_melee=is_melee)
        dmg += co_per_status * co_stacks

    modded_base_hit = max(1.0, w_base_dmg * max(0.15, 1.0 + dmg))
    eff_total_hit = modded_base_hit * (1.0 + max(0.0, elem))

    # Per-element concrete damage & percentage breakdown (sorted highest % first)
    elem_order = sorted(final_elem_vals.items(), key=lambda kv: (-kv[1], kv[0]))
    elem_breakdown: List[Tuple[str, str, float, float]] = []
    for ek, ratio in elem_order:
        if ratio <= 0:
            continue
        el_dmg = round(modded_base_hit * ratio, 1)
        el_pct = round(ratio * 100.0, 1)
        elem_breakdown.append((_ELEM_LABEL_ZH.get(ek, ek), _ELEM_LABEL_EN.get(ek, ek), el_dmg, el_pct))

    return BuildStatSummary(
        weapon_class=w_cls,
        damage_bonus_pct=round(dmg * 100.0, 1),
        eff_damage=round(eff_total_hit, 1),
        multishot_pct=round(ms * 100.0, 1),
        eff_multishot=round(eff_ms, 2),
        crit_chance_bonus_pct=round(cc_mod * 100.0, 1),
        eff_crit_chance_pct=round(eff_cc, 1),
        crit_damage_bonus_pct=round(cd_mod * 100.0, 1),
        eff_crit_mult=round(eff_cd, 2),
        fire_rate_pct=round(fr * 100.0, 1),
        eff_fire_rate=round(eff_fr, 2),
        status_chance_bonus_pct=round(sc_mod * 100.0, 1),
        eff_status_chance_pct=round(eff_sc, 1),
        elemental_pct=round(elem * 100.0, 1),
        element_breakdown=tuple(elem_breakdown),
        status_damage_pct=round(st_dmg * 100.0, 1),
        faction_pct=round(faction * 100.0, 1),
        range_m=round(range_m, 2),
        eff_range_m=round(eff_rng, 2),
        punch_through_m=round(punch_through, 2),
        reload_pct=round(reload_b * 100.0, 1),
    )


def _conflict_with(mod: ModDef, chosen: Sequence[ModDef]) -> bool:
    for c in chosen:
        if c.id == mod.id:
            return True
        if mod.exclusive_group and c.exclusive_group == mod.exclusive_group:
            return True
    return False


def _optimize_for_arcane(
    ev: RivenEvaluation,
    riven_prof: Dict[str, object],
    pool: Sequence[ModDef],
    arcane: Optional[ArcaneDef],
    scenario: str,
    slots: int = 7,
    archetype_id: str = ARCHETYPE_STANDARD,
    valence_element: Optional[str] = None,
    valence_bonus: float = 0.0,
) -> Tuple[List[ModDef], float, Set[str], Set[str]]:
    chosen: List[ModDef] = []
    # For normal light-attack melee (not Slam/Heavy/Glaive/Gunblade), seed Primed Reach / Reach for feel
    # unless the Riven already supplies substantial range.
    if (
        is_reach_recommended_melee(ev.weapon_slug, ev.weapon_name_en, ev.weapon_class, archetype_id)
        and float(riven_prof.get("range_m") or 0.0) < 2.0
        and slots > 0
    ):
        rm = next((m for m in pool if m.id == "primed_reach"), None) or next((m for m in pool if m.id == "reach"), None)
        if rm is not None:
            chosen.append(rm)
    # Seed Weeping Wounds when evaluating Melee Influence (light-attack) so greedy discovers the
    # real high-SC + Condition Overload + standalone Electricity Influence package; Step 2 can still swap it out.
    if (
        arcane is not None
        and arcane.influence_aoe
        and archetype_id not in (ARCHETYPE_HEAVY_ATTACK, ARCHETYPE_HEAVY_SLAM)
    ):
        ww = next((m for m in pool if m.id == "weeping_wounds"), None)
        if ww is not None and len(chosen) < slots and not _conflict_with(ww, chosen):
            chosen.append(ww)

    # Step 1: Greedy forward build with 2-mod elemental pair lookahead (discovers Viral/Corrosive pairs cleanly)
    elem_mods = [m for m in pool if m.element in ("toxin", "cold", "electricity", "heat")]
    while len(chosen) < slots:
        best_score = -1.0
        best_next: Optional[ModDef] = None

        # Evaluate single additions
        for cand in pool:
            if _conflict_with(cand, chosen):
                continue
            sc, _, _ = _score_build(
                ev, riven_prof, chosen + [cand], arcane, scenario,
                archetype_id=archetype_id, valence_element=valence_element, valence_bonus=valence_bonus,
            )
            if sc > best_score:
                best_score = sc
                best_next = cand

        # 2-step lookahead for elemental pairs when >= 2 slots remain
        if len(chosen) <= slots - 2:
            base_now, _, _ = _score_build(
                ev, riven_prof, chosen, arcane, scenario,
                archetype_id=archetype_id, valence_element=valence_element, valence_bonus=valence_bonus,
            )
            best_pair_avg = (best_score - base_now) if best_score > base_now else 0.0
            for i, m1 in enumerate(elem_mods):
                if _conflict_with(m1, chosen):
                    continue
                for m2 in elem_mods[i + 1 :]:
                    if m1.element == m2.element or _conflict_with(m2, chosen) or _conflict_with(m2, [m1]):
                        continue
                    sc2, _, _ = _score_build(
                        ev, riven_prof, chosen + [m1, m2], arcane, scenario,
                        archetype_id=archetype_id, valence_element=valence_element, valence_bonus=valence_bonus,
                    )
                    avg_gain = (sc2 - base_now) * 0.52
                    if avg_gain > best_pair_avg:
                        best_pair_avg = avg_gain
                        best_next = m1

        if best_next is None:
            break
        chosen.append(best_next)

    # Step 2: Coordinate-descent 1-swap local refinement until convergence
    cur_score, cur_comps, cur_rem = _score_build(
        ev, riven_prof, chosen, arcane, scenario,
        archetype_id=archetype_id, valence_element=valence_element, valence_bonus=valence_bonus,
    )
    for _ in range(4):
        improved = False
        for idx in range(len(chosen)):
            others = chosen[:idx] + chosen[idx + 1 :]
            best_m = chosen[idx]
            best_sc = cur_score
            for cand in pool:
                if cand.id == chosen[idx].id or _conflict_with(cand, others):
                    continue
                sc, _, _ = _score_build(
                    ev, riven_prof, others + [cand], arcane, scenario,
                    archetype_id=archetype_id, valence_element=valence_element, valence_bonus=valence_bonus,
                )
                if sc > best_sc * 1.0005:
                    best_sc = sc
                    best_m = cand
            if best_m.id != chosen[idx].id:
                chosen[idx] = best_m
                cur_score = best_sc
                improved = True
        if not improved:
            break

    cur_score, cur_comps, cur_rem = _score_build(
        ev, riven_prof, chosen, arcane, scenario,
        archetype_id=archetype_id, valence_element=valence_element, valence_bonus=valence_bonus,
    )
    return chosen, cur_score, cur_comps, cur_rem


_ELEM_LABEL_ZH: Dict[str, str] = {
    "viral": "病毒",
    "corrosive": "腐蚀",
    "radiation": "辐射",
    "magnetic": "磁力",
    "gas": "毒气",
    "blast": "爆炸",
    "bind": "束缚",
    "marrow": "穿骨",
    "rend": "撕裂",
    "heat": "火焰",
    "cold": "冰冻",
    "toxin": "毒素",
    "electricity": "电击",
    "tau": "Tau",
}
_ELEM_LABEL_EN: Dict[str, str] = {
    "viral": "Viral",
    "corrosive": "Corrosive",
    "radiation": "Radiation",
    "magnetic": "Magnetic",
    "gas": "Gas",
    "blast": "Blast",
    "bind": "Bind",
    "marrow": "Marrow",
    "rend": "Rend",
    "heat": "Heat",
    "cold": "Cold",
    "toxin": "Toxin",
    "electricity": "Electricity",
    "tau": "Tau",
}


def optimize_build_for_riven(
    ev: RivenEvaluation,
    *,
    scenario: str = SCENARIO_STEEL_PATH,
    allow_bane_mods: bool = True,
    archetype: str = ARCHETYPE_AUTO,
    valence_element: Optional[str] = None,
    valence_bonus: Optional[float] = None,
    incarnon_deltas: Optional[Dict[str, float]] = None,
) -> BuildOptimizationResult:
    """Find the optimal 7 Mods + Arcane complementing the scanned Riven, Progenitor Valence & hot meta archetype (<30ms)."""
    w_cls = (ev.weapon_class or "rifle").strip().lower()
    riven_prof = _extract_riven_profile(ev)

    eff_val_el: Optional[str] = None
    eff_val_bonus: float = 0.0
    if is_progenitor_weapon(ev.weapon_slug, ev.weapon_name_en):
        eff_val_el = (valence_element or "").strip().lower() or get_default_progenitor_element(
            ev.weapon_slug, ev.weapon_name_en, w_cls
        )
        eff_val_bonus = max(0.25, min(0.60, float(valence_bonus if valence_bonus is not None else 0.60)))

    if not archetype or archetype == ARCHETYPE_AUTO:
        arch_id, arch_zh, arch_en = detect_meta_archetype(ev, riven_prof)
    else:
        arch_id = archetype
        arch_zh = ARCHETYPE_LABELS_ZH.get(arch_id, arch_id)
        arch_en = ARCHETYPE_LABELS_EN.get(arch_id, arch_id)

    pool = get_mod_pool(
        w_cls,
        allow_bane_mods=allow_bane_mods,
        optimizer_only=True,
        weapon_slug=ev.weapon_slug,
        weapon_name_en=ev.weapon_name_en,
    )
    # Include Heavy/Slam core mods (e.g. Corrupt Charge, Focus Radon, Volatile Quick Return) when Heavy archetype active
    if w_cls == "melee" and arch_id in (ARCHETYPE_HEAVY_ATTACK, ARCHETYPE_HEAVY_SLAM):
        full_melee = get_mod_pool(
            w_cls,
            allow_bane_mods=allow_bane_mods,
            optimizer_only=False,
            weapon_slug=ev.weapon_slug,
            weapon_name_en=ev.weapon_name_en,
        )
        seen_ids = {m.id for m in pool}
        for m in full_melee:
            if m.id in _HEAVY_CORE_MOD_IDS and m.id not in seen_ids:
                pool.append(m)
                seen_ids.add(m.id)

    arcanes = get_arcane_pool(w_cls, optimizer_only=True) or [None]
    if w_cls == "melee" and arch_id in (ARCHETYPE_HEAVY_ATTACK, ARCHETYPE_HEAVY_SLAM):
        all_m_arcs = get_arcane_pool(w_cls, optimizer_only=False)
        for a in all_m_arcs:
            if a.id == "melee_animosity" and all(x is None or x.id != a.id for x in arcanes):
                arcanes.append(a)

    best_mods: List[ModDef] = []
    best_arcane: Optional[ArcaneDef] = None
    best_score = -1.0
    best_comps: Set[str] = set()
    best_rem: Set[str] = set()

    for arc in arcanes:
        mods, sc, comps, rem = _optimize_for_arcane(
            ev, riven_prof, pool, arc, scenario, slots=7, archetype_id=arch_id,
            valence_element=eff_val_el, valence_bonus=eff_val_bonus,
        )
        if sc > best_score:
            best_score = sc
            best_mods = mods
            best_arcane = arc
            best_comps = comps
            best_rem = rem

    # Compute marginal contribution of each chosen Mod and of the Riven itself
    slot_results: List[OptimizedModSlot] = []
    for i, m in enumerate(best_mods):
        without_m = best_mods[:i] + best_mods[i + 1 :]
        sc_without, _, _ = _score_build(
            ev, riven_prof, without_m, best_arcane, scenario,
            archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
        )
        gain_pct = round(((best_score / sc_without) - 1.0) * 100.0, 1) if sc_without > 0 else 0.0
        slot_results.append(OptimizedModSlot(mod=m, marginal_gain_pct=gain_pct))
    slot_results.sort(key=lambda s: s.marginal_gain_pct, reverse=True)
    slot_results = _order_slots_by_elemental_combination(slot_results, best_comps, best_rem)

    sc_no_riven, _, _ = _score_build(
        ev, None, best_mods, best_arcane, scenario,
        archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
    )
    riven_gain_pct = round(((best_score / sc_no_riven) - 1.0) * 100.0, 1) if sc_no_riven > 0 else 0.0

    # Format active elements & smart human-readable explanations
    elem_order = sorted(best_comps) + sorted(best_rem)
    active_zh = [_ELEM_LABEL_ZH.get(e, e) for e in elem_order]
    active_en = [_ELEM_LABEL_EN.get(e, e) for e in elem_order]

    rationale_zh: List[str] = []
    rationale_en: List[str] = []

    if arch_id == ARCHETYPE_NON_CRIT:
        rationale_zh.append(f"已拉取热门流派【{arch_zh}】→ 自动剔除暴击率/爆伤卡，全力堆叠多重、射速、元素与基伤乘区")
        rationale_en.append(f"Meta Archetype [{arch_en}] → stripped crit mods to maximize MS, Fire Rate & elemental scaling")
    elif arch_id == ARCHETYPE_HEAVY_SLAM:
        rationale_zh.append(f"已拉取热门流派【{arch_zh}】→ 自动强化初始连击、重击蓄力与震地攻击乘区（牺牲斩铁双倍暴击）")
        rationale_en.append(f"Meta Archetype [{arch_en}] → prioritized Initial Combo, Heavy Wind-Up & Slam multipliers")
    elif arch_id == ARCHETYPE_HEAVY_ATTACK:
        rationale_zh.append(f"已拉取热门流派【{arch_zh}】→ 自动搭配重击/初始连击体系（牺牲斩铁重击双倍暴击 + 一击必杀/并合肢解）")
        rationale_en.append(f"Meta Archetype [{arch_en}] → built around Initial Combo, Heavy Attack Damage & Sacrificial Steel 2x crit")
    elif arch_id == ARCHETYPE_INCARNON_META:
        rationale_zh.append(f"已拉取热门灵化流派【{arch_zh}】→ 按当前武器灵化定位与紫卡词条自动避开稀释")
        rationale_en.append(f"Incarnon Meta Archetype [{arch_en}] → balanced high-synergy multipliers around your Riven")

    r_base_elems = set(riven_prof["base_elements"])  # type: ignore[arg-type]
    r_comp_elems = set(riven_prof["compound_elements"])  # type: ignore[arg-type]
    if r_comp_elems:
        c_zh = "/".join(_ELEM_LABEL_ZH.get(x, x) for x in sorted(r_comp_elems))
        c_en = "/".join(_ELEM_LABEL_EN.get(x, x) for x in sorted(r_comp_elems))
        rationale_zh.append(f"紫卡自带复合元素【{c_zh}】→ 直接省下 2 个元素卡槽用于补足高收益乘区")
        rationale_en.append(f"Riven carries built-in [{c_en}] → saved 2 elemental slots for higher-value multipliers")
    elif r_base_elems:
        b_zh = "/".join(_ELEM_LABEL_ZH.get(x, x) for x in sorted(r_base_elems))
        b_en = "/".join(_ELEM_LABEL_EN.get(x, x) for x in sorted(r_base_elems))
        rationale_zh.append(f"紫卡自带【{b_zh}】→ 自动配对互补元素（{'+'.join(active_zh) or b_zh}），节省 1 个 Mod 槽位")
        rationale_en.append(f"Riven provides [{b_en}] → auto-paired complementary elements ({'+'.join(active_en) or b_en}) to save 1 slot")

    chosen_ids = {s.mod.id for s in slot_results}
    if best_arcane is not None and best_arcane.damage >= 3.0 and not (chosen_ids & {"serration", "amalgam_serration", "hornet_strike", "primed_point_blank"}):
        rationale_zh.append(f"赋能【{best_arcane.name_zh}】已提供高额基伤 → 自动跳过基础基伤卡避免稀释，换取更高综合 DPS")
        rationale_en.append(f"[{best_arcane.name_en}] saturates base damage → skipped flat Damage mod to avoid dilution")

    if best_arcane is not None and best_arcane.influence_aoe and "electricity" in best_rem:
        rationale_zh.append("保留独立【电击】触发【近战·侵染】大范围异常扩散清图体系")
        rationale_en.append("Preserved standalone [Electricity] to trigger [Melee Influence] AoE spread")

    if eff_val_el and eff_val_bonus > 0:
        ve_zh = PROGENITOR_LABELS_ZH.get(eff_val_el, eff_val_el)
        ve_en = PROGENITOR_LABELS_EN.get(eff_val_el, eff_val_el)
        rationale_zh.insert(0, f"效价加成【{int(round(eff_val_bonus * 100))}% {ve_zh}】已计入基础伤害与元素组合（可顶部自由切换）")
        rationale_en.insert(0, f"Progenitor Valence [{int(round(eff_val_bonus * 100))}% {ve_en}] factored into base damage & elemental merging")

    if not rationale_zh:
        rationale_zh.append("已按当前紫卡词条自动平衡双暴、多重、射速与元素乘区，避免重复稀释")
        rationale_en.append("Balanced Crit, Multishot, Fire Rate & Elemental multipliers around your scanned Riven")

    stat_summary = compute_build_stat_summary(
        ev, riven_prof, best_mods, best_arcane, scenario,
        valence_element=eff_val_el, valence_bonus=eff_val_bonus,
        incarnon_deltas=incarnon_deltas,
    )
    return BuildOptimizationResult(
        weapon_name=ev.weapon_name or ev.weapon_name_en or "",
        weapon_class=w_cls,
        scenario=scenario,
        mods=slot_results,
        arcane=best_arcane,
        total_dps_index=round(best_score, 2),
        riven_gain_pct=riven_gain_pct,
        active_elements_zh=active_zh,
        active_elements_en=active_en,
        rationale_zh=rationale_zh,
        rationale_en=rationale_en,
        delta_vs_recommended_pct=0.0,
        stat_summary=stat_summary,
        exilus_mod=None,
        active_archetype_id=arch_id,
        active_archetype_zh=arch_zh,
        active_archetype_en=arch_en,
        valence_element=eff_val_el,
        valence_bonus=eff_val_bonus,
        use_riven=True,
    )


def evaluate_custom_build_for_riven(
    ev: RivenEvaluation,
    mod_ids: Sequence[Optional[str]],
    arcane_id: Optional[str],
    *,
    scenario: str = SCENARIO_STEEL_PATH,
    reference_score: Optional[float] = None,
    exilus_mod_id: Optional[str] = None,
    archetype: str = ARCHETYPE_AUTO,
    valence_element: Optional[str] = None,
    valence_bonus: Optional[float] = None,
    use_riven: bool = True,
    incarnon_deltas: Optional[Dict[str, float]] = None,
) -> BuildOptimizationResult:
    """Evaluate a user-customized 0..7 (Riven) or 0..8 (No-Riven) Mod + Exilus (#9) + Arcane combination (<2ms)."""
    w_cls = (ev.weapon_class or "rifle").strip().lower()
    eff_val_el: Optional[str] = None
    eff_val_bonus: float = 0.0
    if is_progenitor_weapon(ev.weapon_slug, ev.weapon_name_en):
        eff_val_el = (valence_element or "").strip().lower() or get_default_progenitor_element(
            ev.weapon_slug, ev.weapon_name_en, w_cls
        )
        eff_val_bonus = max(0.25, min(0.60, float(valence_bonus if valence_bonus is not None else 0.60)))

    pool = get_mod_pool(
        w_cls,
        allow_bane_mods=True,
        optimizer_only=False,
        include_exilus=True,
        weapon_slug=ev.weapon_slug,
        weapon_name_en=ev.weapon_name_en,
    )
    mod_by_id: Dict[str, ModDef] = {m.id: m for m in pool}
    arc_by_id: Dict[str, ArcaneDef] = {a.id: a for a in get_arcane_pool(w_cls, optimizer_only=False)}

    max_slots = 7 if use_riven else 8
    chosen_mods: List[ModDef] = []
    seen_ids: Set[str] = set()
    for mid in list(mod_ids)[:max_slots]:
        if not mid:
            continue
        m = mod_by_id.get(str(mid).strip())
        if m is not None and m.id not in seen_ids:
            chosen_mods.append(m)
            seen_ids.add(m.id)

    exilus_mod: Optional[ModDef] = None
    if exilus_mod_id:
        cand_ex = mod_by_id.get(str(exilus_mod_id).strip())
        if cand_ex is not None and cand_ex.id not in seen_ids:
            exilus_mod = cand_ex

    chosen_arcane: Optional[ArcaneDef] = arc_by_id.get(str(arcane_id).strip()) if arcane_id else None
    riven_prof = _extract_riven_profile(ev) if use_riven else None

    if not archetype or archetype == ARCHETYPE_AUTO:
        arch_id, arch_zh, arch_en = detect_meta_archetype(ev, riven_prof)
    else:
        arch_id = archetype
        arch_zh = ARCHETYPE_LABELS_ZH.get(arch_id, arch_id)
        arch_en = ARCHETYPE_LABELS_EN.get(arch_id, arch_id)

    all_active_mods = chosen_mods + ([exilus_mod] if exilus_mod is not None else [])
    score, comps, rem = _score_build(
        ev, riven_prof, all_active_mods, chosen_arcane, scenario,
        archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
        respect_slot_order=True,
    )

    slot_results: List[OptimizedModSlot] = []
    for i, m in enumerate(chosen_mods):
        without_m = chosen_mods[:i] + chosen_mods[i + 1 :] + ([exilus_mod] if exilus_mod is not None else [])
        sc_without, _, _ = _score_build(
            ev, riven_prof, without_m, chosen_arcane, scenario,
            archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
            respect_slot_order=True,
        )
        gain_pct = round(((score / sc_without) - 1.0) * 100.0, 1) if sc_without > 0 else 0.0
        slot_results.append(OptimizedModSlot(mod=m, marginal_gain_pct=gain_pct))

    if use_riven:
        sc_no_riven, _, _ = _score_build(
            ev, None, all_active_mods, chosen_arcane, scenario,
            archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
            respect_slot_order=True,
        )
        riven_gain_pct = round(((score / sc_no_riven) - 1.0) * 100.0, 1) if sc_no_riven > 0 else 0.0
    else:
        riven_gain_pct = 0.0

    delta_vs_rec: Optional[float] = None
    if reference_score is not None and reference_score > 0:
        delta_vs_rec = round(((score / reference_score) - 1.0) * 100.0, 1)

    elem_order = sorted(comps) + sorted(rem)
    active_zh = [_ELEM_LABEL_ZH.get(e, e) for e in elem_order]
    active_en = [_ELEM_LABEL_EN.get(e, e) for e in elem_order]

    rationale_zh: List[str] = []
    rationale_en: List[str] = []

    if chosen_arcane is not None:
        if chosen_arcane.id == "melee_influence" and "electricity" not in rem:
            rationale_zh.append("⚠ 当前赋能为【近战·侵染】，但配卡缺少独立【电击】元素，无法稳定触发大范围扩散")
            rationale_en.append("⚠ [Melee Influence] requires standalone [Electricity] to trigger AoE spread")
        elif chosen_arcane.id == "primary_frostbite" and "cold" not in rem:
            rationale_zh.append("⚠ 当前赋能为【主要·霜冻】，但成型元素中无独立【冰冻】（已被合成为复合元素或未装配），无法叠层")
            rationale_en.append("⚠ [Primary Frostbite] requires uncombined standalone [Cold] procs to stack")
        elif chosen_arcane.id == "primary_blight" and "toxin" not in rem:
            rationale_zh.append("⚠ 当前赋能为【主要·毒侵】，但成型元素中无独立【毒素】（已被合成为病毒/腐蚀等复合元素或未装配），无法叠层")
            rationale_en.append("⚠ [Primary Blight] requires uncombined standalone [Toxin] procs to stack")
        elif chosen_arcane.id == "cascadia_flare" and "heat" not in rem:
            rationale_zh.append("⚠ 当前赋能为【瀑流·耀炎】，但成型元素中无独立【火焰】触发，建议补火卡或改用无情/死首")
            rationale_en.append("⚠ [Cascadia Flare] requires uncombined standalone [Heat] procs; add a Heat mod or switch arcane")

    if len(chosen_mods) < max_slots:
        empty_n = max_slots - len(chosen_mods)
        rationale_zh.append(f"当前有 {empty_n} 个空闲 Mod 槽位，可在卡片下拉菜单中继续补齐")
        rationale_en.append(f"{empty_n} empty Mod slot(s) remaining; pick a Mod from any slot dropdown to fill")

    if delta_vs_rec is not None:
        if delta_vs_rec > 0.1:
            rationale_zh.append(f"已应用你的手动配卡，本地模型预计比自动推荐高 {delta_vs_rec:+.1f}% DPS")
            rationale_en.append(f"Custom build evaluated at {delta_vs_rec:+.1f}% vs auto-recommended baseline")
        elif delta_vs_rec < -0.1:
            rationale_zh.append(f"已应用你的手动配卡（相对自动推荐 {delta_vs_rec:+.1f}% DPS），可根据手感保留或点「恢复自动推荐」")
            rationale_en.append(f"Custom build evaluated at {delta_vs_rec:+.1f}% vs auto-recommended (click Reset anytime)")
        else:
            rationale_zh.append("当前自定义配卡与自动推荐强度基本持平，可一键跳转 WFSim 精确逐帧验证")
            rationale_en.append("Custom build matches the auto-recommended DPS closely; verify in WFSim anytime")

    stat_summary = compute_build_stat_summary(
        ev, riven_prof, all_active_mods, chosen_arcane, scenario,
        valence_element=eff_val_el, valence_bonus=eff_val_bonus,
        incarnon_deltas=incarnon_deltas,
    )
    return BuildOptimizationResult(
        weapon_name=ev.weapon_name or ev.weapon_name_en or "",
        weapon_class=w_cls,
        scenario=scenario,
        mods=slot_results,
        arcane=chosen_arcane,
        total_dps_index=round(score, 2),
        riven_gain_pct=riven_gain_pct,
        active_elements_zh=active_zh,
        active_elements_en=active_en,
        rationale_zh=rationale_zh,
        rationale_en=rationale_en,
        delta_vs_recommended_pct=delta_vs_rec,
        stat_summary=stat_summary,
        exilus_mod=exilus_mod,
        active_archetype_id=arch_id,
        active_archetype_zh=arch_zh,
        active_archetype_en=arch_en,
        valence_element=eff_val_el,
        valence_bonus=eff_val_bonus,
        use_riven=use_riven,
    )
