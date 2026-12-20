"""Unit tests for Normal Steel Path build updater, profile engine, substitutes, and UI mounting."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.build_sp_engine import (
    apply_missing_mod_substitutes,
    classify_weapon_profile,
    optimize_sp_baseline_build,
)
from src.build_updater import (
    BUILD_TIER_SP_READY,
    BUILD_TIER_STARTER,
    WEAPON_PROFILE_AOE,
    WEAPON_PROFILE_CRIT,
    WEAPON_PROFILE_MELEE_HEAVY,
    WEAPON_PROFILE_MELEE_LIGHT,
    WEAPON_PROFILE_RAPID_FIRE,
    WEAPON_PROFILE_STATUS,
    BuildCatalogRepository,
    is_patch_outdated,
    validate_and_clean_builds_payload,
)
from src.data_updater import load_data_versions
from src.evaluator import RivenEvaluation


def _make_eval(
    name_en: str,
    name_zh: str,
    weapon_class: str = "rifle",
    slug: str = "",
) -> RivenEvaluation:
    return RivenEvaluation(
        weapon_name=name_zh,
        weapon_name_en=name_en,
        weapon_slug=slug or name_en.lower().replace(" ", "_"),
        weapon_class=weapon_class,
        disposition=1.0,
        overall_grade="B",
    )


class TestBuildUpdaterAndSpEngine(unittest.TestCase):
    def test_atomic_cache_write_reload_and_patch_outdated(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            cache_path = Path(td) / "builds_sp_cache.json"
            versions_path = Path(td) / "data_versions.json"
            repo = BuildCatalogRepository(cache_path=cache_path, local_game_patch="38.5")

            # Fallback to built-in default when runtime cache absent
            self.assertTrue(repo.load_cache())
            self.assertEqual(repo.get_status_info()["loaded_from"], "builtin_default")
            self.assertIsNotNone(repo.get_weapon_preset("Torid", tier=BUILD_TIER_SP_READY))

            # Mock remote fetch with outdated patch "37.0" and a new weapon entry
            remote_payload = {
                "schema_version": 1,
                "game_patch": "37.0",
                "source": "mock_remote",
                "substitutes": {"galvanized_chamber": ["split_chamber"]},
                "weapons": {
                    "Fulmin Prime": {
                        "zh_name": "雷霆 Prime",
                        "weapon_class": "rifle",
                        "profile": "crit",
                        "builds": {
                            "starter": {
                                "forma_range": "0-1",
                                "mods": ["serration", "split_chamber", "point_strike", "vital_sense"],
                                "arcane": "primary_merciless",  # must be stripped for starter
                                "riven_replace_slot": "serration",
                            },
                            "sp_ready": {
                                "forma_range": "1-3",
                                "mods": ["galvanized_chamber", "critical_delay", "vital_sense", "hunter_munitions"],
                                "arcane": "primary_merciless",
                                "riven_replace_slot": "vital_sense",
                            },
                        },
                    }
                },
            }

            res = repo.refresh_from_network(
                urls=("https://mock.invalid/builds.json",),
                fetcher=lambda _u, _t: remote_payload,
                versions_path=versions_path,
                local_game_patch="38.5",
            )
            self.assertEqual(res["status"], "ok")
            self.assertTrue(res["patch_outdated"])
            self.assertTrue(cache_path.is_file())
            self.assertTrue(is_patch_outdated("37.0", "38.5"))
            self.assertFalse(is_patch_outdated("38.5", "38.5"))

            # data_versions.json recorded "builds"
            vers = load_data_versions(versions_path)
            self.assertIn("builds", vers.get("modules", {}))

            # Zero-restart reload picks up Fulmin Prime and stripped starter arcane
            repo.reload()
            st = repo.get_status_info()
            self.assertEqual(st["loaded_from"], "runtime_cache")
            self.assertTrue(st["patch_outdated"])
            starter_p = repo.get_weapon_preset("Fulmin Prime", tier=BUILD_TIER_STARTER)
            self.assertIsNotNone(starter_p)
            self.assertIsNone(starter_p["arcane"])

    def test_validate_filters_invalid_mismatched_and_conflicting_mods(self) -> None:
        dirty_payload = {
            "schema_version": 1,
            "game_patch": "38.5",
            "weapons": {
                "Test Rifle": {
                    "zh_name": "测试步枪",
                    "weapon_class": "rifle",
                    "profile": "crit",
                    "builds": {
                        "sp_ready": {
                            "mods": [
                                "galvanized_chamber",
                                "nonexistent_fake_mod_999",   # invalid -> removed
                                "galvanized_hell",            # shotgun mod in rifle -> mismatched -> removed
                                "critical_delay",             # crit_chance group -> kept
                                "point_strike",               # crit_chance group conflict -> removed
                                "vital_sense",
                            ],
                            "arcane": "primary_merciless",
                        }
                    },
                }
            },
        }
        # Also test ExportUpgrades + dict.en/zh cross-check
        mock_export = [
            {"name": "/Lotus/Language/Upgrades/GalvChamber", "compatName": "RIFLE"},
            {"name": "/Lotus/Language/Upgrades/CritDelay", "compatName": "RIFLE"},
            {"name": "/Lotus/Language/Upgrades/PointStrike", "compatName": "RIFLE"},
            {"name": "/Lotus/Language/Upgrades/VitalSense", "compatName": "RIFLE"},
        ]
        mock_dict_en = {
            "/Lotus/Language/Upgrades/GalvChamber": "Galvanized Chamber",
            "/Lotus/Language/Upgrades/CritDelay": "Critical Delay",
            "/Lotus/Language/Upgrades/PointStrike": "Point Strike",
            "/Lotus/Language/Upgrades/VitalSense": "Vital Sense",
        }
        cleaned, stats = validate_and_clean_builds_payload(
            dirty_payload,
            export_upgrades=mock_export,
            dict_en=mock_dict_en,
            dict_zh={},
        )
        mods = cleaned["weapons"]["Test Rifle"]["builds"]["sp_ready"]["mods"]
        self.assertEqual(mods, ["galvanized_chamber", "critical_delay", "vital_sense"])
        self.assertGreaterEqual(stats["removed_invalid"], 1)
        self.assertGreaterEqual(stats["removed_mismatched"], 1)
        self.assertGreaterEqual(stats["removed_conflicts"], 1)

    def test_default_no_riven_tiers_and_missing_mod_substitutes(self) -> None:
        ev = _make_eval("Torid", "托里德", "rifle", "torid")

        # 1. Starter tier: default no Riven, 8 slots, 0-1 Forma, no Arcane, no Galvanized/Primed
        starter_res = optimize_sp_baseline_build(ev, tier=BUILD_TIER_STARTER)
        self.assertFalse(starter_res.use_riven)
        self.assertEqual(starter_res.build_tier, BUILD_TIER_STARTER)
        self.assertIsNone(starter_res.arcane)
        self.assertEqual(len(starter_res.mods), 8)
        self.assertTrue(all(not s.mod.id.startswith(("galvanized_", "primed_")) for s in starter_res.mods))
        self.assertTrue(bool(starter_res.riven_replace_mod_id))
        self.assertIn("紫卡", starter_res.riven_replace_hint_zh)

        # 2. SP Ready tier with missing Galvanized Chamber & Critical Delay -> auto-downgrade substitutes
        sp_res = optimize_sp_baseline_build(
            ev,
            tier=BUILD_TIER_SP_READY,
            missing_mod_ids=["galvanized_chamber", "critical_delay"],
        )
        self.assertFalse(sp_res.use_riven)
        sp_ids = set(sp_res.mod_ids)
        self.assertNotIn("galvanized_chamber", sp_ids)
        self.assertNotIn("critical_delay", sp_ids)
        self.assertIn("split_chamber", sp_ids)
        self.assertTrue(len(sp_res.substitute_notes_zh) >= 2)
        self.assertTrue(sp_res.wfsim_verified)

        # Direct substitute-chain downgrade check: galvanized_chamber -> split_chamber, critical_delay -> point_strike
        from src.build_optimizer import get_mod_pool

        rifle_pool = get_mod_pool("rifle", optimizer_only=False)
        by_id = {m.id: m for m in rifle_pool}
        downgraded, d_zh, d_en = apply_missing_mod_substitutes(
            [by_id["galvanized_chamber"], by_id["critical_delay"], by_id["vital_sense"]],
            rifle_pool,
            missing_mod_ids=["galvanized_chamber", "critical_delay"],
        )
        self.assertEqual([m.id for m in downgraded], ["split_chamber", "point_strike", "vital_sense"])
        self.assertEqual(len(d_zh), 2)
        self.assertEqual(len(d_en), 2)

    def test_weapon_profile_classification_and_ranking_differences(self) -> None:
        ev_crit = _make_eval("Nataruk", "太始弓", "rifle", "nataruk")
        ev_status = _make_eval("Cedo", "塞多", "shotgun", "cedo")
        ev_rapid = _make_eval("Soma Prime", "月神 Prime", "rifle", "soma_prime")
        ev_aoe = _make_eval("Ignis Wraith", "伊格尼斯 亡魂", "rifle", "ignis_wraith")
        ev_ml = _make_eval("Broken War", "破碎战争之剑", "melee", "broken_war")
        ev_mh = _make_eval("Xoris", "驱魔之刃", "melee", "xoris")

        self.assertEqual(classify_weapon_profile(ev_crit), WEAPON_PROFILE_CRIT)
        self.assertEqual(classify_weapon_profile(ev_status), WEAPON_PROFILE_STATUS)
        self.assertEqual(classify_weapon_profile(ev_rapid), WEAPON_PROFILE_RAPID_FIRE)
        self.assertEqual(classify_weapon_profile(ev_aoe), WEAPON_PROFILE_AOE)
        self.assertEqual(classify_weapon_profile(ev_ml), WEAPON_PROFILE_MELEE_LIGHT)
        self.assertEqual(classify_weapon_profile(ev_mh), WEAPON_PROFILE_MELEE_HEAVY)

        # Melee light vs melee heavy must produce distinct build priorities
        res_ml = optimize_sp_baseline_build(ev_ml, tier=BUILD_TIER_SP_READY)
        res_mh = optimize_sp_baseline_build(ev_mh, tier=BUILD_TIER_SP_READY)
        self.assertEqual(res_ml.weapon_profile, WEAPON_PROFILE_MELEE_LIGHT)
        self.assertEqual(res_mh.weapon_profile, WEAPON_PROFILE_MELEE_HEAVY)
        self.assertTrue(bool(set(res_mh.mod_ids) & {"corrupt_charge", "galvanized_reflex", "killing_blow"}))
        self.assertFalse(bool(set(res_ml.mod_ids) & {"corrupt_charge", "killing_blow"}))
        self.assertNotEqual(set(res_ml.mod_ids), set(res_mh.mod_ids))

    def test_no_dual_base_damage_and_elemental_convergence(self) -> None:
        from src.build_sp_engine import BASE_DAMAGE_EXCLUSIVE_BY_CLASS

        # 1. Validator strips dual base-damage mods (e.g. condition_overload + pressure_point)
        dirty_melee = {
            "schema_version": 1,
            "game_patch": "38.5",
            "weapons": {
                "DualBaseSword": {
                    "zh_name": "双基伤测试剑",
                    "weapon_class": "melee",
                    "profile": "melee_light",
                    "builds": {
                        "sp_ready": {
                            "mods": ["condition_overload", "pressure_point", "blood_rush", "organ_shatter"],
                            "arcane": "melee_exposure",
                        }
                    },
                }
            },
        }
        cleaned, stats = validate_and_clean_builds_payload(dirty_melee)
        c_mods = cleaned["weapons"]["DualBaseSword"]["builds"]["sp_ready"]["mods"]
        self.assertIn("condition_overload", c_mods)
        self.assertNotIn("pressure_point", c_mods)
        self.assertGreaterEqual(stats["removed_conflicts"], 1)

        # 2. Engine never emits 2 base-damage mods or >3 elemental mods across melee & rifle tiers
        for ev in (
            _make_eval("Broken War", "破碎战争之剑", "melee", "broken_war"),
            _make_eval("Xoris", "驱魔之刃", "melee", "xoris"),
            _make_eval("Torid", "托里德", "rifle", "torid"),
            _make_eval("Ignis Wraith", "伊格尼斯 亡魂", "rifle", "ignis_wraith"),
        ):
            base_grp = BASE_DAMAGE_EXCLUSIVE_BY_CLASS.get(ev.weapon_class, set())
            for tier in (BUILD_TIER_STARTER, BUILD_TIER_SP_READY):
                res = optimize_sp_baseline_build(ev, tier=tier, use_riven=False)
                base_hits = [m for m in res.mod_ids if m in base_grp]
                self.assertLessEqual(len(base_hits), 1, f"{ev.weapon_name_en} ({tier}) dual base dmg: {base_hits}")
                elem_hits = [s.mod.id for s in res.mods if s.mod.element_value > 0]
                self.assertLessEqual(len(elem_hits), 3, f"{ev.weapon_name_en} ({tier}) excess elements: {elem_hits}")

    def test_dialog_ui_tier_chips_no_riven_checkbox_and_update_btn_smoke(self) -> None:
        from PyQt6.QtWidgets import QApplication
        from src.build_optimizer_dialog import BuildOptimizerDialog
        from src.settings_manager import UserSettings

        app = QApplication.instance() or QApplication([])
        dlg = BuildOptimizerDialog(UserSettings(), lang="zh_CN")
        try:
            self.assertIn(BUILD_TIER_STARTER, dlg._tier_btns)
            self.assertIn(BUILD_TIER_SP_READY, dlg._tier_btns)
            self.assertTrue(dlg._chk_no_riven.isChecked())
            self.assertIn("更新配装库", dlg._btn_update_builds.text())
            self.assertIn("配装库 v", dlg._lbl_disclaimer.text())

            # At most 2 core scenario pills are visible
            visible_scenarios = [k for k, b in dlg._scenario_btns.items() if not b.isHidden()]
            self.assertLessEqual(len(visible_scenarios), 2)

            dlg.show_practice_mode("torid")
            app.processEvents()
            self.assertIsNotNone(dlg._last_result)
            self.assertFalse(dlg._last_result.use_riven)

            # No contradictory "紫卡相对空槽 +0.0%" text when use_riven=False
            meta_txt = dlg._lbl_weapon_meta.text()
            self.assertNotIn("紫卡相对空槽", meta_txt)
            self.assertIn("无紫卡基准", meta_txt)

            dlg._set_build_tier(BUILD_TIER_STARTER)
            app.processEvents()
            self.assertEqual(dlg._last_result.build_tier, BUILD_TIER_STARTER)
            self.assertIsNone(dlg._last_result.arcane)

            # Hot-reload callback refreshes footer version & current recommendation without error
            dlg._on_builds_hot_reloaded(["builds"])
            app.processEvents()
            self.assertIn("配装库 v", dlg._lbl_disclaimer.text())

            dlg.retranslate_ui("en_US")
            self.assertIn("No Riven", dlg._chk_no_riven.text())
            self.assertIn("Update Builds", dlg._btn_update_builds.text())
            self.assertIn("No-Riven Baseline", dlg._lbl_weapon_meta.text())
        finally:
            dlg.close()

    def test_china_friendly_multi_mirror_order_and_failover(self) -> None:
        from src.build_updater import DEFAULT_REMOTE_BUILDS_URLS
        from src.io_utils import build_github_cdn_urls, http_get_json_from_mirrors
        from src.mod_drop_data import WFCD_MOD_LOCATIONS_URLS
        from src.relic_prices import WFCD_RELICS_URLS
        from src.version_info import VERSION_CHECK_URLS

        urls = build_github_cdn_urls("WFCD/warframe-items", "master", "data/json/Primary.json")
        self.assertEqual(len(urls), 3)
        self.assertIn("fastly.jsdelivr.net", urls[0])
        self.assertIn("cdn.jsdelivr.net", urls[1])
        self.assertIn("raw.githubusercontent.com", urls[2])

        # All major catalog/update URL tuples put fastly.jsdelivr.net first
        for group in (DEFAULT_REMOTE_BUILDS_URLS, WFCD_MOD_LOCATIONS_URLS, WFCD_RELICS_URLS, VERSION_CHECK_URLS):
            self.assertIn("fastly.jsdelivr.net", group[0])

        # Failover succeeds when mirror 0 times out and mirror 1 responds
        seen = []

        def _fake_fetch(u: str, _t: float):
            seen.append(u)
            if "fastly" in u:
                raise TimeoutError("timed out")
            return {"ok": True, "url": u}

        res = http_get_json_from_mirrors(urls, fetcher=_fake_fetch)
        self.assertTrue(res["ok"])
        self.assertEqual(len(seen), 2)
        self.assertIn("cdn.jsdelivr.net", seen[1])

        # Clear error hint when all mirrors fail
        with self.assertRaises(RuntimeError) as ctx:
            http_get_json_from_mirrors(urls, fetcher=lambda _u, _t: (_ for _ in ()).throw(TimeoutError("timeout")))
        self.assertIn("fastly.jsdelivr.net", str(ctx.exception))
        self.assertIn("代理/加速器", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
