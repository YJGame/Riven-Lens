"""Unit tests for Regular Warframe & Weapon Acquisition Engine (`src/gear_drop_data.py`) & UI (`src/gear_wiki_view.py`)."""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from src.gear_drop_data import (
    GEAR_DROPS_CACHE_SCHEMA_VERSION,
    GearDropRepository,
    build_gear_catalog_from_sources,
    classify_gear_drop_location,
    is_prime_gear,
)
from src.gear_wiki_view import GearWikiViewWidget, filter_gear_for_wiki
from src.resource_wiki_tab import ResourceWikiTabWidget
from src.wishlist_store import WishlistStore

_QAPP: QApplication | None = None


def _ensure_qapp() -> QApplication:
    global _QAPP
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _QAPP = app
    return app


def _make_sample_wfcd_gear():
    warframes = [
        {
            "name": "Ash Prime",
            "uniqueName": "/Lotus/Powersuits/Ninja/AshPrime",
            "category": "Warframes",
            "productCategory": "Suits",
            "isPrime": True,
            "masteryReq": 0,
        },
        {
            "name": "Rhino",
            "uniqueName": "/Lotus/Powersuits/Rhino/Rhino",
            "category": "Warframes",
            "productCategory": "Suits",
            "isPrime": False,
            "masteryReq": 2,
            "bpCost": 35000,
            "components": [
                {"name": "Blueprint", "itemCount": 1, "drops": []},
                {
                    "name": "Neuroptics",
                    "itemCount": 1,
                    "drops": [{"location": "Venus/Fossa (Assassination)", "chance": 0.3872}],
                },
                {
                    "name": "Chassis",
                    "itemCount": 1,
                    "drops": [{"location": "Venus/Fossa (Assassination)", "chance": 0.3872}],
                },
                {
                    "name": "Systems",
                    "itemCount": 1,
                    "drops": [{"location": "Venus/Fossa (Assassination)", "chance": 0.2256}],
                },
                {"name": "Orokin Cell", "itemCount": 1, "drops": []},
            ],
        },
        {
            "name": "Nezha",
            "uniqueName": "/Lotus/Powersuits/Nezha/Nezha",
            "category": "Warframes",
            "productCategory": "Suits",
            "isPrime": False,
            "masteryReq": 0,
            "drops": [{"location": "Tenno Lab", "chance": 1.0}],
            "components": [
                {"name": "Blueprint", "itemCount": 1, "drops": [{"location": "Tenno Lab", "chance": 1.0}]},
                {"name": "Neuroptics", "itemCount": 1, "drops": [{"location": "Tenno Lab", "chance": 1.0}]},
                {"name": "Chassis", "itemCount": 1, "drops": [{"location": "Tenno Lab", "chance": 1.0}]},
                {"name": "Systems", "itemCount": 1, "drops": [{"location": "Tenno Lab", "chance": 1.0}]},
            ],
        },
    ]
    primary = [
        {
            "name": "Soma Prime",
            "uniqueName": "/Lotus/Weapons/Tenno/Rifle/SomaPrime",
            "type": "Rifle",
            "isPrime": True,
            "masteryReq": 7,
        },
        {
            "name": "Ignis",
            "uniqueName": "/Lotus/Weapons/Grineer/LongGuns/GrineerFlamethrower/GrineerFlamethrower",
            "type": "Rifle",
            "isPrime": False,
            "masteryReq": 5,
            "drops": [{"location": "Chem Lab", "chance": 1.0}],
        },
        {
            "name": "Kuva Bramma",
            "uniqueName": "/Lotus/Weapons/Grineer/Bows/KuvaBramma/KuvaBramma",
            "type": "Bow",
            "isPrime": False,
            "masteryReq": 15,
        },
    ]
    melee = [
        {
            "name": "Exalted Blade",
            "uniqueName": "/Lotus/Powersuits/Excalibur/ExcaliburSwordWeapon",
            "type": "Exalted Weapon",
            "masterable": False,
        },
        {
            "name": "Prisma Skana",
            "uniqueName": "/Lotus/Weapons/Tenno/Melee/LongSword/PrismaSkana",
            "type": "Sword",
            "isPrime": False,
            "masteryReq": 4,
            "tradable": True,
        },
    ]
    return warframes, primary, [], melee


