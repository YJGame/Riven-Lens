"""Unit tests for WorldState multi-source automatic failover, 15-minute circuit breaker, & UI status."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from src.worldstate_client import (
    OFFICIAL_WORLDSTATE_SOURCES,
    WORLDSTATE_API_BASE,
    WorldstateSourceHealth,
    fetch_worldstate,
    get_source_health_report,
    reset_source_health,
)
from src.worldstate_tab import WorldstateTabWidget


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


def _make_fake_official_worldstate() -> dict:
    now_ms = int(time.time() * 1000)
    exp_ms = now_ms + 3600 * 1000
    return {
        "Time": int(time.time()),
        "SyndicateMissions": [
            {
                "Tag": "CetusSyndicate",
                "Activation": {"$date": {"$numberLong": str(now_ms - 1000 * 1000)}},
                "Expiry": {"$date": {"$numberLong": str(exp_ms + 2000 * 1000)}},
            }
        ],
        "ActiveMissions": [
            {
                "_id": {"$oid": "abc123"},
                "Node": "SolNode400",
                "MissionType": "MT_CAPTURE",
                "Modifier": "VoidT1",
                "Hard": False,
                "Activation": {"$date": {"$numberLong": str(now_ms - 60000)}},
                "Expiry": {"$date": {"$numberLong": str(exp_ms)}},
            }
        ],
        "VoidTraders": [
            {
                "Character": "Baro Ki'Teer",
                "Node": "MercuryHUB",
                "Activation": {"$date": {"$numberLong": str(now_ms - 60000)}},
                "Expiry": {"$date": {"$numberLong": str(exp_ms)}},
                "Manifest": [
                    {
                        "ItemType": "/Lotus/Upgrades/Mods/Rifle/Expert/WeaponClipMaxModExpert",
                        "PrimePrice": 350,
                        "RegularPrice": 150000,
                    }
                ],
            }
        ],
        "PrimeVaultTraders": [
            {
                "Node": "Maroo's Bazaar",
                "Activation": {"$date": {"$numberLong": str(now_ms - 60000)}},
                "Expiry": {"$date": {"$numberLong": str(exp_ms)}},
                "Manifest": [
                    {
                        "ItemType": "/Lotus/StoreItems/Types/Game/Projections/T1VoidProjectionTestABronze",
                        "RegularPrice": 1,
                    }
                ],
            }
        ],
    }


class TestWorldstateMultiSourceFailover(unittest.TestCase):
    def setUp(self) -> None:
        reset_source_health()

    def tearDown(self) -> None:
        reset_source_health()

    def test_primary_timeout_fails_over_to_official_de_cdn_seamlessly(self) -> None:
        calls: list[str] = []

        def agg_fail(url: str, timeout: int) -> dict:
            calls.append(f"agg:{url}")
            raise TimeoutError("HTTP 502 / timed out")

        def off_ok(url: str, timeout: int) -> dict:
            calls.append(f"off:{url}")
            return _make_fake_official_worldstate()

        with tempfile.TemporaryDirectory() as td:
            snap = fetch_worldstate(
                lang="zh_CN",
                cache_path=Path(td) / "ws_cache.json",
                fetcher=agg_fail,
                official_fetcher=off_ok,
            )
            self.assertFalse(snap.from_cache)
            self.assertTrue(snap.used_fallback_source)
            self.assertEqual(snap.source_display_zh, "DE 官方直连")
            self.assertGreaterEqual(len(snap.fissures), 1)
            self.assertIsNotNone(snap.prime_vault_trader)
            self.assertEqual(len(snap.prime_vault_trader.relic_paths), 1)
            self.assertTrue(any(c.startswith("agg:") for c in calls))
            self.assertTrue(any("api.warframe.com/cdn/worldState.php" in c for c in calls))

            # Health report marks WarframeStatus as cooling down and DE CDN as healthy
            rep = {r["url"]: r for r in get_source_health_report()}
            self.assertEqual(rep[WORLDSTATE_API_BASE]["state"], "cooling")
            self.assertEqual(rep[OFFICIAL_WORLDSTATE_SOURCES[0][2]]["state"], "healthy")

            # Subsequent non-forced refresh immediately skips cooled-down WarframeStatus primary
            calls.clear()
            snap2 = fetch_worldstate(
                lang="zh_CN",
                cache_path=Path(td) / "ws_cache.json",
                fetcher=agg_fail,
                official_fetcher=off_ok,
                force_probe=False,
            )
            self.assertEqual(snap2.source_display_zh, "DE 官方直连")
            self.assertFalse(any(c.startswith("agg:") for c in calls))

    def test_official_pool_failover_chain_and_circuit_breaker_cooldown(self) -> None:
        health = WorldstateSourceHealth(cooldown_sec=900.0)
        t0 = 10000.0
        cands = list(OFFICIAL_WORLDSTATE_SOURCES)

        # Primary fails -> enters 15m cooldown
        health.record_failure(cands[0][2], "timeout", now=t0)
        self.assertTrue(health.is_cooling_down(cands[0][2], now=t0 + 60.0))

        # Subsequent ordering skips cooled-down primary (moves it to tail)
        ordered = health.order_candidates(cands, force_probe=False, now=t0 + 60.0)
        self.assertEqual(ordered[0][2], cands[1][2])
        self.assertEqual(ordered[-1][2], cands[0][2])

        # Manual Refresh (`force_probe=True`) re-probes primary first
        forced = health.order_candidates(cands, force_probe=True, now=t0 + 60.0)
        self.assertEqual(forced[0][2], cands[0][2])

        # After 15 minutes cooldown expires automatically
        self.assertFalse(health.is_cooling_down(cands[0][2], now=t0 + 901.0))

    def test_official_second_and_third_sources_and_custom_mirror_priority(self) -> None:
        tried: list[str] = []

        def agg_custom_ok(url: str, timeout: int) -> dict:
            tried.append(url)
            if "my-mirror.example" in url:
                return {"timestamp": "2026-12-12T12:00:00Z", "fissures": []}
            raise RuntimeError("primary should not be hit first when custom mirror succeeds")

        with tempfile.TemporaryDirectory() as td:
            snap = fetch_worldstate(
                lang="zh_CN",
                cache_path=Path(td) / "ws_cache.json",
                mirror_url="https://my-mirror.example/pc",
                fetcher=agg_custom_ok,
            )
            self.assertEqual(snap.source_label, "Mirror")
            self.assertTrue(tried[0].startswith("https://my-mirror.example/pc"))

        # Test official pool falling through CDN -> Dynamic -> browse.wf
        reset_source_health()
        off_tried: list[str] = []

        def agg_fail(url: str, timeout: int) -> dict:
            raise TimeoutError("down")

        def off_third_ok(url: str, timeout: int) -> dict:
            off_tried.append(url)
            if "oracle.browse.wf" in url:
                return _make_fake_official_worldstate()
            raise TimeoutError("failed")

        with tempfile.TemporaryDirectory() as td:
            snap = fetch_worldstate(
                lang="zh_CN",
                cache_path=Path(td) / "ws_cache.json",
                fetcher=agg_fail,
                official_fetcher=off_third_ok,
            )
            self.assertEqual(len(off_tried), 3)
            self.assertEqual(snap.source_display_zh, "browse.wf 镜像")

    def test_all_sources_fail_raises_for_cache_fallback_and_ui_shows_soft_fallback_status(self) -> None:
        def always_fail(url: str, timeout: int) -> dict:
            raise TimeoutError("all down")

        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(RuntimeError):
                fetch_worldstate(
                    lang="zh_CN",
                    cache_path=Path(td) / "ws_cache.json",
                    fetcher=always_fail,
                    official_fetcher=always_fail,
                )

            # UI status bar shows soft backup notice (NOT yellow error) when failover succeeds
            _ensure_qapp()
            snap = fetch_worldstate(
                lang="zh_CN",
                cache_path=Path(td) / "ws_cache.json",
                fetcher=always_fail,
                official_fetcher=lambda _u, _t: _make_fake_official_worldstate(),
            )
            tab = WorldstateTabWidget(
                initial_lang="zh_CN",
                cache_path=Path(td) / "ws_cache.json",
                auto_fetch=False,
            )
            tab._on_fetch_succeeded(snap)
            status_txt = tab._lbl_status.text()
            self.assertIn("已自动切换至备用源", status_txt)
            self.assertNotIn("⚠", status_txt)
            self.assertIn("#38BDF8", tab._lbl_status.styleSheet())
            tab._on_toggle_mirror_bar(True)
            self.assertTrue(len(tab._lbl_source_health.text()) > 10)
            tab.shutdown()

    def test_official_worldstate_invasion_rewards_and_loctag_localization(self) -> None:
        """Mock raw DE `worldState.php` Invasions (EnergyComponent / ChemComponent / BioComponent /
        CorpusInvasionGeneric / GrineerInvasionGeneric / InfestedInvasionGeneric / Phorid) and
        verify canonical English Wiki names + Simplified Chinese localization without internal leaks.
        """
        from src.worldstate_client import (
            localize_event_desc,
            localize_item_name,
            parse_worldstate_payload,
            synthesize_warframestat_payload_from_official,
        )

        official_raw = {
            "Invasions": [
                {
                    "_id": {"$oid": "inv1"},
                    "Node": "SolNode100",
                    "LocTag": "/Lotus/Language/Menu/CorpusInvasionGeneric",
                    "Faction": "FC_CORPUS",
                    "DefenderFaction": "FC_GRINEER",
                    "Count": 500,
                    "Goal": 1000,
                    "Completed": False,
                    "AttackerReward": {
                        "countedItems": [
                            {"ItemType": "/Lotus/Types/Items/Research/EnergyComponent", "ItemCount": 3}
                        ]
                    },
                    "DefenderReward": {
                        "countedItems": [
                            {"ItemType": "/Lotus/Types/Items/Research/ChemComponent", "ItemCount": 3}
                        ]
                    },
                },
                {
                    "_id": {"$oid": "inv2"},
                    "Node": "SolNode101",
                    "LocTag": "/Lotus/Language/Menu/InfestedInvasionGeneric",
                    "Faction": "FC_INFESTATION",
                    "DefenderFaction": "FC_CORPUS",
                    "Count": 100,
                    "Goal": 1000,
                    "Completed": False,
                    "AttackerReward": {},
                    "DefenderReward": {
                        "countedItems": [
                            {"ItemType": "/Lotus/Types/Items/Research/BioComponent", "ItemCount": 3}
                        ]
                    },
                },
                {
                    "_id": {"$oid": "inv3"},
                    "Node": "SolNode102",
                    "LocTag": "/Lotus/Language/Menu/GrineerInvasionGeneric",
                    "Faction": "FC_GRINEER",
                    "DefenderFaction": "FC_CORPUS",
                    "Count": 0,
                    "Goal": 1000,
                    "Completed": False,
                    "AttackerReward": {
                        "countedItems": [
                            {"ItemType": "/Lotus/Types/Items/MiscItems/InfestedAladCoordinate", "ItemCount": 1}
                        ]
                    },
                    "DefenderReward": {
                        "countedItems": [
                            {"ItemType": "/Lotus/Types/Recipes/Components/OrokinCatalystBlueprint", "ItemCount": 1}
                        ]
                    },
                },
                {
                    "_id": {"$oid": "inv4"},
                    "Node": "SolNode103",
                    "LocTag": "/Lotus/Language/Menu/InfestedInvasionPhorid",
                    "Faction": "FC_INFESTATION",
                    "DefenderFaction": "FC_GRINEER",
                    "Count": 0,
                    "Goal": 1000,
                    "Completed": False,
                    "AttackerReward": {},
                    "DefenderReward": {
                        "countedItems": [
                            {"ItemType": "/Lotus/Types/Recipes/Components/WeaponUtilityUnlockerBlueprint", "ItemCount": 1}
                        ]
                    },
                },
            ]
        }

        payload = synthesize_warframestat_payload_from_official(official_raw, {}, lang="zh_CN")
        snap = parse_worldstate_payload(payload, lang="zh_CN")
        self.assertEqual(len(snap.invasions), 4)

        inv1, inv2, inv3, inv4 = snap.invasions
        # Canonical English names preserved for IconManager Wiki preview (no Energy/Chem/Bio Component)
        self.assertEqual(inv1.attacker_reward, "3x Fieldron")
        self.assertEqual(inv1.defender_reward, "3x Detonite Injector")
        self.assertEqual(inv2.defender_reward, "3x Mutagen Mass")
        self.assertEqual(inv3.attacker_reward, "Mutalist Alad V Nav Coordinate")
        self.assertEqual(inv3.defender_reward, "Orokin Catalyst Blueprint")
        self.assertEqual(inv4.defender_reward, "Exilus Weapon Adapter Blueprint")

        # Simplified Chinese localized display
        self.assertEqual(localize_item_name(inv1.attacker_reward, "zh_CN"), "3x 电磁力场装置")
        self.assertEqual(localize_item_name(inv1.defender_reward, "zh_CN"), "3x 爆燃喷射器")
        self.assertEqual(localize_item_name(inv2.defender_reward, "zh_CN"), "3x 突变原聚合物")
        self.assertEqual(localize_item_name(inv3.attacker_reward, "zh_CN"), "异融 Alad V 导航坐标")
        self.assertEqual(localize_item_name(inv3.defender_reward, "zh_CN"), "奥罗金催化剂蓝图")
        self.assertEqual(localize_item_name(inv4.defender_reward, "zh_CN"), "武器特殊功能槽连接器蓝图")

        # LocTag descriptions localized with no Generic leak
        self.assertEqual(inv1.desc, "Corpus 进攻")
        self.assertEqual(inv2.desc, "Infested 爆发")
        self.assertEqual(inv3.desc, "Grineer 进攻")
        self.assertEqual(inv4.desc, "Infested 爆发（Phorid 刺杀）")
        for iv in snap.invasions:
            self.assertNotIn("Generic", iv.desc)
            self.assertEqual(localize_event_desc(iv.desc, "zh_CN"), iv.desc)
        self.assertEqual(localize_event_desc("Corpus Invasion Generic", "zh_CN"), "Corpus 进攻")
        self.assertEqual(localize_event_desc("Grineer Invasion Generic", "zh_CN"), "Grineer 进攻")
        self.assertEqual(localize_event_desc("Infested Invasion Generic", "zh_CN"), "Infested 爆发")


if __name__ == "__main__":
    unittest.main()
