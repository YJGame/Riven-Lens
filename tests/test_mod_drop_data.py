"""Unit tests for Mod Drop & Acquisition Engine (`src/mod_drop_data.py`) and Wishlist Mod integration."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from src.mod_drop_data import (
    ModDropRepository,
    ModDropSource,
    ModRecord,
    build_en_to_zh_reverse_dict,
    build_mod_catalog_from_sources,
    classify_mod_drop_location,
    dedup_rotation_label,
)
from src.mod_wiki_view import ModAccordionCard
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


def _make_sample_wfcd_mods() -> list[dict]:
    return [
        {
            "name": "Blind Rage",
            "type": "Warframe Mod",
            "polarity": "madurai",
            "rarity": "Rare",
            "tradable": True,
            "drops": [{"location": "Derelict Vault", "chance": 4.17}],
        },
        {
            "name": "Primed Flow",
            "type": "Warframe Mod",
            "polarity": "naramon",
            "rarity": "Legendary",
            "tradable": True,
            "drops": [],
        },
        {
            "name": "Rolling Guard",
            "type": "Warframe Mod",
            "polarity": "vazarin",
            "rarity": "Rare",
            "tradable": True,
            "drops": [],
        },
        {
            "name": "Umbral Intensify",
            "type": "Warframe Mod",
            "polarity": "umbra",
            "rarity": "Legendary",
            "tradable": False,
            "drops": [{"location": "Cephalon Simaris, Complete The Sacrifice", "chance": 100}],
        },
        {
            "name": "Condition Overload",
            "type": "Melee Mod",
            "polarity": "madurai",
            "rarity": "Rare",
            "tradable": True,
            "drops": [
                {"location": "Deimos/Cambion Drift (Level 15 - 25 Cambion Drift Bounty), Rotation A", "chance": 10.5},
                {"location": "Uranus/Ophelia (Survival), Rotation C", "chance": 5.0},
                {"location": "Deimos Jugulus", "chance": 0.4},
                {"location": "Deimos Saxum", "chance": 0.4},
                {"location": "Deimos Carnis", "chance": 0.4},
                {"location": "Drekar Butcher", "chance": 0.02},
                {"location": "Noise Mob 1", "chance": 0.01},
                {"location": "Noise Mob 2", "chance": 0.01},
                {"location": "Noise Mob 3", "chance": 0.01},
            ],
        },
    ]


class TestModDropDataAndWishlistIntegration(unittest.TestCase):
    def test_location_classification_and_grouping_ranking(self) -> None:
        s_shop = classify_mod_drop_location("Cephalon Simaris, Complete The Sacrifice", 100.0)
        self.assertEqual(s_shop.group, "shop")

        s_vault = classify_mod_drop_location("Derelict Vault", 4.17)
        self.assertEqual(s_vault.group, "special")
        self.assertIn("奥罗金宝库", s_vault.location_zh)

        s_mission = classify_mod_drop_location("Uranus/Ophelia (Survival), Rotation C", 5.0)
        self.assertEqual(s_mission.group, "mission")
        self.assertEqual(s_mission.rotation, "C")

        s_enemy = classify_mod_drop_location("Drekar Butcher", 0.02)
        self.assertEqual(s_enemy.group, "enemy")

        recs = build_mod_catalog_from_sources(wfcd_mods=_make_sample_wfcd_mods())
        by_name = {r.name_en: r for r in recs}

        # Arbitration Honors shop auto-attached to Rolling Guard
        rg = by_name["Rolling Guard"]
        self.assertTrue(any(s.group == "shop" and "仲裁商店" in s.location_zh for s in rg.sources))

        # Enemy noise (< 0.05%) filtered out when >= 0.05% enemy drops exist
        co = by_name["Condition Overload"]
        co_grouped = co.grouped_sources()
        self.assertEqual(len(co_grouped["enemy"]), 3)
        self.assertTrue(all((e.chance or 0) >= 0.05 for e in co_grouped["enemy"]))

        # Untradable Mod preserved cleanly
        ui = by_name["Umbral Intensify"]
        self.assertFalse(ui.tradable)
        self.assertEqual(ui.wm_slug, "")

    def test_cn_en_search_and_baro_live_overlay_and_actionable_sync(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            repo = ModDropRepository(cache_path=Path(td) / "mod_test_cache.json")
            repo.set_records_for_testing(build_mod_catalog_from_sources(wfcd_mods=_make_sample_wfcd_mods()))

            # CN & EN search
            self.assertTrue(any(r.name_en == "Blind Rage" for r in repo.search_mods("盲怒")))
            self.assertTrue(any(r.name_en == "Umbral Intensify" for r in repo.search_mods("Umbral")))

            # Baro live overlay
            fake_snap = SimpleNamespace(
                void_trader=SimpleNamespace(
                    is_active=True,
                    inventory=[SimpleNamespace(item="Primed Flow", unique_name="", ducats=350)],
                ),
                circuit=None,
                coda_rotation=None,
                tenet_rotation=None,
            )
            repo.apply_worldstate_overlay(fake_snap)
            info = repo.get_mod_sources("Primed Flow")
            self.assertIsNotNone(info)
            self.assertTrue(info["baro_live"])
            self.assertTrue(any("奸商本期在售" in line for line in info["top_summary_zh"]))

            # WishlistStore Actionable Now surfaces Wishlist Mod sold by Baro
            store = WishlistStore(path=Path(td) / "wl.json")
            store.add_market_item("primed_flow", "Primed Flow", "川流不息 Prime", icon_category="mod")
            act = store.evaluate_actionable_items(fake_snap)
            self.assertTrue(any(a.badge_en == "Baro Live" and a.item.name_en == "Primed Flow" for a in act))

    def test_global_wishlist_search_identifies_untradable_mod_and_ui_accordion_smoke(self) -> None:
        _ensure_qapp()
        # Ensure global search finds Mods including untradable ones (seed in-memory if cache absent on clean clone)
        repo = ModDropRepository.instance()
        repo.load_cache()
        orig_records = list(repo.list_mods())
        seeded = False
        if not any(m.name_en == "Umbral Intensify" for m in orig_records):
            from src.mod_drop_data import ModRecord

            repo.set_records_for_testing(
                orig_records
                + [
                    ModRecord(
                        name_en="Umbral Intensify",
                        name_zh="暗影 聚精会神",
                        slug="umbral_intensify",
                        tradable=False,
                    ),
                    ModRecord(
                        name_en="Blind Rage",
                        name_zh="盲怒",
                        slug="blind_rage",
                        tradable=True,
                        wm_slug="blind_rage",
                    ),
                ]
            )
            seeded = True
        try:
            index = build_global_wishlist_index(force_rebuild=True)
            c_untradable = search_global_wishlist_candidates("Umbral Intensify", index=index, limit=10)
            self.assertTrue(any(c.is_mod and not c.tradable for c in c_untradable))

            c_tradable = search_global_wishlist_candidates("盲怒", index=index, limit=10)
            self.assertTrue(any(c.is_mod and c.tradable and c.slug == "blind_rage" for c in c_tradable))

            with tempfile.TemporaryDirectory() as td:
                store = WishlistStore(path=Path(td) / "wl.json")
                it = store.add_market_item("blind_rage", "Blind Rage", "盲怒", icon_category="mod")
                wtab = WishlistTabWidget(store=store, initial_lang="zh_CN")
                # Expand Mod accordion and re-render cleanly
                wtab._toggle_part_relics(f"mod:{it.id}")
                self.assertIn(f"mod:{it.id}", wtab._expanded_part_keys)
                wtab.shutdown()
        finally:
            if seeded:
                repo.set_records_for_testing(orig_records)

    def test_corrosive_projection_nightwave_shop_first_and_tau_mod_searchable(self) -> None:
        # 1. Corrosive Projection must rank Nightwave Cred Offerings BEFORE Duviri 0.67% drop
        wfcd_sample = [
            {
                "name": "Corrosive Projection",
                "type": "Warframe Mod",
                "polarity": "naramon",
                "rarity": "Uncommon",
                "tradable": True,
                "drops": [{"location": "Duviri/The Circuit (Normal), Rotation C", "chance": 0.67}],
            }
        ]
        # 2. Simulate browse.wf official export with a new Tau Mod + Tau mission & syndicate shop
        browse_upgrades = {
            "/Lotus/Upgrades/Mods/Tau/TauPeritaEdgeMod": {
                "name": "/Lotus/Language/Mods/TauPeritaEdgeName",
                "type": "MELEE",
                "polarity": "AP_ATTACK",
                "rarity": "RARE",
            }
        }
        browse_dict_en = {
            "/Lotus/Language/Mods/TauPeritaEdgeName": "Perita Edge",
            "/Lotus/Language/Syndicates/TauSyndicate": "Perita Vanguard",
        }
        browse_dict_zh = {
            "/Lotus/Language/Mods/TauPeritaEdgeName": "佩里塔利刃",
            "/Lotus/Language/Syndicates/TauSyndicate": "佩里塔先锋",
        }
        browse_syndicates = {
            "TauSyndicate": {
                "name": "/Lotus/Language/Syndicates/TauSyndicate",
                "favours": [
                    {
                        "storeItem": "/Lotus/StoreItems/Upgrades/Mods/Tau/TauPeritaEdgeMod",
                        "standingCost": 25000,
                        "creditsCost": 0,
                    }
                ],
            }
        }
        browse_rewards = {
            "/Lotus/Types/Game/MissionDecks/TauPeritaRewards": [
                [
                    {
                        "type": "/Lotus/StoreItems/Upgrades/Mods/Tau/TauPeritaEdgeMod",
                        "probability": 0.125,
                    }
                ]
            ]
        }

        recs = build_mod_catalog_from_sources(
            wfcd_mods=wfcd_sample,
            browse_upgrades=browse_upgrades,
            browse_rewards=browse_rewards,
            browse_syndicates=browse_syndicates,
            browse_dict_en=browse_dict_en,
            browse_dict_zh=browse_dict_zh,
            include_wm_fallback=True,
        )
        with tempfile.TemporaryDirectory() as td:
            repo = ModDropRepository(cache_path=Path(td) / "mod_tau_test.json")
            repo.set_records_for_testing(recs)

            # Corrosive Projection: Nightwave Cred Offerings is top #1 source, ahead of Duviri
            cp_info = repo.get_mod_sources("腐蚀投射")
            self.assertIsNotNone(cp_info)
            assert cp_info is not None
            top_zh = cp_info["top_summary_zh"]
            self.assertTrue(len(top_zh) >= 1)
            self.assertIn("午夜电波", top_zh[0])
            grouped_cp = cp_info["grouped_sources"]
            self.assertTrue(any("午夜电波" in s.location_zh for s in grouped_cp["shop"]))

            # browse.wf Tau Mod searchable by CN & EN with syndicate + Tau mission sources
            tau_hits = repo.search_mods("佩里塔利刃")
            self.assertTrue(any(r.name_en == "Perita Edge" for r in tau_hits))
            tau_info = repo.get_mod_sources("Perita Edge")
            self.assertIsNotNone(tau_info)
            assert tau_info is not None
            self.assertTrue(any("佩里塔先锋" in s.location_zh for s in tau_info["grouped_sources"]["shop"]))
            self.assertTrue(any("Tau" in s.location_zh for s in tau_info["grouped_sources"]["mission"]))

            # Brand-new Tau Mod present in wm_items_dict.json (Caustic Span / 腐蚀跨度) is searchable
            caustic_hits = repo.search_mods("腐蚀跨度")
            self.assertTrue(any(r.name_en == "Caustic Span" for r in caustic_hits))

    def test_mod_drop_localization_syndicates_circuit_rotation_and_enemies(self) -> None:
        import re

        # 1. Syndicate & Rank (`Conclave, Mistral`) -> Chinese with zero English residual; EN mode keeps original
        s_conclave = classify_mod_drop_location("Conclave, Mistral", 100.0)
        self.assertEqual(s_conclave.group, "shop")
        self.assertIn("武形秘仪", s_conclave.location_zh)
        self.assertIn("疾风", s_conclave.location_zh)
        self.assertIsNone(re.search(r"[A-Za-z]", s_conclave.location_zh))
        self.assertEqual(s_conclave.display_location("en_US"), "Conclave, Mistral")

        s_entrati = classify_mod_drop_location("Entrati (Son), Friend", 100.0)
        self.assertEqual(s_entrati.group, "shop")
        self.assertIn("英择谛", s_entrati.location_zh)
        self.assertIn("朋友", s_entrati.location_zh)
        self.assertIsNone(re.search(r"[A-Za-z]", s_entrati.location_zh))

        # 2. Endless Circuit (`Endless: Tier 1 (Normal)`, `Duviri/Endless: Tier 6 (Hard)`)
        s_tier1 = classify_mod_drop_location("Endless: Tier 1 (Normal)", 10.0)
        self.assertEqual(s_tier1.group, "special")
        self.assertIn("无尽回廊", s_tier1.location_zh)
        self.assertIn("第 1 阶", s_tier1.location_zh)
        self.assertIn("普通", s_tier1.location_zh)
        self.assertIsNone(re.search(r"[A-Za-z]", s_tier1.location_zh))

        s_tier6 = classify_mod_drop_location("Duviri/Endless: Tier 6 (Hard)", 10.0)
        self.assertEqual(s_tier6.group, "special")
        self.assertIn("无尽回廊", s_tier6.location_zh)
        self.assertIn("钢铁之路", s_tier6.location_zh)
        self.assertIsNone(re.search(r"[A-Za-z]", s_tier6.location_zh))

        # 3. Duplicate rotation dedup (`噩梦任务 B 轮 · [B]` -> `噩梦任务 · B 轮`, no `[B]`)
        cleaned = dedup_rotation_label("噩梦任务 B 轮 · [B]")
        self.assertEqual(cleaned, "噩梦任务 · B 轮")
        self.assertNotIn("[B]", cleaned)

        s_nm = classify_mod_drop_location("Nightmare Mode Rewards, Rotation B", 15.0)
        self.assertEqual(s_nm.location_zh, "噩梦任务 · B 轮")
        self.assertEqual(s_nm.rotation, "B")

        _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            store = WishlistStore(path=Path(td) / "wl_nm.json")
            rec_nm = ModRecord(
                name_en="Blaze",
                name_zh="烈焰",
                slug="blaze",
                sources=[s_nm],
            )
            card = ModAccordionCard(rec_nm, store=store, lang="zh_CN")
            card.set_expanded(True)
            from PyQt6.QtWidgets import QLabel

            lbl_texts = [lb.text() for lb in card.findChildren(QLabel)]
            self.assertTrue(any("噩梦任务 · B 轮" in t for t in lbl_texts))
            self.assertFalse(any("[B]" in t for t in lbl_texts))
            card.deleteLater()

        # 4. Enemy & node translation via browse.wf dict.zh.json reverse map
        dict_en = {
            "/Lotus/Language/Enemies/LektroCommander": "Lektro Commander",
            "/Lotus/Language/Enemies/PyrCaptain": "Pyr Captain",
            "/Lotus/Language/Enemies/DrekarButcher": "Drekar Butcher",
            "/Lotus/Language/Locations/ErpoNode": "Erpo",
        }
        dict_zh = {
            "/Lotus/Language/Enemies/LektroCommander": "Lektro 指挥官",
            "/Lotus/Language/Enemies/PyrCaptain": "Pyr 舰长",
            "/Lotus/Language/Enemies/DrekarButcher": "龙舰屠夫",
            "/Lotus/Language/Locations/ErpoNode": "埃尔波",
        }
        export_enemies = {
            "avatars": {
                "1": {"name": "/Lotus/Language/Enemies/LektroCommander"},
                "2": {"name": "/Lotus/Language/Enemies/PyrCaptain"},
                "3": {"name": "/Lotus/Language/Enemies/DrekarButcher"},
            }
        }
        rev = build_en_to_zh_reverse_dict(dict_en, dict_zh, export_enemies=export_enemies)

        s_e1 = classify_mod_drop_location("Lektro Commander", 2.0, en_to_zh=rev)
        self.assertEqual(s_e1.group, "enemy")
        self.assertEqual(s_e1.location_zh, "Lektro 指挥官")

        s_e2 = classify_mod_drop_location("Pyr Captain", 2.0, en_to_zh=rev)
        self.assertEqual(s_e2.location_zh, "Pyr 舰长")

        s_e3 = classify_mod_drop_location("Drekar Butcher", 0.5, en_to_zh=rev)
        self.assertEqual(s_e3.location_zh, "龙舰屠夫")

        s_node = classify_mod_drop_location("Earth/Erpo (Mobile Defense), Rotation A", 5.0, en_to_zh=rev)
        self.assertIn("地球", s_node.location_zh)
        self.assertIn("埃尔波", s_node.location_zh)
        self.assertIn("移动防御", s_node.location_zh)
        self.assertIn("A 轮", s_node.location_zh)

    def test_non_mod_entries_focus_way_and_focus_path_filtered_out(self) -> None:
        wfcd_sample = [
            {
                "name": "Wellspring",
                "uniqueName": "/Lotus/Upgrades/Focus/Power/Active/EnergyPulseUpgrade",
                "type": "Focus Way",
                "category": "Mods",
                "polarity": "zenurik",
                "rarity": "Common",
                "tradable": False,
            },
            {
                "name": "Hardened Wellspring",
                "uniqueName": "/Lotus/Upgrades/Focus/Power/Active/HardenedWellspring",
                "type": "Focus Way",
                "category": "Focus",
                "polarity": "zenurik",
                "rarity": "Common",
                "tradable": False,
            },
            {
                "name": "Madurai Transmute Core",
                "uniqueName": "/Lotus/Upgrades/Mods/TransmuteCoreMadurai",
                "type": "Transmutation Mod",
                "category": "Mods",
                "polarity": "madurai",
                "rarity": "Rare",
                "tradable": False,
            },
            {
                "name": "Peculiar Bloom",
                "uniqueName": "/Lotus/Upgrades/Mods/Warframe/PeculiarBloomMod",
                "type": "Peculiar Mod",
                "category": "Mods",
                "polarity": "naramon",
                "rarity": "Uncommon",
                "tradable": True,
            },
            {
                "name": "Untraceable",
                "uniqueName": "/Lotus/Upgrades/Mods/DataSpike/Cipher/OnHackInvisMod",
                "type": "Parazon Mod",
                "category": "Mods",
                "polarity": "universal",
                "rarity": "Rare",
                "tradable": True,
            },
        ]
        browse_upgrades = {
            "/Lotus/Upgrades/Focus/Power/Active/WellspringNode": {
                "name": "/Lotus/Language/Focus/WellspringName",
                "type": "FOCUS",
                "rarity": "COMMON",
            },
            "/Lotus/Upgrades/Mods/Warframe/AvatarHealthMaxMod": {
                "name": "/Lotus/Language/Mods/VitalityName",
                "type": "WARFRAME",
                "polarity": "AP_DEFENSE",
                "rarity": "COMMON",
            },
        }
        browse_dict_en = {
            "/Lotus/Language/Focus/WellspringName": "Wellspring",
            "/Lotus/Language/Mods/VitalityName": "Vitality",
        }
        recs = build_mod_catalog_from_sources(
            wfcd_mods=wfcd_sample,
            browse_upgrades=browse_upgrades,
            browse_dict_en=browse_dict_en,
            include_wm_fallback=False,
        )
        with tempfile.TemporaryDirectory() as td:
            repo = ModDropRepository(cache_path=Path(td) / "mod_focus_filter_test.json")
            repo.set_records_for_testing(recs)

            self.assertEqual(repo.search_mods("Wellspring"), [])
            self.assertIsNone(repo.get_mod("Wellspring"))
            self.assertEqual(repo.search_mods("Hardened Wellspring"), [])
            self.assertEqual(repo.search_mods("Madurai Transmute Core"), [])

            # Real Mods (including Peculiar & Parazon) remain searchable
            self.assertIsNotNone(repo.get_mod("Vitality"))
            self.assertIsNotNone(repo.get_mod("Peculiar Bloom"))
            self.assertIsNotNone(repo.get_mod("Untraceable"))

    def test_enemy_drop_localization_via_dict_en_zh_same_key_alignment(self) -> None:
        """Mock dict.en.json + dict.zh.json with identical `/Lotus/Language/...` keys and verify
        `Sump Captor`, `Sump Cataphract`, and `Sump Grenadier` translate to Simplified Chinese,
        prioritizing `/Lotus/Language/Enemies/` keys, stripping `<FACTION>` tags, and persisting
        across disk cache reload.
        """
        mock_dict_en = {
            "/Lotus/Language/Misc/SumpCaptorDesc": "Sump Captor",
            "/Lotus/Language/Enemies/SumpCaptor": "Sump Captor",
            "/Lotus/Language/Enemies/SumpCataphract": "Sump Cataphract",
            "/Lotus/Language/Enemies/SumpGrenadier": "Sump Grenadier",
        }
        mock_dict_zh = {
            "/Lotus/Language/Misc/SumpCaptorDesc": "杂项文本",
            "/Lotus/Language/Enemies/SumpCaptor": "腐沼捕手",
            "/Lotus/Language/Enemies/SumpCataphract": "腐沼重甲兵",
            "/Lotus/Language/Enemies/SumpGrenadier": "腐沼掷弹兵",
        }
        mock_wfcd_mods = [
            {
                "name": "Caustic Chain",
                "uniqueName": "/Lotus/Upgrades/Mods/Rifle/CausticChainMod",
                "type": "Primary Mod",
                "category": "Mods",
                "polarity": "madurai",
                "rarity": "Rare",
                "tradable": True,
                "drops": [
                    {"location": "<GRINEER> Sump Captor", "chance": 0.5},
                    {"location": "  Sump   Cataphract  ", "chance": 0.4},
                    {"location": "Sump Grenadier", "chance": 0.3},
                ],
            }
        ]

        recs = build_mod_catalog_from_sources(
            wfcd_mods=mock_wfcd_mods,
            browse_dict_en=mock_dict_en,
            browse_dict_zh=mock_dict_zh,
            include_wm_fallback=False,
        )
        self.assertEqual(len(recs), 1)
        enemy_zh = {s.location_zh for s in recs[0].sources if s.group == "enemy"}
        self.assertEqual(enemy_zh, {"腐沼捕手", "腐沼重甲兵", "腐沼掷弹兵"})

        # Verify cache round-trip persists `en_to_zh` and translates untranslated enemy rows on load
        with tempfile.TemporaryDirectory() as td:
            cache_file = Path(td) / "mod_enemy_zh_cache.json"
            repo_w = ModDropRepository(cache_path=cache_file)

            def _mock_fetcher(url: str, _timeout: int = 10):
                if url.endswith("dict.en.json"):
                    return mock_dict_en
                if url.endswith("dict.zh.json"):
                    return mock_dict_zh
                if url.endswith("Mods.json"):
                    return mock_wfcd_mods
                return {}

            repo_w.refresh_from_network(fetcher=_mock_fetcher)
            saved = json.loads(cache_file.read_text(encoding="utf-8"))
            self.assertIn("en_to_zh", saved)
            self.assertEqual(saved["en_to_zh"].get("sump captor"), "腐沼捕手")
            self.assertEqual(saved["en_to_zh"].get("sump cataphract"), "腐沼重甲兵")
            self.assertEqual(saved["en_to_zh"].get("sump grenadier"), "腐沼掷弹兵")

            # Simulate an older cached record whose enemy location_zh was still English
            for m_dict in saved["mods"]:
                if m_dict.get("en") == "Caustic Chain":
                    for s_dict in m_dict.get("s") or []:
                        if s_dict.get("g") == "enemy":
                            s_dict["lz"] = s_dict.get("le", "")
            cache_file.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")

            repo_r = ModDropRepository(cache_path=cache_file)
            self.assertTrue(repo_r.load_cache())
            loaded_mod = repo_r.get_mod("Caustic Chain")
            self.assertIsNotNone(loaded_mod)
            loaded_zh = {s.location_zh for s in loaded_mod.sources if s.group == "enemy"}
            self.assertEqual(loaded_zh, {"腐沼捕手", "腐沼重甲兵", "腐沼掷弹兵"})

    def test_mission_variant_excavate_post_localization_dedup_and_compound_enemy_fallback(self) -> None:
        import re

        # 1. `Excavate` -> `挖掘` and post-localization dedup merges Cholistan (Excavate/Excavation) & duplicate Nimus (Survival) B
        s_exc = classify_mod_drop_location("Europa/Cholistan (Excavate), Rotation B", 8.33)
        self.assertEqual(s_exc.group, "mission")
        self.assertIn("挖掘", s_exc.location_zh)
        self.assertNotIn("Excavate", s_exc.location_zh)

        browse_upgrades = {
            "/Lotus/Upgrades/Mods/Test/TestDedupMod": {
                "name": "/Lotus/Language/Mods/TestDedupName",
                "type": "RIFLE",
                "polarity": "AP_ATTACK",
                "rarity": "RARE",
            }
        }
        browse_dict_en = {
            "/Lotus/Language/Mods/TestDedupName": "Test Dedup Mod",
            "/Lotus/Language/Locations/Cholistan": "Cholistan",
            "/Lotus/Language/Locations/Europa": "Europa",
            "/Lotus/Language/Locations/Nimus": "Nimus",
            "/Lotus/Language/Locations/Eris": "Eris",
        }
        browse_dict_zh = {
            "/Lotus/Language/Mods/TestDedupName": "测试去重 Mod",
            "/Lotus/Language/Locations/Cholistan": "Cholistan",
            "/Lotus/Language/Locations/Europa": "欧罗巴",
            "/Lotus/Language/Locations/Nimus": "Nimus",
            "/Lotus/Language/Locations/Eris": "阋神星",
        }
        browse_regions = {
            "SolNodeCholistan": {
                "name": "/Lotus/Language/Locations/Cholistan",
                "systemName": "/Lotus/Language/Locations/Europa",
                "missionType": "MT_EXCAVATE",
                "rewardManifests": ["/Lotus/Types/Game/MissionDecks/TestExcavateDeck"],
            },
            "SolNodeNimus": {
                "name": "/Lotus/Language/Locations/Nimus",
                "systemName": "/Lotus/Language/Locations/Eris",
                "missionType": "MT_SURVIVAL",
                "rewardManifests": ["/Lotus/Types/Game/MissionDecks/TestSurvivalDeck"],
            },
        }
        browse_rewards = {
            "/Lotus/Types/Game/MissionDecks/TestExcavateDeck": [
                [],
                [{"type": "/Lotus/Upgrades/Mods/Test/TestDedupMod", "probability": 0.0833}],
                [],
            ],
            "/Lotus/Types/Game/MissionDecks/TestSurvivalDeck": [
                [],
                [{"type": "/Lotus/Upgrades/Mods/Test/TestDedupMod", "probability": 0.10}],
                [],
            ],
        }
        wfcd_mods = [
            {
                "name": "Test Dedup Mod",
                "type": "Primary Mod",
                "polarity": "madurai",
                "rarity": "Rare",
                "tradable": True,
                "drops": [
                    {"location": "Europa/Cholistan (Excavation), Rotation B", "chance": 8.33},
                    {"location": "Eris/Nimus (Survival), Rotation B", "chance": 10.0},
                    {"location": "Asteroid Raknoid", "chance": 1.5},
                    {"location": "Bladeswarm Basilisk", "chance": 1.2},
                    {"location": "Bladeswarm Cannon Battery", "chance": 1.1},
                    {"location": "Bladeswarm Crewship", "chance": 1.0},
                ],
            }
        ]

        recs = build_mod_catalog_from_sources(
            wfcd_mods=wfcd_mods,
            browse_upgrades=browse_upgrades,
            browse_rewards=browse_rewards,
            browse_regions=browse_regions,
            browse_dict_en=browse_dict_en,
            browse_dict_zh=browse_dict_zh,
            include_wm_fallback=False,
        )
        self.assertEqual(len(recs), 1)
        grouped = recs[0].grouped_sources()

        # Exactly 1 Cholistan (挖掘) · B 轮 and 1 Nimus (生存) · B 轮 (no duplicates, no 'Excavate')
        mission_zhs = [s.location_zh for s in grouped["mission"]]
        self.assertEqual(sum("Cholistan" in z and "挖掘" in z for z in mission_zhs), 1)
        self.assertEqual(sum("Nimus" in z and "生存" in z for z in mission_zhs), 1)
        self.assertFalse(any("Excavate" in z for z in mission_zhs))

        # Compound enemy names translated via split-word fallback with zero English residual
        enemy_map = {s.location_en: s.location_zh for s in grouped["enemy"]}
        self.assertEqual(enemy_map.get("Asteroid Raknoid"), "小行星蛛形机")
        self.assertEqual(enemy_map.get("Bladeswarm Basilisk"), "刃群蛇妖战机")
        self.assertEqual(enemy_map.get("Bladeswarm Cannon Battery"), "刃群炮台")
        self.assertEqual(enemy_map.get("Bladeswarm Crewship"), "刃群战舰")
        for zh_val in enemy_map.values():
            self.assertIsNone(re.search(r"[A-Za-z]", zh_val), f"Unexpected English residual in {zh_val!r}")

    def test_tau_sump_enemies_fallback_and_cache_retranslation(self) -> None:
        # Upstream browse.wf dict does not yet contain Sump Captor / Cataphract / Grenadier;
        # WFCD enemy drops & existing disk caches must still translate via split-word fallback.
        s1 = classify_mod_drop_location("Sump Captor", 0.43, en_to_zh={})
        s2 = classify_mod_drop_location("Sump Cataphract", 0.43, en_to_zh={})
        s3 = classify_mod_drop_location("Sump Grenadier", 0.43, en_to_zh={})
        self.assertEqual(s1.group, "enemy")
        self.assertEqual(s1.location_zh, "沼坑捕获者")
        self.assertEqual(s2.location_zh, "沼坑铁甲骑兵")
        self.assertEqual(s3.location_zh, "沼坑掷弹兵")

        # Official dict.en/dict.zh translation still takes priority when upstream adds them
        s1_official = classify_mod_drop_location("Sump Captor", 0.43, en_to_zh={"sump captor": "官方沼坑捕获者"})
        self.assertEqual(s1_official.location_zh, "官方沼坑捕获者")

    def test_pistol_umbra_kinbound_mods_localized_polarity_and_search(self) -> None:
        from src.build_optimizer import (
            lookup_mod_polarity_and_drain,
            lookup_mod_stats_text,
            reload_optimizer_catalog,
        )

        reload_optimizer_catalog()
        repo = ModDropRepository.instance()
        repo.reload()

        # Both "暗影" and "Umbral" searches surface the new Secondary Umbra (Kinbound) Mods
        zh_hits = {r.name_en: r for r in repo.search_mods("暗影", limit=50)}
        en_hits = {r.name_en: r for r in repo.search_mods("Umbral", limit=50)}
        for name_en, exp_zh in (
            ("Kinbound Hornet Strike", "胞绊 黄蜂螫刺"),
            ("Kinbound Gunslinger", "胞绊 神枪手"),
        ):
            self.assertIn(name_en, zh_hits)
            self.assertIn(name_en, en_hits)
            rec = zh_hits[name_en]
            self.assertEqual(rec.name_zh, exp_zh)
            self.assertEqual(rec.mod_type, "Secondary Mod")
            self.assertTrue(any("碧玉之影" in s.location_zh for s in rec.sources))
            pol, drain = lookup_mod_polarity_and_drain(name_en, exp_zh)
            self.assertEqual(pol, "umbra")
            self.assertEqual(drain, 16)
            self.assertIn("Sentient", lookup_mod_stats_text(name_en, exp_zh, "zh_CN"))

    def test_unreleased_primed_and_legacy_phantom_mods_are_excluded(self) -> None:
        """Unreleased / ChinaFrame-only Primed Mods (e.g. Primed Blunderbuss) must never appear in codex or optimizer."""
        from src.build_optimizer import get_mod_pool, reload_optimizer_catalog
        from src.mod_drop_data import _is_excluded_mod_name

        unreleased = (
            "Primed Blunderbuss",
            "Primed Charged Chamber",
            "Primed Electrified Barrel",
            "Primed Fast Deflection",
            "Primed Streamline",
            "Air Martial",
            "Augmented Sonar",
            "Cannonade",
            "Fizzbang Flourish",
            "Harrowed Hook",
            "Necramech Stamina",
            "Resilient Focus",
            "Soaring Truth",
        )
        for name in unreleased:
            self.assertTrue(_is_excluded_mod_name(name), f"{name} must be excluded")

        # Legitimate non-tradable login/quest Mods must remain allowed
        for legit in (
            "Primed Fury",
            "Primed Vigor",
            "Primed Shred",
            "Primed Sure Footed",
            "Mentor's Legacy",
            "Umbral Intensify",
            "Sacrificial Steel",
        ):
            self.assertFalse(_is_excluded_mod_name(legit), f"{legit} must NOT be excluded")

        reload_optimizer_catalog()
        repo = ModDropRepository.instance()
        repo.reload()
        drop_names = {r.name_en.lower() for r in repo.list_mods()}
        for name in unreleased:
            self.assertNotIn(name.lower(), drop_names)

        for wcls in ("rifle", "shotgun", "pistol", "melee", "archgun"):
            pool_names = {m.name_en.lower() for m in get_mod_pool(wcls)}
            for name in unreleased:
                self.assertNotIn(name.lower(), pool_names)


if __name__ == "__main__":
    unittest.main()
