"""Data-driven Build Scoring Rules Loader (`data/build_rules.json`) for Local Build Optimizer.

Provides thread-safe loading, zero-restart `reload()`, and pure scoring helpers for:
  1. Conditional fire-rate Mod feel penalty (`Pressurized Magazine`, `Spring-Loaded Chamber`, `Repeater Clip`).
  2. Crit viability & High-CD / Low-CC exception (e.g. Kuva Nukor 7% CC / 5.0x CD with Secondary Enervate / flat CC).
  3. Base-damage + damage-arcane dilution penalty & triple-element-without-primer penalty.
  4. Riven replacement bucket mapping & harmless negatives.
"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Set, Tuple

from src.io_utils import atomic_write_json
from src.settings_manager import get_data_dir

BUILD_RULES_FILENAME = "build_rules.json"
INCARNON_EVOLUTIONS_FILENAME = "incarnon_evolutions.json"

_INCARNON_VARIANT_PREFIXES = (
    "prisma_", "mk1_", "dex_", "sancti_", "synoid_", "telos_", "rakta_", "vaykor_", "secura_", "carmine_", "mara_",
)
_INCARNON_VARIANT_SUFFIXES = ("_prime", "_wraith", "_vandal", "_umbra")

_FLAT_BASE_DAMAGE_MOD_IDS: Set[str] = {
    "serration",
    "amalgam_serration",
    "heavy_caliber",
    "point_blank",
    "primed_point_blank",
    "hornet_strike",
    "kinbound_hornet_strike",
    "magnum_force",
    "pressure_point",
    "primed_pressure_point",
    "sacrificial_pressure",
}


class BuildRulesRepository:
    """Thread-safe singleton loader for `data/build_rules.json` with zero-restart `reload()`."""

    _instance: Optional["BuildRulesRepository"] = None
    _inst_lock = threading.Lock()

    def __init__(self, rules_path: Optional[Path] = None) -> None:
        self._lock = threading.RLock()
        self._custom_path = Path(rules_path) if rules_path is not None else None
        self._rules: Dict[str, Any] = {}
        self._incarnon_catalog: Dict[str, Dict[str, Any]] = {}
        self._cond_fr_names: Set[str] = set()
        self._cond_cc_names: Set[str] = set()
        self._melee_stack_crit_names: Set[str] = set()
        self._neg_acc_dmg_names: Set[str] = set()
        self._loaded = False
        self.reload()

    @classmethod
    def instance(cls) -> "BuildRulesRepository":
        with cls._inst_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    @classmethod
    def reset_instance_for_tests(cls) -> None:
        with cls._inst_lock:
            cls._instance = None

    @staticmethod
    def _parse_ver_tuple(ver_str: str) -> Tuple[int, ...]:
        parts = []
        for tok in str(ver_str or "").strip().split("."):
            num = "".join(ch for ch in tok if ch.isdigit())
            parts.append(int(num) if num else 0)
        return tuple(parts) or (0,)

    def _resolve_best_json_path(self, filename: str) -> Optional[Path]:
        candidates = [get_data_dir() / filename]
        if getattr(sys, "frozen", False):
            exe_dir = Path(sys.executable).resolve().parent
            candidates.append(exe_dir / "_internal" / "data" / filename)
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "data" / filename)
        candidates.append(Path(__file__).resolve().parent.parent / "data" / filename)

        best_path: Optional[Path] = None
        best_key: Tuple[Tuple[int, ...], str, float] = ((0,), "", -1.0)
        seen: Set[str] = set()
        for p in candidates:
            if not p.is_file():
                continue
            rp = str(p.resolve())
            if rp in seen:
                continue
            seen.add(rp)
            try:
                raw = json.loads(p.read_text(encoding="utf-8"))
                ver_t = self._parse_ver_tuple(raw.get("schema_version") if isinstance(raw, dict) else "")
                upd = str(raw.get("updated_at") or "") if isinstance(raw, dict) else ""
                mtime = p.stat().st_mtime
            except Exception:
                ver_t, upd, mtime = (0,), "", 0.0
            key = (ver_t, upd, mtime)
            if key > best_key:
                best_key = key
                best_path = p
        return best_path

    def _resolve_path(self) -> Optional[Path]:
        if self._custom_path is not None:
            return self._custom_path if self._custom_path.is_file() else None
        return self._resolve_best_json_path(BUILD_RULES_FILENAME)

    def reload(self) -> Dict[str, Any]:
        """Reload `data/build_rules.json` in place (zero restart)."""
        with self._lock:
            p = self._resolve_path()
            data: Dict[str, Any] = {}
            if p is not None:
                try:
                    raw = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        data = raw
                except Exception:
                    data = {}
            self._rules = data
            feel = data.get("feel_and_fire_rate_rules") or {}
            raw_names = feel.get("conditional_fire_rate_mods") or ()
            self._cond_fr_names = {
                str(x or "").strip().lower()
                for x in raw_names
                if str(x or "").strip()
            }
            raw_cc_names = feel.get("conditional_crit_mods") or ()
            self._cond_cc_names = {
                str(x or "").strip().lower()
                for x in raw_cc_names
                if str(x or "").strip()
            }
            melee_crit = ((data.get("crit_viability_rules") or {}).get("melee_crit_stacking_rules")) or {}
            raw_melee_crit = melee_crit.get("stacking_crit_mods") or ()
            self._melee_stack_crit_names = {
                str(x or "").strip().lower().replace("_", " ")
                for x in raw_melee_crit
                if str(x or "").strip()
            }
            neg_acc = data.get("negative_accuracy_damage_rules") or {}
            raw_neg_acc = neg_acc.get("mods") or ()
            self._neg_acc_dmg_names = {
                str(x or "").strip().lower().replace("_", " ")
                for x in raw_neg_acc
                if str(x or "").strip()
            }
            # Load full Incarnon evolutions catalog (`data/incarnon_evolutions.json`) and overlay `build_rules.json`
            inc_cat: Dict[str, Dict[str, Any]] = {}
            inc_p = self._resolve_best_json_path(INCARNON_EVOLUTIONS_FILENAME)
            if inc_p is not None:
                try:
                    inc_raw = json.loads(inc_p.read_text(encoding="utf-8"))
                    w_dict = inc_raw.get("weapons") if isinstance(inc_raw, dict) else None
                    if isinstance(w_dict, dict):
                        for k, v in w_dict.items():
                            if isinstance(v, dict):
                                inc_cat[self._norm_incarnon_family(k)] = dict(v)
                except Exception:
                    pass
            ov_rules = data.get("incarnon_overrides")
            if isinstance(ov_rules, dict):
                for k, v in ov_rules.items():
                    if isinstance(v, dict):
                        inc_cat[self._norm_incarnon_family(k)] = dict(v)
            self._incarnon_catalog = inc_cat
            self._loaded = True
            return dict(self._rules)

    def save_rules(self, payload: Dict[str, Any], target_path: Optional[Path] = None) -> Path:
        """Atomically persist rules JSON and reload immediately."""
        dest = Path(target_path) if target_path is not None else (self._custom_path or (get_data_dir() / BUILD_RULES_FILENAME))
        atomic_write_json(dest, payload)
        self.reload()
        return dest

    @property
    def schema_version(self) -> str:
        with self._lock:
            return str(self._rules.get("schema_version") or "")

    @property
    def updated_at(self) -> str:
        with self._lock:
            return str(self._rules.get("updated_at") or "")

    def get_rules(self) -> Dict[str, Any]:
        with self._lock:
            return dict(self._rules)

    # ---- 1. Conditional Fire-Rate Feel Rules ----

    def is_conditional_fire_rate_mod(self, name_en: str = "", name_zh: str = "", mod_id: str = "") -> bool:
        with self._lock:
            if not self._cond_fr_names:
                return False
            en_l = (name_en or "").strip().lower()
            zh_l = (name_zh or "").strip().lower()
            id_spaced = (mod_id or "").strip().lower().replace("_", " ")
            return (en_l in self._cond_fr_names) or (zh_l in self._cond_fr_names) or (id_spaced in self._cond_fr_names)

    def get_fire_rate_efficiency(self, name_en: str = "", name_zh: str = "", mod_id: str = "") -> float:
        """Return 1.0 for consistent fire-rate Mods, or `conditional_fire_rate_penalty` (0.65) for conditional ones."""
        with self._lock:
            feel = self._rules.get("feel_and_fire_rate_rules") or {}
            if not feel.get("prefer_consistent_fire_rate", True):
                return 1.0
            if not self.is_conditional_fire_rate_mod(name_en, name_zh, mod_id):
                return 1.0
            try:
                pen = float(feel.get("conditional_fire_rate_penalty", 0.65))
                return max(0.1, min(1.0, pen))
            except Exception:
                return 0.65

    def is_conditional_crit_mod(self, name_en: str = "", name_zh: str = "", mod_id: str = "") -> bool:
        with self._lock:
            if not self._cond_cc_names:
                return False
            en_l = (name_en or "").strip().lower()
            zh_l = (name_zh or "").strip().lower()
            id_spaced = (mod_id or "").strip().lower().replace("_", " ")
            return (en_l in self._cond_cc_names) or (zh_l in self._cond_cc_names) or (id_spaced in self._cond_cc_names)

    def get_conditional_crit_efficiency(self, name_en: str = "", name_zh: str = "", mod_id: str = "") -> float:
        """Return `conditional_mods_penalty` (0.65) for on-headshot/aim conditional crit mods, 1.0 otherwise."""
        with self._lock:
            if not self.is_conditional_crit_mod(name_en, name_zh, mod_id):
                return 1.0
            feel = self._rules.get("feel_and_fire_rate_rules") or {}
            try:
                pen = float(feel.get("conditional_mods_penalty", feel.get("conditional_fire_rate_penalty", 0.65)))
                return max(0.1, min(1.0, pen))
            except Exception:
                return 0.65

    def is_melee_stacking_crit_mod(self, name_en: str = "", name_zh: str = "", mod_id: str = "") -> bool:
        with self._lock:
            if not self._melee_stack_crit_names:
                return False
            en_l = (name_en or "").strip().lower()
            zh_l = (name_zh or "").strip().lower()
            id_spaced = (mod_id or "").strip().lower().replace("_", " ")
            return (
                (en_l in self._melee_stack_crit_names)
                or (zh_l in self._melee_stack_crit_names)
                or (id_spaced in self._melee_stack_crit_names)
            )

    def get_max_melee_stacking_crit_mods(self) -> int:
        with self._lock:
            mc = ((self._rules.get("crit_viability_rules") or {}).get("melee_crit_stacking_rules")) or {}
            try:
                return max(1, int(mc.get("max_stacking_crit_mods", 2)))
            except Exception:
                return 2

    def get_melee_crit_stacking_penalty_multiplier(self, stacking_crit_count: int) -> float:
        """Return penalty multiplier (<1.0) when a melee build stacks >2 crit mods (e.g. Galv Steel + Blood Rush + Gladiator Might)."""
        with self._lock:
            mc = ((self._rules.get("crit_viability_rules") or {}).get("melee_crit_stacking_rules")) or {}
            try:
                max_cnt = max(1, int(mc.get("max_stacking_crit_mods", 2)))
            except Exception:
                max_cnt = 2
            try:
                pen = float(mc.get("excess_crit_stack_penalty", -0.55))
            except Exception:
                pen = -0.55
        if int(stacking_crit_count) <= max_cnt:
            return 1.0
        extra = int(stacking_crit_count) - max_cnt
        return max(0.15, min(1.0, (1.0 + pen) ** extra))

    def is_negative_accuracy_damage_mod(self, name_en: str = "", name_zh: str = "", mod_id: str = "") -> bool:
        with self._lock:
            if not self._neg_acc_dmg_names:
                return False
            en_l = (name_en or "").strip().lower()
            zh_l = (name_zh or "").strip().lower()
            id_spaced = (mod_id or "").strip().lower().replace("_", " ")
            return (
                (en_l in self._neg_acc_dmg_names)
                or (zh_l in self._neg_acc_dmg_names)
                or (id_spaced in self._neg_acc_dmg_names)
            )

    def get_negative_accuracy_damage_penalty_multiplier(
        self,
        *,
        has_neg_acc_mod: bool,
        arcane_damage_bonus: float,
        has_gunco: bool,
    ) -> float:
        """Penalize Magnum Force / Heavy Caliber when a gun already has a high damage arcane or GunCO."""
        if not has_neg_acc_mod:
            return 1.0
        if float(arcane_damage_bonus) < 1.5 and not has_gunco:
            return 1.0
        with self._lock:
            na = self._rules.get("negative_accuracy_damage_rules") or {}
            try:
                pen = float(na.get("penalty_with_damage_arcane_or_gunco", -0.55))
            except Exception:
                pen = -0.55
        return max(0.15, min(1.0, 1.0 + pen))

    def get_fire_rate_soft_cap_multiplier(self, total_fire_rate_bonus: float) -> float:
        """Return penalty multiplier (<1.0) when total fire-rate bonus exceeds `max_recommended_fire_rate_bonus` (+110%)."""
        with self._lock:
            feel = self._rules.get("feel_and_fire_rate_rules") or {}
            try:
                max_bonus = float(feel.get("max_recommended_fire_rate_bonus", 1.1))
            except Exception:
                max_bonus = 1.1
            try:
                penalty = float(feel.get("excess_fire_rate_penalty", -0.4))
            except Exception:
                penalty = -0.4
        bonus = float(total_fire_rate_bonus)
        if bonus <= max_bonus:
            return 1.0
        # Smooth diminishing returns above soft cap (no cliff drop that makes +FR mods show negative DPS!)
        # Excess fire-rate above `max_bonus` retains `(1 + penalty)` effective slope (e.g. 60% when penalty=-0.4),
        # modeling real-world reload-ratio dilution while still rewarding high-value fire-rate upgrades like Kinbound Gunslinger.
        excess = bonus - max_bonus
        slope = max(0.35, min(0.95, 1.0 + penalty))
        eff_fr = 1.0 + max_bonus + excess * slope
        return max(0.35, min(1.0, eff_fr / (1.0 + bonus)))

    # ---- 2. Crit Viability & High-CD / Low-CC Exception ----

    def get_low_cd_cutoff(self) -> float:
        with self._lock:
            crit = self._rules.get("crit_viability_rules") or {}
            try:
                return float(crit.get("low_cd_cutoff", 1.8))
            except Exception:
                return 1.8

    def is_high_cd_low_cc_weapon(self, base_cc: float, base_cd: float) -> bool:
        """Return True if weapon base stats match the low-CC / high-CD profile (e.g. Kuva Nukor 7% / 5.0x)."""
        with self._lock:
            crit = self._rules.get("crit_viability_rules") or {}
            exc = crit.get("high_cd_low_cc_exception") or {}
            try:
                max_cc = float(exc.get("max_base_cc", 0.15))
                min_cd = float(exc.get("min_base_cd", 3.5))
            except Exception:
                max_cc, min_cd = 0.15, 3.5
            return (0.0 < float(base_cc) <= max_cc) and (float(base_cd) >= min_cd)

    def has_flat_cc_arcane(
        self,
        *,
        arcane_id: str = "",
        arcane_name_en: str = "",
        arcane_name_zh: str = "",
    ) -> bool:
        """Return True if the equipped arcane provides flat Crit Chance (e.g. Secondary Enervate / Arcane Avenger)."""
        with self._lock:
            crit = self._rules.get("crit_viability_rules") or {}
            exc = crit.get("high_cd_low_cc_exception") or {}
            raw_arcanes = exc.get("required_flat_cc_arcanes")
            tokens = (
                [str(x or "").strip().lower().replace("_", " ") for x in raw_arcanes if str(x or "").strip()]
                if isinstance(raw_arcanes, list) and raw_arcanes
                else ["secondary enervate", "失活", "arcane avenger"]
            )
        haystacks = (
            (arcane_id or "").strip().lower().replace("_", " "),
            (arcane_name_en or "").strip().lower().replace("_", " "),
            (arcane_name_zh or "").strip().lower(),
        )
        if not any(haystacks):
            return False
        for tok in tokens:
            if any(tok in h for h in haystacks if h):
                return True
        return False

    def is_high_cd_low_cc_exception(
        self,
        base_cc: float,
        base_cd: float,
        *,
        arcane_id: str = "",
        arcane_name_en: str = "",
        arcane_name_zh: str = "",
    ) -> bool:
        """Return True ONLY when a low-CC / high-CD weapon is paired with a flat-CC arcane (e.g. Secondary Enervate)."""
        if not self.is_high_cd_low_cc_weapon(base_cc, base_cd):
            return False
        return self.has_flat_cc_arcane(
            arcane_id=arcane_id,
            arcane_name_en=arcane_name_en,
            arcane_name_zh=arcane_name_zh,
        )

    def get_pure_crit_damage_penalty_multiplier(
        self,
        base_cc: float,
        base_cd: float,
        effective_cc: float,
        *,
        arcane_id: str = "",
        arcane_name_en: str = "",
        arcane_name_zh: str = "",
    ) -> float:
        """Return penalty multiplier (<1.0) for pure Crit Damage mods on low-CC/high-CD weapons without flat-CC arcane."""
        if not self.is_high_cd_low_cc_weapon(base_cc, base_cd):
            return 1.0
        if self.has_flat_cc_arcane(
            arcane_id=arcane_id,
            arcane_name_en=arcane_name_en,
            arcane_name_zh=arcane_name_zh,
        ):
            return 1.0
        with self._lock:
            crit = self._rules.get("crit_viability_rules") or {}
            exc = crit.get("high_cd_low_cc_exception") or {}
            try:
                max_cc = float(exc.get("max_base_cc", 0.15))
            except Exception:
                max_cc = 0.15
            fallback = str(exc.get("fallback_when_no_flat_cc_arcane") or "penalize_pure_crit_damage").strip()
            try:
                penalty = float(exc.get("pure_crit_damage_penalty_without_flat_cc", -0.5))
            except Exception:
                penalty = -0.5
        if float(effective_cc) >= max_cc or fallback != "penalize_pure_crit_damage":
            return 1.0
        return max(0.1, min(1.0, 1.0 + penalty))

    # ---- 3. Dilution Penalties ----

    def get_dilution_multiplier(
        self,
        *,
        mod_ids: Iterable[str],
        elemental_mod_count: int,
        arcane_damage_bonus: float,
        has_gunco_or_co: bool,
        weapon_class: str,
    ) -> float:
        """Return multiplicative penalty factor for redundant base damage with damage arcane or triple unprimed elements."""
        with self._lock:
            arch = (self._rules.get("archetype_rules") or {}).get("primary_crit_status") or {}
            penalties = arch.get("dilution_penalties") or {}
            try:
                bd_pen = float(penalties.get("base_damage_with_arcane", -0.35))
            except Exception:
                bd_pen = -0.35
            try:
                tri_pen = float(penalties.get("triple_element_without_primer", -0.15))
            except Exception:
                tri_pen = -0.15

        factor = 1.0
        w_cls = (weapon_class or "").strip().lower()
        ids = {str(x or "").strip().lower() for x in mod_ids}

        # Apply base-damage + damage-arcane dilution penalty on guns when a high damage arcane is active
        if w_cls in ("rifle", "shotgun", "pistol") and arcane_damage_bonus >= 2.0:
            if any(mid in _FLAT_BASE_DAMAGE_MOD_IDS for mid in ids):
                # Mild multiplicative penalty (`-0.35` -> ~0.82x net score weight so GunCO/elemental/crit naturally win)
                factor *= max(0.55, 1.0 + bd_pen * 0.5)

        if elemental_mod_count >= 3 and not has_gunco_or_co:
            factor *= max(0.65, 1.0 + tri_pen * 0.5)

        return factor

    # ---- 4. Riven Replacement Rules ----

    def get_riven_replaces_bucket_map(self) -> Dict[str, str]:
        with self._lock:
            rr = self._rules.get("riven_replacement_rules") or {}
            m = rr.get("replaces_bucket_map")
            return dict(m) if isinstance(m, dict) else {}

    def get_harmless_negatives(self) -> Tuple[str, ...]:
        with self._lock:
            rr = self._rules.get("riven_replacement_rules") or {}
            vals = rr.get("harmless_negatives")
            return tuple(str(x) for x in vals) if isinstance(vals, list) else ()

    # ---- 5. v1.3 Element Rules, GunCO Multiplicative Scaling, & Do-Not-Replace Guard ----

    def disallow_dead_compound_for_influence(self) -> bool:
        with self._lock:
            er = self._rules.get("element_rules") or {}
            return bool(er.get("disallow_dead_compound_for_influence", True))

    def get_min_viral_effective_sc(self) -> float:
        with self._lock:
            er = self._rules.get("element_rules") or {}
            try:
                return max(0.0, float(er.get("min_viral_effective_sc", 0.25)))
            except Exception:
                return 0.25

    def is_forced_electric_throw_weapon(self, weapon_slug: str = "", weapon_name_en: str = "") -> bool:
        """Return True for Glaives with guaranteed forced Electricity proc on heavy detonation (e.g. Xoris, Falcor)."""
        with self._lock:
            er = self._rules.get("element_rules") or {}
            raw = er.get("forced_electric_throw_weapons") or ("xoris", "falcor")
            keys = {str(x or "").strip().lower() for x in raw if str(x or "").strip()}
        blob = f"{weapon_slug or ''} {weapon_name_en or ''}".lower()
        return any(k in blob for k in keys)

    def get_dot_scaling_elements(self) -> Set[str]:
        with self._lock:
            er = self._rules.get("element_rules") or {}
            return {str(x).strip().lower() for x in (er.get("dot_scaling_elements") or ("electricity", "heat", "toxin"))}

    def get_aoe_spread_elements(self) -> Set[str]:
        with self._lock:
            er = self._rules.get("element_rules") or {}
            return {str(x).strip().lower() for x in (er.get("aoe_spread_elements") or ("gas", "blast", "electricity"))}

    def get_archetype_rule(self, key: str) -> Dict[str, Any]:
        with self._lock:
            ar = self._rules.get("archetype_rules") or {}
            val = ar.get(str(key or "").strip())
            return dict(val) if isinstance(val, dict) else {}

    def get_gunco_multiplicative_weight(self) -> float:
        with self._lock:
            gc = self._rules.get("gunco_scaling_rules") or {}
            try:
                return max(1.0, float(gc.get("multiplicative_bonus_weight", 1.25)))
            except Exception:
                return 1.25

    def get_aoe_gunco_penalty_multiplier(self, is_radial_aoe: bool) -> float:
        """Return penalty multiplier (<1.0) for GunCO mods on radial AoE weapons where GunCO does not apply to blast damage."""
        if not is_radial_aoe:
            return 1.0
        with self._lock:
            gc = self._rules.get("gunco_scaling_rules") or {}
            if not gc.get("aoe_radial_no_gunco", True):
                return 1.0
            try:
                pen = float(gc.get("aoe_gunco_penalty", -0.6))
            except Exception:
                pen = -0.6
        return max(0.1, min(1.0, 1.0 + pen))

    def is_hunter_munitions_mod(self, name_en: str = "", name_zh: str = "", mod_id: str = "") -> bool:
        with self._lock:
            hm = self._rules.get("hunter_munitions_rules") or {}
            raw = hm.get("mods") or ("Hunter Munitions", "猎人战利品")
            names = {str(x or "").strip().lower().replace("_", " ") for x in raw if str(x or "").strip()}
        en_l = (name_en or "").strip().lower()
        zh_l = (name_zh or "").strip().lower()
        id_s = (mod_id or "").strip().lower().replace("_", " ")
        return (en_l in names) or (zh_l in names) or (id_s in names)

    def get_hunter_munitions_penalty_multiplier(self, effective_cc: float) -> float:
        """Return penalty multiplier (<1.0) for Hunter Munitions when effective Crit Chance is below `min_effective_cc` (40%)."""
        with self._lock:
            hm = self._rules.get("hunter_munitions_rules") or {}
            try:
                min_cc = float(hm.get("min_effective_cc", 0.4))
            except Exception:
                min_cc = 0.4
            try:
                pen = float(hm.get("low_cc_penalty", -0.8))
            except Exception:
                pen = -0.8
        if float(effective_cc) >= min_cc:
            return 1.0
        return max(0.1, min(1.0, 1.0 + pen))

    def is_gunco_multiplicative_weapon(
        self,
        weapon_slug: str = "",
        weapon_name_en: str = "",
        catalog_entry: Optional[Dict[str, Any]] = None,
    ) -> bool:
        """Return True if weapon is tagged as GunCO multiplicative in catalog or known projectile multiplicative set."""
        if isinstance(catalog_entry, dict) and catalog_entry.get("gunco_multiplicative") is not None:
            return bool(catalog_entry.get("gunco_multiplicative"))
        blob = f"{weapon_slug or ''} {weapon_name_en or ''}".lower()
        return any(
            k in blob
            for k in (
                "arca_plasmor", "nataruk", "paris", "dread", "cinta", "boltor",
                "felarx", "phenmor", "laetum", "stahlta", "aeolak", "perigale",
                "latron", "fulmin", "cedo", "kompressa", "epitaph", "detron",
            )
        )

    def is_slam_only_mod(
        self,
        name_en: str = "",
        name_zh: str = "",
        mod_id: str = "",
        slam_dmg: float = 0.0,
    ) -> bool:
        """Return True for slam-only mods (e.g. Seismic Wave / 震波) that should only appear in melee_slam builds."""
        with self._lock:
            mh = (self._rules.get("archetype_rules") or {}).get("melee_heavy") or {}
            raw = mh.get("slam_only_mods") or ("Seismic Wave", "震波")
            names = {str(x or "").strip().lower().replace("_", " ") for x in raw if str(x or "").strip()}
        en_l = (name_en or "").strip().lower()
        zh_l = (name_zh or "").strip().lower()
        id_s = (mod_id or "").strip().lower().replace("_", " ")
        if (en_l in names) or (zh_l in names) or (id_s in names):
            return True
        return float(slam_dmg) > 0.0

    def should_exclude_slam_mods(self, archetype_id: str = "") -> bool:
        """Exclude slam-only mods in non-slam archetypes (light combo, heavy throw/glaive)."""
        if (archetype_id or "").strip().lower() in ("heavy_slam", "melee_slam"):
            return False
        with self._lock:
            mh = (self._rules.get("archetype_rules") or {}).get("melee_heavy") or {}
            return bool(mh.get("exclude_slam_mods", True))

    def is_glaive_throw_priority_mod(self, name_en: str = "", name_zh: str = "", mod_id: str = "") -> bool:
        with self._lock:
            mh = (self._rules.get("archetype_rules") or {}).get("melee_heavy") or {}
            raw = mh.get("glaive_throw_priority_mods") or ("Volatile Quick Return", "易爆速返", "Power Throw", "奋力一掷")
            names = {str(x or "").strip().lower().replace("_", " ") for x in raw if str(x or "").strip()}
        en_l = (name_en or "").strip().lower()
        zh_l = (name_zh or "").strip().lower()
        id_s = (mod_id or "").strip().lower().replace("_", " ")
        return (en_l in names) or (zh_l in names) or (id_s in names)

    def get_glaive_throw_bonus_weight(self) -> float:
        with self._lock:
            mh = (self._rules.get("archetype_rules") or {}).get("melee_heavy") or {}
            try:
                return max(1.0, float(mh.get("glaive_throw_bonus_weight", 1.38)))
            except Exception:
                return 1.38

    def is_weapon_priority_augment(
        self,
        weapon_slug: str = "",
        weapon_name_en: str = "",
        mod_name_en: str = "",
        mod_name_zh: str = "",
        mod_id: str = "",
        weapon_name_zh: str = "",
    ) -> bool:
        """Return True if a weapon-exclusive augment is marked high-priority in `weapon_augment_priority` (supports list or {mods, exclude_variants})."""
        w_slug_sp = (weapon_slug or "").strip().lower().replace("_", " ")
        w_en_l = (weapon_name_en or "").strip().lower()
        w_zh_l = (weapon_name_zh or "").strip().lower()
        w_blob = f"{w_slug_sp} {w_en_l} {w_zh_l}".strip()
        if not w_blob:
            return False
        m_keys = {
            (mod_name_en or "").strip().lower(),
            (mod_name_zh or "").strip().lower(),
            (mod_id or "").strip().lower().replace("_", " "),
        }
        m_keys.discard("")
        if not m_keys:
            return False
        with self._lock:
            wap = self._rules.get("weapon_augment_priority") or {}
            if not isinstance(wap, dict):
                return False
            for w_pat, cfg in wap.items():
                wk = str(w_pat or "").strip().lower().replace("_", " ")
                if not wk or wk not in w_blob:
                    continue
                if isinstance(cfg, dict):
                    excl = cfg.get("exclude_variants") or []
                    if any(
                        str(ex or "").strip().lower().replace("_", " ") in w_blob
                        for ex in excl
                        if str(ex or "").strip()
                    ):
                        continue
                    mod_list = cfg.get("mods") or []
                elif isinstance(cfg, list):
                    mod_list = cfg
                else:
                    continue
                norm_mods = {str(x or "").strip().lower().replace("_", " ") for x in mod_list if str(x or "").strip()}
                if m_keys & norm_mods:
                    return True
        return False

    def is_weapon_augment_excluded(
        self,
        weapon_slug: str = "",
        weapon_name_en: str = "",
        mod_name_en: str = "",
        mod_name_zh: str = "",
        mod_id: str = "",
        weapon_name_zh: str = "",
    ) -> bool:
        """Return True if a weapon variant is explicitly excluded from equipping/recommending an augment (e.g. Kuva Hek -> Scattered Justice)."""
        w_blob = f"{(weapon_slug or '').strip().lower().replace('_', ' ')} {(weapon_name_en or '').strip().lower()} {(weapon_name_zh or '').strip().lower()}".strip()
        if not w_blob:
            return False
        m_keys = {
            (mod_name_en or "").strip().lower(),
            (mod_name_zh or "").strip().lower(),
            (mod_id or "").strip().lower().replace("_", " "),
        }
        m_keys.discard("")
        if not m_keys:
            return False
        with self._lock:
            wap = self._rules.get("weapon_augment_priority") or {}
            if not isinstance(wap, dict):
                return False
            for cfg in wap.values():
                if not isinstance(cfg, dict):
                    continue
                excl = cfg.get("exclude_variants") or []
                if not any(
                    str(ex or "").strip().lower().replace("_", " ") in w_blob
                    for ex in excl
                    if str(ex or "").strip()
                ):
                    continue
                mod_list = cfg.get("mods") or []
                norm_mods = {str(x or "").strip().lower().replace("_", " ") for x in mod_list if str(x or "").strip()}
                if m_keys & norm_mods:
                    return True
        return False

    @staticmethod
    def _norm_incarnon_family(raw: str) -> str:
        s = (raw or "").strip().lower().replace("&", " ").replace("-", "_").replace(" ", "_")
        while "__" in s:
            s = s.replace("__", "_")
        s = s.strip("_")
        if not s:
            return ""
        # Kuva / Tenet / Coda variants cannot install Incarnon Genesis adapters
        if s.startswith(("kuva_", "tenet_", "coda_")):
            return ""
        for suf in _INCARNON_VARIANT_SUFFIXES:
            if s.endswith(suf) and len(s) > len(suf):
                s = s[: -len(suf)]
                break
        for pre in _INCARNON_VARIANT_PREFIXES:
            if s.startswith(pre) and len(s) > len(pre):
                s = s[len(pre) :]
                break
        s = s.replace("_and_", "_")
        return s.strip("_")

    def get_incarnon_override(
        self,
        weapon_slug: str = "",
        weapon_name_en: str = "",
    ) -> Optional[Dict[str, Any]]:
        """Return Incarnon form base stat override & Evo II/III/IV tree by exact weapon family match."""
        keys = []
        for raw in (weapon_slug, weapon_name_en):
            fk = self._norm_incarnon_family(raw)
            if fk and fk not in keys:
                keys.append(fk)
        if not keys:
            return None
        with self._lock:
            for fk in keys:
                hit = self._incarnon_catalog.get(fk)
                if hit is not None:
                    return dict(hit)
        return None

    def resolve_incarnon_effective_stats(
        self,
        weapon_slug: str = "",
        weapon_name_en: str = "",
        selected_evos: Optional[Dict[str, str]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Resolve effective Incarnon base stats by combining `incarnon_base` with Evo II / III / IV `stat_delta`."""
        ov = self.get_incarnon_override(weapon_slug, weapon_name_en)
        if not ov:
            return None
        evos_cfg = ov.get("evolutions")
        if not isinstance(evos_cfg, dict) or not evos_cfg:
            return {
                "base_cc": float(ov.get("base_cc", 0.35)),
                "base_cd": float(ov.get("base_cd", 2.6)),
                "base_sc": float(ov.get("base_sc", 0.35)),
                "is_beam": bool(ov.get("is_beam", False)),
                "selected_evos": {},
                "active_perks": [],
                "is_custom": False,
                "evolutions": {},
                "summary_zh": "",
                "summary_en": "",
            }

        inc_base = ov.get("incarnon_base") if isinstance(ov.get("incarnon_base"), dict) else {}
        eff_cc = float(inc_base.get("base_cc", ov.get("base_cc", 0.35)))
        eff_cd = float(inc_base.get("base_cd", ov.get("base_cd", 2.6)))
        eff_sc = float(inc_base.get("base_sc", ov.get("base_sc", 0.35)))
        extra_deltas: Dict[str, float] = {
            "base_dmg": 0.0,
            "damage": 0.0,
            "weakpoint": 0.0,
            "fire_rate": 0.0,
            "reload": 0.0,
            "multishot": 0.0,
            "punch_through": 0.0,
            "range_m": 0.0,
        }
        sel_in = selected_evos if isinstance(selected_evos, dict) else {}
        resolved_sel: Dict[str, str] = {}
        active_perks: List[Dict[str, Any]] = []
        is_custom = False
        stage_labels = (("evo_2", "Evo II"), ("evo_3", "Evo III"), ("evo_4", "Evo IV"), ("evo_5", "Evo V"))

        for stage_key, stage_lbl in stage_labels:
            opts = evos_cfg.get(stage_key)
            if not isinstance(opts, list) or not opts:
                continue
            default_opt = next((o for o in opts if isinstance(o, dict) and o.get("default")), opts[0])
            req_id = str(sel_in.get(stage_key) or "").strip()
            chosen = next((o for o in opts if isinstance(o, dict) and str(o.get("id") or "") == req_id), None)
            if chosen is None:
                chosen = default_opt
            elif str(chosen.get("id") or "") != str(default_opt.get("id") or ""):
                is_custom = True

            cid = str(chosen.get("id") or "")
            resolved_sel[stage_key] = cid
            delta = chosen.get("stat_delta") if isinstance(chosen.get("stat_delta"), dict) else {}
            eff_cc = max(0.02, eff_cc + float(delta.get("base_cc", 0.0) or 0.0))
            eff_cd = max(1.0, eff_cd + float(delta.get("base_cd", 0.0) or 0.0))
            eff_sc = max(0.0, eff_sc + float(delta.get("base_sc", 0.0) or 0.0))
            for _ek in ("base_dmg", "damage", "weakpoint", "fire_rate", "reload", "multishot", "punch_through", "range_m"):
                if delta.get(_ek):
                    extra_deltas[_ek] += float(delta.get(_ek) or 0.0)
            active_perks.append(
                {
                    "stage_key": stage_key,
                    "stage_label": stage_lbl,
                    "id": cid,
                    "name": str(chosen.get("name") or cid),
                    "desc": str(chosen.get("desc") or ""),
                    "non_crit_2000": bool(chosen.get("non_crit_2000", False)),
                    "is_default": cid == str(default_opt.get("id") or ""),
                }
            )

        def _short_zh(raw_name: str) -> str:
            return raw_name.split("(")[0].strip() if "(" in raw_name else raw_name

        parts_zh = [f"[{p['stage_label']} {_short_zh(p['name'])}]" for p in active_perks]
        parts_en = [f"[{p['stage_label']} {p['name']}]" for p in active_perks]
        return {
            "base_cc": round(eff_cc, 4),
            "base_cd": round(eff_cd, 4),
            "base_sc": round(eff_sc, 4),
            "extra_deltas": extra_deltas,
            "is_beam": bool(ov.get("is_beam", False)),
            "non_crit_2000": any(bool(p.get("non_crit_2000")) for p in active_perks),
            "selected_evos": resolved_sel,
            "active_perks": active_perks,
            "is_custom": is_custom,
            "evolutions": evos_cfg,
            "summary_zh": " / ".join(parts_zh),
            "summary_en": " / ".join(parts_en),
        }

    def resolve_incarnon_evos_for_archetype(
        self,
        weapon_slug: str,
        weapon_name_en: str = "",
        archetype_id: str = "",
    ) -> Optional[Dict[str, str]]:
        """Derive matching Incarnon evolution overrides when switching archetype on any `non_crit_2000` weapon.

        Applies uniformly to ALL Incarnon weapons that carry a Devouring/Devastating Attrition (`non_crit_2000`)
        perk (e.g. Laetum, Phenmor, Felarx, or any future weapon tagged `non_crit_2000` in incarnon_evolutions.json):
          - `non_crit_devour`: auto-selects the `non_crit_2000` Evo V perk + negative-CC Evo IV perk (Elemental Excess).
          - `standard`: auto-selects the strongest crit/weakpoint/damage non-`non_crit_2000` Evo IV & Evo V perks.
          - `auto` / `incarnon_meta`: returns `{}` to restore the weapon's curated default evolutions.
        Returns `None` if the weapon does NOT have a `non_crit_2000` evolution perk (leave user's selections untouched).
        """
        ov = self.get_incarnon_override(weapon_slug, weapon_name_en)
        evos_cfg = ov.get("evolutions") if isinstance(ov, dict) else None
        if not isinstance(evos_cfg, dict) or not evos_cfg:
            return None
        has_any_nc2000 = any(
            isinstance(o, dict) and bool(o.get("non_crit_2000"))
            for opts in evos_cfg.values()
            if isinstance(opts, list)
            for o in opts
        )
        if not has_any_nc2000:
            return None

        arch = str(archetype_id or "").strip().lower()
        if arch == "non_crit_devour":
            nc_sel: Dict[str, str] = {}
            for sk, opts in evos_cfg.items():
                if not isinstance(opts, list) or not opts:
                    continue
                nc_opt = next((o for o in opts if isinstance(o, dict) and o.get("non_crit_2000")), None)
                if nc_opt is None:
                    nc_opt = next(
                        (
                            o for o in opts
                            if isinstance(o, dict)
                            and isinstance(o.get("stat_delta"), dict)
                            and float(o["stat_delta"].get("base_cc") or 0.0) < 0.0
                        ),
                        None,
                    )
                if nc_opt is not None and nc_opt.get("id"):
                    nc_sel[sk] = str(nc_opt["id"])
            return nc_sel

        if arch == "standard":
            crit_sel: Dict[str, str] = {}
            for sk, opts in evos_cfg.items():
                if not isinstance(opts, list) or not opts:
                    continue
                # Only override stages that have a non_crit_2000 perk or a negative-CC perk
                stage_has_nc = any(
                    isinstance(o, dict) and (
                        bool(o.get("non_crit_2000"))
                        or (isinstance(o.get("stat_delta"), dict) and float(o["stat_delta"].get("base_cc") or 0.0) < 0.0)
                    )
                    for o in opts
                )
                if not stage_has_nc:
                    continue
                best_opt = None
                best_rank = -1.0
                for o in opts:
                    if not isinstance(o, dict) or o.get("non_crit_2000"):
                        continue
                    delta = o.get("stat_delta") if isinstance(o.get("stat_delta"), dict) else {}
                    cc_d = float(delta.get("base_cc") or 0.0)
                    cd_d = float(delta.get("base_cd") or 0.0)
                    wp_d = float(delta.get("weakpoint") or 0.0)
                    dmg_d = float(delta.get("damage") or 0.0)
                    if cc_d < 0.0:
                        continue
                    rank = cc_d * 10.0 + cd_d * 3.0 + wp_d * 2.5 + dmg_d * 0.5 + (0.2 if o.get("default") else 0.0)
                    if rank > best_rank:
                        best_rank = rank
                        best_opt = o
                if best_opt is not None and best_opt.get("id"):
                    crit_sel[sk] = str(best_opt["id"])
            return crit_sel

        if arch in ("auto", "incarnon_meta", ""):
            return {}
        return None

    def evaluate_active_mod_sets(self, mod_ids: Iterable[str]) -> Dict[str, Any]:
        """Compute active Mod Set bonuses (e.g. Kinbound 2/2, Sacrificial 2/2) counting distinct Mod IDs only."""
        distinct_ids = {str(x or "").strip().lower() for x in mod_ids if str(x or "").strip()}
        out: Dict[str, Any] = {
            "damage": 0.0,
            "fire_rate": 0.0,
            "crit_chance": 0.0,
            "crit_damage": 0.0,
            "status_chance": 0.0,
            "multishot": 0.0,
            "active_sets": [],
            "active_member_ids": set(),
        }
        if not distinct_ids:
            return out
        with self._lock:
            sets_cfg = self._rules.get("mod_set_bonuses")
            if not isinstance(sets_cfg, dict):
                return out
            cfg_copy = dict(sets_cfg)

        for set_id, cfg in cfg_copy.items():
            if not isinstance(cfg, dict):
                continue
            members = [str(m or "").strip().lower() for m in (cfg.get("mods") or []) if str(m or "").strip()]
            matched = [m for m in members if m in distinct_ids]
            min_p = max(2, int(cfg.get("min_pieces", 2) or 2))
            if len(matched) < min_p:
                continue
            total_p = max(len(members), int(cfg.get("total_pieces", len(members)) or len(members)))
            bonus = cfg.get(f"bonus_at_{len(matched)}") or cfg.get("bonus_at_2") or {}
            if not isinstance(bonus, dict):
                bonus = {}
            for k in ("damage", "fire_rate", "crit_chance", "crit_damage", "status_chance", "multishot"):
                out[k] += float(bonus.get(k, 0.0) or 0.0)
            out["active_member_ids"].update(matched)
            out["active_sets"].append(
                {
                    "set_id": str(set_id),
                    "name_zh": str(cfg.get("name_zh") or set_id),
                    "name_en": str(cfg.get("name_en") or set_id),
                    "count": len(matched),
                    "total": total_p,
                    "member_ids": matched,
                    "desc_zh": str(bonus.get("desc_zh") or ""),
                    "desc_en": str(bonus.get("desc_en") or ""),
                }
            )
        return out

    def is_do_not_replace_pair(
        self,
        source_name_en: str = "",
        source_id: str = "",
        candidate_name_en: str = "",
        candidate_id: str = "",
    ) -> bool:
        """Return True if `candidate` is forbidden from replacing `source` per `do_not_replace_map` (e.g. Galvanized Steel vs Organ Shatter)."""
        src_keys = {
            (source_name_en or "").strip().lower(),
            (source_id or "").strip().lower().replace("_", " "),
        }
        cand_keys = {
            (candidate_name_en or "").strip().lower(),
            (candidate_id or "").strip().lower().replace("_", " "),
        }
        src_keys.discard("")
        cand_keys.discard("")
        if not src_keys or not cand_keys:
            return False
        with self._lock:
            ar = self._rules.get("archetype_rules") or {}
            for rule in ar.values():
                if not isinstance(rule, dict):
                    continue
                dnr = rule.get("do_not_replace_map")
                if not isinstance(dnr, dict):
                    continue
                for k_name, blocked_list in dnr.items():
                    k_norm = str(k_name or "").strip().lower().replace("_", " ")
                    if k_norm in src_keys and isinstance(blocked_list, list):
                        b_norms = {str(b or "").strip().lower().replace("_", " ") for b in blocked_list}
                        if cand_keys & b_norms:
                            return True
        return False
