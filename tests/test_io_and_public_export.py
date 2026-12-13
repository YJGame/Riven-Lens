"""Unit tests for Phase 3 slimming:
  - `src.io_utils.atomic_write_json`
  - `src.public_export_client.PublicExportClient` cross-engine deduplication & memory release
  - One-time automatic migration of legacy `market_watchlist.json` into `WishlistStore`
"""

from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from src.gear_drop_data import GearDropRepository
from src.io_utils import atomic_write_json
from src.mod_drop_data import ModDropRepository
from src.public_export_client import PublicExportClient, clear_public_export_session_cache, get_public_export_client
from src.relic_data import RelicRepository
from src.wishlist_store import WishlistStore


class TestIOUtilsAndPublicExportClient(unittest.TestCase):
    def setUp(self) -> None:
        clear_public_export_session_cache()

    def tearDown(self) -> None:
        clear_public_export_session_cache()

    def test_atomic_write_json_pretty_and_compact_leave_no_tmp(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p1 = Path(td) / "sub" / "pretty.json"
            p2 = Path(td) / "sub" / "compact.json"
            payload = {"name": "裂罅透镜", "items": [1, 2, 3]}

            atomic_write_json(p1, payload, compact=False, trailing_newline=True)
            atomic_write_json(p2, payload, compact=True)

            self.assertEqual(json.loads(p1.read_text(encoding="utf-8")), payload)
            self.assertEqual(json.loads(p2.read_text(encoding="utf-8")), payload)
            self.assertTrue(p1.read_text(encoding="utf-8").endswith("\n"))
            self.assertNotIn("\n", p2.read_text(encoding="utf-8"))
            # Ensure no leftover .tmp files
            tmp_files = list((Path(td) / "sub").glob("*.tmp"))
            self.assertEqual(tmp_files, [])

    def test_public_export_client_deduplicates_across_three_engines_and_clears(self) -> None:
        """Within one update cycle, relic_data + mod_drop_data + gear_drop_data share browse.wf tables."""
        call_counts: Dict[str, int] = {}

        mock_tables: Dict[str, Any] = {
            "dict.en.json": {
                "/Lotus/Language/Enemies/SumpCaptor": "Sump Captor",
                "/Lotus/Language/Items/HydroidName": "Hydroid",
                "/Lotus/Language/Locations/Earth": "Earth",
                "/Lotus/Language/Locations/EPrime": "E Prime",
            },
            "dict.zh.json": {
                "/Lotus/Language/Enemies/SumpCaptor": "泥潭捕手",
                "/Lotus/Language/Items/HydroidName": "水男",
                "/Lotus/Language/Locations/Earth": "地球",
                "/Lotus/Language/Locations/EPrime": "E Prime",
            },
            "ExportRelics.json": {
                "/Lotus/Types/Game/Projections/T1VoidProjectionA1Bronze": {
                    "era": "Lith",
                    "category": "A1",
                    "quality": "VPQ_BRONZE",
                    "rewardManifest": "/Lotus/Types/Game/MissionDecks/RelicA1",
                }
            },
            "ExportRewards.json": {
                "/Lotus/Types/Game/MissionDecks/RelicA1": [
                    [{"type": "/Lotus/StoreItems/Types/Items/MiscItems/Forma", "probability": 0.25}]
                ]
            },
            "ExportRegions.json": {
                "SolNode1": {
                    "name": "/Lotus/Language/Locations/EPrime",
                    "systemName": "/Lotus/Language/Locations/Earth",
                    "missionName": "Exterminate",
                    "rewardManifests": [],
                }
            },
            "ExportSyndicates.json": {},
            "ExportEnemies.json": {
                "avatars": {
                    "/Lotus/Types/Enemies/SumpCaptor": {"name": "/Lotus/Language/Enemies/SumpCaptor"}
                }
            },
            "ExportUpgrades.json": {
                "/Lotus/Upgrades/Mods/Rifle/SerrationMod": {
                    "name": "/Lotus/Language/Items/Serration",
                    "rarity": "UNCOMMON",
                    "type": "PRIMARY",
                }
            },
            "ExportWarframes.json": {},
            "ExportWeapons.json": {},
            "ExportRecipes.json": {},
            "ExportVendors.json": {},
            "ExportDojoRecipes.json": {},
        }

        def shared_fetcher(url: str, _timeout: int) -> Any:
            key = url.rsplit("/", 1)[-1]
            call_counts[key] = call_counts.get(key, 0) + 1
            if key in mock_tables:
                return mock_tables[key]
            # Minimal WFCD payloads so each repo completes cleanly
            if key == "relics.json":
                return {"relics": []}
            if key == "missionRewards.json":
                return {"missionRewards": {}}
            if key == "Mods.json":
                return [{"uniqueName": "/Lotus/Upgrades/Mods/Rifle/SerrationMod", "name": "Serration", "type": "Primary Mod"}]
            if key == "modLocations.json":
                return {"modLocations": []}
            if key == "Warframes.json":
                return [{"uniqueName": "/Lotus/Powersuits/Pirate/Pirate", "name": "Hydroid", "category": "Warframes"}]
            if key in ("Primary.json", "Secondary.json", "Melee.json"):
                return []
            if key == "blueprintLocations.json":
                return {"blueprintLocations": []}
            return {}

        with tempfile.TemporaryDirectory() as td:
            relic_repo = RelicRepository(cache_path=Path(td) / "relic_cache.json")
            mod_repo = ModDropRepository(cache_path=Path(td) / "mod_cache.json")
            gear_repo = GearDropRepository(cache_path=Path(td) / "gear_cache.json")

            relic_repo.refresh_from_network(fetcher=shared_fetcher)
            mod_repo.refresh_from_network(fetcher=shared_fetcher)
            gear_repo.refresh_from_network(fetcher=shared_fetcher)

            # Shared browse.wf tables requested by 2-3 engines must only be fetched ONCE over HTTP
            for shared_table in (
                "dict.zh.json",
                "dict.en.json",
                "ExportRewards.json",
                "ExportRegions.json",
                "ExportSyndicates.json",
                "ExportEnemies.json",
            ):
                self.assertEqual(
                    call_counts.get(shared_table, 0),
                    1,
                    f"Expected {shared_table} to be fetched exactly once, got {call_counts.get(shared_table, 0)}",
                )

            # Also verify en_to_zh helper reuses the already-cached tables (0 extra HTTP calls)
            client = get_public_export_client()
            en_to_zh = client.get_en_to_zh_map(fetcher=shared_fetcher)
            self.assertEqual(en_to_zh.get("sump captor"), "泥潭捕手")
            self.assertEqual(call_counts.get("dict.zh.json", 0), 1)
            self.assertGreater(client.cached_table_count(), 0)

            # Clearing session cache releases memory immediately
            clear_public_export_session_cache()
            self.assertEqual(client.cached_table_count(), 0)

    def test_legacy_market_watchlist_auto_migration_is_complete_and_idempotent(self) -> None:
        """Legacy `market_watchlist.json` migrates cleanly into `WishlistStore` without overwriting user edits."""
        with tempfile.TemporaryDirectory() as td:
            legacy_path = Path(td) / "market_watchlist.json"
            wishlist_path = Path(td) / "wishlist.json"

            # Pre-existing wishlist.json containing one item whose target_price the user already edited
            existing_wishlist = {
                "schema_version": 1,
                "legacy_market_migrated": False,
                "items": [
                    {
                        "id": "existing001",
                        "item_type": "market_item",
                        "name_en": "Wisp Prime Set",
                        "name_zh": "Wisp Prime 一套",
                        "slug": "wisp_prime_set",
                        "target_price": 40,
                        "target_direction": "buy_below",
                    }
                ],
            }
            wishlist_path.write_text(json.dumps(existing_wishlist, ensure_ascii=False), encoding="utf-8")

            legacy_payload = {
                "version": 1,
                "order_display_limit": 30,
                "history": [
                    {"slug": "arcane_energize", "en_name": "Arcane Energize", "zh_name": "赋能·充沛", "max_rank": 5}
                ],
                "favorites": [
                    {
                        # Already in wishlist.json with target_price=40 -> must NOT be overwritten by 55
                        "slug": "wisp_prime_set",
                        "en_name": "Wisp Prime Set",
                        "zh_name": "Wisp Prime 一套",
                        "target_direction": "buy_below",
                        "target_price": 55,
                        "last_sell_price": 48,
                    },
                    {
                        # New item -> must migrate with target_price & prices intact
                        "slug": "arcane_energize",
                        "en_name": "Arcane Energize",
                        "zh_name": "赋能·充沛",
                        "max_rank": 5,
                        "rank_filter": 5,
                        "target_direction": "buy_below",
                        "target_price": 420,
                        "last_sell_price": 460,
                        "prev_sell_price": 470,
                        "last_buy_price": 410,
                    },
                ],
            }
            legacy_path.write_text(json.dumps(legacy_payload, ensure_ascii=False), encoding="utf-8")

            store = WishlistStore(path=wishlist_path)
            items = store.list_market_tracked_items()
            by_slug = {it.slug: it for it in items}

            self.assertIn("wisp_prime_set", by_slug)
            self.assertIn("arcane_energize", by_slug)
            # Existing wishlist item target_price must NOT be overwritten
            self.assertEqual(by_slug["wisp_prime_set"].target_price, 40)
            # Newly migrated legacy item keeps all fields
            ae = by_slug["arcane_energize"]
            self.assertEqual(ae.target_price, 420)
            self.assertEqual(ae.target_direction, "buy_below")
            self.assertEqual(ae.last_sell_price, 460)
            self.assertEqual(ae.prev_sell_price, 470)
            self.assertEqual(ae.last_buy_price, 410)
            self.assertEqual(ae.max_rank, 5)
            # Order display limit & search history migrated too
            self.assertEqual(store.get_order_display_limit(), 30)
            hist = store.get_history()
            self.assertEqual(len(hist), 1)
            self.assertEqual(hist[0].slug, "arcane_energize")

            # Verify persisted wishlist.json marked legacy_market_migrated=True and survives reload
            persisted = json.loads(wishlist_path.read_text(encoding="utf-8"))
            self.assertTrue(persisted.get("legacy_market_migrated"))

            # Idempotency: removing arcane_energize and reloading must NOT re-import it from legacy file
            store.remove_item(ae.id)
            reloaded = WishlistStore(path=wishlist_path)
            self.assertIsNone(reloaded.find_item(slug="arcane_energize"))
            self.assertIsNotNone(reloaded.find_item(slug="wisp_prime_set"))


if __name__ == "__main__":
    unittest.main()
