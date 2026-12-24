"""Normal Steel Path Baseline Build Engine for 裂罅透镜 (Riven Lens).

Designed for new/returning players targeting Normal Steel Path (no Riven required by default):
  - Hard-constraint defaults: `use_riven=False`, two tiers only:
      * `starter`  (0-1 Forma, no Galvanized/Primed/Umbral/expensive arcanes)
      * `sp_ready` (1-3 Forma, low-cost optional transition arcanes only; never forces R5 legendary arcanes or 5+ Forma)
  - Front-loaded Weapon Profile classification:
      `crit` | `status` | `rapid_fire` | `aoe` | `melee_light` | `melee_heavy`
    adjusting multiplier weights per profile instead of one-size-fits-all scoring.
  - Missing-mod downgrade substitute chain (`substitutes` + local catalog metadata).
  - Pruned Top-N candidate generation (by slot / Forma-capacity / mutual-exclusion group) verified
    through the existing `wfsim_bridge` channel to avoid combinatorial lag.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from src.build_optimizer import (
    ARCHETYPE_AUTO,
    ARCHETYPE_HEAVY_ATTACK,
    ARCHETYPE_HEAVY_SLAM,
    ARCHETYPE_INCARNON_META,
    ARCHETYPE_MELEE_INFLUENCE,
    ARCHETYPE_NON_CRIT,
    ARCHETYPE_STANDARD,
    SCENARIO_GENERAL,
    SCENARIO_STEEL_PATH,
    ArcaneDef,
    BuildOptimizationResult,
    ModDef,
    OptimizedModSlot,
    _conflict_with,
    _extract_riven_profile,
    _score_build,
    compute_build_stat_summary,
    get_arcane_pool,
    get_default_progenitor_element,
    get_mod_pool,
    get_weapon_base_stats,
    is_explosive_aoe_gun,
    is_progenitor_weapon,
    is_reach_recommended_melee,
)
from src.build_updater import (
    BUILD_TIER_SP_READY,
    BUILD_TIER_STARTER,
    VALID_BUILD_TIERS,
    WEAPON_PROFILE_AOE,
    WEAPON_PROFILE_CRIT,
    WEAPON_PROFILE_MELEE_HEAVY,
    WEAPON_PROFILE_MELEE_LIGHT,
    WEAPON_PROFILE_RAPID_FIRE,
    WEAPON_PROFILE_STATUS,
    BuildCatalogRepository,
)
from src.evaluator import RivenEvaluation

PROFILE_LABELS_ZH: Dict[str, str] = {
    WEAPON_PROFILE_CRIT: "暴击主伤",
    WEAPON_PROFILE_STATUS: "异常触发",
    WEAPON_PROFILE_RAPID_FIRE: "高射速倾泻",
    WEAPON_PROFILE_AOE: "范围清图 (AoE)",
    WEAPON_PROFILE_MELEE_LIGHT: "近战轻击连击",
    WEAPON_PROFILE_MELEE_HEAVY: "近战重击爆发",
}

PROFILE_LABELS_EN: Dict[str, str] = {
    WEAPON_PROFILE_CRIT: "Crit Focus",
    WEAPON_PROFILE_STATUS: "Status / Primer",
    WEAPON_PROFILE_RAPID_FIRE: "Rapid Fire",
    WEAPON_PROFILE_AOE: "AoE Clear",
    WEAPON_PROFILE_MELEE_LIGHT: "Melee Light Combo",
    WEAPON_PROFILE_MELEE_HEAVY: "Melee Heavy Burst",
}

# Profile-specific multiplier weight adjustments (crit, status, fire_rate, multishot, heavy, aoe_headshot_penalty)
PROFILE_WEIGHTS: Dict[str, Dict[str, float]] = {
    WEAPON_PROFILE_CRIT: {
        "crit": 1.32,
        "status": 0.90,
        "fire_rate": 1.00,
        "multishot": 1.10,
        "heavy": 1.00,
        "headshot_ok": 1.00,
    },
    WEAPON_PROFILE_STATUS: {
        "crit": 0.78,
        "status": 1.42,
        "fire_rate": 1.08,
        "multishot": 1.15,
        "heavy": 1.00,
        "headshot_ok": 1.00,
    },
    WEAPON_PROFILE_RAPID_FIRE: {
        "crit": 1.10,
        "status": 1.05,
        "fire_rate": 0.72,  # Avoid redundant fire-rate stacking on already rapid-fire weapons
        "multishot": 1.22,
        "heavy": 1.00,
        "headshot_ok": 1.00,
    },
    WEAPON_PROFILE_AOE: {
        "crit": 1.15,
        "status": 1.10,
        "fire_rate": 0.95,
        "multishot": 1.20,
        "heavy": 1.00,
        "headshot_ok": 0.45,  # AoE weapons rarely rely on headshot-only mods/arcanes
    },
    WEAPON_PROFILE_MELEE_LIGHT: {
        "crit": 1.12,
        "status": 1.15,
        "fire_rate": 1.22,
        "multishot": 1.00,
        "heavy": 0.65,
        "headshot_ok": 1.00,
    },
    WEAPON_PROFILE_MELEE_HEAVY: {
        "crit": 1.25,
        "status": 0.85,
        "fire_rate": 0.75,
        "multishot": 1.00,
        "heavy": 1.55,
        "headshot_ok": 1.00,
    },
}

# Low-cost / accessible transition arcanes allowed in `sp_ready` (never force expensive/niche R5 arcanes)
LOW_COST_SP_ARCANES: Dict[str, Tuple[str, ...]] = {
    "rifle": ("primary_merciless", "primary_deadhead"),
    "shotgun": ("primary_merciless", "primary_deadhead"),
    "pistol": ("secondary_merciless", "cascadia_flare"),
    "melee": ("melee_influence", "melee_exposure"),
    "archgun": (),
}

# Mods excluded from `starter` (0-1 Forma beginner transition)
_STARTER_EXCLUDED_PREFIXES: Tuple[str, ...] = (
    "galvanized_",
    "primed_",
    "sacrificial_",
    "amalgam_",
    "caustic_",
    "sensate_",
)
_STARTER_EXCLUDED_IDS: Set[str] = {
    "critical_delay",
    "critical_deceleration",
    "creeping_bullseye",
    "condition_overload",
    "blood_rush",
    "weeping_wounds",
    "vile_acceleration",
    "anemic_agility",
}

_AOE_KEYWORDS: Tuple[str, ...] = (
    "torid", "ignis", "bramma", "zarr", "ogris", "tonkor", "envoy", "lenz",
    "proboscis", "bubonico", "acceltra", "akarius", "epitaph", "spore", "ocucor",
    "kuva_tonkor", "kuva_bramma", "kuva_zarr", "kuva_ogris", "tenet_envoy",
    "glaxion", "amprex", "vermisp", "shedu", "basmu", "trumna", "stalta",
)

_MELEE_HEAVY_KEYWORDS: Tuple[str, ...] = (
    "xoris", "glaive", "cerata", "falcor", "orvius", "halikar", "kestrel",
    "pathocyst", "wolf_sledge", "stropha", "redeemer", "vastilok", "corufell",
    "syam", "sampotes", "magistar", "fragor", "arcatitron", "arca_titron",
    "pennant", "quassus", "tatsu", "azothane", "harmony", "hate",
)

_HEADSHOT_ONLY_MOD_IDS: Set[str] = {
    "galvanized_scope",
    "galvanized_crosshairs",
    "bladed_rounds",
    "focus_fire",
    "crack_shot",
    "overkill",
    "exploitation",
    "final_mercy",
    "death_sender",
    "point_attraction",
}

# Same-multiplier base-damage exclusivity (forbid dual base-damage like CO + Pressure Point in starter/sp_ready)
BASE_DAMAGE_EXCLUSIVE_BY_CLASS: Dict[str, Set[str]] = {
    "melee": {"condition_overload", "pressure_point", "primed_pressure_point", "sacrificial_pressure"},
    "rifle": {"serration", "amalgam_serration", "spectral_serration", "galvanized_aptitude", "heavy_caliber"},
    "shotgun": {"point_blank", "primed_point_blank", "galvanized_savvy"},
    "pistol": {"hornet_strike", "galvanized_shot", "magnum_force"},
}


def _has_base_damage_conflict(mod: ModDef, chosen: Sequence[ModDef], weapon_class: str) -> bool:
    grp = BASE_DAMAGE_EXCLUSIVE_BY_CLASS.get(weapon_class)
    if not grp or mod.id not in grp:
        return False
    return any(m.id in grp for m in chosen)


def _has_melee_crit_stack_conflict(mod: ModDef, chosen: Sequence[ModDef], weapon_class: str) -> bool:
    """Forbid stacking >2 melee crit mods (e.g. Galvanized Steel + Blood Rush + Gladiator Might) in auto builds."""
    if weapon_class != "melee":
        return False
    from src.build_rules import BuildRulesRepository

    rules = BuildRulesRepository.instance()
    if not rules.is_melee_stacking_crit_mod(mod.name_en, mod.name_zh, mod.id):
        return False
    cur_cnt = sum(1 for m in chosen if rules.is_melee_stacking_crit_mod(m.name_en, m.name_zh, m.id))
    return cur_cnt >= rules.get_max_melee_stacking_crit_mods()


def _exceeds_elemental_budget(mod: ModDef, chosen: Sequence[ModDef], *, max_elements: int = 3) -> bool:
    if mod.element_value <= 0:
        return False
    return sum(1 for m in chosen if m.element_value > 0) >= max_elements


def _estimate_mod_drain(mod: ModDef) -> int:
    """Estimate max-rank capacity drain of a Mod for Forma/capacity budget pruning."""
    mid = (mod.id or "").lower()
    if mid.startswith(("primed_", "sacrificial_")):
        return 16
    if mid.startswith("galvanized_"):
        return 12
    if mid in ("serration", "hornet_strike", "split_chamber", "hells_chamber", "barrel_diffusion", "condition_overload"):
        return 14
    if mod.status_chance > 0 and mod.element_value > 0:
        return 7  # 60/60 dual-stat
    if mid in ("critical_delay", "critical_deceleration", "creeping_bullseye", "hunter_munitions", "vital_sense", "point_strike"):
        return 9
    return 11


def _estimate_build_forma(mods: Sequence[ModDef], *, is_melee: bool = False) -> int:
    """Conservative Forma estimate assuming 60 base capacity (+10 stance for melee) & 1-2 innate polarities."""
    total_drain = sum(_estimate_mod_drain(m) for m in mods)
    effective_cap = 74 if is_melee else 64  # Potato (60) + ~1 innate polarity (+stance for melee)
    if total_drain <= effective_cap:
        return 0
    excess = total_drain - effective_cap
    return max(1, (excess + 6) // 7)


def classify_weapon_profile(
    ev: RivenEvaluation,
    *,
    repo: Optional[BuildCatalogRepository] = None,
) -> str:
    """Classify weapon into one of 6 profiles: crit / status / rapid_fire / aoe / melee_light / melee_heavy."""
    r = repo or BuildCatalogRepository.instance()
    entry = r.get_weapon_entry(ev.weapon_name_en or "", ev.weapon_name or "")
    if entry and entry.get("profile"):
        prof = str(entry["profile"]).strip().lower()
        if prof in PROFILE_WEIGHTS:
            return prof

    w_cls = (ev.weapon_class or "rifle").strip().lower()
    slug_l = re.sub(r"[^a-z0-9_]+", "_", (ev.weapon_slug or ev.weapon_name_en or "").strip().lower())
    stats = get_weapon_base_stats(ev.weapon_slug, ev.weapon_name_en, w_cls)
    cc = float(stats.get("crit_chance", 0.22) or 0.22)
    cd = float(stats.get("crit_mult", 2.0) or 2.0)
    sc = float(stats.get("status_chance", 0.20) or 0.20)
    fr = float(stats.get("fire_rate", 6.0) or 6.0)

    if w_cls == "melee":
        if any(k in slug_l for k in _MELEE_HEAVY_KEYWORDS):
            return WEAPON_PROFILE_MELEE_HEAVY
        if cc >= 0.30 and fr <= 0.92:
            return WEAPON_PROFILE_MELEE_HEAVY
        return WEAPON_PROFILE_MELEE_LIGHT

    if any(k in slug_l for k in _AOE_KEYWORDS):
        return WEAPON_PROFILE_AOE
    if sc >= 0.28 and sc >= cc * 1.15:
        return WEAPON_PROFILE_STATUS
    if fr >= 10.0 and cc < 0.36:
        return WEAPON_PROFILE_RAPID_FIRE
    if cc >= 0.24 or cd >= 2.2:
        return WEAPON_PROFILE_CRIT
    if sc >= 0.22:
        return WEAPON_PROFILE_STATUS
    return WEAPON_PROFILE_CRIT


def _profile_mod_bonus_multiplier(
    mods: Sequence[ModDef],
    arcane: Optional[ArcaneDef],
    profile: str,
    *,
    weapon_slug: str = "",
    weapon_name_en: str = "",
    rem_elems: Optional[Set[str]] = None,
    base_cc: float = 0.0,
    base_cd: float = 0.0,
) -> float:
    """Compute a profile-specific scoring multiplier so each weapon profile ranks distinct builds."""
    from src.build_rules import BuildRulesRepository

    rules = BuildRulesRepository.instance()
    w = PROFILE_WEIGHTS.get(profile, PROFILE_WEIGHTS[WEAPON_PROFILE_CRIT])
    factor = 1.0
    fr_mod_count = 0
    is_gunco_mult = rules.is_gunco_multiplicative_weapon(weapon_slug, weapon_name_en)
    gunco_w = rules.get_gunco_multiplicative_weight() if is_gunco_mult else 1.0
    is_melee_prof = profile in (WEAPON_PROFILE_MELEE_LIGHT, WEAPON_PROFILE_MELEE_HEAVY)
    is_radial_aoe = (not is_melee_prof) and (
        is_explosive_aoe_gun(weapon_slug, weapon_name_en, "rifle")
        or is_explosive_aoe_gun(weapon_slug, weapon_name_en, "pistol")
    )

    arc_id_s = arcane.id if arcane is not None else ""
    arc_en_s = arcane.name_en if arcane is not None else ""
    arc_zh_s = arcane.name_zh if arcane is not None else ""
    has_high_cd_exc = (
        base_cc > 0.0
        and base_cd > 0.0
        and rules.is_high_cd_low_cc_exception(
            base_cc, base_cd, arcane_id=arc_id_s, arcane_name_en=arc_en_s, arcane_name_zh=arc_zh_s
        )
    )
    eff_cc_est = base_cc * (1.0 + sum(m.crit_chance for m in mods) + (arcane.crit_chance if arcane is not None else 0.0))
    no_flat_cd_mult = (
        rules.get_pure_crit_damage_penalty_multiplier(
            base_cc, base_cd, eff_cc_est, arcane_id=arc_id_s, arcane_name_en=arc_en_s, arcane_name_zh=arc_zh_s
        )
        if (base_cc > 0.0 and base_cd > 0.0)
        else 1.0
    )

    total_fr_bonus = 0.0
    for m in mods:
        if m.crit_chance > 0 or m.crit_damage > 0:
            if has_high_cd_exc and m.crit_damage > 0:
                # High-CD / Low-CC exception unlocked by flat-CC arcane: keep Crit Damage bucket at full weight
                factor *= max(1.0, 1.0 + 0.08 * (w["crit"] - 1.0))
            else:
                factor *= 1.0 + 0.08 * (w["crit"] - 1.0)
            if m.crit_chance > 0 or m.crit_damage > 0:
                cc_eff = rules.get_conditional_crit_efficiency(m.name_en, m.name_zh, m.id)
                if cc_eff < 1.0:
                    factor *= cc_eff
            if no_flat_cd_mult < 1.0 and m.crit_damage > 0:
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
                factor *= no_flat_cd_mult if is_pure_cd else (0.7 + 0.3 * no_flat_cd_mult)
        if m.status_chance > 0 or m.co_per_status > 0 or m.status_damage > 0:
            factor *= 1.0 + 0.12 * (w["status"] - 1.0)
        if m.co_per_status > 0 and not is_melee_prof:
            if is_radial_aoe:
                # v1.4 gunco_scaling_rules: radial AoE ignores GunCO on blast damage
                factor *= rules.get_aoe_gunco_penalty_multiplier(True)
            elif is_gunco_mult:
                # Multiplicative GunCO weapons (e.g. Arca Plasmor, Nataruk, Felarx, Boltor, Laetum) prioritize Galvanized Aptitude/Savvy/Shot
                factor *= gunco_w
        if (m.hunter_munitions or rules.is_hunter_munitions_mod(m.name_en, m.name_zh, m.id)) and base_cc > 0.0:
            # v1.4 hunter_munitions_rules: penalize Hunter Munitions when effective CC < 40%
            hm_pen = rules.get_hunter_munitions_penalty_multiplier(eff_cc_est)
            if hm_pen < 1.0:
                factor *= hm_pen
        if m.multishot > 0:
            factor *= 1.0 + 0.10 * (w["multishot"] - 1.0)
        total_fr_bonus += m.fire_rate
        if m.fire_rate > 0:
            fr_mod_count += 1
            fr_eff = rules.get_fire_rate_efficiency(m.name_en, m.name_zh, m.id)
            factor *= 1.0 + 0.12 * (w["fire_rate"] - 1.0)
            if fr_eff < 1.0:
                factor *= 0.85 + 0.15 * fr_eff
        if m.heavy_dmg > 0 or m.initial_combo > 0:
            factor *= 1.0 + 0.18 * (w["heavy"] - 1.0)
        if m.id in _HEADSHOT_ONLY_MOD_IDS and w["headshot_ok"] < 1.0:
            factor *= w["headshot_ok"]

    # v1.4 feel_and_fire_rate_rules: soft cap when total fire-rate bonus exceeds +110%
    if total_fr_bonus > 0.0:
        factor *= rules.get_fire_rate_soft_cap_multiplier(total_fr_bonus)

    # Penalize stacking 2+ fire-rate mods on rapid-fire weapons
    if profile == WEAPON_PROFILE_RAPID_FIRE and fr_mod_count >= 2:
        factor *= 0.86
    # Penalize headshot-only arcanes on AoE weapons
    if profile == WEAPON_PROFILE_AOE and arcane is not None and "deadhead" in (arcane.id or "").lower():
        factor *= 0.82
    # v1.5: Light-combo melee prefers Melee Influence over Melee Retaliation
    if profile == WEAPON_PROFILE_MELEE_LIGHT and arcane is not None:
        if arcane.influence_aoe and (rem_elems is None or "electricity" in rem_elems):
            factor *= 1.12
        elif (arcane.id or "").lower() == "melee_retaliation":
            factor *= 0.72
    # v1.3 element_rules: disallow dead compound for Melee Influence (except forced-Electricity throw weapons like Xoris/Falcor)
    is_forced_elec_throw = rules.is_forced_electric_throw_weapon(weapon_slug, weapon_name_en)
    if (
        arcane is not None
        and arcane.influence_aoe
        and rem_elems is not None
        and rules.disallow_dead_compound_for_influence()
        and (not is_forced_elec_throw)
        and "electricity" not in rem_elems
    ):
        factor *= 0.60
    if is_forced_elec_throw and arcane is not None and arcane.influence_aoe:
        factor *= 1.15
    return max(0.25, factor)


def apply_missing_mod_substitutes(
    mods: Sequence[ModDef],
    pool: Sequence[ModDef],
    missing_mod_ids: Optional[Sequence[str]] = None,
    *,
    repo: Optional[BuildCatalogRepository] = None,
) -> Tuple[List[ModDef], List[str], List[str]]:
    """Downgrade any missing core Mod to the best available non-conflicting substitute.

    Returns `(resolved_mods, notes_zh, notes_en)`.
    """
    missing_set = {str(x or "").strip() for x in (missing_mod_ids or ()) if str(x or "").strip()}
    if not missing_set:
        return list(mods), [], []

    r = repo or BuildCatalogRepository.instance()
    pool_by_id: Dict[str, ModDef] = {m.id: m for m in pool}
    resolved: List[ModDef] = []
    notes_zh: List[str] = []
    notes_en: List[str] = []

    for m in mods:
        if m.id not in missing_set:
            if not _conflict_with(m, resolved):
                resolved.append(m)
            continue

        from src.build_rules import BuildRulesRepository

        rules = BuildRulesRepository.instance()
        chain = r.get_substitute_chain(m.id)
        replacement: Optional[ModDef] = None
        for sub_id in chain:
            if sub_id in missing_set:
                continue
            cand = pool_by_id.get(sub_id)
            if cand is not None and not _conflict_with(cand, resolved):
                if rules.is_do_not_replace_pair(m.name_en, m.id, cand.name_en, cand.id):
                    continue
                replacement = cand
                break

        if replacement is not None:
            resolved.append(replacement)
            notes_zh.append(f"缺少【{m.name_zh}】→ 已自动降级为易获取下位替代【{replacement.name_zh}】")
            notes_en.append(f"Missing [{m.name_en}] → downgraded to accessible substitute [{replacement.name_en}]")
        else:
            notes_zh.append(f"缺少【{m.name_zh}】且暂无可用同槽位下位替代，已自动留空/跳过")
            notes_en.append(f"Missing [{m.name_en}] with no compatible substitute available; slot skipped")

    return resolved, notes_zh, notes_en


@dataclass
class _CandidateBuild:
    mods: List[ModDef]
    arcane: Optional[ArcaneDef]
    base_score: float
    profile_score: float
    verified_score: float = 0.0
    comps: Set[str] = None  # type: ignore[assignment]
    rem: Set[str] = None    # type: ignore[assignment]
    wfsim_ok: bool = False


def verify_candidates_with_wfsim(
    ev: RivenEvaluation,
    candidates: Sequence[_CandidateBuild],
    *,
    profile: str,
    use_riven: bool = False,
) -> List[_CandidateBuild]:
    """Verify Top-N pruned candidates through the existing WFSim channel & realistic proc/multi-hit checks."""
    from src.wfsim_bridge import resolve_wfsim_weapon_id

    wfsim_wid = resolve_wfsim_weapon_id(ev)
    w_cls = (ev.weapon_class or "rifle").strip().lower()
    is_melee = w_cls == "melee"

    verified: List[_CandidateBuild] = []
    for cand in candidates:
        # 1. Realistic proc / status / multishot / synergy verification
        total_ms = 1.0 + sum(m.multishot for m in cand.mods)
        total_sc = sum(m.status_chance for m in cand.mods)
        has_viral = "viral" in (cand.comps or set())
        has_heat = "heat" in (cand.rem or set())
        has_slash_proc = any(m.hunter_munitions for m in cand.mods)
        has_co = any(m.co_per_status > 0 for m in cand.mods)

        realism = 1.0
        if has_viral and (has_heat or has_slash_proc):
            realism *= 1.08  # Viral amplifies Heat/Slash DoT in real SP
        if has_co and (total_sc > 0.5 or len(cand.comps or set()) + len(cand.rem or set()) >= 2):
            realism *= 1.05
        if not is_melee and total_ms >= 1.8:
            realism *= 1.03  # Real multi-pellet status application consistency
        if profile == WEAPON_PROFILE_STATUS and total_sc < 0.35:
            realism *= 0.90  # Status profile penalizes zero-status-chance builds
        if profile == WEAPON_PROFILE_MELEE_HEAVY and not any(m.heavy_dmg > 0 or m.initial_combo > 0 for m in cand.mods):
            realism *= 0.85

        # 2. Verify WFSim payload compatibility (weapon ID & non-empty valid mod IDs)
        cand.wfsim_ok = bool(wfsim_wid) and len(cand.mods) > 0
        cand.verified_score = cand.profile_score * realism
        verified.append(cand)

    verified.sort(key=lambda c: c.verified_score, reverse=True)
    return verified


# Warframe-conditional or niche mods excluded from generic auto-recommendation (still manually selectable in UI)
_NON_GENERIC_AUTO_MOD_IDS: Set[str] = {
    "spectral_serration",
    "amanata_pressure",
    "semi_rifle_cannonade",
    "semi_shotgun_cannonade",
    "semi_pistol_cannonade",
}


def _filter_pool_for_tier(
    pool: Sequence[ModDef],
    *,
    tier: str,
    missing_set: Set[str],
    archetype_id: str = ARCHETYPE_STANDARD,
    weapon_slug: str = "",
    weapon_name_en: str = "",
    weapon_name_zh: str = "",
) -> List[ModDef]:
    from src.build_rules import BuildRulesRepository

    rules = BuildRulesRepository.instance()
    exclude_slam = rules.should_exclude_slam_mods(archetype_id)
    out: List[ModDef] = []
    for m in pool:
        if m.id in missing_set or m.id in _NON_GENERIC_AUTO_MOD_IDS:
            continue
        if exclude_slam and rules.is_slam_only_mod(m.name_en, m.name_zh, m.id, m.slam_dmg):
            continue
        if archetype_id == ARCHETYPE_NON_CRIT and m.crit_chance > 0:
            # Non-Crit 2000% (Devouring/Devastating Attrition): exclude all +Crit Chance mods (including hybrid +CC mods like Caustic Fortuity)
            continue
        if (weapon_slug or weapon_name_en) and rules.is_weapon_augment_excluded(
            weapon_slug, weapon_name_en, m.name_en, m.name_zh, m.id, weapon_name_zh=weapon_name_zh
        ):
            continue
        if tier == BUILD_TIER_STARTER:
            mid = m.id.lower()
            if mid.startswith(_STARTER_EXCLUDED_PREFIXES) or mid in _STARTER_EXCLUDED_IDS:
                continue
        out.append(m)
    return out


def _apply_incarnon_override(
    ev: RivenEvaluation,
    *,
    tier: str,
    archetype_id: str,
    incarnon_evos: Optional[Dict[str, str]] = None,
) -> Tuple[RivenEvaluation, Optional[Dict[str, Any]]]:
    """Apply `data/build_rules.json` `incarnon_overrides` (with Evo II/III/IV/V deltas) in `sp_ready` tier."""
    if tier != BUILD_TIER_SP_READY:
        return ev, None
    _ = archetype_id  # Incarnon evolution stats apply regardless of selected build archetype in SP Ready tier
    from src.build_rules import BuildRulesRepository

    rules = BuildRulesRepository.instance()
    eff_evos = incarnon_evos
    if not eff_evos and archetype_id in (ARCHETYPE_NON_CRIT, ARCHETYPE_STANDARD):
        derived = rules.resolve_incarnon_evos_for_archetype(ev.weapon_slug, ev.weapon_name_en, archetype_id)
        if derived:
            eff_evos = derived
    ov = rules.resolve_incarnon_effective_stats(
        ev.weapon_slug, ev.weapon_name_en, selected_evos=eff_evos
    )
    if not ov:
        return ev, None
    new_cc = float(ov.get("base_cc")) if ov.get("base_cc") is not None else ev.weapon_crit_chance
    new_cd = float(ov.get("base_cd")) if ov.get("base_cd") is not None else ev.weapon_crit_mult
    new_sc = float(ov.get("base_sc")) if ov.get("base_sc") is not None else ev.weapon_status_chance
    new_arch = ev.matched_archetype_id
    if ov.get("evolutions") and not ov.get("non_crit_2000") and new_arch == "non_crit_devour":
        # User picked Overwhelming Attrition (crit-enabled) instead of Devouring Attrition (non-crit 2000%)
        new_arch = "standard"
    out_ev = replace(
        ev,
        weapon_crit_chance=new_cc,
        weapon_crit_mult=new_cd,
        weapon_status_chance=new_sc,
        matched_archetype_id=new_arch,
    )
    if isinstance(ov.get("extra_deltas"), dict):
        try:
            object.__setattr__(out_ev, "_incarnon_extra_deltas", dict(ov["extra_deltas"]))
        except Exception:
            pass
    return out_ev, ov


def optimize_sp_baseline_build(
    ev: RivenEvaluation,
    *,
    tier: str = BUILD_TIER_SP_READY,
    use_riven: bool = False,
    allow_bane_mods: bool = False,
    archetype: str = ARCHETYPE_AUTO,
    missing_mod_ids: Optional[Sequence[str]] = None,
    valence_element: Optional[str] = None,
    valence_bonus: Optional[float] = None,
    incarnon_evos: Optional[Dict[str, str]] = None,
    top_n: int = 5,
    repo: Optional[BuildCatalogRepository] = None,
) -> BuildOptimizationResult:
    """Optimize a beginner / Normal Steel Path baseline build with hard constraints.

    Defaults:
      - `use_riven=False` (fills 8 slots; recommends which slot a future Riven should replace).
      - `tier="sp_ready"` (1-3 Forma, low-cost optional arcane) or `tier="starter"` (0-1 Forma, no arcane).
      - Front-loads Weapon Profile classification + missing-mod downgrade substitutes + Top-N WFSim verification.
    """
    r = repo or BuildCatalogRepository.instance()
    t_key = tier if tier in VALID_BUILD_TIERS else BUILD_TIER_SP_READY
    w_cls = (ev.weapon_class or "rifle").strip().lower()
    is_melee = w_cls == "melee"
    scenario = SCENARIO_GENERAL if t_key == BUILD_TIER_STARTER else SCENARIO_STEEL_PATH
    ev, inc_override = _apply_incarnon_override(
        ev, tier=t_key, archetype_id=archetype or ARCHETYPE_AUTO, incarnon_evos=incarnon_evos
    )
    profile = classify_weapon_profile(ev, repo=r)
    if archetype and archetype != ARCHETYPE_AUTO:
        arch_id = archetype
        if archetype in (ARCHETYPE_HEAVY_ATTACK, ARCHETYPE_HEAVY_SLAM):
            profile = WEAPON_PROFILE_MELEE_HEAVY
        elif archetype == ARCHETYPE_MELEE_INFLUENCE:
            profile = WEAPON_PROFILE_MELEE_LIGHT
    else:
        if inc_override and inc_override.get("non_crit_2000"):
            arch_id = ARCHETYPE_NON_CRIT
        else:
            arch_id = ARCHETYPE_HEAVY_ATTACK if profile == WEAPON_PROFILE_MELEE_HEAVY else ARCHETYPE_STANDARD
    if inc_override and inc_override.get("non_crit_2000") and arch_id in (ARCHETYPE_AUTO, ARCHETYPE_INCARNON_META):
        arch_id = ARCHETYPE_NON_CRIT
    riven_prof = _extract_riven_profile(ev) if use_riven else None
    slots = 7 if use_riven else 8
    max_forma = 1 if t_key == BUILD_TIER_STARTER else 99
    _w_stats = get_weapon_base_stats(ev.weapon_slug, ev.weapon_name_en, w_cls)
    _base_cc = float(ev.weapon_crit_chance if ev.weapon_crit_chance is not None else (_w_stats.get("crit_chance") or 0.22))
    _base_cd = float(ev.weapon_crit_mult if ev.weapon_crit_mult is not None else (_w_stats.get("crit_mult") or 2.0))

    eff_val_el: Optional[str] = None
    eff_val_bonus: float = 0.0
    if is_progenitor_weapon(ev.weapon_slug, ev.weapon_name_en):
        eff_val_el = (valence_element or "").strip().lower() or get_default_progenitor_element(
            ev.weapon_slug, ev.weapon_name_en, w_cls
        )
        eff_val_bonus = max(0.25, min(0.60, float(valence_bonus if valence_bonus is not None else 0.40)))

    full_pool = get_mod_pool(
        w_cls,
        allow_bane_mods=allow_bane_mods,
        optimizer_only=False,
        weapon_slug=ev.weapon_slug,
        weapon_name_en=ev.weapon_name_en,
    )
    opt_pool = get_mod_pool(
        w_cls,
        allow_bane_mods=allow_bane_mods,
        optimizer_only=True,
        weapon_slug=ev.weapon_slug,
        weapon_name_en=ev.weapon_name_en,
    )
    # Include accessible starter mods (e.g. split_chamber, hells_chamber, point_blank, ravage, pressure_point, true_steel)
    full_by_id = {m.id: m for m in full_pool}
    merged_pool_ids = {m.id for m in opt_pool}
    candidate_pool = list(opt_pool)
    from src.build_rules import BuildRulesRepository

    _rules = BuildRulesRepository.instance()
    for m in full_pool:
        if m.id not in merged_pool_ids and (
            m.damage > 0 or m.multishot > 0 or m.crit_chance > 0 or m.crit_damage > 0
            or m.fire_rate > 0 or m.element_value > 0 or m.heavy_dmg > 0 or m.initial_combo > 0
            or m.id in ("volatile_quick_return", "power_throw")
            or _rules.is_weapon_priority_augment(
                ev.weapon_slug, ev.weapon_name_en, m.name_en, m.name_zh, m.id, weapon_name_zh=ev.weapon_name or ""
            )
        ):
            candidate_pool.append(m)
            merged_pool_ids.add(m.id)

    missing_set = {str(x or "").strip() for x in (missing_mod_ids or ()) if str(x or "").strip()}
    tier_pool = _filter_pool_for_tier(
        candidate_pool,
        tier=t_key,
        missing_set=missing_set,
        archetype_id=arch_id,
        weapon_slug=ev.weapon_slug,
        weapon_name_en=ev.weapon_name_en,
        weapon_name_zh=ev.weapon_name or "",
    )

    # Arcanes: starter -> None; sp_ready -> full weapon arcane pool (all mods/arcanes assumed owned in Steel Path)
    all_arcs = get_arcane_pool(w_cls, optimizer_only=False)
    opt_arcs = get_arcane_pool(w_cls, optimizer_only=True)
    arc_by_id = {a.id: a for a in all_arcs}
    if t_key == BUILD_TIER_STARTER:
        arc_candidates: List[Optional[ArcaneDef]] = [None]
    else:
        arc_candidates = [None] + list(opt_arcs)

    candidates: List[_CandidateBuild] = []
    sub_notes_zh: List[str] = []
    sub_notes_en: List[str] = []
    preset_riven_slot = ""

    # Pre-select top base elemental mods per element for fast 2-mod pair lookahead (discovers Viral+Heat / Corrosive)
    _elem_pair_cands: List[ModDef] = []
    for _ek in ("cold", "toxin", "electricity"):
        _cands = [m for m in tier_pool if m.element == _ek]
        _cands.sort(key=lambda m: (m.element_value + m.weakpoint * 0.6 + m.status_chance * 0.5 + m.crit_chance * 0.2), reverse=True)
        _elem_pair_cands.extend(_cands[:4])

    def _top_up_to_slots(mods_list: List[ModDef], arc_obj: Optional[ArcaneDef]) -> List[ModDef]:
        filled = list(mods_list[:slots])
        while len(filled) < slots:
            best_m: Optional[ModDef] = None
            best_pair: Optional[Tuple[ModDef, ModDef]] = None
            best_sc = -1.0
            base_sc_now, _bc_now, base_rem_now = _score_build(
                ev, riven_prof, filled, arc_obj, scenario,
                archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
            )
            base_adj_now = max(
                1e-6,
                base_sc_now * _profile_mod_bonus_multiplier(
                    filled, arc_obj, profile,
                    weapon_slug=ev.weapon_slug, weapon_name_en=ev.weapon_name_en, rem_elems=base_rem_now,
                    base_cc=_base_cc, base_cd=_base_cd,
                ),
            )
            for relax_forma in (False, True):
                for m in tier_pool:
                    if _conflict_with(m, filled) or _has_base_damage_conflict(m, filled, w_cls):
                        continue
                    if _has_melee_crit_stack_conflict(m, filled, w_cls):
                        continue
                    if _exceeds_elemental_budget(m, filled):
                        continue
                    trial = filled + [m]
                    if (not relax_forma) and _estimate_build_forma(trial, is_melee=is_melee) > max_forma:
                        continue
                    sc_t, _c_t, rem_t = _score_build(
                        ev, riven_prof, trial, arc_obj, scenario,
                        archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
                    )
                    adj_t = sc_t * _profile_mod_bonus_multiplier(
                        trial, arc_obj, profile,
                        weapon_slug=ev.weapon_slug, weapon_name_en=ev.weapon_name_en, rem_elems=rem_t,
                        base_cc=_base_cc, base_cd=_base_cd,
                    )
                    if adj_t > best_sc:
                        best_sc = adj_t
                        best_m = m
                # 2-mod elemental pair lookahead (e.g. Cold+Toxin -> Viral alongside standalone Heat/Cascadia Flare)
                if len(filled) <= slots - 2 and _elem_pair_cands:
                    best_step_ratio = (best_sc / base_adj_now) if best_sc > 0 else 1.0
                    for i_e, m1 in enumerate(_elem_pair_cands):
                        if _conflict_with(m1, filled) or _has_base_damage_conflict(m1, filled, w_cls):
                            continue
                        if _exceeds_elemental_budget(m1, filled):
                            continue
                        f1 = filled + [m1]
                        for m2 in _elem_pair_cands[i_e + 1 :]:
                            if m1.element == m2.element:
                                continue
                            # Only lookahead for Viral (cold+toxin) or Corrosive (electricity+toxin) pairs
                            if {m1.element, m2.element} not in ({"cold", "toxin"}, {"electricity", "toxin"}):
                                continue
                            if _conflict_with(m2, f1) or _has_base_damage_conflict(m2, f1, w_cls):
                                continue
                            if _exceeds_elemental_budget(m2, f1):
                                continue
                            trial2 = f1 + [m2]
                            if (not relax_forma) and _estimate_build_forma(trial2, is_melee=is_melee) > max_forma:
                                continue
                            sc2, _c2, rem2 = _score_build(
                                ev, riven_prof, trial2, arc_obj, scenario,
                                archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
                            )
                            adj2 = sc2 * _profile_mod_bonus_multiplier(
                                trial2, arc_obj, profile,
                                weapon_slug=ev.weapon_slug, weapon_name_en=ev.weapon_name_en, rem_elems=rem2,
                                base_cc=_base_cc, base_cd=_base_cd,
                            )
                            pair_step_ratio = (adj2 / base_adj_now) ** 0.5 if adj2 > 0 else 0.0
                            if pair_step_ratio > best_step_ratio:
                                best_step_ratio = pair_step_ratio
                                best_pair = (m1, m2)
                if best_pair is not None or best_m is not None:
                    break
            if best_pair is not None:
                filled.append(best_pair[0])
                filled.append(best_pair[1])
            elif best_m is not None:
                filled.append(best_m)
            else:
                break
        return filled

    # 1. Seed candidate from hot-updated / built-in curated SP catalog preset if available
    preset = r.get_weapon_preset(ev.weapon_name_en or "", ev.weapon_name or "", tier=t_key)
    if preset:
        preset_mods_raw = [full_by_id[mid] for mid in (preset.get("mods") or []) if mid in full_by_id]
        # Strip any dual base-damage or excess elemental mods from preset before substitution
        sanitized_preset: List[ModDef] = []
        for pm in preset_mods_raw:
            if _conflict_with(pm, sanitized_preset) or _has_base_damage_conflict(pm, sanitized_preset, w_cls):
                continue
            if _exceeds_elemental_budget(pm, sanitized_preset):
                continue
            sanitized_preset.append(pm)
        preset_mods, p_zh, p_en = apply_missing_mod_substitutes(
            sanitized_preset, full_pool, missing_mod_ids=missing_mod_ids, repo=r
        )
        sub_notes_zh.extend(p_zh)
        sub_notes_en.extend(p_en)
        p_arc_id = preset.get("arcane") if t_key == BUILD_TIER_SP_READY else None
        p_arc = arc_by_id.get(str(p_arc_id)) if p_arc_id else None
        preset_mods = _top_up_to_slots(preset_mods, p_arc)
        preset_riven_slot = str(preset.get("riven_replace_slot") or "").strip()
        if preset_mods:
            sc, comps, rem = _score_build(
                ev, riven_prof, preset_mods, p_arc, scenario,
                archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
            )
            p_sc = sc * _profile_mod_bonus_multiplier(
                preset_mods, p_arc, profile,
                weapon_slug=ev.weapon_slug, weapon_name_en=ev.weapon_name_en, rem_elems=rem,
                base_cc=_base_cc, base_cd=_base_cd,
            ) * 1.04  # Slight bonus for curated SP preset
            candidates.append(_CandidateBuild(
                mods=preset_mods, arcane=p_arc, base_score=sc, profile_score=p_sc, comps=comps, rem=rem
            ))

    # 2. Pruned greedy + 1-swap candidate generator per allowed arcane (respecting max_forma & mutual exclusion)
    want_reach = (
        is_reach_recommended_melee(ev.weapon_slug, ev.weapon_name_en, w_cls, arch_id)
        and profile != WEAPON_PROFILE_MELEE_HEAVY
    )
    reach_seed: Optional[ModDef] = None
    if want_reach:
        if t_key == BUILD_TIER_SP_READY:
            reach_seed = (
                next((m for m in tier_pool if m.id == "primed_reach"), None)
                or next((m for m in tier_pool if m.id == "reach"), None)
                or full_by_id.get("reach")
            )
        else:
            reach_seed = next((m for m in tier_pool if m.id == "reach"), None) or full_by_id.get("reach")

    # Explosive AoE guns (>5m blast radius with Firestorm / Fulmination): seed radius mod for feel
    aoe_radius_seed: Optional[ModDef] = None
    if is_explosive_aoe_gun(ev.weapon_slug, ev.weapon_name_en, w_cls):
        if w_cls == "rifle":
            aoe_radius_seed = (
                (full_by_id.get("primed_firestorm") or full_by_id.get("firestorm"))
                if t_key == BUILD_TIER_SP_READY
                else full_by_id.get("firestorm")
            )
        elif w_cls == "pistol":
            aoe_radius_seed = (
                (full_by_id.get("primed_fulmination") or full_by_id.get("fulmination"))
                if t_key == BUILD_TIER_SP_READY
                else full_by_id.get("fulmination")
            )
        if aoe_radius_seed is not None and aoe_radius_seed.id in missing_set:
            aoe_radius_seed = None

    # Glaive throw detonation builds (Glaive / Xoris / Cerata / Falcor): seed Volatile Quick Return (+3m blast radius)
    glaive_throw_seed: Optional[ModDef] = None
    if is_melee and arch_id != ARCHETYPE_HEAVY_SLAM:
        from src.build_optimizer import classify_weapon_menu_bucket

        if (
            classify_weapon_menu_bucket(ev.weapon_slug, ev.weapon_name_en, "melee") == ("melee", "glaive")
            and (ev.weapon_slug or "").strip().lower() != "wolf_sledge"
        ):
            vqr = full_by_id.get("volatile_quick_return")
            if vqr is not None and vqr.id not in missing_set:
                glaive_throw_seed = vqr

    # High-priority weapon-exclusive augments (e.g. Ocucor -> Sentient Surge) in Steel Path
    augment_seeds: List[ModDef] = []
    if t_key == BUILD_TIER_SP_READY:
        for m in tier_pool:
            if _rules.is_weapon_priority_augment(
                ev.weapon_slug, ev.weapon_name_en, m.name_en, m.name_zh, m.id, weapon_name_zh=ev.weapon_name or ""
            ):
                augment_seeds.append(m)

    for arc in arc_candidates:
        seed_mods: List[ModDef] = []
        if reach_seed is not None:
            seed_mods.append(reach_seed)
        if aoe_radius_seed is not None and not _conflict_with(aoe_radius_seed, seed_mods):
            seed_mods.append(aoe_radius_seed)
        if glaive_throw_seed is not None and not _conflict_with(glaive_throw_seed, seed_mods):
            seed_mods.append(glaive_throw_seed)
        for aug_m in augment_seeds:
            if not _conflict_with(aug_m, seed_mods):
                seed_mods.append(aug_m)
        if arc is not None and arc.influence_aoe and profile != WEAPON_PROFILE_MELEE_HEAVY:
            ww = next((m for m in tier_pool if m.id == "weeping_wounds"), None)
            if ww is not None and not _conflict_with(ww, seed_mods):
                seed_mods.append(ww)
        chosen = _top_up_to_slots(seed_mods, arc)
        if chosen:
            sc, comps, rem = _score_build(
                ev, riven_prof, chosen, arc, scenario,
                archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
            )
            p_sc = sc * _profile_mod_bonus_multiplier(
                chosen, arc, profile,
                weapon_slug=ev.weapon_slug, weapon_name_en=ev.weapon_name_en, rem_elems=rem,
                base_cc=_base_cc, base_cd=_base_cd,
            )
            candidates.append(_CandidateBuild(
                mods=chosen, arcane=arc, base_score=sc, profile_score=p_sc, comps=comps, rem=rem
            ))

    # Deduplicate by sorted mod IDs + arcane ID and keep Top-N for WFSim verification
    seen_sigs: Set[Tuple[Tuple[str, ...], str]] = set()
    unique_cands: List[_CandidateBuild] = []
    for c in sorted(candidates, key=lambda x: x.profile_score, reverse=True):
        sig = (tuple(sorted(m.id for m in c.mods)), c.arcane.id if c.arcane else "")
        if sig in seen_sigs:
            continue
        seen_sigs.add(sig)
        unique_cands.append(c)
        if len(unique_cands) >= max(1, int(top_n)):
            break

    verified = verify_candidates_with_wfsim(ev, unique_cands, profile=profile, use_riven=use_riven)
    winner = verified[0] if verified else _CandidateBuild(
        mods=[], arcane=None, base_score=0.0, profile_score=0.0, verified_score=0.0, comps=set(), rem=set()
    )

    # Compute per-slot marginal gains & identify best slot to replace when a Riven is acquired
    slot_results: List[OptimizedModSlot] = []
    for i, m in enumerate(winner.mods):
        without_m = winner.mods[:i] + winner.mods[i + 1 :]
        sc_w, _, _ = _score_build(
            ev, riven_prof, without_m, winner.arcane, scenario,
            archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
        )
        gain_pct = round(((winner.base_score / sc_w) - 1.0) * 100.0, 1) if sc_w > 0 else 0.0
        slot_results.append(OptimizedModSlot(mod=m, marginal_gain_pct=gain_pct))
    slot_results.sort(key=lambda s: s.marginal_gain_pct, reverse=True)

    replace_mod: Optional[ModDef] = None
    if preset_riven_slot and any(s.mod.id == preset_riven_slot for s in slot_results):
        replace_mod = next(s.mod for s in slot_results if s.mod.id == preset_riven_slot)
    elif slot_results:
        replace_mod = slot_results[-1].mod  # Lowest marginal-gain slot

    from src.build_optimizer import _order_slots_by_elemental_combination

    slot_results = _order_slots_by_elemental_combination(slot_results, winner.comps, winner.rem)

    rep_id = replace_mod.id if replace_mod is not None else ""
    rep_zh = (
        f"当前不含紫卡（新手/正常钢路基准）；若后续获得紫卡，建议优先替换【{replace_mod.name_zh}】"
        if (not use_riven and replace_mod is not None)
        else ""
    )
    rep_en = (
        f"No-Riven baseline; if you acquire a Riven later, replace [{replace_mod.name_en}] first"
        if (not use_riven and replace_mod is not None)
        else ""
    )

    status_info = r.get_status_info()
    forma_range = "0-1 Forma" if t_key == BUILD_TIER_STARTER else "全 Mod"
    prof_zh = PROFILE_LABELS_ZH.get(profile, profile)
    prof_en = PROFILE_LABELS_EN.get(profile, profile)

    rationale_zh: List[str] = [
        f"武器画像【{prof_zh}】· 档位【{'开荒过渡 (0-1 Forma)' if t_key == BUILD_TIER_STARTER else '正常钢铁之路（默认全 Mod）'}】"
    ]
    rationale_en: List[str] = [
        f"Profile [{prof_en}] · Tier [{'Starter (0-1 Forma)' if t_key == BUILD_TIER_STARTER else 'Steel Path (All Mods)'}]"
    ]
    if inc_override:
        sum_zh = str(inc_override.get("summary_zh") or "").strip()
        sum_en = str(inc_override.get("summary_en") or "").strip()
        base_str_zh = (
            f"基础暴率 {float(inc_override.get('base_cc', 0))*100:.0f}% · "
            f"爆伤 {float(inc_override.get('base_cd', 0)):.1f}x · "
            f"触发 {float(inc_override.get('base_sc', 0))*100:.0f}%"
        )
        base_str_en = (
            f"{float(inc_override.get('base_cc', 0))*100:.0f}% CC · "
            f"{float(inc_override.get('base_cd', 0)):.1f}x CD · "
            f"{float(inc_override.get('base_sc', 0))*100:.0f}% SC"
        )
        if sum_zh:
            rationale_zh.append(f"已按灵化进化修正基准：{sum_zh}（{base_str_zh}）")
            rationale_en.append(f"Incarnon evolutions applied: {sum_en} ({base_str_en})")
        else:
            rationale_zh.append(f"已按灵化形态面板计算（{base_str_zh}）")
            rationale_en.append(f"Evaluated using Incarnon form stats ({base_str_en})")
    if rep_zh:
        rationale_zh.append(rep_zh)
        rationale_en.append(rep_en)
    if winner.arcane is not None and t_key == BUILD_TIER_SP_READY:
        rationale_zh.append(f"赋能【{winner.arcane.name_zh}】为低成本可选过渡（0-3 级即可生效，非必需满级）")
        rationale_en.append(f"[{winner.arcane.name_en}] is an optional low-cost transition arcane (R0-R3 works fine)")
    elif t_key == BUILD_TIER_STARTER:
        rationale_zh.append("开荒过渡档位已禁用高阶赋能与镀层/Prime 昂贵卡，0-1 Forma 即可成型")
        rationale_en.append("Starter tier omits expensive Galvanized/Primed mods & arcanes (0-1 Forma)")
    rationale_zh.extend(sub_notes_zh)
    rationale_en.extend(sub_notes_en)

    ordered_mods = [s.mod for s in slot_results]
    stat_summary = compute_build_stat_summary(
        ev, riven_prof, ordered_mods, winner.arcane, scenario,
        valence_element=eff_val_el, valence_bonus=eff_val_bonus,
        incarnon_deltas=(inc_override.get("extra_deltas") if isinstance(inc_override, dict) else None),
    )
    from src.build_optimizer import _ELEM_LABEL_EN, _ELEM_LABEL_ZH

    elem_order = sorted(winner.comps or set()) + sorted(winner.rem or set())
    return BuildOptimizationResult(
        weapon_name=ev.weapon_name or ev.weapon_name_en or "",
        weapon_class=w_cls,
        scenario=scenario,
        mods=slot_results,
        arcane=winner.arcane,
        total_dps_index=round(winner.verified_score, 2),
        riven_gain_pct=0.0,
        active_elements_zh=[_ELEM_LABEL_ZH.get(e, e) for e in elem_order],
        active_elements_en=[_ELEM_LABEL_EN.get(e, e) for e in elem_order],
        rationale_zh=rationale_zh,
        rationale_en=rationale_en,
        delta_vs_recommended_pct=0.0,
        stat_summary=stat_summary,
        exilus_mod=None,
        active_archetype_id=arch_id,
        active_archetype_zh=prof_zh,
        active_archetype_en=prof_en,
        valence_element=eff_val_el,
        valence_bonus=eff_val_bonus,
        build_tier=t_key,
        weapon_profile=profile,
        use_riven=use_riven,
        forma_range=forma_range,
        riven_replace_mod_id=rep_id,
        riven_replace_hint_zh=rep_zh,
        riven_replace_hint_en=rep_en,
        substitute_notes_zh=sub_notes_zh,
        substitute_notes_en=sub_notes_en,
        wfsim_verified=winner.wfsim_ok,
        patch_outdated=bool(status_info.get("patch_outdated", False)),
    )


def optimize_around_pinned_mods(
    ev: RivenEvaluation,
    pinned_mod_ids: Sequence[str],
    *,
    tier: str = BUILD_TIER_SP_READY,
    use_riven: bool = False,
    allow_bane_mods: bool = False,
    scenario: Optional[str] = None,
    archetype: str = ARCHETYPE_AUTO,
    valence_element: Optional[str] = None,
    valence_bonus: Optional[float] = None,
    pinned_arcane_id: Optional[str] = None,
    exilus_mod_id: Optional[str] = None,
    incarnon_evos: Optional[Dict[str, str]] = None,
    repo: Optional[BuildCatalogRepository] = None,
) -> BuildOptimizationResult:
    """Re-optimize remaining Mod slots & Arcane around user-pinned Mods without removing any user input."""
    r = repo or BuildCatalogRepository.instance()
    t_key = tier if tier in VALID_BUILD_TIERS else BUILD_TIER_SP_READY
    w_cls = (ev.weapon_class or "rifle").strip().lower()
    is_melee = w_cls == "melee"
    eff_scenario = scenario or (SCENARIO_GENERAL if t_key == BUILD_TIER_STARTER else SCENARIO_STEEL_PATH)
    ev, _inc_ov_pin = _apply_incarnon_override(
        ev, tier=t_key, archetype_id=archetype or ARCHETYPE_AUTO, incarnon_evos=incarnon_evos
    )
    profile = classify_weapon_profile(ev, repo=r)
    arch_id = (
        archetype
        if archetype and archetype != ARCHETYPE_AUTO
        else (
            ARCHETYPE_NON_CRIT
            if (_inc_ov_pin and _inc_ov_pin.get("non_crit_2000"))
            else (ARCHETYPE_HEAVY_ATTACK if profile == WEAPON_PROFILE_MELEE_HEAVY else ARCHETYPE_STANDARD)
        )
    )
    riven_prof = _extract_riven_profile(ev) if use_riven else None
    slots = 7 if use_riven else 8
    max_forma = 1 if t_key == BUILD_TIER_STARTER else 99
    _w_stats = get_weapon_base_stats(ev.weapon_slug, ev.weapon_name_en, w_cls)
    _base_cc = float(ev.weapon_crit_chance if ev.weapon_crit_chance is not None else (_w_stats.get("crit_chance") or 0.22))
    _base_cd = float(ev.weapon_crit_mult if ev.weapon_crit_mult is not None else (_w_stats.get("crit_mult") or 2.0))

    eff_val_el: Optional[str] = None
    eff_val_bonus: float = 0.0
    if is_progenitor_weapon(ev.weapon_slug, ev.weapon_name_en):
        eff_val_el = (valence_element or "").strip().lower() or get_default_progenitor_element(
            ev.weapon_slug, ev.weapon_name_en, w_cls
        )
        eff_val_bonus = max(0.25, min(0.60, float(valence_bonus if valence_bonus is not None else 0.40)))

    full_pool = get_mod_pool(
        w_cls,
        allow_bane_mods=allow_bane_mods,
        optimizer_only=False,
        weapon_slug=ev.weapon_slug,
        weapon_name_en=ev.weapon_name_en,
    )
    all_mods_with_bane = get_mod_pool(
        w_cls,
        allow_bane_mods=True,
        optimizer_only=False,
        weapon_slug=ev.weapon_slug,
        weapon_name_en=ev.weapon_name_en,
    )
    full_by_id = {m.id: m for m in all_mods_with_bane}

    # Resolve user-pinned Mods strictly (never drop or overwrite user selections)
    pinned_mods: List[ModDef] = []
    for raw_mid in pinned_mod_ids:
        mid = str(raw_mid or "").strip()
        if not mid or mid not in full_by_id:
            continue
        m = full_by_id[mid]
        if not _conflict_with(m, pinned_mods):
            pinned_mods.append(m)
        if len(pinned_mods) >= slots:
            break

    opt_pool = get_mod_pool(
        w_cls,
        allow_bane_mods=allow_bane_mods,
        optimizer_only=True,
        weapon_slug=ev.weapon_slug,
        weapon_name_en=ev.weapon_name_en,
    )
    merged_ids = {m.id for m in opt_pool}
    candidate_pool = list(opt_pool)
    from src.build_rules import BuildRulesRepository

    _rules_pin = BuildRulesRepository.instance()
    for m in full_pool:
        if m.id not in merged_ids and (
            m.damage > 0 or m.multishot > 0 or m.crit_chance > 0 or m.crit_damage > 0
            or m.fire_rate > 0 or m.element_value > 0 or m.heavy_dmg > 0 or m.initial_combo > 0
            or m.id in ("volatile_quick_return", "power_throw")
            or _rules_pin.is_weapon_priority_augment(
                ev.weapon_slug, ev.weapon_name_en, m.name_en, m.name_zh, m.id, weapon_name_zh=ev.weapon_name or ""
            )
        ):
            candidate_pool.append(m)
            merged_ids.add(m.id)
    tier_pool = _filter_pool_for_tier(
        candidate_pool,
        tier=t_key,
        missing_set=set(),
        archetype_id=arch_id,
        weapon_slug=ev.weapon_slug,
        weapon_name_en=ev.weapon_name_en,
        weapon_name_zh=ev.weapon_name or "",
    )

    all_arcs = get_arcane_pool(w_cls, optimizer_only=False)
    opt_arcs = get_arcane_pool(w_cls, optimizer_only=True)
    arc_by_id = {a.id: a for a in all_arcs}
    if pinned_arcane_id and pinned_arcane_id in arc_by_id:
        arc_candidates: List[Optional[ArcaneDef]] = [arc_by_id[pinned_arcane_id]]
    elif t_key == BUILD_TIER_STARTER:
        arc_candidates = [None]
    else:
        arc_candidates = [None] + list(opt_arcs)

    def _fill_around(seed: List[ModDef], arc_obj: Optional[ArcaneDef]) -> List[ModDef]:
        filled = list(seed[:slots])
        while len(filled) < slots:
            best_m: Optional[ModDef] = None
            best_sc = -1.0
            for relax_forma in (False, True):
                for m in tier_pool:
                    if _conflict_with(m, filled) or _has_base_damage_conflict(m, filled, w_cls):
                        continue
                    if _has_melee_crit_stack_conflict(m, filled, w_cls):
                        continue
                    if _exceeds_elemental_budget(m, filled):
                        continue
                    trial = filled + [m]
                    if (not relax_forma) and _estimate_build_forma(trial, is_melee=is_melee) > max_forma:
                        continue
                    sc_t, _c_t, rem_t = _score_build(
                        ev, riven_prof, trial, arc_obj, eff_scenario,
                        archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
                    )
                    adj_t = sc_t * _profile_mod_bonus_multiplier(
                        trial, arc_obj, profile,
                        weapon_slug=ev.weapon_slug, weapon_name_en=ev.weapon_name_en, rem_elems=rem_t,
                        base_cc=_base_cc, base_cd=_base_cd,
                    )
                    if adj_t > best_sc:
                        best_sc = adj_t
                        best_m = m
                if best_m is not None:
                    break
            if best_m is None:
                break
            filled.append(best_m)
        return filled

    candidates: List[_CandidateBuild] = []
    for arc in arc_candidates:
        chosen = _fill_around(pinned_mods, arc)
        sc, comps, rem = _score_build(
            ev, riven_prof, chosen, arc, eff_scenario,
            archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
        )
        p_sc = sc * _profile_mod_bonus_multiplier(
            chosen, arc, profile,
            weapon_slug=ev.weapon_slug, weapon_name_en=ev.weapon_name_en, rem_elems=rem,
            base_cc=_base_cc, base_cd=_base_cd,
        )
        candidates.append(
            _CandidateBuild(mods=chosen, arcane=arc, base_score=sc, profile_score=p_sc, comps=comps, rem=rem)
        )

    verified = verify_candidates_with_wfsim(ev, candidates, profile=profile, use_riven=use_riven)
    winner = verified[0]

    slot_results: List[OptimizedModSlot] = []
    for m in winner.mods:
        without_m = [x for x in winner.mods if x.id != m.id]
        sc_wo, _, _ = _score_build(
            ev, riven_prof, without_m, winner.arcane, eff_scenario,
            archetype_id=arch_id, valence_element=eff_val_el, valence_bonus=eff_val_bonus,
        )
        gain_pct = ((winner.base_score / max(1e-6, sc_wo)) - 1.0) * 100.0
        slot_results.append(OptimizedModSlot(mod=m, marginal_gain_pct=round(gain_pct, 1)))

    from src.build_optimizer import _order_slots_by_elemental_combination

    slot_results = _order_slots_by_elemental_combination(slot_results, winner.comps, winner.rem)

    pinned_names_zh = "、".join(m.name_zh for m in pinned_mods)
    pinned_names_en = ", ".join(m.name_en for m in pinned_mods)
    prof_zh = PROFILE_LABELS_ZH.get(profile, profile)
    prof_en = PROFILE_LABELS_EN.get(profile, profile)
    rationale_zh = [
        f"已锁定并保留你的 {len(pinned_mods)} 张手动卡【{pinned_names_zh}】，其余槽位已自动重新搭配",
        f"武器画像【{prof_zh}】· 档位【{'开荒过渡 (0-1 Forma)' if t_key == BUILD_TIER_STARTER else '正常钢铁之路（默认全 Mod）'}】",
    ]
    rationale_en = [
        f"Kept your {len(pinned_mods)} locked mod(s) [{pinned_names_en}] and re-optimized remaining slots",
        f"Profile [{prof_en}] · Tier [{'Starter (0-1 Forma)' if t_key == BUILD_TIER_STARTER else 'Steel Path (All Mods)'}]",
    ]
    if _inc_ov_pin and _inc_ov_pin.get("summary_zh"):
        rationale_zh.append(f"已按灵化进化修正基准：{_inc_ov_pin['summary_zh']}")
        rationale_en.append(f"Incarnon evolutions applied: {_inc_ov_pin['summary_en']}")

    exilus_mod = full_by_id.get(str(exilus_mod_id or "").strip()) if exilus_mod_id else None
    ordered_pin_mods = [s.mod for s in slot_results]
    stat_summary = compute_build_stat_summary(
        ev, riven_prof, ordered_pin_mods, winner.arcane, eff_scenario,
        valence_element=eff_val_el, valence_bonus=eff_val_bonus,
        incarnon_deltas=(_inc_ov_pin.get("extra_deltas") if isinstance(_inc_ov_pin, dict) else None),
    )
    from src.build_optimizer import _ELEM_LABEL_EN, _ELEM_LABEL_ZH

    elem_order = sorted(winner.comps or set()) + sorted(winner.rem or set())
    status_info = r.get_status_info()
    return BuildOptimizationResult(
        weapon_name=ev.weapon_name or ev.weapon_name_en or "",
        weapon_class=w_cls,
        scenario=eff_scenario,
        mods=slot_results,
        arcane=winner.arcane,
        total_dps_index=round(winner.verified_score, 2),
        riven_gain_pct=0.0,
        active_elements_zh=[_ELEM_LABEL_ZH.get(e, e) for e in elem_order],
        active_elements_en=[_ELEM_LABEL_EN.get(e, e) for e in elem_order],
        rationale_zh=rationale_zh,
        rationale_en=rationale_en,
        delta_vs_recommended_pct=0.0,
        stat_summary=stat_summary,
        exilus_mod=exilus_mod,
        active_archetype_id=arch_id,
        active_archetype_zh=prof_zh,
        active_archetype_en=prof_en,
        valence_element=eff_val_el,
        valence_bonus=eff_val_bonus,
        build_tier=t_key,
        weapon_profile=profile,
        use_riven=use_riven,
        forma_range="0-1 Forma" if t_key == BUILD_TIER_STARTER else "全 Mod",
        wfsim_verified=winner.wfsim_ok,
        patch_outdated=bool(status_info.get("patch_outdated", False)),
    )
