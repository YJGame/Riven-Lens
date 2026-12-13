"""Unit tests for global WishlistStore, Actionable Now evaluator, Baro owned sync,
Relic overlay wishlist highlighting, and WishlistTabWidget.
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QLabel

from src.companion_overlays import RelicRewardsOverlayWindow
from src.relic_prices import RelicRewardMatch
from src.settings_manager import load_user_settings
from src.wishlist_store import WishlistPrimePart, WishlistStore
from src.wishlist_tab import WishlistTabWidget


_APP: QApplication | None = None


def _ensure_qapp() -> QApplication:
    global _APP
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _APP = app
    return app


class TestWishlistStore(unittest.TestCase):
    def setUp(self) -> None:
        _ensure_qapp()
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp_dir = Path(self._tmp.name)
        self.wl_path = self.tmp_dir / "wishlist.json"
        self.settings_path = self.tmp_dir / "user_settings.json"
        self.store = WishlistStore(self.wl_path, settings_path=self.settings_path)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_atomic_persistence_roundtrip_all_five_types(self) -> None:
        # 1. Prime set
        p_item = self.store.add_prime_set("acceltra_prime_set")
        self.assertEqual(p_item.item_type, "prime_set")
        self.assertGreaterEqual(len(p_item.parts), 3)

        # 2. Market item
        m_item = self.store.add_market_item(
            "arcane_energize",
            "Arcane Energize",
            "赋能·充沛",
            target_price=400,
            last_sell_price=450,
        )
        self.assertEqual(m_item.target_price, 400)

        # 3. Rotation item (Coda with element + min %)
        r_item = self.store.add_rotation_item(
            "coda",
            "Coda Hema",
            "终幕·赫马",
            target_element="toxin",
            min_bonus_pct=50.0,
        )
        self.assertEqual(r_item.target_element, "toxin")
        self.assertEqual(r_item.min_bonus_pct, 50.0)

        # 4. Relic
        rel_item = self.store.add_relic("Axi W4 Relic", "后纪 W4 遗物")
        self.assertEqual(rel_item.relic_era, "axi")

        # 5. Resource
        res_item = self.store.add_resource(
            "argon_crystal",
            "Argon Crystal",
            "氩结晶",
            top1_title="虚空歼灭砸罐子",
            top1_location="虚空 - Hepit / Ukko",
        )
        self.assertEqual(res_item.top1_title, "虚空歼灭砸罐子")

        # Verify atomic JSON file on disk and clean reload in a brand-new instance
        self.assertTrue(self.wl_path.is_file())
        raw = json.loads(self.wl_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["schema_version"], 1)
        self.assertEqual(len(raw["items"]), 5)

        reloaded = WishlistStore(self.wl_path, settings_path=self.settings_path)
        self.assertEqual(len(reloaded.list_items()), 5)
        reloaded_coda = reloaded.find_item(item_type="rotation_item", rotation_source="coda", name_en="Coda Hema")
        self.assertIsNotNone(reloaded_coda)
        self.assertEqual(reloaded_coda.target_element, "toxin")
        self.assertEqual(reloaded_coda.min_bonus_pct, 50.0)

    def test_prime_parts_progress_archive_and_relic_missing_match(self) -> None:
        parts = [
            WishlistPrimePart(slug="gauss_prime_blueprint", name_en="Gauss Prime Blueprint", name_zh="Gauss Prime 蓝图"),
            WishlistPrimePart(slug="gauss_prime_chassis", name_en="Gauss Prime Chassis", name_zh="Gauss Prime 机体"),
            WishlistPrimePart(slug="gauss_prime_neuroptics", name_en="Gauss Prime Neuroptics", name_zh="Gauss Prime 头部神经光元"),
            WishlistPrimePart(slug="gauss_prime_systems", name_en="Gauss Prime Systems", name_zh="Gauss Prime 系统"),
        ]
        it = self.store.add_prime_set(
            "gauss_prime_set",
            name_en="Gauss Prime Set",
            name_zh="Gauss Prime 一套",
            parts=parts,
        )
        self.assertEqual(it.progress_text, "0/4")
        self.assertFalse(it.is_prime_complete)

        # Toggle 2 parts owned -> progress 2/4
        self.store.toggle_prime_part(it.id, "gauss_prime_blueprint", True)
        self.store.toggle_prime_part(it.id, "gauss_prime_chassis", True)
        refreshed = self.store.get_item(it.id)
        self.assertIsNotNone(refreshed)
        self.assertEqual(refreshed.progress_text, "2/4")
        self.assertFalse(refreshed.is_prime_complete)

        # Relic OCR match: owned part must NOT match; unowned part MUST match
        self.assertIsNone(
            self.store.match_missing_prime_part(en_name="Gauss Prime Blueprint", zh_name="Gauss Prime 蓝图")
        )
        hit = self.store.match_missing_prime_part(en_name="Gauss Prime Systems", zh_name="Gauss Prime 系统")
        self.assertIsNotNone(hit)
        self.assertEqual(hit[1].slug, "gauss_prime_systems")

        # Complete remaining 2 parts -> 4/4 & complete
        self.store.toggle_prime_part(it.id, "gauss_prime_neuroptics", True)
        self.store.toggle_prime_part(it.id, "gauss_prime_systems", True)
        self.assertEqual(self.store.get_item(it.id).progress_text, "4/4")
        self.assertTrue(self.store.get_item(it.id).is_prime_complete)

        # Archive hides it from active list
        self.store.archive_item(it.id, True)
        self.assertEqual(len(self.store.list_items(include_archived=False)), 0)
        self.assertEqual(len(self.store.list_items(include_archived=True)), 1)

    def test_baro_obtained_syncs_user_settings_baro_owned_items(self) -> None:
        synced_events = []
        self.store.baro_owned_sync_requested.connect(lambda k, owned: synced_events.append((k, owned)))

        baro_item = self.store.add_rotation_item(
            "baro",
            "Primed Flow",
            "川流不息 Prime",
            baro_key="/Lotus/Upgrades/Mods/Warframe/Expert/AvatarPowerMaxModExpert",
            ducats=350,
            credits=110000,
        )
        self.store.mark_obtained(baro_item.id, True)

        # Signal emitted
        self.assertEqual(
            synced_events,
            [("/Lotus/Upgrades/Mods/Warframe/Expert/AvatarPowerMaxModExpert", True)],
        )
        # Persisted into user_settings.json -> baro_owned_items
        loaded_settings = load_user_settings(self.settings_path)
        self.assertIn(
            "/Lotus/Upgrades/Mods/Warframe/Expert/AvatarPowerMaxModExpert",
            loaded_settings.baro_owned_items,
        )

    def test_evaluate_actionable_items_across_sources(self) -> None:
        # Market hit (sell 380 <= target 400)
        self.store.add_market_item("arcane_energize", "Arcane Energize", "赋能·充沛", target_price=400, last_sell_price=380)
        # Baro item
        self.store.add_rotation_item("baro", "Primed Flow", "川流不息 Prime", baro_key="primed flow")
        # Circuit frame
        self.store.add_rotation_item("circuit_frame", "Mag", "磁力")
        # Coda weapon meeting threshold (>= 50% toxin)
        self.store.add_rotation_item("coda", "Coda Hema", "终幕·赫马", target_element="toxin", min_bonus_pct=50.0)
        # Coda weapon NOT meeting threshold (wants >= 55% heat, shop has 42% cold)
        self.store.add_rotation_item("coda", "Coda Mire", "终幕·米尔", target_element="heat", min_bonus_pct=55.0)

        fake_snap = SimpleNamespace(
            void_trader=SimpleNamespace(
                active=True,
                inventory=[SimpleNamespace(item="Primed Flow", unique_name="primed flow", ducats=350)],
            ),
            circuit=SimpleNamespace(
                normal_frames=["Mag (磁力)"],
                normal_frames_en=["Mag"],
                steel_path_incarnons=[],
                steel_path_incarnons_en=[],
            ),
            coda_rotation=SimpleNamespace(
                shop_key="coda",
                weapons=[
                    SimpleNamespace(weapon_en="Coda Hema", weapon_zh="终幕·赫马", element_en="toxin", element_zh="毒素", bonus_pct=54.0),
                    SimpleNamespace(weapon_en="Coda Mire", weapon_zh="终幕·米尔", element_en="cold", element_zh="冰冻", bonus_pct=42.0),
                ],
            ),
            tenet_rotation=None,
        )

        actionable = self.store.evaluate_actionable_items(fake_snap)
        names = {a.item.name_en for a in actionable}
        self.assertIn("Arcane Energize", names)
        self.assertIn("Primed Flow", names)
        self.assertIn("Mag", names)
        self.assertIn("Coda Hema", names)
        self.assertNotIn("Coda Mire", names)

    def test_relic_overlay_highlights_missing_wishlist_part(self) -> None:
        # Temporarily swap singleton instance so RelicRewardsOverlayWindow uses test store
        orig = WishlistStore._instance
        WishlistStore._instance = self.store
        try:
            parts = [
                WishlistPrimePart(slug="glaive_prime_blueprint", name_en="Glaive Prime Blueprint", name_zh="战刃 Prime 蓝图", owned=False),
                WishlistPrimePart(slug="glaive_prime_blade", name_en="Glaive Prime Blade", name_zh="战刃 Prime 刀刃", owned=True),
            ]
            self.store.add_prime_set("glaive_prime_set", name_en="Glaive Prime Set", name_zh="战刃 Prime 一套", parts=parts)

            win = RelicRewardsOverlayWindow(lang="zh_CN")
            try:
                matches = [
                    RelicRewardMatch(raw_text="Glaive Prime Blueprint", matched_zh="战刃 Prime 蓝图", matched_en="Glaive Prime Blueprint", plat_price=15, ducats=100),
                    RelicRewardMatch(raw_text="Glaive Prime Blade", matched_zh="战刃 Prime 刀刃", matched_en="Glaive Prime Blade", plat_price=80, ducats=45),
                ]
                win.show_relic_rewards(matches)
                self.assertEqual(len(win._row_widgets), 2)
                self.assertTrue(bool(win._row_widgets[0].property("wishlist_hit")))
                self.assertFalse(bool(win._row_widgets[1].property("wishlist_hit")))
                badges = [lbl.text() for lbl in win._row_widgets[0].findChildren(QLabel) if lbl.objectName() == "RelicWishlistBadge"]
                self.assertTrue(any("愿望单缺件" in b for b in badges))
            finally:
                win.close()
                win.deleteLater()
        finally:
            WishlistStore._instance = orig

    def test_wishlist_tab_widget_renders_cleanly(self) -> None:
        self.store.add_prime_set("acceltra_prime_set")
        self.store.add_resource("argon_crystal", "Argon Crystal", "氩结晶", top1_title="砸罐子", top1_location="虚空")
        tab = WishlistTabWidget(store=self.store, initial_lang="zh_CN")
        try:
            tab.set_language("en_US")
            tab.set_font_size(14)
            tab.refresh_view()
            self.assertGreater(tab._list_lay.count(), 1)
        finally:
            tab.close()
            tab.deleteLater()

    def test_market_item_primed_fulmination_baro_dual_linkage(self) -> None:
        """Market item 'Primed Fulmination' auto-detects Baro trackable, triggers Actionable Now,
        matches Baro inventory, respects notify toggle, and syncs baro_owned_items on obtain."""
        from src.worldstate_tab import WorldstateTabWidget

        item = self.store.add_market_item(
            "primed_fulmination",
            "Primed Fulmination",
            "猛烈爆发 Prime",
            target_price=80,
            last_sell_price=120,
            icon_category="mod",
        )
        self.assertEqual(item.item_type, "market_item")
        self.assertTrue(item.is_baro_trackable())
        self.assertTrue(item.baro_notify_enabled)

        # Baro inventory match works even though primary item_type is market_item
        baro_match = self.store.match_baro_item(
            item_id="/Lotus/Upgrades/Mods/Pistol/Expert/WeaponExplosionRadiusModExpert",
            raw_en="Primed Fulmination",
            en_clean="Primed Fulmination",
            display_name="猛烈爆发 Prime",
        )
        self.assertIsNotNone(baro_match)
        self.assertEqual(baro_match.id, item.id)

        mock_snap = SimpleNamespace(
            void_trader=SimpleNamespace(
                is_active=True,
                inventory=[
                    SimpleNamespace(
                        item="Primed Fulmination",
                        unique_name="/Lotus/Upgrades/Mods/Pistol/Expert/WeaponExplosionRadiusModExpert",
                        ducats=350,
                        credits=140000,
                    )
                ],
            ),
            circuit=None,
            coda_rotation=None,
            tenet_rotation=None,
        )

        # Actionable Now surfaces it as Baro Live with source_kind="baro"
        actionable = self.store.evaluate_actionable_items(mock_snap)
        baro_hits = [a for a in actionable if a.item.id == item.id and a.source_kind == "baro"]
        self.assertEqual(len(baro_hits), 1)
        self.assertEqual(baro_hits[0].badge_zh, "奸商在售")

        # WorldstateTabWidget deduplicated desktop alert fires when enabled, skips when muted
        orig = WishlistStore._instance
        WishlistStore._instance = self.store
        emitted: list[tuple[str, str]] = []
        try:
            ws_tab = WorldstateTabWidget(initial_lang="zh_CN")
            try:
                ws_tab.tray_alert_requested.connect(lambda t, m: emitted.append((t, m)))
                ws_tab._evaluate_wishlist_notifications(mock_snap)
                self.assertEqual(len(emitted), 1)
                self.assertIn("猛烈爆发 Prime", emitted[0][1])

                # Dedup: second call with same snapshot does NOT re-notify
                ws_tab._evaluate_wishlist_notifications(mock_snap)
                self.assertEqual(len(emitted), 1)

                # Muted: clear dedup cache and disable baro_notify_enabled -> must NOT notify
                ws_tab._notified_wishlist_keys.clear()
                self.store.set_baro_notify_enabled(item.id, False)
                ws_tab._evaluate_wishlist_notifications(mock_snap)
                self.assertEqual(len(emitted), 1)
            finally:
                ws_tab.shutdown()
                ws_tab.deleteLater()
                _ensure_qapp().processEvents()
        finally:
            WishlistStore._instance = orig

        # WishlistTabWidget includes Baro-trackable market_item under "rotation_item" chip too
        tab = WishlistTabWidget(store=self.store, initial_lang="zh_CN")
        try:
            tab._worldstate_snapshot = mock_snap
            tab._set_filter("rotation_item")
            _ensure_qapp().processEvents()
            self.assertGreater(tab._list_lay.count(), 1)
        finally:
            tab.shutdown()
            tab.close()
            tab.deleteLater()
            _ensure_qapp().processEvents()

        # Marking obtained syncs baro_owned_items into user_settings.json
        self.store.mark_obtained(item.id, True)
        st = load_user_settings(self.settings_path)
        self.assertTrue(any("fulmination" in k.lower() for k in st.baro_owned_items))

    def test_omnibox_unified_search_one_click_add_and_inline_edit(self) -> None:
        from src.wishlist_tab import (
            WishlistTabWidget,
            find_existing_wishlist_item_for_candidate,
        )

        _ensure_qapp()
        tab = WishlistTabWidget(store=self.store, initial_lang="zh_CN")
        try:
            tab.resize(900, 620)
            tab.show()
            _ensure_qapp().processEvents()

            # 1. No standalone "+ 添加愿望" button; placeholder reflects unified Omnibox
            self.assertFalse(hasattr(tab, "_btn_add"))
            self.assertIn("查找并添加", tab._inp_search.placeholderText())

            # 2. Typing populates the floating Omnibox popup with catalog matches
            tab._inp_search.setText("Primed Fulmination")
            tab._refresh_omnibox_popup()
            self.assertTrue(tab._omnibox_popup.isVisible())
            self.assertGreater(tab._omnibox_popup.candidate_count(), 0)

            top_cand = tab._omnibox_popup.selected_candidate()
            self.assertIsNotNone(top_cand)
            self.assertIsNone(find_existing_wishlist_item_for_candidate(self.store, top_cand))

            # 3. Activating a candidate adds directly (no dialog), clears search, hides popup
            tab._on_omnibox_candidate_activated(top_cand)
            _ensure_qapp().processEvents()
            self.assertEqual(tab._inp_search.text(), "")
            self.assertFalse(tab._omnibox_popup.isVisible())
            added = find_existing_wishlist_item_for_candidate(self.store, top_cand)
            self.assertIsNotNone(added)
            self.assertIn(added.id, tab._card_widgets_by_id)

            # 4. Searching again shows it as already wishlisted, and hideEvent hides popup
            tab._inp_search.setText("Primed Fulmination")
            tab._refresh_omnibox_popup()
            self.assertTrue(tab._omnibox_popup.isVisible())
            tab.hide()
            _ensure_qapp().processEvents()
            self.assertFalse(tab._omnibox_popup.isVisible())
        finally:
            tab.shutdown()
            tab.close()
            tab.deleteLater()
            _ensure_qapp().processEvents()


if __name__ == "__main__":
    unittest.main()
