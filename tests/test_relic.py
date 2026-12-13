"""Unit tests for Phase 2.5 + Phase 3: Wishlist Global Auto-Classification, Relic Engine, & Cross-Tab Jump."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from src.relic_data import (
    RelicDrop,
    RelicFarmSource,
    RelicRecord,
    RelicRepository,
    build_relic_catalog_from_sources,
    classify_relic_status,
    compute_expected_minutes_per_relic,
    compute_relic_ev,
    compute_squad_drop_chance,
    format_radshare_chat,
    match_fissures_to_sources,
)
from src.relic_tab import RelicTabWidget
from src.wishlist_store import WishlistStore
from src.wishlist_tab import (
    WishlistTabWidget,
    build_global_wishlist_index,
    search_global_wishlist_candidates,
)


_QAPP: QApplication | None = None


def _ensure_qapp() -> QApplication:
    global _QAPP
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _QAPP = app
    return app


def _make_sample_relics() -> list[RelicRecord]:
    d_rare = RelicDrop(
        item_name_en="Acceltra Prime Barrel",
        item_name_zh="迅发电浆炮 Prime 枪管",
        slug="acceltra_prime_barrel",
        rarity="Rare",
        intact_chance=2.0,
        radiant_chance=10.0,
        plat_price=20.0,
        ducats=100,
    )
    d_unc = RelicDrop(
        item_name_en="Ash Prime Systems Blueprint",
        item_name_zh="Ash Prime 系统 蓝图",
        slug="ash_prime_systems_blueprint",
        rarity="Uncommon",
        intact_chance=11.0,
        radiant_chance=20.0,
        plat_price=10.0,
        ducats=45,
    )
    d_com = RelicDrop(
        item_name_en="Braton Prime Stock",
        item_name_zh="布莱顿 Prime 枪托",
        slug="braton_prime_stock",
        rarity="Common",
        intact_chance=25.33,
        radiant_chance=16.67,
        plat_price=2.0,
        ducats=15,
    )
    ev_i, ev_r, ev_g, ev_di, ev_dr = compute_relic_ev([d_rare, d_unc, d_com])

    src_cap = RelicFarmSource(
        node_code="SolNode400",
        node_name_en="Hepit",
        node_name_zh="Hepit",
        planet_en="Void",
        planet_zh="虚空",
        mission_type_en="Capture",
        mission_type_zh="捕获",
        rotation="",
        drop_chance=14.29,
        source_kind="star_chart",
        avg_round_min=1.2,
        expected_min_per_relic=8.4,
    )

    r_active = RelicRecord(
        unique_name="/Lotus/Types/Game/Projections/T1VoidProjectionTestABronze",
        tier="Lith",
        code="T1",
        name_en="Lith T1 Relic",
        name_zh="古纪 T1 遗物",
        slug="lith_t1_relic",
        base_status="active",
        status="active",
        drops=[d_rare, d_unc, d_com],
        sources=[src_cap],
        ev_intact_plat=ev_i,
        ev_radiant_plat=ev_r,
        ev_gain_per_100_traces=ev_g,
        ev_intact_ducats=ev_di,
        ev_radiant_ducats=ev_dr,
    )
    r_vaulted = RelicRecord(
        unique_name="/Lotus/Types/Game/Projections/T4VoidProjectionTestVaultBronze",
        tier="Axi",
        code="K1",
        name_en="Axi K1 Relic",
        name_zh="后纪 K1 遗物",
        slug="axi_k1_relic",
        base_status="vaulted",
        status="vaulted",
        drops=[d_rare, d_com],
        sources=[],
        ev_intact_plat=ev_i,
        ev_radiant_plat=ev_r,
        ev_gain_per_100_traces=ev_g,
        ev_intact_ducats=ev_di,
        ev_radiant_ducats=ev_dr,
    )
    return [r_active, r_vaulted]


class TestRelicEngineAndWishlistAutoClassify(unittest.TestCase):
    def test_six_state_classification(self) -> None:
        self.assertEqual(classify_relic_status(star_chart_hit=True), "active")
        self.assertEqual(classify_relic_status(resurgence_hit=True), "resurgence")
        self.assertEqual(classify_relic_status(tau_hit=True), "tau_legends")
        self.assertEqual(classify_relic_status(railjack_hit=True), "railjack")
        self.assertEqual(classify_relic_status(baro_ever=True), "baro")
        self.assertEqual(classify_relic_status(baro_live=True), "baro")
        self.assertEqual(classify_relic_status(), "vaulted")

    def test_ev_and_squad_odds_and_radshare_chat(self) -> None:
        drops = [
            RelicDrop("Rare Part", "稀有", "rare_part", "Rare", 2.0, 10.0, 50.0, 100),
            RelicDrop("Unc 1", "罕见1", "u1", "Uncommon", 11.0, 20.0, 10.0, 45),
            RelicDrop("Unc 2", "罕见2", "u2", "Uncommon", 11.0, 20.0, 10.0, 45),
            RelicDrop("Com 1", "常见1", "c1", "Common", 25.33, 16.67, 2.0, 15),
            RelicDrop("Com 2", "常见2", "c2", "Common", 25.33, 16.67, 2.0, 15),
            RelicDrop("Com 3", "常见3", "c3", "Common", 25.33, 16.67, 2.0, 15),
        ]
        ev_i, ev_r, ev_g, ev_di, ev_dr = compute_relic_ev(drops)
        self.assertGreater(ev_r, ev_i)
        self.assertAlmostEqual(ev_g, round(ev_r - ev_i, 2), places=2)
        self.assertGreater(ev_dr, ev_di)

        # 4x Radiant Rare: 1 - 0.9^4 = 34.39% -> 34.4%
        self.assertAlmostEqual(compute_squad_drop_chance(10.0, 4), 34.4, places=1)
        # 4x Radiant Uncommon: 1 - 0.8^4 = 59.04% -> 59.0%
        self.assertAlmostEqual(compute_squad_drop_chance(20.0, 4), 59.0, places=1)

        rec = _make_sample_relics()[1]
        self.assertEqual(format_radshare_chat(rec, refinement="radiant", lang="zh_CN"), "开 [后纪 K1 遗物] 光辉 1=3")
        self.assertEqual(format_radshare_chat(rec, refinement="radiant", lang="en_US"), "H [Axi K1 Relic] rad 1/4")

    def test_expected_minutes_per_relic_weights(self) -> None:
        exp_cap, avg_cap, ctrl_cap = compute_expected_minutes_per_relic("Capture", "", 14.29)
        self.assertAlmostEqual(avg_cap, 1.2, places=1)
        self.assertFalse(ctrl_cap)
        self.assertLess(exp_cap, 10.0)

        exp_dis, avg_dis, ctrl_dis = compute_expected_minutes_per_relic("Disruption", "C", 14.29)
        self.assertAlmostEqual(avg_dis, 2.8, places=1)
        self.assertTrue(ctrl_dis)
        # Disruption rotation C has multiplier 1.0 (controllable), faster than Survival rotation C (4x5m)
        exp_surv, _avg_s, _ctrl_s = compute_expected_minutes_per_relic("Survival", "C", 14.29)
        self.assertLess(exp_dis, exp_surv)

    def test_fissure_matching_and_reverse_part_lookup_and_worldstate_overlay(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = RelicRepository(cache_path=Path(td) / "relic_test_cache.json")
            repo.set_records_for_testing(_make_sample_relics())

            # Reverse lookup sorts Active before Vaulted
            hits = repo.find_relics_for_part(slug="acceltra_prime_barrel")
            self.assertEqual(len(hits), 2)
            self.assertEqual(hits[0][0].status, "active")
            self.assertEqual(hits[1][0].status, "vaulted")

            # Live WorldState overlay: Varzia promotes Axi K1 to resurgence & fissure lights up Hepit
            fake_fissure = SimpleNamespace(
                node="Hepit (Void)",
                node_en="Hepit (Void)",
                tier="Lith",
                is_hard=False,
                is_storm=False,
                expired=False,
            )
            fake_pvt = SimpleNamespace(
                relic_paths=["/Lotus/StoreItems/Types/Game/Projections/T4VoidProjectionTestVaultBronze"],
                expiry_utc=None,
            )
            fake_snap = SimpleNamespace(
                prime_vault_trader=fake_pvt,
                void_trader=None,
                fissures=[fake_fissure],
            )
            repo.apply_worldstate_overlay(fake_snap)

            axi_k1 = repo.get_relic("Axi K1 Relic")
            self.assertIsNotNone(axi_k1)
            self.assertEqual(axi_k1.status, "resurgence")
            self.assertTrue(any(s.source_kind == "resurgence" for s in axi_k1.effective_sources()))

            lith_t1 = repo.get_relic("Lith T1 Relic")
            self.assertIsNotNone(lith_t1)
            self.assertTrue(any(s.fissure_active for s in lith_t1.effective_sources()))

    def test_wishlist_global_search_auto_classification(self) -> None:
        index = build_global_wishlist_index(force_rebuild=True)
        self.assertGreater(len(index), 100)

        # 1. Prime Set
        c_ps = search_global_wishlist_candidates("Ash Prime Set", index=index, limit=10)
        self.assertTrue(any(c.item_type == "prime_set" and "ash prime" in c.name_en.lower() for c in c_ps))

        # 2. Standalone Prime Part
        c_pp = search_global_wishlist_candidates("Acceltra Prime Barrel", index=index, limit=10)
        self.assertTrue(any(c.item_type == "market_item" and c.is_prime_part for c in c_pp))

        # 3. Resource (CN & EN)
        c_res = search_global_wishlist_candidates("氩结晶", index=index, limit=10)
        self.assertTrue(any(c.item_type == "resource" and "argon" in c.name_en.lower() for c in c_res))

        # 4. Rotation (Coda / Tenet)
        c_rot = search_global_wishlist_candidates("Tenet", index=index, limit=15)
        self.assertTrue(any(c.item_type == "rotation_item" and c.rotation_source == "tenet" for c in c_rot))

        # 5. Market item (Arcane)
        c_mk = search_global_wishlist_candidates("Arcane Energize", index=index, limit=10)
        self.assertTrue(any(c.item_type == "market_item" and not c.is_prime_part for c in c_mk))

        # 6. Relic
        c_rel = search_global_wishlist_candidates("Relic", index=index, limit=15)
        self.assertTrue(any(c.item_type == "relic" for c in c_rel))

    def test_ui_smoke_omnibox_unified_search_and_relic_tab_focus(self) -> None:
        _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            store = WishlistStore(path=Path(td) / "wl.json")

            repo = RelicRepository(cache_path=Path(td) / "rc.json")
            repo.set_records_for_testing(_make_sample_relics())
            rtab = RelicTabWidget(repo=repo, store=store, initial_lang="zh_CN")
            self.assertTrue(rtab.focus_relic("Axi K1 Relic"))
            self.assertIn("axi_k1_relic", rtab._expanded_slugs)
            rtab.shutdown()

            wtab = WishlistTabWidget(store=store, initial_lang="zh_CN")
            try:
                # Confirm standalone "+ 添加愿望" button was removed in favor of unified Omnibox
                self.assertFalse(hasattr(wtab, "_btn_add"))
                self.assertTrue(hasattr(wtab, "_omnibox_popup"))
                jumped: list[str] = []
                wtab.open_relic_requested.connect(jumped.append)
                wtab.open_relic_requested.emit("Axi K1 Relic")
                self.assertEqual(jumped, ["Axi K1 Relic"])
            finally:
                wtab.shutdown()
                wtab.deleteLater()

    def test_requiem_active_vanguard_not_tau_resurgence_storeitems_and_zh_part_lookup(self) -> None:
        export_relics = {
            "/Lotus/Types/Game/Projections/T5VoidProjectionImmortalABronze": {
                "era": "Requiem", "category": "I", "quality": "VPQ_BRONZE",
            },
            "/Lotus/Types/Game/Projections/T5VoidProjectionImmortalBBronze": {
                "era": "Requiem", "category": "II", "quality": "VPQ_BRONZE",
            },
            "/Lotus/Types/Game/Projections/T5VoidProjectionImmortalCBronze": {
                "era": "Requiem", "category": "III", "quality": "VPQ_BRONZE",
            },
            "/Lotus/Types/Game/Projections/T5VoidProjectionImmortalDBronze": {
                "era": "Requiem", "category": "IV", "quality": "VPQ_BRONZE",
            },
            "/Lotus/Types/Game/Projections/T5VoidProjectionImmortalOmniA": {
                "era": "Requiem", "category": "Eterna", "quality": "VPQ_BRONZE",
            },
            "/Lotus/Types/Game/Projections/T4VanguardVaultABronze": {
                "era": "Vanguard", "category": "C1", "quality": "VPQ_BRONZE",
            },
            "/Lotus/Types/Game/Projections/T4VanguardVaultBBronze": {
                "era": "Vanguard", "category": "P1", "quality": "VPQ_BRONZE",
            },
            "/Lotus/Types/Game/Projections/T4VanguardVaultCBronze": {
                "era": "Vanguard", "category": "M1", "quality": "VPQ_BRONZE",
            },
            "/Lotus/Types/Game/Projections/T4VanguardVaultDBronze": {
                "era": "Vanguard", "category": "E1", "quality": "VPQ_BRONZE",
            },
        }
        de_public = {
            "/Lotus/Types/Game/Projections/T1VoidProjectionSevagothHydroidVaultABronze": {
                "era": "Lith", "category": "S20", "quality": "VPQ_BRONZE", "name": "Lith S20 Relic",
            },
            "/Lotus/Types/Game/Projections/T4VoidProjectionKullervoPrimeCBronze": {
                "era": "Axi", "category": "A24", "quality": "VPQ_BRONZE", "name": "Axi A24 Relic",
            },
        }
        wfcd_relics = [
            {
                "tier": "Axi",
                "relicName": "A24",
                "state": "Intact",
                "rewards": [
                    {"itemName": "Vitrica Prime Blueprint", "chance": 2.0, "rarity": "Rare"},
                ],
            }
        ]
        recs = build_relic_catalog_from_sources(
            export_relics=export_relics,
            de_public_relics=de_public,
            wfcd_relics=wfcd_relics,
        )
        by_en = {r.name_en: r for r in recs}

        # 1a. Requiem Eterna is ALWAYS Active with Kuva Flood / Kuva Siphon / Lich Thrall sources (sorted fastest first)
        eterna = by_en["Requiem Eterna Relic"]
        self.assertEqual(eterna.status, "active")
        self.assertGreaterEqual(len(eterna.sources), 3)
        self.assertIn("Kuva Flood", eterna.sources[0].node_name_en)
        self.assertAlmostEqual(eterna.sources[0].expected_min_per_relic, 4.0)
        self.assertIn("Kuva Siphon", eterna.sources[1].node_name_en)
        self.assertAlmostEqual(eterna.sources[1].expected_min_per_relic, 7.0)
        self.assertIn("Thralls", eterna.sources[2].node_name_en)
        self.assertAlmostEqual(eterna.sources[2].expected_min_per_relic, 60.0)

        # 1b. Requiem I-IV are ALWAYS Active via Iron Wake · Palladino (Riven Sliver), NOT Kuva Flood/Siphon
        for roman in ("I", "II", "III", "IV"):
            rq = by_en[f"Requiem {roman} Relic"]
            self.assertEqual(rq.status, "active")
            self.assertTrue(any("Palladino" in s.node_name_en and "Iron Wake" in s.node_name_en for s in rq.sources))
            self.assertTrue(any("裂罅碎银" in s.note_zh and "钢铁守望" in s.node_name_zh for s in rq.sources))
            self.assertFalse(any("Kuva Flood" in s.node_name_en or "Kuva Siphon" in s.node_name_en or "Thralls" in s.node_name_en for s in rq.sources))

        # 2. Vanguard C1/E1/M1/P1 are NOT misclassified as tau_legends
        for code in ("C1", "E1", "M1", "P1"):
            vg = by_en[f"Vanguard {code} Relic"]
            self.assertNotEqual(vg.status, "tau_legends")

        # 3. PrimeVaultTraders with /StoreItems/ prefix matches Resurgence
        with tempfile.TemporaryDirectory() as td:
            repo = RelicRepository(cache_path=Path(td) / "rc.json")
            repo.set_records_for_testing(recs)
            fake_snap = SimpleNamespace(
                prime_vault_trader=SimpleNamespace(
                    relic_paths=["/Lotus/StoreItems/Types/Game/Projections/T1VoidProjectionSevagothHydroidVaultABronze"],
                    expiry_utc=None,
                ),
                void_trader=None,
                fissures=[],
            )
            repo.apply_worldstate_overlay(fake_snap)
            s20 = repo.get_relic("Lith S20 Relic")
            self.assertIsNotNone(s20)
            self.assertEqual(s20.status, "resurgence")

            # 4. Chinese part name (`金璃剑 Prime 蓝图`) reverse-lookups Axi A24 Relic
            hits_zh = repo.find_relics_for_part(name_zh="金璃剑 Prime 蓝图")
            self.assertTrue(any(r.name_en == "Axi A24 Relic" for r, _d in hits_zh))

    def test_relic_tab_wishlist_inplace_no_rebuild_and_nofocus(self) -> None:
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QApplication
        from src.relic_tab import RelicTabWidget
        from src.wishlist_store import WishlistStore

        app = _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            repo = RelicRepository(cache_path=Path(td) / "rc.json")
            rec = RelicRecord(
                unique_name="/Lotus/Types/Game/Projections/T4VoidProjectionK1Bronze",
                tier="Axi",
                code="K1",
                name_en="Axi K1 Relic",
                name_zh="后纪 K1 遗物",
                slug="axi_k1_relic",
                status="active",
                drops=[
                    RelicDrop(
                        item_name_en="Kullervo Prime Blueprint",
                        item_name_zh="库勒沃 Prime 蓝图",
                        slug="kullervo_prime_blueprint",
                        rarity="Rare",
                        intact_chance=2.0,
                        radiant_chance=10.0,
                        ducats=100,
                    )
                ],
            )
            repo.set_records_for_testing([rec])
            store = WishlistStore(Path(td) / "wl.json", settings_path=Path(td) / "settings.json")

            tab = RelicTabWidget(repo=repo, store=store, initial_lang="zh_CN")
            try:
                tab._expanded_slugs.add(rec.slug)
                tab.refresh_view()
                app.processEvents()

                self.assertEqual(len(tab._rendered_cards), 1)
                meta = tab._rendered_cards[0]
                card_before = meta["card"]
                btn_wl = meta["btn_wl"]
                b_heart = meta["drop_rows"][0]["btn_heart"]
                self.assertIsNotNone(b_heart)
                self.assertEqual(btn_wl.focusPolicy(), Qt.FocusPolicy.NoFocus)
                self.assertEqual(b_heart.focusPolicy(), Qt.FocusPolicy.NoFocus)
                self.assertEqual(btn_wl.text(), "♡")
                self.assertEqual(b_heart.text(), "♡")

                # Toggling relic wishlist updates in-place without rebuilding card widget
                tab._toggle_relic_wishlist(rec)
                app.processEvents()
                self.assertIs(tab._rendered_cards[0]["card"], card_before)
                self.assertEqual(btn_wl.text(), "♥")

                # Toggling drop wishlist updates drop heart & missing badge in-place
                tab._toggle_drop_wishlist(rec.drops[0])
                app.processEvents()
                self.assertIs(tab._rendered_cards[0]["card"], card_before)
                self.assertEqual(b_heart.text(), "♥")
                self.assertFalse(meta["wl_badge"].isHidden())
            finally:
                tab.shutdown()
                tab.deleteLater()
                app.processEvents()

    def test_railjack_lith_c7_classification_and_detail_panel_ui(self) -> None:
        from PyQt6.QtWidgets import QApplication, QLabel

        # 1. Lith C7 Relic with WFCD-style plain planet names ("Saturn", "Venus", "Neptune")
        export_relics = {
            "/Lotus/Types/Game/Projections/T1VoidProjectionNyxValkyrRailjackABronze": {
                "era": "Lith",
                "category": "C7",
                "quality": "VPQ_BRONZE",
            }
        }
        wfcd_missions = {
            "Saturn": {
                "Kasio's Rest (Caches)": {
                    "gameMode": "Caches",
                    "rewards": [{"itemName": "Lith C7 Relic", "chance": 11.76}],
                },
                "Lupal Pass (Caches)": {
                    "gameMode": "Caches",
                    "rewards": [{"itemName": "Lith C7 Relic", "chance": 11.76}],
                },
                "Mordo Cluster (Caches)": {
                    "gameMode": "Caches",
                    "rewards": [{"itemName": "Lith C7 Relic", "chance": 11.76}],
                },
                "Nodo Gap (Caches)": {
                    "gameMode": "Caches",
                    "rewards": [{"itemName": "Lith C7 Relic", "chance": 11.76}],
                },
                "Vand Cluster (Caches)": {
                    "gameMode": "Caches",
                    "rewards": [{"itemName": "Lith C7 Relic", "chance": 11.76}],
                },
            },
            "Venus": {
                "Beacon Shield Ring (Caches)": {
                    "gameMode": "Caches",
                    "rewards": [{"itemName": "Lith C7 Relic", "chance": 12.12}],
                },
                "Bifrost Echo (Caches)": {
                    "gameMode": "Caches",
                    "rewards": [{"itemName": "Lith C7 Relic", "chance": 12.12}],
                },
                "Falling Glory (Caches)": {
                    "gameMode": "Caches",
                    "rewards": [{"itemName": "Lith C7 Relic", "chance": 12.12}],
                },
            },
        }
        wfcd_relics = [
            {
                "tier": "Lith",
                "relicName": "C7",
                "state": "Intact",
                "rewards": [
                    {"itemName": "Cernos Prime Lower Limb", "chance": 2.0, "rarity": "Rare"},
                    {"itemName": "Forma Blueprint", "chance": 25.33, "rarity": "Common"},
                ],
            }
        ]
        recs = build_relic_catalog_from_sources(
            export_relics=export_relics,
            wfcd_relics=wfcd_relics,
            wfcd_missions=wfcd_missions,
        )
        c7 = next((r for r in recs if r.name_en == "Lith C7 Relic"), None)
        self.assertIsNotNone(c7)
        self.assertEqual(c7.status, "railjack")
        self.assertEqual(c7.base_status, "railjack")
        self.assertEqual(c7.status_label("zh_CN")[0], "九重天常驻")
        self.assertTrue(c7.sources)
        self.assertTrue(all(s.source_kind == "railjack" for s in c7.sources))
        locs_zh = [s.display_location("zh_CN") for s in c7.sources]
        self.assertTrue(any("土星比邻星 (九重天)" in loc and "Kasio's Rest" in loc for loc in locs_zh))
        self.assertTrue(any("金星比邻星 (九重天)" in loc and "Beacon Shield Ring" in loc for loc in locs_zh))

        # 2. Detail panel UI: no fixed drop-chance noise, no '杜' / '杜/白', shows 7d avg price & icons
        app = _ensure_qapp()
        c7.drops[0].plat_price = 27.2
        c7.drops[0].avg_7d_price = 27.2
        c7.drops[0].ducats = 100
        with tempfile.TemporaryDirectory() as td:
            repo = RelicRepository(cache_path=Path(td) / "rc.json")
            repo.set_records_for_testing([c7])
            store = WishlistStore(Path(td) / "wl.json", settings_path=Path(td) / "settings.json")
            tab = RelicTabWidget(repo=repo, store=store, initial_lang="zh_CN")
            try:
                tab._expanded_slugs.add(c7.slug)
                tab.refresh_view()
                app.processEvents()
                card = tab._rendered_cards[0]["card"]
                label_texts = [lbl.text() for lbl in card.findChildren(QLabel) if lbl.text()]
                self.assertIn("📦 掉落物明细", label_texts)
                self.assertFalse(any("4光" in t or "含单开" in t for t in label_texts))
                self.assertFalse(any("杜/白" in t or "100 杜" in t for t in label_texts))
                self.assertIn("100", label_texts)
                self.assertIn("7天均价 27.2", label_texts)
                self.assertIn("—", label_texts)
            finally:
                tab.shutdown()
                tab.deleteLater()
                app.processEvents()


if __name__ == "__main__":
    unittest.main()