class TestGearDropDataAndView(unittest.TestCase):
    def test_prime_and_exalted_filtering_and_warframe_component_breakdown(self) -> None:
        self.assertTrue(is_prime_gear("Ash Prime"))
        self.assertTrue(is_prime_gear("Soma Prime"))
        self.assertFalse(is_prime_gear("Excalibur Umbra"))

        wf, pri, sec, mel = _make_sample_wfcd_gear()
        recs = build_gear_catalog_from_sources(
            wfcd_warframes=wf,
            wfcd_primary=pri,
            wfcd_secondary=sec,
            wfcd_melee=mel,
        )
        names = {r.name_en for r in recs}

        # Prime & Exalted strictly excluded
        self.assertNotIn("Ash Prime", names)
        self.assertNotIn("Soma Prime", names)
        self.assertNotIn("Exalted Blade", names)

        # Regular Warframes & Weapons included
        self.assertIn("Rhino", names)
        self.assertIn("Nezha", names)
        self.assertIn("Ignis", names)
        self.assertIn("Kuva Bramma", names)
        self.assertIn("Prisma Skana", names)

        by_en = {r.name_en: r for r in recs}

        # Rhino: Blueprint (Market 35,000 Credits + Duviri Circuit) + 3 Boss parts (Orokin Cell ignored)
        rhino = by_en["Rhino"]
        self.assertEqual(rhino.kind, "warframe")
        self.assertEqual(rhino.icon_category, "warframe")
        comp_zh_names = [c.name_zh for c in rhino.components]
        self.assertEqual(comp_zh_names, ["总图", "头部神经光元", "机体", "系统"])
        self.assertTrue(any("35,000 星币" in s.location_zh for s in rhino.components[0].sources))
        self.assertTrue(any("无尽回廊" in s.location_zh for s in rhino.components[0].sources))
        self.assertTrue(any("金星" in s.location_zh and "刺杀" in s.location_zh for s in rhino.components[1].sources))

        # Nezha: Tenno Lab Dojo Chinese localization
        nezha = by_en["Nezha"]
        self.assertTrue(any("Tenno 实验室" in s.location_zh for s in nezha.components[0].sources))
        self.assertIn("shop_dojo", nezha.source_tags)

        # Ignis: Chem Lab Dojo Chinese localization
        ignis = by_en["Ignis"]
        self.assertEqual(ignis.kind, "weapon")
        self.assertIn("dojo", ignis.source_tags)
        self.assertTrue(any("化学实验室" in s.location_zh for s in ignis.components[0].sources))

        # Kuva Bramma: Bow icon + Nemesis Chinese localization
        bramma = by_en["Kuva Bramma"]
        self.assertEqual(bramma.icon_category, "bow")
        self.assertIn("nemesis", bramma.source_tags)
        self.assertTrue(any("赤毒玄骸" in s.location_zh for s in bramma.components[0].sources))

        # Prisma Skana: Melee icon + Baro localization
        pskana = by_en["Prisma Skana"]
        self.assertEqual(pskana.icon_category, "melee")
        self.assertTrue(any("虚空商人" in s.location_zh for s in pskana.components[0].sources))

    def test_dojo_market_boss_localization_helpers(self) -> None:
        s_tenno = classify_gear_drop_location("Tenno Lab", 100.0)
        self.assertEqual(s_tenno.group, "dojo")
        self.assertIn("Tenno 实验室", s_tenno.location_zh)

        s_bio = classify_gear_drop_location("Bio Lab", 100.0)
        self.assertEqual(s_bio.group, "dojo")
        self.assertIn("生物实验室", s_bio.location_zh)

        s_energy = classify_gear_drop_location("Energy Lab", 100.0)
        self.assertEqual(s_energy.group, "dojo")
        self.assertIn("能量实验室", s_energy.location_zh)

        s_mkt = classify_gear_drop_location("Market Blueprint (15,000 Credits)", 100.0)
        self.assertEqual(s_mkt.group, "shop")
        self.assertIn("15,000 星币", s_mkt.location_zh)

        s_boss = classify_gear_drop_location("Jupiter/Themisto (Assassination)", 38.72)
        self.assertEqual(s_boss.group, "boss")
        self.assertIn("木星", s_boss.location_zh)
        self.assertIn("刺杀", s_boss.location_zh)

    def test_zero_restart_hot_reload(self) -> None:
        wf, pri, sec, mel = _make_sample_wfcd_gear()
        recs_v1 = build_gear_catalog_from_sources(wfcd_warframes=wf[:2])  # Rhino only
        recs_v2 = build_gear_catalog_from_sources(wfcd_warframes=wf, wfcd_primary=pri)  # Rhino + Nezha + Ignis + Kuva Bramma

        with tempfile.TemporaryDirectory() as td:
            cache_path = Path(td) / "gear_drops_cache.json"
            repo = GearDropRepository(cache_path=cache_path)

            cache_path.write_text(
                json.dumps(
                    {
                        "schema_version": GEAR_DROPS_CACHE_SCHEMA_VERSION,
                        "fetched_at": 1000.0,
                        "gear": [r.to_dict() for r in recs_v1],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self.assertTrue(repo.load_cache())
            self.assertIsNotNone(repo.get_gear("Rhino"))
            self.assertIsNone(repo.get_gear("Nezha"))

            # Overwrite disk cache & hot-reload without restarting
            cache_path.write_text(
                json.dumps(
                    {
                        "schema_version": GEAR_DROPS_CACHE_SCHEMA_VERSION,
                        "fetched_at": 2000.0,
                        "gear": [r.to_dict() for r in recs_v2],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            cnt = repo.reload()
            self.assertEqual(cnt, len(recs_v2))
            self.assertIsNotNone(repo.get_gear("Nezha"))
            self.assertIsNotNone(repo.get_gear("Kuva Bramma"))

    def test_gear_wiki_view_and_codex_4_subview_smoke(self) -> None:
        _ensure_qapp()
        wf, pri, sec, mel = _make_sample_wfcd_gear()
        recs = build_gear_catalog_from_sources(
            wfcd_warframes=wf,
            wfcd_primary=pri,
            wfcd_secondary=sec,
            wfcd_melee=mel,
        )
        with tempfile.TemporaryDirectory() as td:
            repo = GearDropRepository(cache_path=Path(td) / "gear_ui_test.json")
            repo.set_records_for_testing(recs)
            store = WishlistStore(path=Path(td) / "wl_gear_test.json")

            wf_view = GearWikiViewWidget(kind="warframe", repo=repo, store=store, initial_lang="zh_CN")
            self.assertEqual(wf_view.total_gear_count(), 2)
            self.assertEqual(len(filter_gear_for_wiki(repo.list_gear("warframe"), source_filter="boss")), 1)
            # Expand first card & toggle wishlist
            wf_view._rendered_cards[0].set_expanded(True)
            wf_view._rendered_cards[0]._on_wishlist_clicked()
            self.assertEqual(len(store.list_items()), 1)
            wf_view.shutdown()

            wp_view = GearWikiViewWidget(kind="weapon", repo=repo, store=store, initial_lang="zh_CN")
            from src.gear_drop_data import build_curated_archgun_records
            self.assertEqual(wp_view.total_gear_count(), 3 + len(build_curated_archgun_records()))
            self.assertGreaterEqual(len(filter_gear_for_wiki(repo.list_gear("weapon"), source_filter="nemesis")), 1)
            self.assertGreaterEqual(len(filter_gear_for_wiki(repo.list_gear("weapon"), source_filter="archgun")), 15)
            wp_view.shutdown()

            cp_view = GearWikiViewWidget(kind="companion", repo=repo, store=store, initial_lang="zh_CN")
            self.assertGreaterEqual(cp_view.total_gear_count(), 30)
            self.assertGreaterEqual(len(filter_gear_for_wiki(repo.list_gear("companion"), source_filter="vulpaphyla")), 3)
            self.assertGreaterEqual(len(filter_gear_for_wiki(repo.list_gear("companion"), source_filter="sentinel")), 10)
            cp_view.shutdown()

            ac_view = GearWikiViewWidget(kind="arcane", repo=repo, store=store, initial_lang="zh_CN")
            self.assertGreaterEqual(ac_view.total_gear_count(), 150)
            self.assertGreaterEqual(len(filter_gear_for_wiki(repo.list_gear("arcane"), source_filter="warframe")), 50)
            self.assertGreaterEqual(len(filter_gear_for_wiki(repo.list_gear("arcane"), source_filter="melee")), 10)
            ac_view.shutdown()

            # ResourceWikiTabWidget has all 6 subview chips (材料 / Mod / 战甲 / 武器 / 同伴 / 赋能)
            tab = ResourceWikiTabWidget(initial_lang="zh_CN")
            self.assertEqual(tab._btn_sub_mods.text(), "Mod")
            tab._select_subview("warframes")
            self.assertEqual(tab._sub_stack.currentIndex(), 2)
            tab._select_subview("weapons")
            self.assertEqual(tab._sub_stack.currentIndex(), 3)
            tab._select_subview("companions")
            self.assertEqual(tab._sub_stack.currentIndex(), 4)
            self.assertTrue(tab.is_subview_loaded("companions"))
            self.assertIn("同伴", tab._btn_sub_companions.text())
            tab._select_subview("arcanes")
            self.assertEqual(tab._sub_stack.currentIndex(), 5)
            self.assertTrue(tab.is_subview_loaded("arcanes"))
            self.assertIn("赋能", tab._btn_sub_arcanes.text())
            tab.shutdown()

    def test_representative_gear_drop_sources_hydroid_gyre_harrow_acceltra_aeolak(self) -> None:
        """Verify reverse-indexing of browse.wf exports + WFCD blueprintLocations for Hydroid,
        Gyre, Harrow, Hildryn, Acceltra, Aeolak, and Afentis (including raw uniqueName-only WFCD components).
        """
        wfcd_warframes = [
            {
                "name": "Hydroid",
                "uniqueName": "/Lotus/Powersuits/Pirate/Pirate",
                "category": "Warframes",
                "productCategory": "Suits",
                "isPrime": False,
                "bpCost": 50000,
                "components": [
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/HydroidBlueprint", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/HydroidHelmetComponent", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/HydroidChassisComponent", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/HydroidSystemsComponent", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Items/MiscItems/OrokinCell", "itemCount": 1},
                ],
            },
            {
                "name": "Gyre",
                "uniqueName": "/Lotus/Powersuits/Gyre/Gyre",
                "category": "Warframes",
                "productCategory": "Suits",
                "isPrime": False,
                "components": [
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/GyreBlueprint", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/GyreHelmetComponent", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/GyreChassisComponent", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/GyreSystemsComponent", "itemCount": 1},
                ],
            },
            {
                "name": "Harrow",
                "uniqueName": "/Lotus/Powersuits/Priest/Priest",
                "category": "Warframes",
                "productCategory": "Suits",
                "isPrime": False,
                "components": [
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/PriestBlueprint", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/PriestHelmetComponent", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/PriestChassisComponent", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/PriestSystemsComponent", "itemCount": 1},
                ],
            },
            {
                "name": "Hildryn",
                "uniqueName": "/Lotus/Powersuits/IronFrame/IronFrame",
                "category": "Warframes",
                "productCategory": "Suits",
                "isPrime": False,
                "components": [
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/IronframeBlueprint", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/IronframeHelmetComponent", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/IronframeChassisComponent", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/WarframeRecipes/IronframeSystemsComponent", "itemCount": 1},
                ],
            },
        ]
        wfcd_primary = [
            {
                "name": "Acceltra",
                "uniqueName": "/Lotus/Weapons/Tenno/LongGuns/SapientPrimary/SapientPrimaryWeapon",
                "type": "Rifle",
                "isPrime": False,
                "masteryReq": 8,
                "components": [
                    {"uniqueName": "/Lotus/Types/Recipes/Weapons/SapientPrimaryBlueprint", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Items/MiscItems/Plastids", "itemCount": 1200},
                ],
            },
            {
                "name": "Aeolak",
                "uniqueName": "/Lotus/Weapons/Tenno/LongGuns/TnRifleErsatz/TnRifleErsatzWeapon",
                "type": "Rifle",
                "isPrime": False,
                "masteryReq": 10,
                "components": [
                    {"uniqueName": "/Lotus/Types/Recipes/Weapons/DuviriRifleBlueprint", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/Weapons/WeaponParts/DuviriRifleBarrel", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/Weapons/WeaponParts/DuviriRifleReceiver", "itemCount": 1},
                    {"uniqueName": "/Lotus/Types/Recipes/Weapons/WeaponParts/DuviriRifleStock", "itemCount": 1},
                ],
            },
            {
                "name": "Afentis",
                "uniqueName": "/Lotus/Weapons/Tenno/LongGuns/TnHopliteSpear/TnHopliteSpearGunWeapon",
                "type": "Rifle",
                "isPrime": False,
                "masteryReq": 8,
                "components": [
                    {"uniqueName": "/Lotus/Types/Recipes/Weapons/TnHopliteSpearGunWeaponBlueprint", "itemCount": 1},
                ],
            },
        ]

        browse_recipes = {
            "/Lotus/Types/Recipes/WarframeRecipes/HydroidBlueprint": {
                "resultType": "/Lotus/Powersuits/Pirate/Pirate",
                "ingredients": [
                    {"ItemType": "/Lotus/Types/Recipes/WarframeRecipes/HydroidHelmetComponent"},
                    {"ItemType": "/Lotus/Types/Recipes/WarframeRecipes/HydroidChassisComponent"},
                    {"ItemType": "/Lotus/Types/Recipes/WarframeRecipes/HydroidSystemsComponent"},
                    {"ItemType": "/Lotus/Types/Items/MiscItems/OrokinCell"},
                ],
            },
            "/Lotus/Types/Recipes/WarframeRecipes/HydroidHelmetBlueprint": {
                "resultType": "/Lotus/Types/Recipes/WarframeRecipes/HydroidHelmetComponent",
            },
            "/Lotus/Types/Recipes/WarframeRecipes/HydroidChassisBlueprint": {
                "resultType": "/Lotus/Types/Recipes/WarframeRecipes/HydroidChassisComponent",
            },
            "/Lotus/Types/Recipes/WarframeRecipes/HydroidSystemsBlueprint": {
                "resultType": "/Lotus/Types/Recipes/WarframeRecipes/HydroidSystemsComponent",
            },
            "/Lotus/Types/Recipes/WarframeRecipes/GyreBlueprint": {
                "resultType": "/Lotus/Powersuits/Gyre/Gyre",
                "ingredients": [
                    {"ItemType": "/Lotus/Types/Recipes/WarframeRecipes/GyreHelmetComponent"},
                    {"ItemType": "/Lotus/Types/Recipes/WarframeRecipes/GyreChassisComponent"},
                    {"ItemType": "/Lotus/Types/Recipes/WarframeRecipes/GyreSystemsComponent"},
                ],
            },
            "/Lotus/Types/Recipes/WarframeRecipes/GyreHelmetBlueprint": {
                "resultType": "/Lotus/Types/Recipes/WarframeRecipes/GyreHelmetComponent",
            },
            "/Lotus/Types/Recipes/WarframeRecipes/GyreChassisBlueprint": {
                "resultType": "/Lotus/Types/Recipes/WarframeRecipes/GyreChassisComponent",
            },
            "/Lotus/Types/Recipes/WarframeRecipes/GyreSystemsBlueprint": {
                "resultType": "/Lotus/Types/Recipes/WarframeRecipes/GyreSystemsComponent",
            },
            "/Lotus/Types/Recipes/WarframeRecipes/PriestBlueprint": {
                "resultType": "/Lotus/Powersuits/Priest/Priest",
                "ingredients": [
                    {"ItemType": "/Lotus/Types/Recipes/WarframeRecipes/PriestHelmetComponent"},
                    {"ItemType": "/Lotus/Types/Recipes/WarframeRecipes/PriestChassisComponent"},
                    {"ItemType": "/Lotus/Types/Recipes/WarframeRecipes/PriestSystemsComponent"},
                ],
            },
            "/Lotus/Types/Recipes/WarframeRecipes/PriestHelmetBlueprint": {
                "resultType": "/Lotus/Types/Recipes/WarframeRecipes/PriestHelmetComponent",
            },
            "/Lotus/Types/Recipes/WarframeRecipes/PriestSystemsBlueprint": {
                "resultType": "/Lotus/Types/Recipes/WarframeRecipes/PriestSystemsComponent",
            },
            "/Lotus/Types/Recipes/WarframeRecipes/IronframeBlueprint": {
                "resultType": "/Lotus/Powersuits/IronFrame/IronFrame",
                "ingredients": [
                    {"ItemType": "/Lotus/Types/Recipes/WarframeRecipes/IronframeHelmetComponent"},
                    {"ItemType": "/Lotus/Types/Recipes/WarframeRecipes/IronframeChassisComponent"},
                    {"ItemType": "/Lotus/Types/Recipes/WarframeRecipes/IronframeSystemsComponent"},
                ],
            },
            "/Lotus/Types/Recipes/Weapons/DuviriRifleBlueprint": {
                "resultType": "/Lotus/Weapons/Tenno/LongGuns/TnRifleErsatz/TnRifleErsatzWeapon",
                "ingredients": [
                    {"ItemType": "/Lotus/Types/Recipes/Weapons/WeaponParts/DuviriRifleBarrel"},
                    {"ItemType": "/Lotus/Types/Recipes/Weapons/WeaponParts/DuviriRifleReceiver"},
                    {"ItemType": "/Lotus/Types/Recipes/Weapons/WeaponParts/DuviriRifleStock"},
                ],
            },
            "/Lotus/Types/Recipes/Weapons/WeaponParts/DuviriRifleBarrelBlueprint": {
                "resultType": "/Lotus/Types/Recipes/Weapons/WeaponParts/DuviriRifleBarrel",
            },
            "/Lotus/Types/Recipes/Weapons/WeaponParts/DuviriRifleReceiverBlueprint": {
                "resultType": "/Lotus/Types/Recipes/Weapons/WeaponParts/DuviriRifleReceiver",
            },
            "/Lotus/Types/Recipes/Weapons/WeaponParts/DuviriRifleStockBlueprint": {
                "resultType": "/Lotus/Types/Recipes/Weapons/WeaponParts/DuviriRifleStock",
            },
            "/Lotus/Types/Recipes/Weapons/TnHopliteSpearGunWeaponBlueprint": {
                "resultType": "/Lotus/Weapons/Tenno/LongGuns/TnHopliteSpear/TnHopliteSpearGunWeapon",
                "ingredients": [],
            },
        }

        browse_regions = {
            "SolNode24": {
                "name": "/Lotus/Language/Locations/Oro",
                "systemName": "/Lotus/Language/Locations/Earth",
                "missionType": "MT_ASSASSINATION",
                "missionName": "/Lotus/Language/Missions/MissionName_Assassination",
                "rewardManifests": ["/Lotus/Types/Game/MissionDecks/BossMissionRewards/HydroidRewards"],
            },
            "SolNode744": {
                "name": "/Lotus/Language/Locations/FortressNodeD",
                "systemName": "/Lotus/Language/Locations/Fortress",
                "missionType": "MT_SURVIVAL",
                "missionName": "/Lotus/Language/Missions/MissionName_Survival",
                "rewardManifests": ["/Lotus/Types/Game/MissionDecks/SurvivalMissionRewards/QueenHighLevelRewards"],
            },
            "SolNode232": {
                "name": "/Lotus/Language/Zariman/ZarimanNodeC",
                "systemName": "/Lotus/Language/Zariman/ZarimanRegionName",
                "missionType": "MT_VOID_CASCADE",
                "missionName": "/Lotus/Language/Missions/MissionName_VoidCascade",
                "rewardManifests": ["/Lotus/Types/Game/MissionDecks/ZarimanMissionRewards/VoidCascadeRewards"],
            },
            "SolNode230": {
                "name": "/Lotus/Language/Zariman/ZarimanNodeA",
                "systemName": "/Lotus/Language/Zariman/ZarimanRegionName",
                "missionType": "MT_VOID_FLOOD",
                "missionName": "/Lotus/Language/Missions/MissionName_VoidFlood",
                "rewardManifests": ["/Lotus/Types/Game/MissionDecks/ZarimanMissionRewards/VoidFloodRewards"],
            },
        }

        browse_rewards = {
            "/Lotus/Types/Game/MissionDecks/BossMissionRewards/HydroidRewards": [
                [
                    {"type": "/Lotus/StoreItems/Types/Recipes/WarframeRecipes/HydroidHelmetBlueprint", "probability": 0.3872},
                    {"type": "/Lotus/StoreItems/Types/Recipes/WarframeRecipes/HydroidChassisBlueprint", "probability": 0.3872},
                    {"type": "/Lotus/StoreItems/Types/Recipes/WarframeRecipes/HydroidSystemsBlueprint", "probability": 0.2256},
                ]
            ],
            "/Lotus/Types/Game/MissionDecks/ZarimanJobMissionRewards/TierATableRewards": [
                [{"type": "/Lotus/StoreItems/Types/Recipes/WarframeRecipes/GyreHelmetBlueprint", "probability": 0.1304}]
            ],
            "/Lotus/Types/Game/MissionDecks/ZarimanJobMissionRewards/TierBTableRewards": [
                [{"type": "/Lotus/StoreItems/Types/Recipes/WarframeRecipes/GyreChassisBlueprint", "probability": 0.1356}]
            ],
            "/Lotus/Types/Game/MissionDecks/ZarimanJobMissionRewards/TierCTableARewards": [
                [{"type": "/Lotus/StoreItems/Types/Recipes/WarframeRecipes/GyreSystemsBlueprint", "probability": 0.119}]
            ],
            "/Lotus/Types/Game/MissionDecks/ZarimanJobMissionRewards/TierETableRewards": [
                [
                    {"type": "/Lotus/StoreItems/Types/Recipes/WarframeRecipes/GyreBlueprint", "probability": 0.1299},
                    {"type": "/Lotus/StoreItems/Types/Recipes/Weapons/DuviriRifleBlueprint", "probability": 0.1299},
                ]
            ],
            "/Lotus/Types/Game/MissionDecks/SurvivalMissionRewards/QueenHighLevelRewards": [
                [],
                [],
                [
                    {"type": "/Lotus/StoreItems/Types/Recipes/WarframeRecipes/PriestHelmetBlueprint", "probability": 0.12},
                    {"type": "/Lotus/StoreItems/Types/Recipes/WarframeRecipes/PriestSystemsBlueprint", "probability": 0.12},
                ],
            ],
            "/Lotus/Types/Game/MissionDecks/ZarimanMissionRewards/VoidCascadeRewards": [
                [],
                [],
                [{"type": "/Lotus/StoreItems/Types/Recipes/Weapons/WeaponParts/DuviriRifleBarrelBlueprint", "probability": 0.1}],
            ],
            "/Lotus/Types/Game/MissionDecks/ZarimanMissionRewards/VoidFloodRewards": [
                [],
                [],
                [
                    {"type": "/Lotus/StoreItems/Types/Recipes/Weapons/WeaponParts/DuviriRifleReceiverBlueprint", "probability": 0.1},
                    {"type": "/Lotus/StoreItems/Types/Recipes/Weapons/WeaponParts/DuviriRifleStockBlueprint", "probability": 0.1},
                ],
            ],
        }

        browse_syndicates = {
            "VoxSyndicate": {
                "name": "/Lotus/Language/Syndicates/VoxSolName",
                "favours": [
                    {"storeItem": "/Lotus/StoreItems/Types/Recipes/WarframeRecipes/IronframeBlueprint", "standingCost": 5000}
                ],
            },
            "LibrarySyndicate": {
                "name": "/Lotus/Language/Syndicates/LibraryTitle",
                "favours": [
                    {"storeItem": "/Lotus/StoreItems/Types/Recipes/WarframeRecipes/PriestBlueprint", "standingCost": 50000}
                ],
            },
        }

        browse_vendors = {
            "/Lotus/Types/Game/VendorManifests/Kahl/ChipperVendorManifest": {
                "items": [
                    {"storeItem": "/Lotus/StoreItems/Types/Recipes/Weapons/TnHopliteSpearGunWeaponBlueprint"}
                ]
            }
        }

        browse_dict_en = {
            "/Lotus/Language/Locations/Oro": "Oro",
            "/Lotus/Language/Locations/Earth": "Earth",
            "/Lotus/Language/Locations/FortressNodeD": "Taveuni",
            "/Lotus/Language/Locations/Fortress": "Kuva Fortress",
            "/Lotus/Language/Zariman/ZarimanNodeC": "Tuvul Commons",
            "/Lotus/Language/Zariman/ZarimanNodeA": "Everview Arc",
            "/Lotus/Language/Zariman/ZarimanRegionName": "Zariman",
            "/Lotus/Language/Missions/MissionName_Assassination": "Assassination",
            "/Lotus/Language/Missions/MissionName_Survival": "Survival",
            "/Lotus/Language/Missions/MissionName_VoidCascade": "Void Cascade",
            "/Lotus/Language/Missions/MissionName_VoidFlood": "Void Flood",
            "/Lotus/Language/Syndicates/VoxSolName": "Vox Solaris",
            "/Lotus/Language/Syndicates/LibraryTitle": "Cephalon Simaris",
        }
        browse_dict_zh = {
            "/Lotus/Language/Locations/Oro": "Oro",
            "/Lotus/Language/Locations/Earth": "地球",
            "/Lotus/Language/Locations/FortressNodeD": "Taveuni",
            "/Lotus/Language/Locations/Fortress": "赤毒要塞",
            "/Lotus/Language/Zariman/ZarimanNodeC": "涂沃主厅",
            "/Lotus/Language/Zariman/ZarimanNodeA": "永视弧域",
            "/Lotus/Language/Zariman/ZarimanRegionName": "扎里曼号",
            "/Lotus/Language/Missions/MissionName_Assassination": "刺杀",
            "/Lotus/Language/Missions/MissionName_Survival": "生存",
            "/Lotus/Language/Missions/MissionName_VoidCascade": "虚空覆涌",
            "/Lotus/Language/Missions/MissionName_VoidFlood": "虚空洪流",
            "/Lotus/Language/Syndicates/VoxSolName": "索拉里斯之声",
            "/Lotus/Language/Syndicates/LibraryTitle": "中枢 Simaris",
        }

        wfcd_blueprint_locations = {
            "blueprintLocations": [
                {
                    "itemName": "Acceltra Blueprint",
                    "enemies": [
                        {"enemyName": "Demolisher Boiler", "enemyBlueprintDropChance": 5, "chance": 50},
                        {"enemyName": "Demolisher Thrasher", "enemyBlueprintDropChance": 5, "chance": 50},
                    ],
                },
                {
                    "itemName": "Harrow Chassis Blueprint",
                    "enemies": [
                        {"enemyName": "Void Fissure Corrupted Enemy", "enemyBlueprintDropChance": 3, "chance": 100},
                    ],
                },
                {
                    "itemName": "Hildryn Neuroptics Blueprint",
                    "enemies": [{"enemyName": "Exploiter Orb", "enemyBlueprintDropChance": 100, "chance": 38.72}],
                },
                {
                    "itemName": "Hildryn Chassis Blueprint",
                    "enemies": [{"enemyName": "Exploiter Orb", "enemyBlueprintDropChance": 100, "chance": 38.72}],
                },
                {
                    "itemName": "Hildryn Systems Blueprint",
                    "enemies": [{"enemyName": "Exploiter Orb", "enemyBlueprintDropChance": 100, "chance": 22.56}],
                },
            ]
        }

        recs = build_gear_catalog_from_sources(
            wfcd_warframes=wfcd_warframes,
            wfcd_primary=wfcd_primary,
            browse_recipes=browse_recipes,
            browse_rewards=browse_rewards,
            browse_regions=browse_regions,
            browse_syndicates=browse_syndicates,
            browse_vendors=browse_vendors,
            browse_dict_en=browse_dict_en,
            browse_dict_zh=browse_dict_zh,
            wfcd_blueprint_locations=wfcd_blueprint_locations,
        )
        by_en = {r.name_en: r for r in recs}

        # 1. Hydroid: Blueprint + all 3 parts have real boss drop sources
        hydroid = by_en["Hydroid"]
        self.assertEqual([c.name_zh for c in hydroid.components], ["总图", "头部神经光元", "机体", "系统"])
        for part in hydroid.components[1:]:
            self.assertTrue(part.sources, f"Hydroid {part.name_zh} missing drop sources")
            self.assertTrue(any("地球" in s.location_zh and "刺杀" in s.location_zh for s in part.sources))

        # 2. Gyre: Zariman Bounty sources on blueprint + all 3 parts
        gyre = by_en["Gyre"]
        self.assertEqual([c.name_zh for c in gyre.components], ["总图", "头部神经光元", "机体", "系统"])
        for part in gyre.components:
            self.assertTrue(part.sources, f"Gyre {part.name_zh} missing bounty sources")
            self.assertTrue(any("扎里曼赏金" in s.location_zh for s in part.sources))

        # 3. Harrow: Simaris shop + Kuva Fortress Survival C rotation + Void Fissure enemy drop
        harrow = by_en["Harrow"]
        self.assertEqual([c.name_zh for c in harrow.components], ["总图", "头部神经光元", "机体", "系统"])
        self.assertTrue(any("中枢西玛里斯" in s.location_zh for s in harrow.components[0].sources))
        self.assertTrue(any("赤毒要塞" in s.location_zh and "C 轮" in s.location_zh for s in harrow.components[1].sources))
        self.assertTrue(any("虚空裂缝" in s.location_zh for s in harrow.components[2].sources))
        self.assertTrue(any("C 轮" in s.location_zh for s in harrow.components[3].sources))

        # 4. Hildryn: Vox Solaris + Exploiter Orb for all 3 parts
        hildryn = by_en["Hildryn"]
        self.assertTrue(any("索拉里斯之声" in s.location_zh for s in hildryn.components[0].sources))
        for part in hildryn.components[1:]:
            self.assertTrue(any("剥削者圆蛛" in s.location_zh for s in part.sources))

        # 5. Acceltra: Uranus Ur Disruption Demolisher drops
        acceltra = by_en["Acceltra"]
        self.assertTrue(acceltra.components)
        self.assertTrue(
            any("爆破使" in s.location_zh and "天王星" in s.location_zh for s in acceltra.components[0].sources)
        )

        # 6. Aeolak: Zariman Bounty (BP) + Zariman Void Cascade/Flood C rotation (Barrel/Receiver/Stock)
        aeolak = by_en["Aeolak"]
        aeolak_parts = {c.name_zh: c for c in aeolak.components}
        self.assertIn("总图", aeolak_parts)
        self.assertIn("枪管", aeolak_parts)
        self.assertIn("枪机", aeolak_parts)
        self.assertIn("枪托", aeolak_parts)
        self.assertTrue(any("扎里曼赏金" in s.location_zh for s in aeolak_parts["总图"].sources))
        self.assertTrue(any("虚空覆涌" in s.location_zh and "C 轮" in s.location_zh for s in aeolak_parts["枪管"].sources))
        self.assertTrue(any("虚空洪流" in s.location_zh and "C 轮" in s.location_zh for s in aeolak_parts["枪机"].sources))

        # 7. Afentis: Kahl's Garrison Chipper shop
        afentis = by_en["Afentis"]
        self.assertTrue(afentis.components)
        self.assertTrue(any("卡尔驻军" in s.location_zh for s in afentis.components[0].sources))

    def test_archgun_codex_and_optimizer_menu_integration(self) -> None:
        from src.build_optimizer import (
            WEAPON_MENU_GROUPS,
            classify_weapon_menu_bucket,
            get_arcane_pool,
            get_mod_pool,
        )
        from src.gear_drop_data import GearDropRepository, build_curated_archgun_records
        from src.gear_wiki_view import WEAPON_FILTERS, filter_gear_for_wiki

        # 1. Codex Weapons filter includes 'archgun' ('空战武器') and lists curated Archguns
        self.assertIn("archgun", [k for k, *_ in WEAPON_FILTERS])
        curated_ag = build_curated_archgun_records()
        self.assertGreaterEqual(len(curated_ag), 15)
        self.assertIn("mausolon", {r.slug for r in curated_ag})
        repo = GearDropRepository.instance()
        filtered = filter_gear_for_wiki(repo.list_gear(kind="weapon"), source_filter="archgun")
        self.assertGreaterEqual(len(filtered), 15)
        self.assertTrue(any(r.slug == "mausolon" and r.name_zh == "惩戒者" for r in filtered))

        # 2. Optimizer menu exposes dedicated '空战武器' top group, full Archgun Mod pool & Arcanes
        self.assertIn("archgun", [gk for gk, *_ in WEAPON_MENU_GROUPS])
        self.assertEqual(classify_weapon_menu_bucket("mausolon", "Mausolon", "archgun"), ("archgun", "heavy_gun"))
        ag_mods = get_mod_pool("archgun", optimizer_only=False, weapon_slug="mausolon", weapon_name_en="Mausolon")
        self.assertGreaterEqual(len(ag_mods), 25)
        ag_arcanes = get_arcane_pool("archgun", optimizer_only=False)
        self.assertGreaterEqual(len(ag_arcanes), 10)


if __name__ == "__main__":
    unittest.main()
