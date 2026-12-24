"""Unit tests for `data/build_rules.json`, `src/build_rules.py`, and scoring engine integration."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.build_optimizer import (
    ArcaneDef,
    ModDef,
    SCENARIO_STEEL_PATH,
    _score_build,
)
from src.build_rules import BuildRulesRepository
from src.evaluator import RivenEvaluation


class TestBuildRulesAndScoringIntegration(unittest.TestCase):
    def tearDown(self) -> None:
        BuildRulesRepository.reset_instance_for_tests()

    def test_bundled_rules_load_and_zero_restart_atomic_reload(self) -> None:
        repo = BuildRulesRepository()
        self.assertEqual(repo.schema_version, "1.6")
        self.assertEqual(repo.updated_at, "2026-12-23")
        self.assertEqual(repo.get_low_cd_cutoff(), 1.8)
        self.assertIn("zoom", repo.get_harmless_negatives())
        self.assertEqual(repo.get_riven_replaces_bucket_map().get("multishot"), "multishot_galvanized")
        # v1.3 rules
        self.assertTrue(repo.disallow_dead_compound_for_influence())
        self.assertEqual(repo.get_dot_scaling_elements(), {"electricity", "heat", "toxin"})
        self.assertEqual(repo.get_aoe_spread_elements(), {"gas", "blast", "electricity"})
        self.assertAlmostEqual(repo.get_gunco_multiplicative_weight(), 1.25)
        self.assertIn("slam_damage", repo.get_archetype_rule("melee_slam").get("core_slots", []))
        self.assertEqual(repo.get_archetype_rule("melee_influence").get("recommended_exilus"), ["Tennokai"])
        # Galvanized Steel must NEVER be replaced by Organ Shatter / Amalgam Organ Shatter
        self.assertTrue(repo.is_do_not_replace_pair("Galvanized Steel", "galvanized_steel", "Organ Shatter", "organ_shatter"))
        self.assertTrue(repo.is_do_not_replace_pair("Galvanized Steel", "galvanized_steel", "Amalgam Organ Shatter", "amalgam_organ_shatter"))
        self.assertFalse(repo.is_do_not_replace_pair("Galvanized Steel", "galvanized_steel", "True Steel", "true_steel"))
        # GunCO multiplicative detection
        self.assertTrue(repo.is_gunco_multiplicative_weapon("tenet_arca_plasmor", "Tenet Arca Plasmor"))
        self.assertTrue(repo.is_gunco_multiplicative_weapon("custom_gun", "Custom Gun", {"gunco_multiplicative": True}))
        self.assertFalse(repo.is_gunco_multiplicative_weapon("braton_prime", "Braton Prime"))

        with tempfile.TemporaryDirectory() as td:
            custom_p = Path(td) / "build_rules.json"
            r2 = BuildRulesRepository(rules_path=custom_p)
            r2.save_rules(
                {
                    "schema_version": "1.3-test",
                    "updated_at": "2026-12-24",
                    "feel_and_fire_rate_rules": {
                        "prefer_consistent_fire_rate": True,
                        "conditional_fire_rate_penalty": 0.50,
                        "conditional_fire_rate_mods": ["Pressurized Magazine", "增压弹匣"],
                    },
                },
                target_path=custom_p,
            )
            self.assertEqual(r2.schema_version, "1.3-test")
            self.assertAlmostEqual(r2.get_fire_rate_efficiency(name_en="Pressurized Magazine"), 0.50)
            self.assertAlmostEqual(r2.get_fire_rate_efficiency(name_zh="增压弹匣"), 0.50)
            self.assertAlmostEqual(r2.get_fire_rate_efficiency(name_en="Lethal Torrent"), 1.0)
            # Atomic file is valid JSON on disk
            disk_data = json.loads(custom_p.read_text(encoding="utf-8"))
            self.assertEqual(disk_data["schema_version"], "1.3-test")

    def test_conditional_fire_rate_penalty_prefers_consistent_fire_rate(self) -> None:
        repo = BuildRulesRepository.instance()
        for cond_name in ("Pressurized Magazine", "Spring-Loaded Chamber", "Repeater Clip", "增压弹匣", "簧压膛室", "连发弹夹"):
            self.assertTrue(repo.is_conditional_fire_rate_mod(name_en=cond_name, name_zh=cond_name))
            self.assertAlmostEqual(repo.get_fire_rate_efficiency(name_en=cond_name, name_zh=cond_name), 0.65)

        ev = RivenEvaluation(
            weapon_name="伯斯顿 Prime",
            weapon_name_en="Burston Prime",
            weapon_slug="burston_prime",
            weapon_class="rifle",
            disposition=1.2,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.22,
            weapon_crit_mult=2.2,
            weapon_status_chance=0.26,
        )
        m_cond = ModDef("spring_loaded_chamber", "簧压膛室", "Spring-Loaded Chamber", fire_rate=0.75)
        m_const = ModDef("speed_trigger", "灵敏扳机", "Speed Trigger", fire_rate=0.75)
        sc_cond, _, _ = _score_build(ev, None, [m_cond], None, SCENARIO_STEEL_PATH)
        sc_const, _, _ = _score_build(ev, None, [m_const], None, SCENARIO_STEEL_PATH)
        self.assertGreater(sc_const, sc_cond)

    def test_high_cd_low_cc_exception_requires_flat_cc_arcane_on_kuva_nukor(self) -> None:
        from src.build_sp_engine import optimize_around_pinned_mods, optimize_sp_baseline_build

        repo = BuildRulesRepository.instance()
        # Kuva Nukor: 7% CC, 5.0x CD
        self.assertTrue(repo.is_high_cd_low_cc_weapon(0.07, 5.0))
        self.assertFalse(repo.is_high_cd_low_cc_weapon(0.08, 1.5))

        # Without flat-CC arcane (e.g. Cascadia Flare or None), exception MUST NOT trigger!
        self.assertFalse(repo.is_high_cd_low_cc_exception(0.07, 5.0))
        self.assertFalse(
            repo.is_high_cd_low_cc_exception(
                0.07, 5.0, arcane_id="cascadia_flare", arcane_name_en="Cascadia Flare", arcane_name_zh="瀑流·耀炎"
            )
        )
        self.assertAlmostEqual(
            repo.get_pure_crit_damage_penalty_multiplier(
                0.07, 5.0, 0.07, arcane_id="cascadia_flare", arcane_name_en="Cascadia Flare", arcane_name_zh="瀑流·耀炎"
            ),
            0.5,
        )

        # With flat-CC arcane (Secondary Enervate / Arcane Avenger), exception UNLOCKS!
        self.assertTrue(
            repo.is_high_cd_low_cc_exception(
                0.07, 5.0, arcane_id="secondary_enervate", arcane_name_en="Secondary Enervate", arcane_name_zh="次要·失活"
            )
        )
        self.assertTrue(
            repo.is_high_cd_low_cc_exception(
                0.07, 5.0, arcane_id="arcane_avenger", arcane_name_en="Arcane Avenger", arcane_name_zh="赋能·复仇者"
            )
        )
        self.assertAlmostEqual(
            repo.get_pure_crit_damage_penalty_multiplier(
                0.07, 5.0, 0.07, arcane_id="secondary_enervate", arcane_name_en="Secondary Enervate", arcane_name_zh="次要·失活"
            ),
            1.0,
        )

        ev_nukor = RivenEvaluation(
            weapon_name="赤毒·努寇微波枪",
            weapon_name_en="Kuva Nukor",
            weapon_slug="kuva_nukor",
            weapon_class="pistol",
            disposition=0.5,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.07,
            weapon_crit_mult=5.0,
            weapon_status_chance=0.50,
        )
        m_cd = ModDef("primed_target_cracker", "弱点专精 Prime", "Primed Target Cracker", crit_damage=1.10)
        arc_flare = ArcaneDef("cascadia_flare", "瀑流·耀炎", "Cascadia Flare", damage=4.8)
        arc_enervate = ArcaneDef("secondary_enervate", "次要·失活", "Secondary Enervate", crit_chance=2.5)

        # Case 1: Cascadia Flare (no flat CC) -> pure Crit Damage is penalized, NOT boosted!
        sc_flare_base, _, _ = _score_build(ev_nukor, None, [], arc_flare, SCENARIO_STEEL_PATH)
        sc_flare_cd, _, _ = _score_build(ev_nukor, None, [m_cd], arc_flare, SCENARIO_STEEL_PATH)
        self.assertLess(sc_flare_cd, sc_flare_base)

        # Case 2: Secondary Enervate (flat CC) -> Primed Target Cracker delivers strong (>60%) gain!
        sc_en_base, _, _ = _score_build(ev_nukor, None, [], arc_enervate, SCENARIO_STEEL_PATH)
        sc_en_cd, _, _ = _score_build(ev_nukor, None, [m_cd], arc_enervate, SCENARIO_STEEL_PATH)
        self.assertGreater(sc_en_cd / max(1e-6, sc_en_base), 1.60)

        # End-to-end: Kuva Nukor pinned with Cascadia Flare MUST NEVER stack bare CD at <15% total CC
        res_flare = optimize_around_pinned_mods(ev_nukor, [], pinned_arcane_id="cascadia_flare")
        flare_mod_ids = {s.mod.id for s in res_flare.mods}
        self.assertNotIn("magnetic_might", flare_mod_ids)
        if res_flare.stat_summary is not None and res_flare.stat_summary.eff_crit_chance_pct < 15.0:
            self.assertNotIn("primed_target_cracker", flare_mod_ids)
            self.assertNotIn("target_cracker", flare_mod_ids)
            self.assertNotIn("hollow_point", flare_mod_ids)

        # End-to-end: Default SP recommendation on Kuva Nukor must never pair non-flat-CC arcane with bare CD at <15% CC
        res_auto = optimize_sp_baseline_build(ev_nukor)
        auto_mod_ids = {s.mod.id for s in res_auto.mods}
        if res_auto.arcane is None or not repo.has_flat_cc_arcane(
            arcane_id=res_auto.arcane.id,
            arcane_name_en=res_auto.arcane.name_en,
            arcane_name_zh=res_auto.arcane.name_zh,
        ):
            if res_auto.stat_summary is not None and res_auto.stat_summary.eff_crit_chance_pct < 15.0:
                self.assertNotIn("primed_target_cracker", auto_mod_ids)
                self.assertNotIn("target_cracker", auto_mod_ids)
                self.assertNotIn("hollow_point", auto_mod_ids)

    def test_base_damage_with_arcane_dilution_penalty(self) -> None:
        repo = BuildRulesRepository.instance()
        pen_with_bd = repo.get_dilution_multiplier(
            mod_ids=["serration", "vital_sense"],
            elemental_mod_count=2,
            arcane_damage_bonus=3.6,
            has_gunco_or_co=False,
            weapon_class="rifle",
        )
        pen_without_bd = repo.get_dilution_multiplier(
            mod_ids=["galvanized_aptitude", "vital_sense"],
            elemental_mod_count=2,
            arcane_damage_bonus=3.6,
            has_gunco_or_co=True,
            weapon_class="rifle",
        )
        self.assertLess(pen_with_bd, 1.0)
        self.assertAlmostEqual(pen_without_bd, 1.0)

    def test_v14_aoe_no_gunco_hunter_munitions_cc_gate_and_fire_rate_soft_cap(self) -> None:
        from src.build_sp_engine import optimize_sp_baseline_build

        repo = BuildRulesRepository.instance()
        # 1. AoE radial no-GunCO rule
        self.assertAlmostEqual(repo.get_aoe_gunco_penalty_multiplier(True), 0.4)
        self.assertAlmostEqual(repo.get_aoe_gunco_penalty_multiplier(False), 1.0)
        ev_bramma = RivenEvaluation(
            weapon_name="赤毒·布拉玛",
            weapon_name_en="Kuva Bramma",
            weapon_slug="kuva_bramma",
            weapon_class="rifle",
            disposition=0.65,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.35,
            weapon_crit_mult=2.1,
            weapon_status_chance=0.21,
        )
        m_gunco = ModDef("galvanized_aptitude", "镀层 步枪才能", "Galvanized Aptitude", status_chance=0.80, co_per_status=0.80)
        sc_bramma_base, _, _ = _score_build(ev_bramma, None, [], None, SCENARIO_STEEL_PATH)
        sc_bramma_gunco, _, _ = _score_build(ev_bramma, None, [m_gunco], None, SCENARIO_STEEL_PATH)
        self.assertLess(sc_bramma_gunco, sc_bramma_base)
        res_bramma = optimize_sp_baseline_build(ev_bramma)
        self.assertNotIn("galvanized_aptitude", {s.mod.id for s in res_bramma.mods})

        # 2. Hunter Munitions < 40% effective CC penalty
        self.assertTrue(repo.is_hunter_munitions_mod(name_en="Hunter Munitions"))
        self.assertTrue(repo.is_hunter_munitions_mod(name_zh="猎人战利品"))
        self.assertAlmostEqual(repo.get_hunter_munitions_penalty_multiplier(0.25), 0.2)
        self.assertAlmostEqual(repo.get_hunter_munitions_penalty_multiplier(0.45), 1.0)
        ev_low_cc = RivenEvaluation(
            weapon_name="低暴步枪",
            weapon_name_en="Low Crit Rifle",
            weapon_slug="low_crit_rifle",
            weapon_class="rifle",
            disposition=1.0,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.12,
            weapon_crit_mult=2.0,
            weapon_status_chance=0.30,
        )
        m_hm = ModDef("hunter_munitions", "猎人战利品", "Hunter Munitions", hunter_munitions=True)
        sc_low_base, _, _ = _score_build(ev_low_cc, None, [], None, SCENARIO_STEEL_PATH)
        sc_low_hm, _, _ = _score_build(ev_low_cc, None, [m_hm], None, SCENARIO_STEEL_PATH)
        self.assertLess(sc_low_hm, sc_low_base)

        # 3. Fire-rate soft cap (> +110% smooth diminishing returns without negative-DPS cliff)
        self.assertAlmostEqual(repo.get_fire_rate_soft_cap_multiplier(0.90), 1.0)
        self.assertAlmostEqual(repo.get_fire_rate_soft_cap_multiplier(1.10), 1.0)
        m145 = repo.get_fire_rate_soft_cap_multiplier(1.45)
        m220 = repo.get_fire_rate_soft_cap_multiplier(2.20)
        self.assertLess(m145, 1.0)
        self.assertLess(m220, m145)
        # Adding fire rate above soft cap remains positive (no -14.9% cliff), but with diminishing marginal slope
        self.assertGreater((1.0 + 1.92) * repo.get_fire_rate_soft_cap_multiplier(1.92), (1.0 + 1.10) * 1.0)
        m_va = ModDef("vile_acceleration", "卑劣加速", "Vile Acceleration", fire_rate=0.90, damage=-0.15)
        m_shred = ModDef("primed_shred", "撕裂 Prime", "Primed Shred", fire_rate=0.55, punch_through=2.2)
        sc_one_fr, _, _ = _score_build(ev_bramma, None, [m_va], None, SCENARIO_STEEL_PATH)
        sc_two_fr, _, _ = _score_build(ev_bramma, None, [m_va, m_shred], None, SCENARIO_STEEL_PATH)
        self.assertGreater(sc_two_fr, sc_one_fr)

    def test_v15_conditional_crit_melee_crit_cap_influence_default_and_magnum_force(self) -> None:
        from src.build_sp_engine import optimize_sp_baseline_build

        repo = BuildRulesRepository.instance()
        # 1. Conditional crit/CD mods (Hydraulic Crosshairs / Argon Scope / Laser Sight / Sharpened Bullets / Bladed Rounds) -> 0.50 efficiency
        for name in (
            "Hydraulic Crosshairs", "液压准心", "Argon Scope", "氩格瞄具", "Laser Sight", "激光瞄准",
            "Sharpened Bullets", "尖锐子弹", "Bladed Rounds", "尖刃弹头", "Shrapnel Shot", "破片射击",
        ):
            self.assertTrue(repo.is_conditional_crit_mod(name_en=name, name_zh=name))
            self.assertAlmostEqual(repo.get_conditional_crit_efficiency(name_en=name, name_zh=name), 0.50)
        ev_pistol = RivenEvaluation(
            weapon_name="雷克斯 Prime",
            weapon_name_en="Lex Prime",
            weapon_slug="lex_prime",
            weapon_class="pistol",
            disposition=1.1,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.25,
            weapon_crit_mult=2.2,
            weapon_status_chance=0.25,
        )
        m_hc = ModDef("hydraulic_crosshairs", "液压准心", "Hydraulic Crosshairs", crit_chance=1.35)
        m_steady_cc = ModDef("pistol_gambit", "手枪精通", "Pistol Gambit", crit_chance=1.35)
        sc_hc, _, _ = _score_build(ev_pistol, None, [m_hc], None, SCENARIO_STEEL_PATH)
        sc_steady, _, _ = _score_build(ev_pistol, None, [m_steady_cc], None, SCENARIO_STEEL_PATH)
        self.assertGreater(sc_steady, sc_hc)

        # 2. Melee crit stacking cap (<= 2) & default Melee Influence over Melee Retaliation (Thalys / 大力士)
        self.assertAlmostEqual(repo.get_melee_crit_stacking_penalty_multiplier(2), 1.0)
        self.assertLess(repo.get_melee_crit_stacking_penalty_multiplier(3), 0.5)
        ev_thalys = RivenEvaluation(
            weapon_name="大力士",
            weapon_name_en="Thalys",
            weapon_slug="thalys",
            weapon_class="melee",
            disposition=0.8,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.26,
            weapon_crit_mult=2.4,
            weapon_status_chance=0.24,
        )
        res_thalys = optimize_sp_baseline_build(ev_thalys)
        thalys_ids = {s.mod.id for s in res_thalys.mods}
        stack_cc_cnt = sum(
            1 for s in res_thalys.mods if repo.is_melee_stacking_crit_mod(s.mod.name_en, s.mod.name_zh, s.mod.id)
        )
        self.assertLessEqual(stack_cc_cnt, 2)
        self.assertIsNotNone(res_thalys.arcane)
        self.assertEqual(res_thalys.arcane.id, "melee_influence")
        self.assertNotEqual(res_thalys.arcane.id, "melee_retaliation")
        self.assertNotEqual(thalys_ids & {"galvanized_steel", "blood_rush", "gladiator_might"}, {"galvanized_steel", "blood_rush", "gladiator_might"})

        # 3. Secondary Magnum Force penalized with damage arcane / Galvanized Shot & excluded on Kuva Nukor
        self.assertTrue(repo.is_negative_accuracy_damage_mod(name_en="Magnum Force", name_zh="重装火力", mod_id="magnum_force"))
        self.assertLess(
            repo.get_negative_accuracy_damage_penalty_multiplier(
                has_neg_acc_mod=True, arcane_damage_bonus=3.6, has_gunco=True
            ),
            0.5,
        )
        ev_nukor = RivenEvaluation(
            weapon_name="赤毒·努寇微波枪",
            weapon_name_en="Kuva Nukor",
            weapon_slug="kuva_nukor",
            weapon_class="pistol",
            disposition=0.5,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.07,
            weapon_crit_mult=5.0,
            weapon_status_chance=0.50,
        )
        res_nukor = optimize_sp_baseline_build(ev_nukor)
        nukor_ids = {s.mod.id for s in res_nukor.mods}
        self.assertNotIn("magnum_force", nukor_ids)
        self.assertNotIn("sharpened_bullets", nukor_ids)
        self.assertNotIn("hydraulic_crosshairs", nukor_ids)

        ev_cycron = RivenEvaluation(
            weapon_name="信条·循环离子枪",
            weapon_name_en="Tenet Cycron",
            weapon_slug="tenet_cycron",
            weapon_class="pistol",
            disposition=0.65,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.20,
            weapon_crit_mult=2.4,
            weapon_status_chance=0.40,
        )
        res_cycron = optimize_sp_baseline_build(ev_cycron)
        cycron_ids = {s.mod.id for s in res_cycron.mods}
        self.assertNotIn("hydraulic_crosshairs", cycron_ids)
        self.assertNotIn("sharpened_bullets", cycron_ids)

    def test_weapon_menu_excludes_companion_weapons_and_splits_melee_subcats(self) -> None:
        from src.build_optimizer import (
            _load_variant_families,
            categorize_weapons_for_menu,
            is_companion_or_sentinel_weapon,
            list_warframe_and_companion_menu_entries,
            pick_family_menu_representative,
        )

        by_fam, _ = _load_variant_families()
        all_ws = [
            pick_family_menu_representative(v) for v in by_fam.values() if v
        ] + list_warframe_and_companion_menu_entries()
        tree = categorize_weapons_for_menu(all_ws, lang="zh_CN")
        by_top = {top: {sub: [w.slug for w in items] for sub, items in subs} for top, subs in tree}

        # 1. Sentinel/companion weapons MUST NOT appear in Primary / Secondary / Melee
        player_slugs = set()
        for top_lbl in ("主手武器", "副手武器", "近战武器"):
            for slugs in by_top[top_lbl].values():
                player_slugs.update(slugs)
        for bad in (
            "deconstructor_prime", "verglas_prime", "sweeper_prime",
            "burst_laser_prime", "batoten", "akaten", "lacerten",
            "vulcax", "artax", "helstrum", "tazicor", "deth_machine_rifle_prime",
        ):
            self.assertNotIn(bad, player_slugs)
            self.assertTrue(is_companion_or_sentinel_weapon(bad))

        # 2. Glaive & Redeemer separated into 战刃 (投掷) vs 枪刃
        melee_subs = by_top["近战武器"]
        self.assertTrue("glaive" in melee_subs["战刃 (投掷)"] or "glaive_prime" in melee_subs["战刃 (投掷)"])
        self.assertIn("xoris", melee_subs["战刃 (投掷)"])
        self.assertTrue("redeemer" in melee_subs["枪刃"] or "redeemer_prime" in melee_subs["枪刃"])
        self.assertIn("stropha", melee_subs["枪刃"])
        self.assertNotIn("redeemer_prime", melee_subs["战刃 (投掷)"])
        self.assertNotIn("glaive_prime", melee_subs["枪刃"])

        # 3. Zaw, Sword & Shield, Nunchaku separated out of 杂项; 杂项 heavily compressed
        # AND families prefer BASE weapon when it exists (Silva & Aegis, Cobra & Crane, Burston),
        # falling back to variant only when no base exists (Kuva Bramma, Tenet Agendus)!
        self.assertIn("sepfahn", melee_subs["Zaw / 模块化"])
        self.assertIn("plague_kripath", melee_subs["Zaw / 模块化"])
        self.assertIn("silva_and_aegis", melee_subs["剑盾"])
        self.assertNotIn("silva_aegis_prime", melee_subs["剑盾"])
        self.assertIn("cobra_and_crane", melee_subs["剑盾"])
        self.assertNotIn("cobra_crane_prime", melee_subs["剑盾"])
        self.assertIn("tenet_agendus", melee_subs["剑盾"])
        self.assertIn("burston", player_slugs)
        self.assertNotIn("burston_prime", player_slugs)
        self.assertIn("kuva_bramma", player_slugs)
        self.assertIn("shaku", melee_subs["双节棍"])
        self.assertIn("sheev", melee_subs["轻刃"])
        self.assertIn("arum_spinosa", melee_subs["拳套/武扇"])
        self.assertLessEqual(len(melee_subs["杂项"]), 5)

        # 4. Rauta & Rauta Prime both classify as Shotgun (never Rifle)
        from src.build_optimizer import classify_weapon_menu_bucket

        self.assertEqual(classify_weapon_menu_bucket("rauta", "Rauta", "shotgun"), ("primary", "shotgun"))
        self.assertEqual(classify_weapon_menu_bucket("rauta_prime", "Rauta Prime", "rifle"), ("primary", "shotgun"))
        self.assertIn("rauta", by_top["主手武器"]["霰弹枪"])
        self.assertNotIn("rauta_prime", by_top["主手武器"]["步枪"])

        # 5. Primary & Secondary menus both have dedicated 组合枪 / 模块化 (Kitgun) subcategory
        self.assertIn("组合枪 / 模块化", by_top["主手武器"])
        self.assertIn("组合枪 / 模块化", by_top["副手武器"])
        for kg in ("catchmoon", "gaze", "rattleguts", "sporelacer", "tombfinger", "vermisplicer"):
            self.assertIn(kg, by_top["主手武器"]["组合枪 / 模块化"])
            self.assertIn(kg, by_top["副手武器"]["组合枪 / 模块化"])

        # 6. Secondary shotgun pistols MUST be in 副手武器 -> 霰弹枪, NEVER in 主手武器
        pri_all = {slug for slugs in by_top["主手武器"].values() for slug in slugs}
        sec_shotguns = set(by_top["副手武器"]["霰弹枪"])
        for sec_sg in (
            "twin_kohmak", "twin_rogga", "kohmak", "brakk",
            "detron", "euphona_prime", "bronco", "akbronco", "pyrana",
        ):
            self.assertNotIn(sec_sg, pri_all, f"Secondary shotgun {sec_sg} leaked into 主手武器!")
            self.assertIn(sec_sg, sec_shotguns, f"Secondary shotgun {sec_sg} missing from 副手武器 -> 霰弹枪!")

    def test_ocucor_sp_build_prioritizes_sentient_surge_augment(self) -> None:
        from src.build_sp_engine import optimize_sp_baseline_build
        from src.build_updater import BUILD_TIER_SP_READY

        repo = BuildRulesRepository.instance()
        self.assertTrue(
            repo.is_weapon_priority_augment("ocucor", "Ocucor", "Sentient Surge", "Sentient 涌现", "sentient_surge")
        )
        self.assertTrue(
            repo.is_weapon_priority_augment("kuva_sobek", "Kuva Sobek", "Acid Shells", "酸性弹药", "acid_shells")
        )
        self.assertTrue(
            repo.is_weapon_priority_augment("kuva_ogris", "Kuva Ogris", "Nightwatch Napalm", "夜巡燃烧弹", "nightwatch_napalm")
        )
        self.assertTrue(
            repo.is_weapon_priority_augment("jat_kittag", "Jat Kittag", "Vulcan Blitz", "火神闪击", "vulcan_blitz")
        )
        # Hek includes Scattered Justice, while Kuva Hek MUST be excluded!
        self.assertTrue(
            repo.is_weapon_priority_augment("hek", "Hek", "Scattered Justice", "散射正义", "scattered_justice", weapon_name_zh="海克")
        )
        self.assertFalse(
            repo.is_weapon_priority_augment("kuva_hek", "Kuva Hek", "Scattered Justice", "散射正义", "scattered_justice", weapon_name_zh="赤毒·海克")
        )

        cases = [
            ("视使之触", "Ocucor", "ocucor", "pistol", 0.16, 1.8, 0.24, "sentient_surge"),
            ("赤毒·鳄神", "Kuva Sobek", "kuva_sobek", "shotgun", 0.17, 2.0, 0.30, "acid_shells"),
            ("赤毒·食人女魔", "Kuva Ogris", "kuva_ogris", "rifle", 0.09, 2.0, 0.47, "nightwatch_napalm"),
            ("毒囊双枪", "Catabolyst", "catabolyst", "pistol", 0.11, 2.9, 0.39, "critical_mutation"),
            ("喷射战锤", "Jat Kittag", "jat_kittag", "melee", 0.25, 2.0, 0.25, "vulcan_blitz"),
            ("海克", "Hek", "hek", "shotgun", 0.10, 2.0, 0.25, "scattered_justice"),
        ]
        for zh, en, slug, cls, cc, cd, sc, expected_mod in cases:
            ev = RivenEvaluation(
                weapon_name=zh,
                weapon_name_en=en,
                weapon_slug=slug,
                weapon_class=cls,
                disposition=1.0,
                disposition_source="database",
                combo_pattern="0+0-",
                overall_grade="?",
                overall_roll_pct=None,
                weapon_crit_chance=cc,
                weapon_crit_mult=cd,
                weapon_status_chance=sc,
            )
            res = optimize_sp_baseline_build(ev, tier=BUILD_TIER_SP_READY)
            self.assertIn(expected_mod, {s.mod.id for s in res.mods}, f"{en} missing priority augment {expected_mod}")

        ev_kuva_hek = RivenEvaluation(
            weapon_name="赤毒·海克",
            weapon_name_en="Kuva Hek",
            weapon_slug="kuva_hek",
            weapon_class="shotgun",
            disposition=0.75,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.23,
            weapon_crit_mult=2.2,
            weapon_status_chance=0.13,
        )
        res_kuva_hek = optimize_sp_baseline_build(ev_kuva_hek, tier=BUILD_TIER_SP_READY)
        self.assertNotIn("scattered_justice", {s.mod.id for s in res_kuva_hek.mods})

    def test_incarnon_overrides_apply_in_sp_ready_and_stay_base_in_starter(self) -> None:
        from src.build_sp_engine import optimize_sp_baseline_build
        from src.build_updater import BUILD_TIER_SP_READY, BUILD_TIER_STARTER

        repo = BuildRulesRepository.instance()
        for w_slug, w_en, exp_cc in (
            ("torid", "Torid", 0.43),
            ("burston_prime", "Burston Prime", 0.34),
            ("latron_prime", "Latron Prime", 0.48),
            ("dual_toxocyst", "Dual Toxocyst", 0.36),
        ):
            ov = repo.get_incarnon_override(w_slug, w_en)
            self.assertIsNotNone(ov)
            self.assertAlmostEqual(float(ov["base_cc"]), exp_cc)

        ev_torid = RivenEvaluation(
            weapon_name="托里德",
            weapon_name_en="Torid",
            weapon_slug="torid",
            weapon_class="rifle",
            disposition=1.3,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.15,
            weapon_crit_mult=2.0,
            weapon_status_chance=0.41,
        )
        # Normal Steel Path -> uses Torid Incarnon form (43% base CC -> >100% final CC with crit mod!)
        res_sp = optimize_sp_baseline_build(ev_torid, tier=BUILD_TIER_SP_READY)
        self.assertIsNotNone(res_sp.stat_summary)
        self.assertGreater(res_sp.stat_summary.eff_crit_chance_pct, 100.0)
        self.assertTrue(any("灵化进化" in line for line in res_sp.rationale_zh))

        # Starter tier -> stays on base 15% CC (no Incarnon override!)
        res_starter = optimize_sp_baseline_build(ev_torid, tier=BUILD_TIER_STARTER)
        self.assertIsNotNone(res_starter.stat_summary)
        self.assertLess(res_starter.stat_summary.eff_crit_chance_pct, 50.0)

        # Explicit 'standard' archetype on SP -> still honors Incarnon evolutions (switching Evo IV updates stats!)
        res_std = optimize_sp_baseline_build(ev_torid, tier=BUILD_TIER_SP_READY, archetype="standard")
        res_std_stat = optimize_sp_baseline_build(
            ev_torid, tier=BUILD_TIER_SP_READY, archetype="standard", incarnon_evos={"evo_4": "elemental_balance"}
        )
        res_inc = optimize_sp_baseline_build(ev_torid, tier=BUILD_TIER_SP_READY, archetype="incarnon_meta")
        self.assertGreater(res_std.stat_summary.eff_crit_chance_pct, 90.0)
        self.assertLess(res_std_stat.stat_summary.eff_crit_chance_pct, res_std.stat_summary.eff_crit_chance_pct)
        self.assertGreater(res_inc.stat_summary.eff_crit_chance_pct, 100.0)

        # Switching Evo IV perks on Torid changes effective base_cc / base_sc & UI displayed stats cleanly!
        ev_def = repo.resolve_incarnon_effective_stats("torid", "Torid")
        ev_crit = repo.resolve_incarnon_effective_stats("torid", "Torid", {"evo_4": "commodores_fortune"})
        ev_stat = repo.resolve_incarnon_effective_stats("torid", "Torid", {"evo_4": "elemental_balance"})
        self.assertAlmostEqual(ev_def["base_cc"], 0.43)
        self.assertAlmostEqual(ev_def["base_sc"], 0.43)
        self.assertAlmostEqual(ev_crit["base_cc"], 0.50)
        self.assertAlmostEqual(ev_crit["base_sc"], 0.35)
        self.assertAlmostEqual(ev_stat["base_cc"], 0.35)
        self.assertAlmostEqual(ev_stat["base_sc"], 0.50)

        # UI integration: compact Incarnon Evo button visible in SP, hidden in Starter; switching Evo IV updates stats & respects 60/60 cap + clean #9 Exilus
        from PyQt6.QtWidgets import QApplication
        from src.build_optimizer_dialog import BuildOptimizerDialog
        from src.settings_manager import UserSettings

        app = QApplication.instance() or QApplication([])
        dlg = BuildOptimizerDialog(UserSettings(), lang="zh_CN")
        try:
            dlg.show_practice_mode("torid")
            app.processEvents()
            self.assertFalse(dlg._btn_incarnon_evos.isHidden())
            self.assertIn("自动推荐", dlg._btn_incarnon_evos.text())
            self.assertIsNone(dlg._selected_exilus_id)
            used_cap, max_cap, _pol = dlg._compute_capacity_summary(
                dlg._last_result, {s.mod.id: s.mod for s in dlg._last_result.mods}
            )
            self.assertLessEqual(used_cap, max_cap)
            cc_default = dlg._last_result.stat_summary.eff_crit_chance_pct
            sc_default = dlg._last_result.stat_summary.eff_status_chance_pct

            dlg.set_incarnon_evolutions({"evo_4": "commodores_fortune"})
            app.processEvents()
            self.assertIn("已自定义", dlg._btn_incarnon_evos.text())
            self.assertIn("准将沐福", dlg._lbl_rationale_body.text())
            cc_fortune = dlg._last_result.stat_summary.eff_crit_chance_pct
            self.assertGreater(cc_fortune, cc_default)

            dlg.set_incarnon_evolutions({"evo_4": "elemental_balance"})
            app.processEvents()
            sc_elem = dlg._last_result.stat_summary.eff_status_chance_pct
            cc_elem = dlg._last_result.stat_summary.eff_crit_chance_pct
            self.assertGreater(sc_elem, sc_default)
            self.assertLess(cc_elem, cc_fortune)

            # Starter tier hides Incarnon Evo button and stays on base 15% CC
            dlg._set_build_tier(BUILD_TIER_STARTER)
            app.processEvents()
            self.assertTrue(dlg._btn_incarnon_evos.isHidden())
            self.assertLess(dlg._last_result.stat_summary.eff_crit_chance_pct, 50.0)
        finally:
            dlg.close()

    def test_all_incarnon_weapons_coverage_and_laetum_non_crit_vs_crit_evo4(self) -> None:
        from src.build_sp_engine import optimize_sp_baseline_build
        from src.build_updater import BUILD_TIER_SP_READY

        repo = BuildRulesRepository.instance()
        # 1. Verify full coverage: 5 Zariman originals + representative Primary / Secondary / Melee Incarnon Genesis families
        must_hit = (
            ("laetum", "Laetum"),
            ("phenmor", "Phenmor"),
            ("felarx", "Felarx"),
            ("innodem", "Innodem"),
            ("praedos", "Praedos"),
            ("braton_prime", "Braton Prime"),
            ("mk1_braton", "MK1-Braton"),
            ("braton_vandal", "Braton Vandal"),
            ("burston_prime", "Burston Prime"),
            ("latron_prime", "Latron Prime"),
            ("strun_prime", "Strun Prime"),
            ("torid", "Torid"),
            ("lex_prime", "Lex Prime"),
            ("dual_toxocyst", "Dual Toxocyst"),
            ("furis", "Furis"),
            ("prisma_skana", "Prisma Skana"),
            ("ceramic_dagger", "Ceramic Dagger"),
            ("dual_ichor", "Dual Ichor"),
            ("sancti_magistar", "Sancti Magistar"),
            ("ack_and_brunt", "Ack & Brunt"),
            ("hate", "Hate"),
            ("okina_prime", "Okina Prime"),
            ("onos", "Onos"),
            ("ruvox", "Ruvox"),
            ("thalys", "Thalys"),
        )
        for slug, en in must_hit:
            ov = repo.get_incarnon_override(slug, en)
            self.assertIsNotNone(ov, f"Missing Incarnon evolution entry for {en} ({slug})")
            evos = ov.get("evolutions") or {}
            self.assertIn("evo_2", evos)
            self.assertIn("evo_3", evos)
            self.assertIn("evo_4", evos)

        # Ensure short family 'bo' does NOT falsely match 'kuva_bramma' or 'sobek'
        self.assertIsNotNone(repo.get_incarnon_override("bo_prime", "Bo Prime"))
        self.assertIsNone(repo.get_incarnon_override("kuva_sobek", "Kuva Sobek"))
        self.assertIsNone(repo.get_incarnon_override("kuva_bramma", "Kuva Bramma"))

        # 1b. Verify 5 Zariman originals have Evo V (4 selectable tiers: Evo II/III/IV/V),
        #     while Circuit Genesis adapters (e.g. Torid, Burston) have 3 selectable tiers (Evo II/III/IV)
        for z_slug, z_en in (("laetum", "Laetum"), ("phenmor", "Phenmor"), ("felarx", "Felarx"), ("innodem", "Innodem"), ("praedos", "Praedos")):
            z_evos = (repo.get_incarnon_override(z_slug, z_en) or {}).get("evolutions") or {}
            self.assertIn("evo_5", z_evos, f"Zariman original {z_en} missing evo_5")
        for c_slug, c_en in (("torid", "Torid"), ("burston_prime", "Burston Prime")):
            c_evos = (repo.get_incarnon_override(c_slug, c_en) or {}).get("evolutions") or {}
            self.assertNotIn("evo_5", c_evos, f"Circuit Genesis {c_en} should only have Evo II/III/IV")

        # 2. Laetum: default Evo IV ('elemental_excess') + Evo V ('devouring_attrition' non-crit 2000%)
        #    vs Crit Evo IV ('caparison_of_fury') + Evo V ('overwhelming_attrition')
        ev_laetum = RivenEvaluation(
            weapon_name="奏凯",
            weapon_name_en="Laetum",
            weapon_slug="laetum",
            weapon_class="pistol",
            disposition=0.6,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.22,
            weapon_crit_mult=2.2,
            weapon_status_chance=0.22,
        )
        res_non_crit = optimize_sp_baseline_build(
            ev_laetum,
            tier=BUILD_TIER_SP_READY,
            incarnon_evos={"evo_4": "elemental_excess", "evo_5": "devouring_attrition"},
        )
        res_crit = optimize_sp_baseline_build(
            ev_laetum,
            tier=BUILD_TIER_SP_READY,
            incarnon_evos={"evo_4": "caparison_of_fury", "evo_5": "overwhelming_attrition"},
        )
        # Non-crit 2000% build avoids ALL +Crit Chance mods (including hybrid Caustic Fortuity) and Heavy Warhead!
        non_crit_ids = {s.mod.id for s in res_non_crit.mods}
        self.assertNotIn("primed_pistol_gambit", non_crit_ids)
        self.assertNotIn("creeping_bullseye", non_crit_ids)
        self.assertNotIn("caustic_fortuity", non_crit_ids)
        self.assertNotIn("heavy_warhead", non_crit_ids)
        self.assertTrue(all(s.mod.crit_chance <= 0.0 for s in res_non_crit.mods))
        self.assertGreater(
            res_crit.stat_summary.eff_crit_chance_pct,
            res_non_crit.stat_summary.eff_crit_chance_pct + 20.0,
        )

    def test_codex_mod_auto_syncs_to_optimizer_pool_with_umbra_polarity_and_reoptimize(self) -> None:
        from src.build_optimizer import (
            calc_effective_drain,
            get_mod_pool,
            lookup_mod_polarity_and_drain,
            reload_optimizer_catalog,
        )
        from src.build_sp_engine import optimize_around_pinned_mods
        from src.mod_drop_data import ModDropRepository, ModRecord

        # 1. Existing Kinbound Umbra pistol Mods in Codex auto-sync into pistol optimizer pool!
        reload_optimizer_catalog()
        pistol_pool = get_mod_pool("pistol", optimizer_only=False)
        pistol_ids = {m.id for m in pistol_pool}
        self.assertIn("kinbound_hornet_strike", pistol_ids)
        self.assertIn("kinbound_gunslinger", pistol_ids)

        # 2. Simulate adding a brand-new future AP_UMBRA pistol Mod to ModDropRepository & reloading!
        repo = ModDropRepository.instance()
        orig_records = list(repo.list_mods())
        synthetic_umbra = ModRecord(
            name_en="Umbral Test Barrel",
            name_zh="暗影 测试枪管",
            slug="umbral_test_barrel",
            mod_type="Secondary Mod",
            polarity="AP_UMBRA",
            drain=16,
            stats_zh="+150% 伤害 · +45% 射速",
            stats_en="+150% Damage · +45% Fire Rate",
        )
        try:
            repo.set_records_for_testing(orig_records + [synthetic_umbra])
            reload_optimizer_catalog()

            updated_pool = get_mod_pool("pistol", optimizer_only=False)
            found = next((m for m in updated_pool if m.id == "umbral_test_barrel"), None)
            self.assertIsNotNone(found)
            self.assertEqual(found.name_zh, "暗影 测试枪管")
            self.assertAlmostEqual(found.damage, 1.50, places=2)
            self.assertAlmostEqual(found.fire_rate, 0.45, places=2)

            # Polarity & capacity calculation work cleanly for AP_UMBRA
            pol, drain = lookup_mod_polarity_and_drain(found.name_en, found.name_zh, found.id)
            self.assertEqual(pol, "umbra")
            self.assertEqual(drain, 16)
            self.assertEqual(calc_effective_drain(drain, polarized=True), 8)

            # Manual pinning + '围绕已改重配' preserves the brand-new AP_UMBRA Mod untouched!
            ev_lex = RivenEvaluation(
                weapon_name="雷克斯 Prime",
                weapon_name_en="Lex Prime",
                weapon_slug="lex_prime",
                weapon_class="pistol",
                disposition=1.1,
                disposition_source="database",
                combo_pattern="0+0-",
                overall_grade="?",
                overall_roll_pct=None,
                weapon_crit_chance=0.25,
                weapon_crit_mult=2.2,
                weapon_status_chance=0.25,
            )
            reopt = optimize_around_pinned_mods(ev_lex, ["umbral_test_barrel"])
            self.assertIn("umbral_test_barrel", {s.mod.id for s in reopt.mods})
            self.assertEqual(len(reopt.mods), 8)
        finally:
            repo.set_records_for_testing(orig_records)
            reload_optimizer_catalog()

    def test_conclave_pvp_mods_excluded_from_optimizer_pools_but_kept_in_codex(self) -> None:
        from src.build_optimizer import get_mod_pool, reload_optimizer_catalog
        from src.mod_drop_data import ModDropRepository, ModRecord

        repo = ModDropRepository.instance()
        orig_records = list(repo.list_mods())

        # 1. Real Conclave-only Mods remain in Mod Codex, but MUST NOT appear in optimizer pools
        reload_optimizer_catalog()
        all_opt_ids = set()
        for w_cls in ("rifle", "shotgun", "pistol", "melee"):
            all_opt_ids.update(m.id for m in get_mod_pool(w_cls, optimizer_only=False))
        for pvp_id in ("apex_predator", "blind_shot", "comet_rounds", "counterweight", "crash_shot"):
            self.assertNotIn(pvp_id, all_opt_ids, f"Conclave PvP Mod {pvp_id} leaked into optimizer pool!")
        self.assertTrue(any(r.name_en == "Comet Rounds" for r in orig_records))

        # 2. Synthetic PvP mods tagged via unique_name='/PvPMods/' or is_conclave=True are also strictly blocked
        pvp_by_flag = ModRecord(
            name_en="Conclave Flagged Rifle",
            name_zh="武形秘仪 标记步枪",
            slug="conclave_flagged_rifle",
            mod_type="Primary Mod",
            is_conclave=True,
            stats_en="+500% Damage",
        )
        pvp_by_path = ModRecord(
            name_en="Conclave Path Pistol",
            name_zh="武形秘仪 路径手枪",
            slug="conclave_path_pistol",
            mod_type="Secondary Mod",
            unique_name="/Lotus/Upgrades/Mods/PvPMods/Pistol/ConclavePathPistol",
            stats_en="+500% Damage",
        )
        try:
            repo.set_records_for_testing(orig_records + [pvp_by_flag, pvp_by_path])
            reload_optimizer_catalog()
            self.assertNotIn("conclave_flagged_rifle", {m.id for m in get_mod_pool("rifle", optimizer_only=False)})
            self.assertNotIn("conclave_path_pistol", {m.id for m in get_mod_pool("pistol", optimizer_only=False)})
        finally:
            repo.set_records_for_testing(orig_records)
            reload_optimizer_catalog()

    def test_kinbound_umbra_set_bonus_at_2_pieces_and_not_at_1_piece(self) -> None:
        from src.build_optimizer import (
            SCENARIO_STEEL_PATH,
            _score_build,
            compute_build_stat_summary,
            get_mod_pool,
            reload_optimizer_catalog,
        )

        reload_optimizer_catalog()
        rules = BuildRulesRepository.instance()
        # 1 piece -> no set bonus; duplicate same mod -> still 1 distinct piece -> no set bonus
        ev_1 = rules.evaluate_active_mod_sets(["kinbound_hornet_strike"])
        ev_dup = rules.evaluate_active_mod_sets(["kinbound_hornet_strike", "kinbound_hornet_strike"])
        self.assertEqual(len(ev_1["active_sets"]), 0)
        self.assertEqual(len(ev_dup["active_sets"]), 0)
        self.assertAlmostEqual(ev_1["damage"], 0.0)

        # 2 distinct pieces -> Kinbound 2/2 set bonus (+55% DMG, +33% Fire Rate)
        ev_2 = rules.evaluate_active_mod_sets(["kinbound_hornet_strike", "kinbound_gunslinger"])
        self.assertEqual(len(ev_2["active_sets"]), 1)
        self.assertEqual(ev_2["active_sets"][0]["count"], 2)
        self.assertAlmostEqual(ev_2["damage"], 0.55)
        self.assertAlmostEqual(ev_2["fire_rate"], 0.33)

        # Scoring & Stat Summary reflect 2/2 bonus (> sum of identical non-set mods!)
        ev_laetum = RivenEvaluation(
            weapon_name="奏凯",
            weapon_name_en="Laetum",
            weapon_slug="laetum",
            weapon_class="pistol",
            disposition=0.6,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.12,
            weapon_crit_mult=2.2,
            weapon_status_chance=0.42,
        )
        pistol_by_id = {m.id: m for m in get_mod_pool("pistol", optimizer_only=False)}
        m_khs = pistol_by_id["kinbound_hornet_strike"]
        m_kgs = pistol_by_id["kinbound_gunslinger"]
        m_plain_dmg = ModDef("plain_dmg", "普通伤", "Plain DMG", damage=m_khs.damage)
        m_plain_fr = ModDef("plain_fr", "普通射速", "Plain FR", fire_rate=m_kgs.fire_rate)

        sc_set, _, _ = _score_build(ev_laetum, None, [m_khs, m_kgs], None, SCENARIO_STEEL_PATH)
        sc_plain, _, _ = _score_build(ev_laetum, None, [m_plain_dmg, m_plain_fr], None, SCENARIO_STEEL_PATH)
        self.assertGreater(sc_set, sc_plain * 1.15)

        sum_set = compute_build_stat_summary(ev_laetum, None, [m_khs, m_kgs], None, SCENARIO_STEEL_PATH)
        sum_plain = compute_build_stat_summary(ev_laetum, None, [m_plain_dmg, m_plain_fr], None, SCENARIO_STEEL_PATH)
        self.assertAlmostEqual(sum_set.damage_bonus_pct - sum_plain.damage_bonus_pct, 55.0, places=1)
        self.assertAlmostEqual(sum_set.fire_rate_pct - sum_plain.fire_rate_pct, 33.0, places=1)

        # Steady Hands (-60% Recoil) vs Primed Steady Hands (-85% Recoil) regression check
        from src.build_optimizer import format_mod_stats, get_exilus_pool

        exilus_by_id = {m.id: m for m in get_exilus_pool("pistol")}
        m_sh = exilus_by_id["steady_hands"]
        m_psh = exilus_by_id["primed_steady_hands"]
        self.assertIn("-60%", format_mod_stats(m_sh, "pistol", "zh_CN"))
        self.assertNotIn("-90%", format_mod_stats(m_sh, "pistol", "zh_CN"))
        self.assertIn("-85%", format_mod_stats(m_psh, "pistol", "zh_CN"))

    def test_glaive_xoris_starter_excludes_seismic_wave_and_supports_volatile_quick_return(self) -> None:
        from src.build_sp_engine import optimize_sp_baseline_build
        from src.build_updater import BUILD_TIER_STARTER

        repo = BuildRulesRepository.instance()
        self.assertTrue(repo.is_slam_only_mod(name_en="Seismic Wave", name_zh="震波", mod_id="seismic_wave", slam_dmg=2.0))
        self.assertTrue(repo.should_exclude_slam_mods("heavy_attack"))
        self.assertTrue(repo.should_exclude_slam_mods("standard"))
        self.assertFalse(repo.should_exclude_slam_mods("heavy_slam"))

        ev_xoris = RivenEvaluation(
            weapon_name="驱魔之刃",
            weapon_name_en="Xoris",
            weapon_slug="xoris",
            weapon_class="melee",
            disposition=0.65,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.20,
            weapon_crit_mult=2.0,
            weapon_status_chance=0.18,
        )
        res_starter = optimize_sp_baseline_build(ev_xoris, tier=BUILD_TIER_STARTER)
        starter_ids = {s.mod.id for s in res_starter.mods}
        self.assertNotIn("seismic_wave", starter_ids)
        self.assertIn("volatile_quick_return", starter_ids)

        # Normal Steel Path Xoris (18% SC, forced Electric throw):
        # 1) Must NOT force Viral at 18% SC (< 25% threshold)
        # 2) Prefers Melee Influence + Electric mod + Volatile Quick Return (NOT Melee Retaliation)
        from src.build_updater import BUILD_TIER_SP_READY

        self.assertAlmostEqual(repo.get_min_viral_effective_sc(), 0.25)
        self.assertTrue(repo.is_forced_electric_throw_weapon("xoris", "Xoris"))
        res_sp = optimize_sp_baseline_build(ev_xoris, tier=BUILD_TIER_SP_READY)
        sp_ids = {s.mod.id for s in res_sp.mods}
        self.assertNotIn("seismic_wave", sp_ids)
        self.assertIn("volatile_quick_return", sp_ids)
        self.assertNotIn("病毒", res_sp.active_elements_zh)
        self.assertIsNotNone(res_sp.arcane)
        self.assertEqual(res_sp.arcane.id, "melee_influence")
        self.assertTrue(any(s.mod.element == "electricity" for s in res_sp.mods))

    def test_stale_data_dir_never_shadows_newer_bundled_rules(self) -> None:
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as td:
            stale_dir = Path(td)
            (stale_dir / "build_rules.json").write_text(
                json.dumps({"schema_version": "1.3", "updated_at": "2026-12-23"}),
                encoding="utf-8",
            )
            with patch("src.build_rules.get_data_dir", return_value=stale_dir):
                repo = BuildRulesRepository()
                # Bundled v1.5 in repo/data MUST win over stale v1.3 in runtime data/
                self.assertEqual(repo.schema_version, "1.6")
                self.assertTrue(repo.is_conditional_crit_mod(name_en="Sharpened Bullets"))
                self.assertTrue(repo.is_conditional_crit_mod(name_en="Hydraulic Crosshairs"))

    def test_manual_edit_highlight_and_reoptimize_around_locked_mods(self) -> None:
        from PyQt6.QtWidgets import QApplication, QLabel
        from src.build_optimizer_dialog import BuildOptimizerDialog
        from src.settings_manager import UserSettings

        app = QApplication.instance() or QApplication([])
        dlg = BuildOptimizerDialog(UserSettings(), lang="zh_CN")
        try:
            dlg.show_practice_mode_for_weapon("Burston Prime", "伯斯顿 Prime")
            app.processEvents()
            self.assertEqual(len(dlg._locked_slots), 0)
            self.assertFalse(dlg._btn_reopt_locked.isEnabled())

            # User manually edits slot #2 -> Serration and slot #6 -> Hammer Shot
            dlg.set_slot_mod(2, "serration")
            dlg.set_slot_mod(6, "hammer_shot")
            app.processEvents()
            self.assertEqual(dlg._locked_slots, {2, 6})
            self.assertTrue(dlg._btn_reopt_locked.isEnabled())

            # Highlight badge '🔒 已改' is rendered on locked cards
            locked_badges = [lbl.text() for lbl in dlg.findChildren(QLabel) if "🔒 已改" in lbl.text()]
            self.assertGreaterEqual(len(locked_badges), 2)

            # Click re-optimize around edits -> user's exact slots #2 & #6 MUST be preserved untouched!
            dlg._btn_reopt_locked.click()
            app.processEvents()
            self.assertEqual(dlg._slot_mod_ids[2], "serration")
            self.assertEqual(dlg._slot_mod_ids[6], "hammer_shot")
            self.assertEqual(dlg._locked_slots, {2, 6})
            self.assertEqual(len([m for m in dlg._slot_mod_ids[:8] if m]), 8)
            self.assertIn("已锁定并保留", dlg._lbl_rationale_body.text())

            # Reset restores clean auto recommendation and clears locked slots
            dlg._on_reset_recommended_clicked()
            app.processEvents()
            self.assertEqual(len(dlg._locked_slots), 0)
            self.assertFalse(dlg._btn_reopt_locked.isEnabled())
        finally:
            dlg.close()

    def test_elemental_slot_ordering_matches_warframe_fusion(self) -> None:
        from src.build_optimizer import (
            ModDef,
            OptimizedModSlot,
            _order_slots_by_elemental_combination,
        )
        from src.build_sp_engine import optimize_sp_baseline_build
        from src.build_updater import BUILD_TIER_SP_READY

        # 1. Direct unit check: Cold (#1), Non-elem (#2), Heat (#3), Toxin (#4) with Viral + Heat
        #    MUST reorder to Cold (#1), Non-elem (#2), Toxin (#3), Heat (#4)
        #    so Warframe left-to-right fusion yields Viral + Heat (NOT Blast + Toxin)!
        m_cold = ModDef("crack_shot", "神准射手", "Crack Shot", element="cold", element_value=0.60, weakpoint=1.80)
        m_ms = ModDef("galvanized_diffusion", "镀层 弹头扩散", "Galvanized Diffusion", multishot=2.30)
        m_heat = ModDef("primed_heated_charge", "火焰装填 Prime", "Primed Heated Charge", element="heat", element_value=1.65)
        m_tox = ModDef("pistol_pestilence", "瘟疫手枪", "Pistol Pestilence", element="toxin", element_value=0.60, status_chance=0.60)
        raw_slots = [
            OptimizedModSlot(mod=m_cold, marginal_gain_pct=155.0),
            OptimizedModSlot(mod=m_ms, marginal_gain_pct=140.0),
            OptimizedModSlot(mod=m_heat, marginal_gain_pct=125.0),
            OptimizedModSlot(mod=m_tox, marginal_gain_pct=105.0),
        ]
        ordered = _order_slots_by_elemental_combination(raw_slots, {"viral"}, {"heat"})
        self.assertEqual([s.mod.id for s in ordered], ["crack_shot", "galvanized_diffusion", "pistol_pestilence", "primed_heated_charge"])
        # Marginal gain values stay attached to their own cards
        self.assertEqual([s.marginal_gain_pct for s in ordered], [155.0, 140.0, 105.0, 125.0])

        # 2. End-to-end Laetum Steel Path check: if Viral + Heat are active, both Cold & Toxin appear BEFORE Heat
        ev_laetum = RivenEvaluation(
            weapon_name="奏凯",
            weapon_name_en="Laetum",
            weapon_slug="laetum",
            weapon_class="pistol",
            disposition=0.60,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.22,
            weapon_crit_mult=2.2,
            weapon_status_chance=0.22,
        )
        res = optimize_sp_baseline_build(ev_laetum, tier=BUILD_TIER_SP_READY)
        if "病毒" in res.active_elements_zh and "火焰" in res.active_elements_zh:
            cold_idxs = [i for i, s in enumerate(res.mods) if s.mod.element == "cold"]
            tox_idxs = [i for i, s in enumerate(res.mods) if s.mod.element == "toxin"]
            heat_idxs = [i for i, s in enumerate(res.mods) if s.mod.element == "heat"]
            if cold_idxs and tox_idxs and heat_idxs:
                self.assertLess(max(cold_idxs + tox_idxs), min(heat_idxs))

    def test_physical_plus_tau_functional_combinations_and_co_synergy(self) -> None:
        from src.build_optimizer import (
            OptimizedModSlot,
            _order_slots_by_elemental_combination,
            compute_build_stat_summary,
            evaluate_custom_build_for_riven,
        )

        ev_thalys = RivenEvaluation(
            weapon_name="大力士",
            weapon_name_en="Thalys",
            weapon_slug="thalys",
            weapon_class="melee",
            disposition=0.65,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
            weapon_crit_chance=0.28,
            weapon_crit_mult=2.4,
            weapon_status_chance=0.24,
        )

        # 1. Collision Force (Impact) + Sensate Strike (Tau) -> Bind (束缚), NOT standalone Tau
        res_bind = evaluate_custom_build_for_riven(
            ev_thalys,
            ["collision_force", "condition_overload", "sensate_strike"],
            arcane_id=None,
            use_riven=False,
        )
        self.assertIn("束缚", res_bind.active_elements_zh)
        self.assertIn("Bind", res_bind.active_elements_en)
        self.assertNotIn("Tau", res_bind.active_elements_zh)
        bd_labels = [e_zh for e_zh, _en, _dmg, _pct in res_bind.stat_summary.element_breakdown]
        self.assertIn("束缚", bd_labels)
        self.assertNotIn("Tau", bd_labels)

        # Compare Condition Overload build with vs without Sensate Strike (Bind adds +1 distinct status for CO)
        res_no_tau = evaluate_custom_build_for_riven(
            ev_thalys,
            ["collision_force", "condition_overload"],
            arcane_id=None,
            use_riven=False,
        )
        self.assertGreater(res_bind.total_dps_index, res_no_tau.total_dps_index)
        self.assertGreater(res_bind.stat_summary.damage_bonus_pct, res_no_tau.stat_summary.damage_bonus_pct)

        # 2. Puncture + Tau -> Marrow (穿骨); Slash + Tau -> Rend (撕裂)
        m_punc = ModDef("auger_strike", "螺旋打击", "Auger Strike", ips_type="puncture", ips_value=1.20)
        m_slash = ModDef("buzz_kill", "败兴虐杀", "Buzz Kill", ips_type="slash", ips_value=1.20)
        m_imp = ModDef("collision_force", "冲击巨力", "Collision Force", ips_type="impact", ips_value=1.20)
        m_tau = ModDef("sensate_strike", "感知打击", "Sensate Strike", element="tau", element_value=0.90)
        m_co = ModDef("condition_overload", "异况超量", "Condition Overload", co_per_status=0.80)

        sc_marrow, comps_marrow, rem_marrow = _score_build(ev_thalys, None, [m_punc, m_tau], None, SCENARIO_STEEL_PATH)
        self.assertIn("marrow", comps_marrow)
        self.assertNotIn("tau", rem_marrow)
        self.assertGreater(sc_marrow, 0.0)

        sc_rend, comps_rend, rem_rend = _score_build(ev_thalys, None, [m_slash, m_tau], None, SCENARIO_STEEL_PATH)
        self.assertIn("rend", comps_rend)
        self.assertNotIn("tau", rem_rend)
        self.assertGreater(sc_rend, 0.0)

        # 3. Slot-order priority: first IPS Mod in slot order binds with Tau
        sum_slash_first = compute_build_stat_summary(ev_thalys, None, [m_slash, m_imp, m_tau], None, SCENARIO_STEEL_PATH)
        self.assertIn("撕裂", [z for z, _e, _d, _p in sum_slash_first.element_breakdown])
        sum_imp_first = compute_build_stat_summary(ev_thalys, None, [m_imp, m_slash, m_tau], None, SCENARIO_STEEL_PATH)
        self.assertIn("束缚", [z for z, _e, _d, _p in sum_imp_first.element_breakdown])

        # 4. Slot ordering places paired IPS Mod and Tau Mod adjacent
        raw = [
            OptimizedModSlot(mod=m_imp, marginal_gain_pct=120.0),
            OptimizedModSlot(mod=m_co, marginal_gain_pct=110.0),
            OptimizedModSlot(mod=m_tau, marginal_gain_pct=60.0),
        ]
        ordered = _order_slots_by_elemental_combination(raw, {"bind"}, set())
        self.assertEqual([s.mod.id for s in ordered], ["collision_force", "sensate_strike", "condition_overload"])

    def test_progenitor_valence_combines_after_mod_elements_in_warframe_order(self) -> None:
        from src.build_optimizer import _combine_elements_with_values

        # Mod Cold + Mod Heat + Progenitor Toxin -> Mods fuse FIRST into Blast, Valence Toxin stays Toxin!
        comps, rem, vals = _combine_elements_with_values(
            {"cold": 1.65, "heat": 0.60},
            {},
            innate_base_element="toxin",
            innate_base_value=0.375,
        )
        self.assertEqual(comps, {"blast"})
        self.assertEqual(rem, {"toxin"})
        self.assertIn("blast", vals)
        self.assertIn("toxin", vals)

        # Mod Cold alone + Progenitor Toxin -> Viral!
        comps2, rem2, _ = _combine_elements_with_values(
            {"cold": 1.65},
            {},
            innate_base_element="toxin",
            innate_base_value=0.375,
        )
        self.assertEqual(comps2, {"viral"})
        self.assertEqual(rem2, set())

        # Mod Cold + Mod Toxin + Mod Heat + Progenitor Toxin -> Viral + Heat (Valence merges with Mod Toxin)
        comps3, rem3, _ = _combine_elements_with_values(
            {"cold": 1.65, "toxin": 0.60, "heat": 0.60},
            {},
            innate_base_element="toxin",
            innate_base_value=0.375,
        )
        self.assertEqual(comps3, {"viral"})
        self.assertEqual(rem3, {"heat"})

    def test_non_crit_archetype_syncs_incarnon_evos_and_discovers_viral_heat(self) -> None:
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PyQt6.QtWidgets import QApplication
        from src.build_optimizer_dialog import BuildOptimizerDialog
        from src.evaluator import RivenEvaluator
        from src.riven_parser import RivenParser
        from src.settings_manager import UserSettings

        _app = QApplication.instance() or QApplication([])
        ev = RivenEvaluator().evaluate(
            RivenParser().parse(["奏凯 Sati-croniata", "+115% 多重射击", "+75% 射速", "段位 14 O 18"])
        )
        dlg = BuildOptimizerDialog(settings=UserSettings(), lang="zh_CN")
        try:
            dlg.show_for_card(ev, None)
            dlg._set_build_tier("sp_ready")
            dlg._on_no_riven_toggled(True)
            self.assertEqual(
                dlg.get_active_incarnon_evo_ids(),
                ["", "rapid_wrath", "lethal_rearmament", "caput_mortuum", "overwhelming_attrition"],
            )
            # Switching archetype to non_crit_devour auto-selects Elemental Excess + Devouring Attrition
            # and 2-mod elemental pair lookahead discovers Viral + Heat (never stalling on bare Heat + Bind)
            dlg.set_archetype("non_crit_devour")
            self.assertEqual(
                dlg.get_active_incarnon_evo_ids(),
                ["", "rapid_wrath", "lethal_rearmament", "elemental_excess", "devouring_attrition"],
            )
            mids = set(dlg._slot_mod_ids)
            self.assertTrue(
                bool(mids & {"crack_shot", "frostbite", "deep_freeze"})
                and bool(mids & {"pathogen_rounds", "pistol_pestilence"})
                and bool(mids & {"primed_heated_charge", "heated_charge", "scorch"}),
                f"Expected Viral+Heat in non-crit Laetum build, got: {dlg._slot_mod_ids}",
            )
            # Switching back to auto restores default recommended Incarnon evolutions
            dlg.set_archetype("auto")
            self.assertEqual(
                dlg.get_active_incarnon_evo_ids(),
                ["", "rapid_wrath", "lethal_rearmament", "caput_mortuum", "overwhelming_attrition"],
            )

            # Same archetype <-> Incarnon evolution sync applies to ALL non_crit_2000 weapons (Phenmor & Felarx)
            for w_card, nc_evo5, std_evo5 in (
                ("凤殁 Sati-croniata", "devouring_attrition", "overwhelming_attrition"),
                ("逐枭 Sati-croniata", "devastating_attrition", "mounting_momentum"),
            ):
                ev_w = RivenEvaluator().evaluate(
                    RivenParser().parse([w_card, "+100% 多重射击", "+60% 射速", "段位 14 O 10"])
                )
                dlg.show_for_card(ev_w, None)
                dlg._set_build_tier("sp_ready")
                dlg._on_no_riven_toggled(True)
                # Switching to standard switches away from Devouring/Devastating Attrition to crit-enabled Evo IV/V
                dlg.set_archetype("standard")
                evos_std = dlg.get_active_incarnon_evo_ids()
                self.assertEqual(evos_std[-1], std_evo5, f"{w_card} standard should pick {std_evo5}, got {evos_std}")
                self.assertNotIn("elemental_excess", evos_std)
                # Switching to non_crit_devour selects Elemental Excess + Devouring/Devastating Attrition
                dlg.set_archetype("non_crit_devour")
                evos_nc = dlg.get_active_incarnon_evo_ids()
                self.assertEqual(evos_nc[-1], nc_evo5, f"{w_card} non_crit should pick {nc_evo5}, got {evos_nc}")
                self.assertIn("elemental_excess", evos_nc)
                # Switching back to auto restores default evolutions
                dlg.set_archetype("auto")
                self.assertEqual(dlg.get_active_incarnon_evo_ids()[-1], nc_evo5)
        finally:
            dlg.close()


if __name__ == "__main__":
    unittest.main()
