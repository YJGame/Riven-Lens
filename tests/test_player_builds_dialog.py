"""Unit tests for PlayerBuildRepository & dedicated Warframe/Companion PlayerBuildsDialog."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QPushButton, QWidget

from src.build_optimizer_dialog import BuildOptimizerDialog
from src.player_builds_dialog import (
    CATEGORY_COMPANION,
    CATEGORY_FRAME,
    CATEGORY_WEAPON,
    PlayerBuildRepository,
    PlayerBuildsDialog,
    compute_panel_stats_from_mods,
    lookup_mod_polarity_and_drain_by_name,
    parse_archon_shard_spec,
)
from src.settings_manager import UserSettings


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class TestPlayerBuildsRepositoryAndDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = _ensure_qapp()

    def tearDown(self) -> None:
        PlayerBuildRepository.reset_instance_for_tests()

    def test_loads_real_data_build_directory_and_polarities(self) -> None:
        repo = PlayerBuildRepository.instance()
        frames = repo.list_entries(CATEGORY_FRAME)
        companions = repo.list_entries(CATEGORY_COMPANION)
        weapons = repo.list_entries(CATEGORY_WEAPON)
        rivens = repo.list_riven_recommendations()

        self.assertGreaterEqual(len(frames), 14)
        self.assertGreaterEqual(len(companions), 3)
        self.assertGreaterEqual(len(weapons), 4)
        self.assertGreaterEqual(len(rivens), 1)

        # Verify real Mod polarity & drain lookup works for Warframe/Companion Chinese names
        pol, drain = lookup_mod_polarity_and_drain_by_name("盲怒")
        self.assertIsNotNone(pol)
        self.assertIsNotNone(drain)
        pol2, _ = lookup_mod_polarity_and_drain_by_name("腐蚀投射")
        self.assertIsNotNone(pol2)
        pol3, _ = lookup_mod_polarity_and_drain_by_name("动物本能 Prime")
        self.assertIsNotNone(pol3)

    def test_zero_restart_reload_picks_up_new_files(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bdir = Path(td)
            (bdir / "part1.json").write_text(
                json.dumps(
                    {
                        "updated_at": "2026-12-25",
                        "frame_templates": [
                            {
                                "id": "test_frame_1",
                                "frame": "Excalibur",
                                "frame_zh": "圣剑",
                                "name": "测试流派 1",
                                "source_author": "TesterA",
                                "source_platform": "bilibili",
                                "source_id": "BV1test0001",
                                "updated_at": "2026-12-25",
                                "mods": ["持久力 Prime", "盲怒"],
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            repo = PlayerBuildRepository(build_dir=bdir)
            self.assertEqual(repo.total_count(), 1)

            (bdir / "part2.json").write_text(
                json.dumps(
                    {
                        "updated_at": "2026-12-26",
                        "companion_templates": [
                            {
                                "id": "test_comp_1",
                                "name": "测试同伴",
                                "source_author": "TesterB",
                                "updated_at": "2026-12-26",
                                "mods": ["动物本能 Prime"],
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self.assertEqual(repo.reload(), 2)
            self.assertEqual(repo.latest_updated_at(), "2026-12-26")

    def test_dedicated_warframe_dialog_layout_polarities_frameless_arcanes_and_highlight(self) -> None:
        repo = PlayerBuildRepository.instance()
        dlg = PlayerBuildsDialog(kind="warframe", lang="zh_CN", repo=repo)
        try:
            dlg.show_for_entity("Gauss Prime", "迅电驰影 Prime")
            # Dedicated Warframe window title — completely separate from weapon optimizer
            self.assertIn("战甲固定配卡", dlg.windowTitle())
            self.assertFalse(hasattr(dlg, "_cmb_practice_weapon"))
            self.assertFalse(hasattr(dlg, "_btn_send_wfsim"))

            # Highlighted dropdown container + switchable hint badge
            self.assertEqual(dlg._dropdown_box.objectName(), "HighlightDropdownBox")
            cnt = dlg._cmb_build.count()
            self.assertGreaterEqual(cnt, 3)
            self.assertIn(f"可切换 {cnt} 套流派", dlg._lbl_switch_hint.text())

            # Author, date, and source URL
            self.assertIn("宕机_47", dlg._lbl_author.text())
            self.assertIn("2026-12-25", dlg._lbl_date.text())
            self.assertIsNotNone(dlg._active_source_url)
            self.assertIn("bilibili.com/video/BV", dlg._active_source_url)

            # In-game Arsenal layout: Aura (0,1), Exilus (0,2), 8 Mods (1..2,0..3), 2 Frameless Arcanes (1..2,4)
            self.assertEqual(len(dlg._slot_frames), 12)
            self.assertIsNotNone(dlg._mod_grid.itemAtPosition(0, 1))
            self.assertIsNotNone(dlg._mod_grid.itemAtPosition(0, 2))
            self.assertIsNotNone(dlg._mod_grid.itemAtPosition(1, 0))
            self.assertIsNotNone(dlg._mod_grid.itemAtPosition(2, 3))

            arc1 = dlg._mod_grid.itemAtPosition(1, 4).widget()
            arc2 = dlg._mod_grid.itemAtPosition(2, 4).widget()
            self.assertEqual(arc1.objectName(), "FramelessArcaneSlot")
            self.assertEqual(arc2.objectName(), "FramelessArcaneSlot")
            self.assertIn("border: none", arc1.styleSheet())
            self.assertIsInstance(arc1.layout(), QHBoxLayout)
            self.assertGreaterEqual(arc1.width(), 110)
            self.assertLessEqual(arc1.width(), 130)
            self.assertEqual(dlg._mod_grid.columnStretch(4), 0)
            arc1_icon = arc1.findChild(QLabel, "ArcaneIconLabel")
            arc1_name = arc1.findChild(QLabel, "ArcaneNameLabel")
            self.assertIsNotNone(arc1_icon)
            self.assertIsNotNone(arc1_name)

            # Left Warframe Panel Stats sidebar: compact width (140~160), icons ONLY for health/shield/energy
            sidebar = dlg._stats_sidebar
            self.assertFalse(sidebar.isHidden())
            self.assertGreaterEqual(sidebar.width(), 140)
            self.assertLessEqual(sidebar.width(), 160)
            stat_icons = sidebar.findChildren(QLabel, "PanelStatIconLabel")
            self.assertEqual([lbl.property("stat_key") for lbl in stat_icons], ["health", "energy", "shield", "armor"])
            self.assertTrue(all(not lbl.pixmap().isNull() for lbl in stat_icons))
            # Verify strength/duration/efficiency/range rows have ZERO icons
            for ab_key in ("strength", "duration", "efficiency", "range"):
                ab_row = sidebar.findChild(QWidget, f"StatRow_{ab_key}")
                self.assertIsNotNone(ab_row)
                self.assertEqual(ab_row.findChildren(QLabel, "PanelStatIconLabel"), [])

            # Polarity icons rendered on mod cards, and Arcane icon matches polarity icon size
            pol_labels = dlg._grid_container.findChildren(QLabel, "PolarityIconLabel")
            self.assertGreaterEqual(len(pol_labels), 8)
            pol_pm = pol_labels[0].pixmap()
            self.assertEqual(arc1_icon.width(), pol_pm.width())
            self.assertEqual(arc1_icon.height(), pol_pm.height())

            # Archon Shards rendered as individual shard icons (Gauss Tenacity: 3 blue + 1 yellow + 1 yellow = 5)
            shards_row = dlg._detail_container.findChild(QWidget, "ArchonShardsRow")
            self.assertIsNotNone(shards_row)
            shard_icons = shards_row.findChildren(QLabel, "ArchonShardIconLabel")
            self.assertEqual(len(shard_icons), 5)
            shard_keys = [lbl.property("shard_key") for lbl in shard_icons]
            self.assertEqual(shard_keys.count("azure"), 3)
            self.assertEqual(shard_keys.count("amber"), 2)
            self.assertTrue(all(not lbl.pixmap().isNull() for lbl in shard_icons))

            # Verify Brysko templates (brysko_jun_xv has NO panel_stats; brysko_card has only ability stats)
            self.assertEqual(parse_archon_shard_spec("3红(技能强度)"), ("crimson", 3, "技能强度"))
            self.assertEqual(parse_archon_shard_spec("建议含黄石(开局能量)"), ("amber", 1, "建议含 · 开局能量"))
            self.assertEqual(parse_archon_shard_spec("其余随意"), (None, 0, "其余随意"))
            dlg.show_for_entity("Brysko", "卡牌男枪")
            self.assertEqual(dlg.current_build_id(), "brysko_jun_xv")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_health").text(), "—")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_strength").text(), "—")
            # Switch to brysko_card (partial panel_stats: no health/shield/energy, has strength/duration/efficiency/range)
            dlg._cmb_build.setCurrentIndex(1)
            self.assertEqual(dlg.current_build_id(), "brysko_card")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_health").text(), "—")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_strength").text(), "288%")
            bry_shards = dlg._detail_container.findChild(QWidget, "ArchonShardsRow")
            self.assertIsNotNone(bry_shards)
            bry_icons = bry_shards.findChildren(QLabel, "ArchonShardIconLabel")
            self.assertEqual([lbl.property("shard_key") for lbl in bry_icons].count("crimson"), 3)
            self.assertEqual([lbl.property("shard_key") for lbl in bry_icons].count("amber"), 2)

            # Switch across ALL 14 frame templates to guarantee zero crashes on any missing/partial panel_stats
            dlg.show_for_entity("", "")
            for i in range(dlg._cmb_build.count()):
                dlg._cmb_build.setCurrentIndex(i)

            # Switch back to Gauss to verify Required Synergies card
            dlg.show_for_entity("Gauss Prime", "迅电驰影 Prime")
            # Exclusive dropdown must NOT include generic_archetypes
            gauss_ids = [dlg._cmb_build.itemData(i) for i in range(dlg._cmb_build.count())]
            self.assertGreaterEqual(len(gauss_ids), 3)
            self.assertFalse(any(str(x).startswith("generic_") for x in gauss_ids))
            self.assertEqual(len(repo.list_generic_archetypes()), 4)

            # Manual click on "通用模板" toggles to the 4 generic archetypes and computes live panel stats
            self.assertFalse(dlg._btn_generic_templates.isHidden())
            dlg._btn_generic_templates.click()
            self.assertTrue(dlg._showing_generic_mode)
            self.assertEqual(dlg._cmb_build.count(), 4)
            gen_ids = [dlg._cmb_build.itemData(i) for i in range(dlg._cmb_build.count())]
            self.assertEqual(
                gen_ids,
                ["generic_shield_gate", "generic_health_tank", "generic_range_nuke", "generic_team_support"],
            )
            # 1) Shield Gate: Shield x0.20 -> ×20%, Energy +185% -> ×285%, Health -> —, 199/179/45/145
            dlg._cmb_build.setCurrentIndex(0)
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_health").text(), "—")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_shield").text(), "×20%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_energy").text(), "×285%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_strength").text(), "199%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_duration").text(), "179%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_efficiency").text(), "45%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_range").text(), "145%")

            # 2) Health Tank (3-piece Umbral): Health ×280%, Shield —, Energy ×285%, 177/155/100/100
            dlg._cmb_build.setCurrentIndex(1)
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_health").text(), "×280%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_shield").text(), "—")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_energy").text(), "×285%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_strength").text(), "177%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_duration").text(), "155%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_efficiency").text(), "100%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_range").text(), "100%")

            # 3) Range Nuke: Energy ×285%, 194/127.5/45/280
            dlg._cmb_build.setCurrentIndex(2)
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_energy").text(), "×285%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_strength").text(), "194%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_duration").text(), "127.5%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_efficiency").text(), "45%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_range").text(), "280%")

            # 4) Team Support: Energy ×285%, 243/254/45/79
            dlg._cmb_build.setCurrentIndex(3)
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_health").text(), "—")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_energy").text(), "×285%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_strength").text(), "243%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_duration").text(), "254%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_efficiency").text(), "45%")
            self.assertEqual(sidebar.findChild(QLabel, "StatValue_range").text(), "79%")

            # Efficiency 175% cap check
            cap_stats = compute_panel_stats_from_mods(["简化", "弹指瞬技"])
            self.assertEqual(cap_stats["efficiency"], "175%")

            # Toggle back to Gauss exclusive builds
            dlg._btn_generic_templates.click()
            self.assertFalse(dlg._showing_generic_mode)
            self.assertGreaterEqual(dlg._cmb_build.count(), 3)

            # Warframe with zero exclusive builds shows clean EmptyStateCard + direct generic template trigger
            dlg.show_for_entity("__NoExclusiveBuildFrame__", "无专属流派测试甲")
            self.assertEqual(dlg._cmb_build.count(), 0)
            self.assertTrue(dlg._grid_container.isHidden())
            empty_card = dlg._detail_container.findChild(QWidget, "EmptyStateCard")
            self.assertIsNotNone(empty_card)
            open_gen_btn = empty_card.findChild(QPushButton, "EmptyOpenGenericBtn")
            self.assertIsNotNone(open_gen_btn)
            open_gen_btn.click()
            self.assertTrue(dlg._showing_generic_mode)
            self.assertEqual(dlg._cmb_build.count(), 4)
            self.assertFalse(dlg._grid_container.isHidden())

            # Restore Gauss for subsequent assertions
            dlg.show_for_entity("Gauss Prime", "迅电驰影 Prime")

            # Gauss Tenacity build renders Required Synergies card (Panzer Vulpaphyla + Akarius Prime)
            syn_card = dlg._detail_container.findChild(QWidget, "RequiredSynergiesCard")
            self.assertIsNotNone(syn_card)
            syn_texts = " ".join(lbl.text() for lbl in syn_card.findChildren(QLabel))
            self.assertIn("铁甲狐帕菲拉", syn_texts)
            self.assertIn("阿利乌双枪 Prime", syn_texts)

            # Atlas Prime renders Exalted Weapon (Landslide Fists Prime) + Required Synergies (Huras Kubrow + Batoten)
            dlg.show_for_entity("Atlas Prime", "撼天刑者 Prime")
            ew_card = dlg._detail_container.findChild(QWidget, "ExaltedWeaponCard")
            self.assertIsNotNone(ew_card)
            ew_texts = " ".join(lbl.text() for lbl in ew_card.findChildren(QLabel))
            self.assertIn("土石坍方 Prime", ew_texts)
            self.assertIn("近战·侵染", ew_texts)
            atlas_syn = dlg._detail_container.findChild(QWidget, "RequiredSynergiesCard")
            self.assertIsNotNone(atlas_syn)
            atlas_syn_texts = " ".join(lbl.text() for lbl in atlas_syn.findChildren(QLabel))
            self.assertIn("匿踪型库狛", atlas_syn_texts)
            self.assertIn("巴托腾", atlas_syn_texts)
        finally:
            dlg.close()

    def test_dedicated_companion_dialog_separate_from_warframe_and_weapon(self) -> None:
        repo = PlayerBuildRepository.instance()
        comp_dlg = PlayerBuildsDialog(kind="companion", lang="zh_CN", repo=repo)
        opt_dlg = BuildOptimizerDialog(settings=UserSettings())
        opt_dlg.retranslate_ui("zh_CN")
        try:
            comp_dlg.show_for_entity("Panzer Vulpaphyla", "铁甲狐帕菲拉")
            self.assertIn("同伴固定配卡", comp_dlg.windowTitle())
            self.assertGreaterEqual(comp_dlg._cmb_build.count(), 1)
            self.assertEqual(len(comp_dlg._slot_frames), 10)  # 2x5 companion mod layout
            pol_labels = comp_dlg._grid_container.findChildren(QLabel, "PolarityIconLabel")
            self.assertGreaterEqual(len(pol_labels), 8)

            # Weapon optimizer stays strictly for weapons (no Warframe/Companion menu categories)
            opt_dlg.show_practice_mode()
            wmenu = opt_dlg._cmb_practice_weapon.build_category_menu()
            try:
                top_titles = [a.text() for a in wmenu.actions() if a.menu() is not None]
                self.assertEqual(len(top_titles), 4)
                self.assertFalse(any(t.startswith(("战甲", "同伴")) for t in top_titles))
            finally:
                wmenu.deleteLater()

            # ResourceWikiTabWidget routes Warframe & Companion build buttons to distinct signals
            from src.resource_wiki_tab import ResourceWikiTabWidget

            rw = ResourceWikiTabWidget(initial_lang="zh_CN")
            try:
                wf_hits = []
                cp_hits = []
                wp_hits = []
                rw.open_warframe_build_requested.connect(lambda en, zh: wf_hits.append((en, zh)))
                rw.open_companion_build_requested.connect(lambda en, zh: cp_hits.append((en, zh)))
                rw.open_build_requested.connect(lambda en, zh: wp_hits.append((en, zh)))

                rw._select_subview("warframes")
                rw._select_subview("companions")
                rw._warframe_view.open_build_requested.emit("Gauss Prime", "迅电驰影 Prime")
                rw._companion_view.open_build_requested.emit("Panzer Vulpaphyla", "铁甲狐帕菲拉")
                self.assertEqual(wf_hits, [("Gauss Prime", "迅电驰影 Prime")])
                self.assertEqual(cp_hits, [("Panzer Vulpaphyla", "铁甲狐帕菲拉")])
                self.assertEqual(wp_hits, [])
            finally:
                rw.close()
        finally:
            comp_dlg.close()
            opt_dlg.close()

    def test_english_ui_translates_mods_arcanes_shards_and_templates_without_cjk_leak(self) -> None:
        import re

        cjk_re = re.compile(r"[\u4e00-\u9fff]")
        repo = PlayerBuildRepository.instance()
        dlg = PlayerBuildsDialog(kind="warframe", lang="en_US", repo=repo)
        try:
            # 1) Generic Templates mode in English must have ZERO Chinese characters anywhere in UI
            dlg.show_for_entity("Gauss Prime", "迅电驰影 Prime")
            dlg.set_generic_mode(True)
            for idx in range(dlg._cmb_build.count()):
                dlg._cmb_build.setCurrentIndex(idx)
                texts = [lbl.text() for lbl in dlg.findChildren(QLabel)]
                texts.append(dlg._cmb_build.currentText())
                leaked = [t for t in texts if cjk_re.search(t)]
                self.assertEqual(leaked, [], f"CJK leaked in EN generic build #{idx}: {leaked}")
            # Verify specific official English Mod & Arcane names on Team Support (index 3)
            dlg._cmb_build.setCurrentIndex(3)
            grid_texts = " | ".join(lbl.text() for lbl in dlg._grid_container.findChildren(QLabel))
            self.assertIn("Blind Rage", grid_texts)
            self.assertIn("Primed Flow", grid_texts)
            self.assertIn("Molt Augmented", grid_texts)
            self.assertIn("Arcane Energize", grid_texts)

            # 2) Exclusive Gauss Prime in English renders official English Mods, Arcanes, Synergies, Shards
            dlg.set_generic_mode(False)
            dlg.show_for_entity("Gauss Prime", "迅电驰影 Prime")
            self.assertIn("Tenacity Immortal", dlg._cmb_build.currentText())
            g_texts = " | ".join(lbl.text() for lbl in dlg._grid_container.findChildren(QLabel))
            self.assertIn("Corrosive Projection", g_texts)
            self.assertIn("Molt Reconstruct", g_texts)
            d_texts = " | ".join(lbl.text() for lbl in dlg._detail_container.findChildren(QLabel))
            self.assertIn("Starting Energy", d_texts)
            self.assertIn("Panzer Vulpaphyla", d_texts)
            self.assertIn("Akarius Prime", d_texts)
        finally:
            dlg.close()


    def test_remote_hot_update_player_builds_mirror_fallback_and_validation(self) -> None:
        from src.data_updater import (
            HOT_UPDATE_ALL_MODULES,
            PLAYER_BUILDS_REMOTE_URLS,
            sync_player_builds_from_remote,
        )

        self.assertIn("player_builds", HOT_UPDATE_ALL_MODULES)
        self.assertGreaterEqual(len(PLAYER_BUILDS_REMOTE_URLS), 2)

        calls: list[str] = []

        def fake_fetch(url: str, timeout: int):
            calls.append(url)
            if len(calls) == 1:
                raise OSError("Simulated primary CDN timeout")
            return {
                "schema_version": "1.1",
                "updated_at": "2026-12-26",
                "frame_templates": [
                    {
                        "id": "remote_test_frame",
                        "frame": "Volt Prime",
                        "frame_zh": "电男",
                        "name": "云端热更新测试流",
                        "mods": ["盲怒"],
                    }
                ],
                "companion_templates": [],
                "weapon_templates": [],
            }

        with tempfile.TemporaryDirectory() as tmpdir:
            res = sync_player_builds_from_remote(target_dir=Path(tmpdir), fetcher=fake_fetch)
            self.assertEqual(len(calls), 2)
            self.assertEqual(res["frame_count"], 1)
            saved = Path(tmpdir) / "companion_and_frame_templates.json"
            self.assertTrue(saved.is_file())
            parsed = json.loads(saved.read_text(encoding="utf-8"))
            self.assertEqual(parsed["frame_templates"][0]["id"], "remote_test_frame")

            # Invalid empty payload must fail without overwriting valid local file
            with self.assertRaises(RuntimeError):
                sync_player_builds_from_remote(
                    target_dir=Path(tmpdir),
                    fetcher=lambda _u, _t: {"frame_templates": []},
                )
            still_valid = json.loads(saved.read_text(encoding="utf-8"))
            self.assertEqual(still_valid["frame_templates"][0]["id"], "remote_test_frame")


if __name__ == "__main__":
    unittest.main()
