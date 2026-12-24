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
        self.assertTrue(len(sp_res.substitute_notes_zh) >= 1)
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
            self.assertTrue(dlg._lbl_archetype.isHidden())
            self.assertTrue(dlg._cmb_archetype.isHidden())
            self.assertEqual(dlg._archetype, "auto")

            # Switching back to Normal Steel Path on a multi-archetype melee weapon restores archetype dropdown
            dlg._load_practice_weapon("xoris")
            dlg._set_build_tier(BUILD_TIER_SP_READY)
            app.processEvents()
            self.assertFalse(dlg._lbl_archetype.isHidden())
            self.assertFalse(dlg._cmb_archetype.isHidden())
            # Selecting a specific SP archetype then switching to Starter resets to 'auto' and hides dropdown
            dlg.set_archetype("heavy_slam")
            app.processEvents()
            self.assertEqual(dlg._archetype, "heavy_slam")
            dlg._set_build_tier(BUILD_TIER_STARTER)
            app.processEvents()
            self.assertEqual(dlg._archetype, "auto")
            self.assertTrue(dlg._lbl_archetype.isHidden())
            self.assertTrue(dlg._cmb_archetype.isHidden())

            # Hot-reload callback refreshes footer version & current recommendation without error
            dlg._on_builds_hot_reloaded(["builds"])
            app.processEvents()
            self.assertIn("配装库 v", dlg._lbl_disclaimer.text())

            dlg.retranslate_ui("en_US")
            self.assertIn("No Riven", dlg._chk_no_riven.text())
            self.assertIn("Update Builds", dlg._btn_update_builds.text())
            self.assertIn("No-Riven Baseline", dlg._lbl_weapon_meta.text())

            # Practice mode weapon selector uses cascading 2-level CategorySearchSelector menu
            # (Primary / Secondary / Melee / Warframe placeholder / Companion placeholder)
            self.assertFalse(hasattr(dlg, "_practice_class_btns"))
            dlg.retranslate_ui("zh_CN")
            self.assertEqual(dlg.windowTitle(), "本地配装器")
            self.assertEqual(dlg._lbl_title.text(), "本地配装器")
            wmenu = dlg._cmb_practice_weapon.build_category_menu()
            try:
                top_titles = [a.text() for a in wmenu.actions() if a.menu() is not None]
                self.assertEqual(len(top_titles), 6)
                self.assertTrue(top_titles[0].startswith("主手武器"))
                self.assertTrue(top_titles[1].startswith("副手武器"))
                self.assertTrue(top_titles[2].startswith("近战武器"))
                self.assertTrue(top_titles[3].startswith("空战武器"))
                self.assertTrue(top_titles[4].startswith("战甲 ("))
                self.assertTrue(top_titles[5].startswith("同伴 ("))
                # Check Warframe & Companion subcategories are populated with classified items
                wf_sub_titles = [a.text() for a in wmenu.actions()[4].menu().actions()]
                self.assertEqual([t.split(" (")[0] for t in wf_sub_titles], ["伤害", "群体控制", "辅助", "生存", "偷袭"])
                self.assertTrue(all("(" in t for t in wf_sub_titles), wf_sub_titles)
                comp_sub_titles = [a.text() for a in wmenu.actions()[5].menu().actions()]
                self.assertEqual([t.split(" (")[0] for t in comp_sub_titles], ["守护", "恐鸟", "猎犬", "库狛", "库娃", "狐帕菲拉", "扑猎达赛"])
                self.assertTrue(all("(" in t for t in comp_sub_titles), comp_sub_titles)
            finally:
                wmenu.deleteLater()
            # Selecting a Warframe or Companion renders empty placeholder build without crashing
            dlg._on_practice_weapon_selected("warframe:wisp")
            app.processEvents()
            self.assertIsNone(dlg._last_result)
            self.assertEqual(len(dlg._slot_frames), 8)
            self.assertTrue(dlg._summary_frame.isHidden())
            dlg._on_practice_weapon_selected("companion:panzer_vulpaphyla")
            app.processEvents()
            self.assertIsNone(dlg._last_result)
            self.assertEqual(len(dlg._slot_frames), 8)
            # Switching back to a weapon restores build optimization cleanly
            matches = dlg._cmb_practice_weapon.search_matching_ids("glaive")
            self.assertTrue(any("glaive" in m for m in matches))
            dlg._on_practice_weapon_selected(matches[0])
            app.processEvents()
            self.assertIsNotNone(dlg._last_result)
            self.assertEqual(dlg._last_result.weapon_class, "melee")
        finally:
            dlg.close()

    def test_perita_corrosive_mods_available_in_optimizer_pools(self) -> None:
        from src.build_optimizer import get_mod_pool, match_mod_search, reload_optimizer_catalog

        reload_optimizer_catalog()
        expected = {
            "rifle": ("caustic_induction", "腐蚀感应", "Caustic Induction"),
            "shotgun": ("caustic_ruinate", "腐蚀毁灭", "Caustic Ruinate"),
            "pistol": ("caustic_fortuity", "腐蚀巧合", "Caustic Fortuity"),
            "melee": ("caustic_span", "腐蚀跨度", "Caustic Span"),
            "archgun": ("caustic_barillet", "腐蚀性弹鼓", "Caustic Barillet"),
        }
        for w_cls, (mid, zh, en) in expected.items():
            pool = get_mod_pool(w_cls, optimizer_only=True)
            found = next((m for m in pool if m.id == mid), None)
            self.assertIsNotNone(found, f"Missing {mid} in {w_cls} optimizer_core pool")
            self.assertEqual(found.name_zh, zh)
            self.assertEqual(found.name_en, en)
            self.assertEqual(found.element, "corrosive")
            self.assertAlmostEqual(found.element_value, 0.60, places=2)
            self.assertTrue(match_mod_search(found, "腐蚀", w_cls))
            self.assertTrue(match_mod_search(found, "caustic", w_cls))

    def test_fornax_mods_aligned_and_codex_displays_mod_stats(self) -> None:
        from PyQt6.QtWidgets import QApplication, QLabel
        from src.build_optimizer import get_mod_pool, lookup_mod_stats_text, reload_optimizer_catalog
        from src.mod_drop_data import ModRecord
        from src.mod_wiki_view import ModAccordionCard
        from src.wishlist_store import WishlistStore

        reload_optimizer_catalog()
        expected_fornax = {
            "rifle": ("sensate_rounds", "focus_fire", "exploitation"),
            "shotgun": ("sensate_shell", "overkill", "death_sender", "point_attraction"),
            "pistol": ("sensate_shot", "crack_shot", "final_mercy"),
            "melee": ("sensate_strike",),
            "archgun": ("sensate_barrel",),
        }
        for w_cls, mids in expected_fornax.items():
            ids = {m.id for m in get_mod_pool(w_cls)}
            for mid in mids:
                self.assertIn(mid, ids, f"Missing Fornax mod {mid} in {w_cls}")

        self.assertIn("+90% Tau", lookup_mod_stats_text("Sensate Rounds", "感知弹头", "zh_CN"))
        self.assertIn("+180% 弱点伤害", lookup_mod_stats_text("Focus Fire", "集中火力", "zh_CN"))
        self.assertIn("+60% 腐蚀伤害", lookup_mod_stats_text("Caustic Span", "腐蚀跨度", "zh_CN"))
        # Non-weapon Mods (Warframe / Tektolyst) also resolve official DE stats
        self.assertIn("90%", lookup_mod_stats_text("Adaptation", "适应", "zh_CN"))
        self.assertIn("指挥官护盾", lookup_mod_stats_text("Da-Ren", "达仁", "zh_CN"))

        app = QApplication.instance() or QApplication([])
        rec = ModRecord(name_en="Focus Fire", name_zh="集中火力", slug="focus_fire", mod_type="Primary Mod")
        with tempfile.TemporaryDirectory() as td:
            wl = WishlistStore(path=Path(td) / "wl.json")
            card = ModAccordionCard(rec, store=wl, lang="zh_CN")
            try:
                card._build_details()
                texts = [lbl.text() for lbl in card._detail_box.findChildren(QLabel)]
                self.assertIn("属性", texts)
                self.assertFalse(any("满级" in t or "📊" in t for t in texts))
                self.assertTrue(any("+180% 弱点伤害" in t for t in texts))
            finally:
                card.hide()
                card.deleteLater()
                app.processEvents()

    def test_weapon_codex_build_jump_button_and_dialog_resolution(self) -> None:
        from PyQt6.QtWidgets import QApplication, QPushButton
        from src.build_optimizer_dialog import BuildOptimizerDialog
        from src.gear_drop_data import GearRecord
        from src.gear_wiki_view import GearAccordionCard
        from src.settings_manager import UserSettings
        from src.wishlist_store import WishlistStore

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as td:
            wl = WishlistStore(path=Path(td) / "wl.json")
            w_rec = GearRecord(
                kind="weapon",
                name_en="Torid",
                name_zh="托里德",
                slug="torid",
                wiki_url="https://wiki.warframe.com/w/Torid",
            )
            wf_rec = GearRecord(
                kind="warframe",
                name_en="Wisp",
                name_zh="Wisp",
                slug="wisp",
                wiki_url="https://wiki.warframe.com/w/Wisp",
            )
            w_card = GearAccordionCard(w_rec, store=wl, lang="zh_CN")
            wf_card = GearAccordionCard(wf_rec, store=wl, lang="zh_CN")
            emitted = []
            w_card.open_build_requested.connect(lambda en, zh: emitted.append((en, zh)))
            dlg = BuildOptimizerDialog(UserSettings(), lang="zh_CN")
            try:
                w_card._build_details()
                wf_card._build_details()
                w_btns = [b.text() for b in w_card._detail_frame.findChildren(QPushButton)]
                wf_btns = [b.text() for b in wf_card._detail_frame.findChildren(QPushButton)]
                self.assertIn("配装", w_btns)
                self.assertIn("🔗 Wiki", w_btns)
                self.assertLess(w_btns.index("配装"), w_btns.index("🔗 Wiki"))
                self.assertNotIn("配装", wf_btns)

                btn_build = next(b for b in w_card._detail_frame.findChildren(QPushButton) if b.text() == "配装")
                btn_build.click()
                self.assertEqual(emitted, [("Torid", "托里德")])

                dlg.show_practice_mode_for_weapon("Burston", "伯斯顿")
                app.processEvents()
                self.assertIsNotNone(dlg._last_result)
                self.assertIn("burston", str(dlg._cmb_practice_weapon.current_id() or "").lower())

                # No-Riven mode fills all 8 slots (#1..#8) with polarity/drain/polarization controls
                self.assertFalse(dlg._last_result.use_riven)
                self.assertEqual(len(dlg._last_result.mods), 8)
                self.assertEqual(len(dlg._slot_combos), 8)
                self.assertIsNotNone(dlg._slot_mod_ids[7])
                self.assertIn("容量", dlg._lbl_weapon_meta.text())
                self.assertIn("已极化", dlg._lbl_weapon_meta.text())

                # Toggling slot #1 polarization updates capacity immediately
                before_pol = dlg._slot_polarized[0]
                dlg._toggle_slot_polarized(0)
                app.processEvents()
                self.assertEqual(dlg._slot_polarized[0], not before_pol)
            finally:
                dlg.close()
                w_card.hide()
                w_card.deleteLater()
                wf_card.hide()
                wf_card.deleteLater()
                app.processEvents()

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

    def test_co_scales_with_sc_and_influence_never_fuses_elec_heat(self) -> None:
        from src.build_optimizer import (
            _calc_effective_co_stacks,
            _combine_elements_with_values,
        )
        from src.build_sp_engine import optimize_sp_baseline_build
        from src.evaluator import RivenEvaluation

        # 1. Electricity + Heat ALWAYS fuse into Radiation even with prefer_influence=True
        comps, rem, vals = _combine_elements_with_values(
            {"electricity": 0.9, "heat": 0.9}, {}, prefer_influence=True
        )
        self.assertIn("radiation", comps)
        self.assertNotIn("electricity", rem)
        self.assertNotIn("electricity", vals)

        # 3 base elements (Toxin + Cold + Electricity) CAN keep standalone Electricity alongside Viral
        comps3, rem3, _vals3 = _combine_elements_with_values(
            {"toxin": 0.9, "cold": 0.9, "electricity": 0.9}, {}, prefer_influence=True
        )
        self.assertIn("viral", comps3)
        self.assertIn("electricity", rem3)

        # 2. Condition Overload stacks scale realistically with actual status chance
        low_sc_stacks = _calc_effective_co_stacks(0.24, 1.0, 4.0, is_melee=True)
        high_sc_stacks = _calc_effective_co_stacks(1.30, 1.0, 4.0, is_melee=True)
        self.assertLess(low_sc_stacks, 1.5)
        self.assertGreater(high_sc_stacks, 2.5)

        # 3. Okina Prime SP build never pairs Melee Influence with fused Electricity+Heat or fake +400% CO at 24% SC
        ev = RivenEvaluation(
            weapon_name="翁 Prime",
            weapon_name_en="Okina Prime",
            weapon_slug="okina_prime",
            weapon_class="melee",
            disposition=1.1,
            disposition_source="database",
            combo_pattern="0+0-",
            overall_grade="?",
            overall_roll_pct=None,
        )
        res = optimize_sp_baseline_build(ev, tier="sp_ready", use_riven=False)
        mod_ids_sp = [s.mod.id for s in res.mods]
        self.assertIn("primed_reach", mod_ids_sp)
        res_st = optimize_sp_baseline_build(ev, tier="starter", use_riven=False)
        self.assertIn("reach", [s.mod.id for s in res_st.mods])

        # Ranged melee (Glaive Prime) and Heavy/Slam (Sampotes) must NOT force Reach
        ev_glaive = RivenEvaluation(
            weapon_name="战刃 Prime", weapon_name_en="Glaive Prime", weapon_slug="glaive_prime",
            weapon_class="melee", disposition=1.0, disposition_source="database",
            combo_pattern="0+0-", overall_grade="?", overall_roll_pct=None,
        )
        g_ids = [s.mod.id for s in optimize_sp_baseline_build(ev_glaive, tier="sp_ready", use_riven=False).mods]
        self.assertNotIn("primed_reach", g_ids)
        self.assertNotIn("reach", g_ids)

        if res.arcane is not None and res.arcane.id == "melee_influence":
            self.assertIn("电击", res.active_elements_zh)
            self.assertGreaterEqual(res.stat_summary.eff_status_chance_pct, 60.0)
        if res.stat_summary.eff_status_chance_pct <= 30.0:
            for slot in res.mods:
                if slot.mod.id == "condition_overload":
                    self.assertLess(slot.marginal_gain_pct, 200.0)


if __name__ == "__main__":
    unittest.main()
