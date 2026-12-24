"""Unit tests for pure-selection per-weapon favorite Riven stats feature."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from src.control_panel import RivenControlPanel
from src.evaluator import RivenEvaluator
from src.favorite_stats_dialog import PAGE_STATS, PAGE_WEAPONS, FavoriteStatsDialog
from src.riven_parser import RivenParser
from src.settings_manager import UserSettings, load_user_settings, save_user_settings


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class TestFavoriteWeaponStats(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = _ensure_qapp()

    def setUp(self) -> None:
        self.parser = RivenParser()
        self.evaluator = RivenEvaluator()

    def test_settings_roundtrip_and_sanitization(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg = Path(tmpdir) / "user_settings.json"
            s = UserSettings()
            s.set_weapon_favorite_stats(
                "托里德",
                ["暴击几率", "暴击伤害", "暴击几率", "射速"],
                ["变焦", "变焦"],
            )
            self.assertEqual(
                s.get_weapon_favorite_stats("托里德"),
                {"positives": ["暴击几率", "暴击伤害", "射速"], "negatives": ["变焦"]},
            )
            save_user_settings(s, path=cfg)

            loaded = load_user_settings(path=cfg)
            self.assertEqual(
                loaded.favorite_weapon_stats,
                {"托里德": {"positives": ["暴击几率", "暴击伤害", "射速"], "negatives": ["变焦"]}},
            )

            # Removing or saving empty lists removes the weapon entry cleanly
            loaded.set_weapon_favorite_stats("托里德", [], [])
            self.assertNotIn("托里德", loaded.favorite_weapon_stats)

    def test_available_stats_strictly_filtered_by_weapon_class_and_polarity(self) -> None:
        rifle_pos, rifle_neg = self.evaluator.get_available_stats_for_class("rifle")
        melee_pos, melee_neg = self.evaluator.get_available_stats_for_class("melee")

        # Rifle has Multishot & Zoom, NOT Melee Range / Initial Combo
        self.assertIn("多重射击", rifle_pos)
        self.assertIn("变焦", rifle_neg)
        self.assertNotIn("攻击范围", rifle_pos)
        self.assertNotIn("初始连击", rifle_pos)

        # Melee has Range & Initial Combo & Attack Speed, NOT Multishot / Zoom
        self.assertIn("攻击范围", melee_pos)
        self.assertIn("初始连击", melee_pos)
        self.assertIn("攻击速度", melee_pos)
        self.assertNotIn("多重射击", melee_pos)
        self.assertNotIn("变焦", melee_neg)

        # Positive-only elemental/compound/utility stats MUST NOT appear in negative pool
        for pos_only in ("毒素伤害", "火焰伤害", "病毒伤害", "腐蚀伤害", "穿透"):
            self.assertIn(pos_only, rifle_pos)
            self.assertNotIn(pos_only, rifle_neg)
        self.assertNotIn("初始连击", melee_neg)
        self.assertNotIn("重击效率", melee_neg)

    def test_evaluator_prioritizes_user_favorites_over_builtin_and_special_rules(self) -> None:
        # Customize Torid with user's personal preference (Status Chance + Fire Rate + Electric, -Ammo Max)
        self.evaluator.set_user_favorite_stats(
            {
                "托里德": {
                    "positives": ["触发几率", "射速", "电击伤害"],
                    "negatives": ["弹药最大值"],
                }
            }
        )
        riven = self.parser.parse(
            [
                "托里德 Hexa-cronitron",
                "+110.0% 触发几率",
                "+72.0% 射速",
                "+108.0% 电击伤害",
                "-48.0% 弹药最大值",
                "段位 16 O 3",
            ]
        )
        ev = self.evaluator.evaluate(riven)
        self.assertEqual(ev.recommendation_source, "user_custom")
        self.assertEqual(ev.recommendation_source_cn, "自选词条")
        self.assertEqual(ev.recommended_positives, ["触发几率", "射速", "电击伤害"])
        self.assertEqual(ev.recommended_negatives, ["弹药最大值"])
        self.assertEqual(ev.matched_rec_pos, 3)
        self.assertTrue(ev.matched_rec_neg)
        self.assertTrue(all(se.is_recommended for se in ev.stat_evaluations))

        # Also verify user favorites override Incarnon special_rules (e.g. 奏凯 / Laetum)
        self.evaluator.set_user_favorite_stats(
            {
                "奏凯": {
                    "positives": ["装填速度", "弹匣容量"],
                    "negatives": ["变焦"],
                }
            }
        )
        r_laetum = self.parser.parse(
            [
                "奏凯 Feva-magna",
                "+60.0% 装填速度",
                "+60.0% 弹匣容量",
                "-60.0% 变焦",
                "段位 14 O 1",
            ]
        )
        ev_laetum = self.evaluator.evaluate(r_laetum)
        self.assertEqual(ev_laetum.recommendation_source, "user_custom")
        self.assertEqual(ev_laetum.recommended_positives, ["装填速度", "弹匣容量"])
        self.assertEqual(ev_laetum.matched_rec_pos, 2)
        self.assertTrue(ev_laetum.matched_rec_neg)

    def test_pure_selection_dialog_two_step_workflow_and_panel_button(self) -> None:
        settings = UserSettings()
        panel = RivenControlPanel(settings=settings, initial_ui_lang="zh_CN")
        dlg = FavoriteStatsDialog(evaluator=self.evaluator, settings=settings, lang="zh_CN")
        try:
            # Control panel button emits signal cleanly
            clicked = []
            panel.favorite_stats_requested.connect(lambda: clicked.append(True))
            panel._btn_favorite_stats.click()
            self.assertEqual(clicked, [True])

            # Step 1: starts on weapon picker page with class filter pills
            self.assertEqual(dlg._stack.currentIndex(), PAGE_WEAPONS)
            self.assertGreater(dlg._list_weapons.count(), 100)

            # Filter to melee only -> all listed weapons must be melee
            dlg._set_class_filter("melee")
            self.assertGreater(dlg._list_weapons.count(), 20)
            first_key = dlg._list_weapons.item(0).data(256)  # Qt.ItemDataRole.UserRole = 256
            self.assertEqual(dlg._weapons_by_key[first_key]["weapon_class"], "melee")

            # Filter back to rifle and open a known rifle ("托里德") into Step 2
            dlg._set_class_filter("rifle")
            self.assertTrue(dlg.select_weapon_and_open_stats("托里德"))
            self.assertEqual(dlg._stack.currentIndex(), PAGE_STATS)

            # Verify only rifle-legal checkboxes are presented (no melee Range, no negative Toxin)
            self.assertIn("多重射击", dlg._pos_checkboxes)
            self.assertNotIn("攻击范围", dlg._pos_checkboxes)
            self.assertIn("变焦", dlg._neg_checkboxes)
            self.assertNotIn("毒素伤害", dlg._neg_checkboxes)

            # Pure-selection checking + Save
            saved_events = []
            dlg.favorites_saved.connect(lambda d: saved_events.append(dict(d)))
            self.assertTrue(dlg.set_stat_checked("暴击几率", True, is_negative=False))
            self.assertTrue(dlg.set_stat_checked("暴击伤害", True, is_negative=False))
            self.assertTrue(dlg.set_stat_checked("多重射击", True, is_negative=False))
            self.assertTrue(dlg.set_stat_checked("变焦", True, is_negative=True))
            dlg._btn_save.click()

            self.assertEqual(len(saved_events), 1)
            self.assertEqual(
                settings.favorite_weapon_stats["托里德"],
                {"positives": ["暴击几率", "暴击伤害", "多重射击"], "negatives": ["变焦"]},
            )
            panel.refresh_favorite_stats_count(len(settings.favorite_weapon_stats))
            self.assertIn("(1)", panel._btn_favorite_stats.text())

            # Return to Step 1 & filter by "favorites" -> shows exactly 1 saved weapon
            dlg._back_to_weapons()
            self.assertEqual(dlg._stack.currentIndex(), PAGE_WEAPONS)
            dlg._set_class_filter("favorites")
            self.assertEqual(dlg._list_weapons.count(), 1)
            self.assertIn("托里德", dlg._list_weapons.item(0).text())

            # Re-open weapon & click Reset -> clears custom override
            self.assertTrue(dlg.select_weapon_and_open_stats("托里德"))
            dlg._btn_remove_weapon.click()
            self.assertNotIn("托里德", settings.favorite_weapon_stats)
        finally:
            dlg.close()
            panel.close()

    def test_picker_removes_variants_adds_companion_category_and_subtype_dropdown(self) -> None:
        settings = UserSettings()
        dlg = FavoriteStatsDialog(evaluator=self.evaluator, settings=settings, lang="zh_CN")
        try:
            en_names = {w["en_name"] for w in dlg._weapons_cache}
            # Shared-Riven variants MUST be removed
            for variant in (
                "Braton Prime",
                "Kuva Hek",
                "Tenet Glaxion",
                "Coda Hema",
                "Ignis Wraith",
                "Opticor Vandal",
                "Prisma Grakata",
                "MK1-Braton",
                "Mara Detron",
                "Verglas Prime",
                "Sweeper Prime",
            ):
                self.assertNotIn(variant, en_names)

            # Standalone Riven weapons & base weapons MUST remain
            for standalone in (
                "Braton",
                "Hek",
                "Glaxion",
                "Hema",
                "Kuva Bramma",
                "Tenet Envoy",
                "Coda Bassocyst",
                "Dakra Prime",
                "Verglas",
                "Sweeper",
                "Deconstructor",
            ):
                self.assertIn(standalone, en_names)

            # Companion weapons are grouped into the dedicated "companion" category
            self.assertIn("冰凇", dlg._weapons_by_key)
            self.assertEqual(dlg._weapons_by_key["冰凇"]["en_name"], "Verglas")
            self.assertEqual(dlg._weapons_by_key["冰凇"]["weapon_class"], "companion")
            self.assertEqual(dlg._weapons_by_key["冰凇"]["riven_class"], "rifle")

            dlg._set_class_filter("companion")
            self.assertGreaterEqual(dlg._list_weapons.count(), 17)
            for i in range(dlg._list_weapons.count()):
                wk = dlg._list_weapons.item(i).data(256)
                self.assertEqual(dlg._weapons_by_key[wk]["weapon_class"], "companion")

            # Companion melee subtype shows 4 melee companion weapons & legal melee stats on Page 2
            dlg._set_subtype_filter("companion_melee")
            self.assertEqual(dlg._list_weapons.count(), 4)
            self.assertTrue(dlg.select_weapon_and_open_stats("分离"))
            self.assertIn("攻击范围", dlg._pos_checkboxes)
            self.assertNotIn("多重射击", dlg._pos_checkboxes)

            # Companion rifle (Verglas / 冰凇) shows legal rifle stats on Page 2
            dlg._back_to_weapons()
            self.assertTrue(dlg.select_weapon_and_open_stats("冰凇"))
            self.assertIn("多重射击", dlg._pos_checkboxes)
            self.assertIn("变焦", dlg._neg_checkboxes)
            self.assertNotIn("攻击范围", dlg._pos_checkboxes)

            # Primary weapon unified subtype dropdown (aligned with Build Optimizer): Precision Rifle, Bow, Shotgun
            dlg._back_to_weapons()
            dlg._set_class_filter("primary")
            dlg._set_subtype_filter("precision")
            self.assertGreaterEqual(dlg._list_weapons.count(), 8)
            prec_ens = {dlg._weapons_by_key[dlg._list_weapons.item(i).data(256)]["en_name"] for i in range(dlg._list_weapons.count())}
            self.assertIn("Rubico", prec_ens)
            self.assertNotIn("Torid", prec_ens)

            dlg._set_subtype_filter("bow")
            self.assertGreaterEqual(dlg._list_weapons.count(), 8)
            for i in range(dlg._list_weapons.count()):
                wk = dlg._list_weapons.item(i).data(256)
                self.assertEqual(dlg._weapons_by_key[wk]["menu_subcat"], "bow")

            dlg._set_subtype_filter("shotgun")
            self.assertGreaterEqual(dlg._list_weapons.count(), 12)
            for i in range(dlg._list_weapons.count()):
                wk = dlg._list_weapons.item(i).data(256)
                self.assertEqual(dlg._weapons_by_key[wk]["menu_subcat"], "shotgun")
        finally:
            dlg.close()

    def test_base_weapon_favorite_matches_all_variants(self) -> None:
        self.evaluator.set_user_favorite_stats(
            {
                "海克": {"positives": ["多重射击", "暴击伤害"], "negatives": ["变焦"]},
                "冷冻光束步枪": {"positives": ["暴击几率", "射速"], "negatives": ["弹药最大值"]},
                "冰凇": {"positives": ["射速", "多重射击"], "negatives": ["变焦"]},
            }
        )
        for variant_name in ("海克", "赤毒·海克", "赤毒海克", "勇气 海克", "Kuva Hek"):
            fav = self.evaluator._lookup_user_favorite_stats(variant_name)
            self.assertIsNotNone(fav, f"Expected favorite match for {variant_name}")
            self.assertEqual(fav["positives"], ["多重射击", "暴击伤害"])

        for variant_name in ("冷冻光束步枪", "信条·冷冻光束步枪", "冷冻光束步枪 破坏者", "Tenet Glaxion"):
            fav = self.evaluator._lookup_user_favorite_stats(variant_name)
            self.assertIsNotNone(fav, f"Expected favorite match for {variant_name}")
            self.assertEqual(fav["positives"], ["暴击几率", "射速"])

        for variant_name in ("冰凇", "冰凇 Prime", "Verglas Prime"):
            fav = self.evaluator._lookup_user_favorite_stats(variant_name)
            self.assertIsNotNone(fav, f"Expected favorite match for {variant_name}")
            self.assertEqual(fav["positives"], ["射速", "多重射击"])

    def test_market_lookup_live_autocomplete_and_dropdown(self) -> None:
        settings = UserSettings()
        panel = RivenControlPanel(settings=settings, initial_ui_lang="zh_CN")
        try:
            # Completer populated with canonical weapons (no Prime/Kuva shared-variant clutter)
            all_entries = panel._weapon_completer_model.stringList()
            self.assertGreater(len(all_entries), 350)
            self.assertTrue(any("托里德" in s and "Torid" in s for s in all_entries))
            self.assertFalse(any("Braton Prime" in s for s in all_entries))

            # Typing partial English or Chinese immediately matches via completer
            panel._inp_weapon.setText("tor")
            panel._on_weapon_input_edited("tor")
            self.assertGreaterEqual(panel._weapon_completer.completionCount(), 1)

            panel._inp_weapon.setText("托里")
            panel._on_weapon_input_edited("托里")
            self.assertGreaterEqual(panel._weapon_completer.completionCount(), 1)

            # Submitting unique partial or display string resolves cleanly to canonical name
            emitted = []
            panel.wm_fetch_requested.connect(emitted.append)
            panel._on_fetch_wm_clicked()
            self.assertEqual(emitted[-1], "托里德")

            panel._inp_weapon.setText("冰凇  (Verglas)")
            panel._on_fetch_wm_clicked()
            self.assertEqual(emitted[-1], "冰凇")

            # Categorized weapon lookup dropdown menu matches Build Optimizer hierarchy
            w_menu = panel.build_weapon_lookup_menu()
            top_titles = [a.text() for a in w_menu.actions()]
            self.assertTrue(any("主手武器" in t for t in top_titles))
            self.assertTrue(any("副手武器" in t for t in top_titles))
            self.assertTrue(any("近战武器" in t for t in top_titles))
            w_menu.deleteLater()
        finally:
            panel.close()

    def test_german_ammo_max_stat_and_snip_loading_state(self) -> None:
        from PyQt6.QtCore import QRect
        from src.companion_overlays import SnipPricePopupWindow

        riven = self.parser.parse(["Torid Crita-ampican", "+150% Krit. Chance", "-45% Maximale Munition"])
        stat_names = [s.stat_name for s in riven.stats]
        self.assertIn("弹药最大值", stat_names)

        popup = SnipPricePopupWindow(lang="zh_CN")
        try:
            popup.show_loading(QRect(100, 100, 300, 200))
            self.assertTrue(popup._is_loading)
            popup.set_font_size(15)
            self.assertTrue(popup._is_loading)
            popup.dismiss()
            self.assertFalse(popup._is_loading)
        finally:
            popup.close()


if __name__ == "__main__":
    unittest.main()
