"""Unit tests for Warframe Live Worldstate client, localization, cache, fallback, and UI Tab."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QCheckBox, QFrame, QLabel, QProgressBar, QPushButton

from src.control_panel import RivenControlPanel
from src.settings_manager import THEME_PRESETS, UserSettings, load_user_settings, save_user_settings
from src.worldstate_client import (
    compute_cycle_progress,
    extract_planet_from_node,
    fetch_worldstate,
    format_countdown,
    is_expired,
    is_high_value_reward,
    load_cached_worldstate,
    localize_boss,
    localize_bounty_job,
    localize_cycle_state,
    localize_event_desc,
    localize_faction,
    localize_item_name,
    localize_mission_type,
    localize_modifier,
    localize_nightwave_desc,
    localize_nightwave_title,
    localize_planet,
    localize_planet_node,
    localize_syndicate,
    localize_tier,
    parse_worldstate_payload,
)
from src.worldstate_tab import (
    SUBVIEW_ORDER,
    CycleStateIconWidget,
    FactionIconWidget,
    WorldstateTabWidget,
    load_worldstate_icon_pixmap,
)


_QAPP_REF: QApplication | None = None


def _ensure_qapp() -> QApplication:
    global _QAPP_REF
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _QAPP_REF = app
    return app


def _sample_worldstate_payload(now_utc: datetime) -> dict:
    iso = lambda delta_min: (now_utc + timedelta(minutes=delta_min)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {
        "timestamp": iso(0),
        "cetusCycle": {"state": "night", "activation": iso(-15), "expiry": iso(35)},
        "vallisCycle": {"state": "warm", "activation": iso(-3), "expiry": iso(4)},
        "cambionCycle": {"state": "fass", "activation": iso(-60), "expiry": iso(40)},
        "duviriCycle": {
            "state": "joy",
            "activation": iso(-30),
            "expiry": iso(90),
            "choices": [
                {"category": "normal", "choices": ["Excalibur", "Volt"]},
                {"category": "hard", "choices": ["Torid", "Burston", "Latron"]},
            ],
        },
        "zarimanCycle": {"state": "grineer", "activation": iso(-40), "expiry": iso(110)},
        "earthCycle": {"state": "day", "activation": iso(-90), "expiry": iso(150)},
        "voidTrader": {
            "character": "Baro Ki'Teer",
            "location": "Larunda Relay (Mercury)",
            "active": True,
            "activation": iso(-60),
            "expiry": iso(2400),
            "inventory": [
                {"item": "Primed Continuity", "ducats": 350, "credits": 100000},
                {"item": "Prisma Skana", "ducats": 510, "credits": 175000},
            ],
        },
        "sortie": {
            "boss": "Lech Kril",
            "faction": "Grineer",
            "expiry": iso(480),
            "variants": [
                {"missionType": "Capture", "node": "Cassini (Saturn)", "modifier": "Energy Reduction"},
                {"missionType": "Survival", "node": "Ophelia (Uranus)", "modifier": "Eximus Stronghold"},
                {"missionType": "Assassination", "node": "Exta (Ceres)", "modifier": "Augmented Enemy Armor"},
            ],
        },
        "archonHunt": {
            "boss": "Archon Amar",
            "expiry": iso(3000),
            "missions": [
                {"type": "Mobile Defense", "node": "Ara (Mars)"},
                {"type": "Excavation", "node": "Augustus (Mars)"},
                {"type": "Assassination", "node": "War (Mars)"},
            ],
        },
        "archimedeas": [
            {
                "type": "C T_ L A B",
                "typeKey": "C T_ L A B",
                "expiry": iso(4000),
                "missions": [
                    {
                        "missionType": "Defense",
                        "deviation": {"key": "HostileSecurity", "name": "Eroding Senses", "description": "Auricle takes damage"},
                        "risks": [
                            {"key": "ShieldedFoes", "name": "Bolstered Belligerents", "description": "Overguard", "isHard": False},
                            {"key": "Deflectors", "name": "Fortified Foes", "description": "Guardian Eximus", "isHard": True},
                        ],
                    }
                ],
                "personalModifiers": [
                    {"key": "DecayingFlesh", "name": "Permanent Injury", "description": "Max health reduced"},
                    {"key": "ChannelDrain", "name": "Channeled Greed", "description": "Shields drained"},
                ],
            },
            {
                "type": "C T_ H E X",
                "typeKey": "C T_ H E X",
                "expiry": iso(4000),
                "missions": [
                    {
                        "missionType": "Assassination",
                        "deviation": {"key": "TankSuperToxic", "name": "Toxic Tank", "description": "Toxin aura"},
                        "risks": [{"key": "Quicksand", "name": "Entanglement", "description": "Slow", "isHard": True}],
                    }
                ],
                "personalModifiers": [
                    {"key": "AntiGuard", "name": "Dropped Guard", "description": "Overguard reduced 75%"},
                ],
            },
        ],
        "fissures": [
            {
                "node": "Hepit (Void)",
                "missionType": "Capture",
                "enemy": "Orokin",
                "tier": "Lith",
                "tierNum": 1,
                "isHard": False,
                "isStorm": False,
                "expired": False,
                "expiry": iso(45),
            },
            {
                "node": "Apollo (Lua)",
                "missionType": "Disruption",
                "enemy": "Corpus",
                "tier": "Axi",
                "tierNum": 4,
                "isHard": True,
                "isStorm": False,
                "expired": False,
                "expiry": iso(55),
            },
            {
                "node": "Flexa (Veil)",
                "missionType": "Skirmish",
                "enemy": "Grineer",
                "tier": "Axi",
                "tierNum": 4,
                "isHard": False,
                "isStorm": True,
                "expired": False,
                "expiry": iso(75),
            },
            {
                "node": "StaleNode (Earth)",
                "missionType": "Extermination",
                "enemy": "Grineer",
                "tier": "Lith",
                "tierNum": 1,
                "isHard": False,
                "isStorm": False,
                "expired": False,
                "expiry": iso(-2),  # expired by wall-clock even if flag wasn't set
            },
            {
                "node": "Expired (Earth)",
                "missionType": "Capture",
                "enemy": "Grineer",
                "tier": "Lith",
                "tierNum": 1,
                "expired": True,
                "expiry": iso(-5),
            },
        ],
        "invasions": [
            {
                "node": "Adaro (Sedna)",
                "desc": "Grineer Offensive",
                "completed": False,
                "completion": 62.5,
                "vsInfested": False,
                "attacker": {"faction": "Grineer", "reward": {"asString": "Orokin Catalyst Blueprint"}},
                "defender": {"faction": "Corpus", "reward": {"asString": "Orokin Reactor Blueprint"}},
            },
            {
                "node": "Done (Mars)",
                "desc": "Done",
                "completed": True,
                "completion": 100.0,
            },
        ],
        "alerts": [
            {
                "expired": False,
                "expiry": iso(120),
                "mission": {
                    "description": "Gift of the Lotus",
                    "node": "E Prime (Earth)",
                    "type": "Defense",
                    "faction": "Grineer",
                    "reward": {"asString": "Forma Blueprint"},
                },
            }
        ],
        "syndicateMissions": [
            {
                "syndicate": "Ostrons",
                "expiry": iso(95),
                "jobs": [
                    {"type": "Find the Hidden Artifact", "enemyLevels": [5, 15]},
                    {"type": "Capture the Grineer Agent", "enemyLevels": [100, 100]},
                ],
            },
            {
                "syndicate": "Steel Meridian",
                "expiry": iso(95),
                "nodes": ["A", "B", "C"],
            },
        ],
        "_oracleBounties": {
            "expiry": int((now_utc + timedelta(minutes=95)).timestamp() * 1000),
            "bounties": {
                "ZarimanSyndicate": [
                    {"node": "SolNode232", "challenge": "/Lotus/Types/Challenges/Zariman/ZarimanKillCorpusEasyChallenge"},
                    {"node": "SolNode231", "challenge": "/Lotus/Types/Challenges/Zariman/ZarimanExterminateFastCompleteChallenge"},
                ],
                "EntratiLabSyndicate": [
                    {"node": "SolNode718", "challenge": "/Lotus/Types/Challenges/EntratiLab/EntratiLabDestroyDecorationChallenge"},
                ],
                "HexSyndicate": [
                    {"node": "SolNode850", "challenge": "/Lotus/Types/Challenges/Vania/VaniaSafeCracker", "ally": "/Lotus/Types/Gameplay/1999Wf/ProtoframeAllies/ArthurAllyAgent"},
                    {"node": "SolNode852", "challenge": "/Lotus/Types/Challenges/Vania/VaniaInfestedCrossfire", "ally": "/Lotus/Types/Gameplay/1999Wf/ProtoframeAllies/LettieAllyAgent"},
                ],
            },
        },
        "nightwave": {
            "season": 9,
            "tag": "Nora's Mix Vol. 9",
            "expiry": iso(10000),
            "activeChallenges": [
                {"title": "Daily Task", "desc": "Kill 150 enemies", "reputation": 1000, "isDaily": True, "isElite": False, "expiry": iso(600)},
                {"title": "Elite Task", "desc": "Complete 3 Sorties", "reputation": 7000, "isDaily": False, "isElite": True, "expiry": iso(3600)},
                {"title": "Weekly Task", "desc": "Open 10 Relics", "reputation": 4500, "isDaily": False, "isElite": False, "expiry": iso(3600)},
            ],
        },
        "events": [
            {
                "expired": False,
                "description": "Thermia Fractures",
                "tooltip": "Seal fractures in Orb Vallis",
                "node": "Orb Vallis (Venus)",
                "rewards": [{"asString": "Opticor Vandal"}],
                "expiry": iso(2000),
            }
        ],
        "dailyDeals": [
            {
                "item": "Kestrel",
                "originalPrice": 150,
                "salePrice": 75,
                "discount": 50,
                "total": 200,
                "sold": 120,
                "expiry": iso(500),
            }
        ],
        "steelPath": {
            "currentReward": {"name": "Umbra Forma Blueprint", "cost": 150},
            "expiry": iso(5000),
        },
        "news": [
            {
                "message": "Devstream 190 Coming Soon!",
                "translations": {"zh": "开发者直播 190 即将到来！", "en": "Devstream 190 Coming Soon!"},
                "link": "https://www.warframe.com/news/devstream-190",
                "date": iso(-30),
                "priority": True,
            }
        ],
    }


class TestWorldstateClient(unittest.TestCase):
    def test_localization_and_item_helpers(self) -> None:
        self.assertEqual(localize_tier("Axi", "zh_CN"), "后纪")
        self.assertEqual(localize_tier("Axi", "en_US"), "Axi")
        self.assertEqual(localize_mission_type("Capture", "zh_CN"), "捕获")
        self.assertEqual(extract_planet_from_node("Hepit (Void)"), "Void")
        self.assertEqual(localize_planet("Void", "zh_CN"), "虚空")
        self.assertEqual(localize_planet_node("Hepit (Void)", "zh_CN"), "Hepit (虚空)")
        self.assertEqual(localize_cycle_state("night", "zh_CN"), "夜晚")
        self.assertEqual(localize_modifier("Energy Reduction", "zh_CN"), "能量上限降低")
        self.assertEqual(localize_syndicate("Ostrons", "zh_CN"), "希图斯 · 欧斯特朗")
        self.assertTrue(is_high_value_reward("Orokin Catalyst Blueprint"))
        self.assertFalse(is_high_value_reward("3x Fieldron"))

        # High-frequency item, weapon DB, relay, boss, faction, bounty & Nightwave localization
        self.assertEqual(localize_item_name("Orokin Catalyst Blueprint", "zh_CN"), "奥罗金催化剂蓝图")
        self.assertNotIn("银土豆", localize_item_name("Orokin Catalyst Blueprint", "zh_CN"))
        self.assertEqual(localize_item_name("Primed Continuity", "zh_CN"), "持久力 Prime")
        self.assertEqual(localize_item_name("3x Fieldron", "zh_CN"), "3x 电磁力场装置")
        self.assertEqual(localize_item_name("Torid", "zh_CN"), "托里德")
        self.assertEqual(localize_item_name("Kestrel", "zh_CN"), "红隼")
        self.assertEqual(localize_planet_node("Larunda Relay (Mercury)", "zh_CN"), "拉伦达中继站 (水星)")
        self.assertEqual(localize_boss("Archon Boreal", "zh_CN"), "执刑官 · 玻瑞尔")
        self.assertEqual(localize_boss("Lephantis", "zh_CN"), "勒菲斯")
        self.assertEqual(localize_faction("Crossfire", "zh_CN"), "多方交战")
        self.assertEqual(localize_faction("The Murmur", "zh_CN"), "低语者")
        self.assertEqual(localize_event_desc("Gift From The Lotus", "zh_CN"), "Lotus 的馈赠")
        self.assertEqual(localize_event_desc("Grineer Offensive", "zh_CN"), "Grineer 攻势")
        self.assertEqual(localize_bounty_job("Capture the Grineer Commander", "zh_CN"), "捕获 Grineer 指挥官")
        self.assertEqual(localize_syndicate("Perrin Sequence", "zh_CN"), "佩兰数列")
        self.assertEqual(localize_modifier("Weapon Restriction: Pistol Only", "zh_CN"), "武器限定：仅限手枪")
        self.assertEqual(localize_nightwave_title("Mission Complete XVI", "zh_CN"), "任务完成 XVI")
        self.assertEqual(localize_nightwave_desc("Complete any 15 missions", "zh_CN"), "完成任意 15 项任务")
        self.assertEqual(localize_nightwave_desc("Kill 30 Eximus", "zh_CN"), "击杀 30 名卓越者")
        self.assertEqual(localize_item_name("Orokin Catalyst Blueprint", "en_US"), "Orokin Catalyst Blueprint")
        self.assertEqual(localize_item_name("Primed Continuity", "ja_JP"), "Primed Continuity")

    def test_countdown_expiry_and_cycle_progress(self) -> None:
        now = datetime(2026, 11, 29, 12, 0, 0, tzinfo=timezone.utc)
        self.assertTrue(is_expired(now - timedelta(seconds=1), now=now))
        self.assertFalse(is_expired(now + timedelta(seconds=10), now=now))
        self.assertEqual(format_countdown(now - timedelta(seconds=5), now=now, lang="zh_CN"), "已结束")
        self.assertEqual(format_countdown(now - timedelta(seconds=5), now=now, lang="en_US"), "Expired")
        self.assertEqual(format_countdown(now + timedelta(minutes=12, seconds=5), now=now, lang="zh_CN"), "12分 05秒")

        snap = parse_worldstate_payload(_sample_worldstate_payload(now), lang="zh_CN", now=now)
        cetus = next(c for c in snap.cycles if c.key == "cetus")
        # 15m elapsed out of 50m total = 0.30; 10m later = 0.50 (fills over time!)
        p0 = compute_cycle_progress(cetus, now=now)
        p1 = compute_cycle_progress(cetus, now=now + timedelta(minutes=10))
        self.assertAlmostEqual(p0, 0.30, places=2)
        self.assertAlmostEqual(p1, 0.50, places=2)
        self.assertGreater(p1, p0)

    def test_parse_cache_staleness_and_mirror_fallback(self) -> None:
        now = datetime.now(tz=timezone.utc)
        raw = _sample_worldstate_payload(now)
        snap = parse_worldstate_payload(raw, lang="zh_CN")

        self.assertEqual(len(snap.cycles), 6)
        duviri = next(c for c in snap.cycles if c.key == "duviri")
        self.assertIn("托里德", duviri.extra_note)
        self.assertEqual([c.reputation for c in snap.nightwave.challenges], [7000, 4500, 1000])

        # Stale cache detection (>15 min)
        old_snap = parse_worldstate_payload(raw, lang="zh_CN", from_cache=True, fetched_at_utc=now - timedelta(minutes=25))
        self.assertTrue(old_snap.is_cache_stale(now))
        self.assertFalse(snap.is_cache_stale(now))

        # Mirror fallback when primary URL fails
        calls = []

        def _fallback_fetcher(url: str, _to: int) -> dict:
            calls.append(url)
            if "warframestat.us" in url:
                raise TimeoutError("primary timed out")
            return raw

        with tempfile.TemporaryDirectory() as td:
            cpath = Path(td) / "ws_cache.json"
            mirror_snap = fetch_worldstate(
                lang="zh_CN",
                cache_path=cpath,
                mirror_url="https://mirror.example.com/pc",
                fetcher=_fallback_fetcher,
            )
            self.assertEqual(len(calls), 1)
            self.assertIn("mirror.example.com", calls[0])
            self.assertEqual(mirror_snap.source_label, "Mirror")
            self.assertTrue(cpath.is_file())
            cached = load_cached_worldstate(lang="en_US", cache_path=cpath)
            self.assertIsNotNone(cached)
            self.assertTrue(cached.from_cache)
            self.assertEqual(cached.news[0].message, "Devstream 190 Coming Soon!")

    def test_settings_persistence_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            sp = Path(td) / "user_settings.json"
            s = UserSettings(
                worldstate_mirror_url="https://ess.example.org/pc",
                worldstate_fissure_filters={
                    "mode": "sp",
                    "tier": "Axi",
                    "fast_only": True,
                    "planets": ["Void", "Lua"],
                    "missions": ["Capture", "Disruption"],
                },
            )
            save_user_settings(s, sp)
            loaded = load_user_settings(sp)
            self.assertEqual(loaded.worldstate_mirror_url, "https://ess.example.org/pc")
            self.assertEqual(loaded.worldstate_fissure_filters["mode"], "sp")
            self.assertEqual(loaded.worldstate_fissure_filters["planets"], ["Void", "Lua"])
            self.assertEqual(loaded.worldstate_fissure_filters["missions"], ["Capture", "Disruption"])


class TestWorldstateTabUI(unittest.TestCase):
    def test_cycle_icons_progress_fine_filters_search_and_zero_leak(self) -> None:
        _ensure_qapp()
        now = datetime.now(tz=timezone.utc)
        snap = parse_worldstate_payload(_sample_worldstate_payload(now), lang="zh_CN", now=now)

        tab = WorldstateTabWidget(initial_lang="zh_CN", auto_fetch=False)
        tab.set_snapshot(snap)

        # 1. All 13 bundled icon PNGs load cleanly + Overview renders 6 cycle icons & filling bars
        for stem in (
            "fass", "vome", "vallis_warm", "vallis_cold",
            "orokin", "corpus", "grineer", "infested", "murmur", "sentient",
            "shard_crimson", "shard_amber", "shard_azure",
        ):
            pm = load_worldstate_icon_pixmap(stem, 24)
            self.assertFalse(pm.isNull(), f"Missing bundled Worldstate icon: {stem}.png")

        # Verify Classic 6 Relay Syndicates removed; Zariman, Cavia & 1999 included with mission types
        syn_names = [s.syndicate for s in snap.syndicates]
        self.assertNotIn("Steel Meridian", syn_names)
        self.assertEqual(syn_names, ["Ostrons", "The Holdfasts", "Cavia", "The Hex"])
        ostrons = snap.syndicates[0]
        self.assertEqual([j.difficulty for j in ostrons.jobs], ["normal", "sp"])
        zariman = snap.syndicates[1]
        self.assertEqual(zariman.jobs[0].mission_type, "Void Cascade")
        hex_hub = snap.syndicates[3]
        self.assertEqual(hex_hub.jobs[0].mission_type, "Legacyte Harvest")
        self.assertEqual(snap.archon_hunt.shard_key, "crimson")

        # Verify Archon Shard icon & Weekly Archimedeas (深层科研 + 时光科研) render in Sortie view
        self.assertEqual(len(snap.archimedeas), 2)
        self.assertEqual(snap.archimedeas[0].kind, "CT_LAB")
        self.assertEqual(snap.archimedeas[0].missions[0].mission_type, "Mirror Defense")
        self.assertEqual(snap.archimedeas[0].missions[0].deviation.name, "侵蚀感官")
        self.assertEqual(snap.archimedeas[1].kind, "CT_HEX")
        self.assertEqual(snap.archimedeas[1].missions[0].deviation.name, "剧毒坦克")

        tab.set_subview("sortie")
        tab.toggle_all_sections()
        shard_icons = [w for w in tab.findChildren(QLabel) if w.objectName() == "ArchonShardIcon"]
        self.assertEqual(len(shard_icons), 1)
        self.assertEqual(len(tab.findChildren(FactionIconWidget)), 0)
        self.assertFalse(any("执刑官源力石" in l.text() for l in tab.findChildren(QLabel)))
        self.assertTrue(any("侵蚀感官" in l.text() for l in tab.findChildren(QLabel)))
        self.assertTrue(any("剧毒坦克" in l.text() for l in tab.findChildren(QLabel)))

        # Verify framed individual bounty boxes + official challenge text & rewards in Nightwave & Bounties view
        tab.set_subview("nightwave")
        tab.toggle_all_sections()
        bounty_boxes = [f for f in tab.findChildren(QFrame) if f.objectName() == "WsBountyBox"]
        self.assertEqual(len(bounty_boxes), 7)  # 2 Ostrons + 2 Zariman + 1 Cavia + 2 Hex
        self.assertEqual(zariman.jobs[0].standing_reward, "1/2 虚空翎羽")
        self.assertIn("6 分钟", zariman.jobs[1].challenge_hint)
        self.assertIn("Arthur", hex_hub.jobs[0].ally)

        # Verify Steel Path fissure card is NOT highlighted
        tab.set_subview("fissures")
        sp_highlighted = [f for f in tab._fissure_list_container.findChildren(QFrame) if f.objectName() == "WsCardHighlight"]
        self.assertEqual(len(sp_highlighted), 0)

        tab.set_subview("overview")
        tab.toggle_section("ov_cycles")

        icons = tab.findChildren(CycleStateIconWidget)
        bars = tab.findChildren(QProgressBar)
        self.assertEqual(len(icons), 6)
        self.assertGreaterEqual(len(bars), 6)
        for ic in icons:
            ic.grab()

        # Verify Crossfire crossed-swords & all faction icon widgets render cleanly
        for fac in ("Grineer", "Corpus", "Infested", "Orokin", "The Murmur", "Sentient", "Crossfire"):
            fw = FactionIconWidget(fac, lang="zh_CN", size_px=20)
            fw.grab()

        # Verify collapse/expand hides & restores cycle cards cleanly
        tab.toggle_section("ov_cycles")
        self.assertTrue(tab.is_section_collapsed("ov_cycles"))
        self.assertEqual(len(tab.findChildren(CycleStateIconWidget)), 0)
        tab.toggle_section("ov_cycles")
        self.assertFalse(tab.is_section_collapsed("ov_cycles"))
        self.assertEqual(len(tab.findChildren(CycleStateIconWidget)), 6)

        # 2. All 6 subviews render cleanly & fast-run option is removed
        for sv in SUBVIEW_ORDER:
            tab.set_subview(sv)
            self.assertEqual(tab.current_subview, sv)
            for cb in tab.findChildren(QCheckBox):
                self.assertNotIn("速刷", cb.text())

        # 3. Fine-grained fissure filters (auto-hides expired StaleNode, supports mission type multi-select + keyword search)
        tab.set_subview("fissures")
        live = [f for f in snap.fissures if not is_expired(f.expiry_utc, now=now)]
        self.assertEqual(len(live), 3)  # StaleNode auto-filtered!
        self.assertEqual(len(tab._filter_fissures(live)), 3)

        # Planet multi-select removed; mission type multi-select works cleanly
        tab._toggle_fissure_mission("Disruption", True)
        self.assertEqual(len(tab._filter_fissures(live)), 1)
        self.assertEqual(tab._filter_fissures(live)[0].node, "Apollo (Lua)")

        # Reset clears everything back to 3 matches
        tab._reset_fissure_filters()
        self.assertEqual(len(tab._filter_fissures(live)), 3)

        # Live Chinese keyword search works
        tab._on_fissure_search_edited("捕获")
        self.assertEqual(len(tab._filter_fissures(live)), 1)
        self.assertEqual(tab._filter_fissures(live)[0].mission_type, "Capture")
        tab._on_fissure_search_edited("")

        # 4. Baro search + News Open button
        opened_urls = []
        tab.open_url_requested.connect(opened_urls.append)
        tab.set_subview("baro_news")
        tab.toggle_all_sections()
        tab._on_baro_search_edited("持久力")
        baro_labels = [lbl.text() for lbl in tab._baro_items_container.findChildren(QLabel)]
        self.assertTrue(any("持久力 Prime" in t for t in baro_labels))
        self.assertFalse(any("棱晶 空刃" in t for t in baro_labels))

        open_btns = [b for b in tab.findChildren(QPushButton) if "打开" in b.text()]
        self.assertEqual(len(open_btns), 1)
        open_btns[0].click()
        self.assertEqual(opened_urls, ["https://www.warframe.com/news/devstream-190"])

        # 5. Stale cache status warning
        stale_snap = parse_worldstate_payload(
            _sample_worldstate_payload(now),
            lang="zh_CN",
            from_cache=True,
            fetched_at_utc=now - timedelta(minutes=22),
        )
        tab.set_snapshot(stale_snap)
        self.assertIn("可能已过期", tab._lbl_status.text())

        # 6. Live language switch WITHOUT manual re-parse must auto-relocalize snapshot with ZERO CJK leak in ja_JP
        tab.set_theme_colors(list(THEME_PRESETS.values())[-1])
        tab.set_language("ja_JP")
        for sv in SUBVIEW_ORDER:
            tab.set_subview(sv)
            for lbl in tab.findChildren(QLabel):
                txt = lbl.text()
                self.assertFalse(
                    any("\u4e00" <= ch <= "\u9fff" for ch in txt),
                    f"Unexpected CJK leaked in ja_JP Worldstate label ({sv}): {txt!r}",
                )
            for btn in tab.findChildren(QPushButton):
                txt = btn.text()
                self.assertFalse(
                    any("\u4e00" <= ch <= "\u9fff" for ch in txt),
                    f"Unexpected CJK leaked in ja_JP Worldstate button ({sv}): {txt!r}",
                )
            for cb in tab.findChildren(QCheckBox):
                txt = cb.text()
                self.assertFalse(
                    any("\u4e00" <= ch <= "\u9fff" for ch in txt),
                    f"Unexpected CJK leaked in ja_JP Worldstate checkbox ({sv}): {txt!r}",
                )
        tab.shutdown()

        # 7. RivenControlPanel integration + preference propagation
        emitted_prefs = []
        panel = RivenControlPanel(UserSettings(), initial_ui_lang="zh_CN")
        panel._worldstate_tab._auto_fetch = False
        panel.worldstate_prefs_changed.connect(lambda u, f: emitted_prefs.append((u, f)))
        panel._worldstate_tab._toggle_fissure_mission("Capture", True)
        self.assertEqual(len(emitted_prefs), 1)
        self.assertEqual(emitted_prefs[0][1]["missions"], ["Capture"])

        panel._main_tabs.setCurrentIndex(1)
        self.assertTrue(panel._worldstate_tab.is_tab_active)
        self.assertTrue(panel._worldstate_tab._countdown_timer.isActive())
        panel._main_tabs.setCurrentIndex(0)
        self.assertFalse(panel._worldstate_tab.is_tab_active)
        self.assertFalse(panel._worldstate_tab._countdown_timer.isActive())
        panel.close()

    def test_toggle_all_sections_persistence_and_alert_evaluator(self) -> None:
        from src.worldstate_client import WorldstateAlertEvaluator
        from src.worldstate_tab import WorldstateAlertDialog, WorldstateTabWidget

        _ensure_qapp()
        now = datetime.now(tz=timezone.utc)
        iso = lambda dt: dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        # Build payload where Cetus is 3m before night, potato invasion exists, forma alert exists, Baro is active
        payload = _sample_worldstate_payload(now)
        payload["cetusCycle"] = {
            "state": "day",
            "isDay": True,
            "activation": iso(now - timedelta(minutes=97)),
            "expiry": iso(now + timedelta(minutes=3)),
        }
        payload["voidTrader"]["active"] = True
        payload["voidTrader"]["activation"] = iso(now - timedelta(hours=1))
        payload["voidTrader"]["expiry"] = iso(now + timedelta(hours=40))
        snap = parse_worldstate_payload(payload, lang="zh_CN")

        # 1. Default-all-collapsed + One-click Expand All / Collapse All + persistence signal
        state_events = []
        tab = WorldstateTabWidget(
            initial_lang="zh_CN",
            auto_fetch=False,
            initial_collapsed_sections=[],
        )
        tab.state_changed.connect(lambda cols, al: state_events.append((cols, al)))
        tab.set_snapshot(snap)
        self.assertTrue(tab.is_section_collapsed("ov_cycles"))
        self.assertTrue(tab.is_section_collapsed("ov_baro"))
        self.assertTrue(tab.is_section_collapsed("ov_summary"))
        self.assertIn("全部展开", tab._btn_toggle_all.text())

        # Click Expand All -> every visible overview section expands & button flips to Collapse All
        tab.toggle_all_sections()
        self.assertIn("全部收起", tab._btn_toggle_all.text())
        self.assertFalse(tab.is_section_collapsed("ov_cycles"))
        self.assertFalse(tab.is_section_collapsed("ov_baro"))
        self.assertFalse(tab.is_section_collapsed("ov_summary"))
        self.assertEqual(len(state_events), 1)
        self.assertIn("expanded:ov_cycles", state_events[-1][0])

        # Click Collapse All -> every visible overview section collapses cleanly
        tab.toggle_all_sections()
        self.assertIn("全部展开", tab._btn_toggle_all.text())
        self.assertTrue(tab.is_section_collapsed("ov_cycles"))
        self.assertTrue(tab.is_section_collapsed("ov_baro"))

        # Nested symmetry test on Nightwave & Bounties sub-view (default collapsed -> Expand All -> Collapse All)
        tab.set_subview("nightwave")
        self.assertTrue(tab.is_section_collapsed("sec_syndicates"))
        self.assertIn("全部展开", tab._btn_toggle_all.text())
        tab.toggle_all_sections()
        self.assertFalse(tab.is_section_collapsed("sec_syndicates"))
        for syn in snap.syndicates:
            self.assertFalse(tab.is_section_collapsed(f"bounty_hub_{syn.syndicate}"))
        tab.toggle_all_sections()
        self.assertTrue(tab.is_section_collapsed("sec_syndicates"))
        self.assertIn("全部展开", tab._btn_toggle_all.text())

        # Non-Chinese UI (ja_JP) must have zero Simplified Chinese leak in toolbar & alert dialog
        tab.set_language("ja_JP")
        self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in tab._btn_toggle_all.text()))
        self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in tab._btn_alerts_cfg.text()))
        dlg_ja = WorldstateAlertDialog({"enabled": False}, lang="ja_JP")
        self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in dlg_ja.windowTitle()))
        self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in dlg_ja._chk_master.text()))
        dlg_ja.close()

        # Alert dialog returns updated user-selected prefs
        dlg_zh = WorldstateAlertDialog(
            {"enabled": False, "cetus_night": True, "potato_invasion": True, "forma_alert": True, "baro_arrived": True},
            lang="zh_CN",
        )
        dlg_zh._chk_master.setChecked(True)
        dlg_zh._event_chks["baro_arrived"].setChecked(False)
        res_prefs = dlg_zh.result_prefs()
        self.assertTrue(res_prefs["enabled"])
        self.assertTrue(res_prefs["cetus_night"])
        self.assertFalse(res_prefs["baro_arrived"])
        dlg_zh.close()
        tab.shutdown()

        # 2. WorldstateAlertEvaluator: disabled -> [], enabled -> fires selected events once (deduped)
        ev_eng = WorldstateAlertEvaluator()
        self.assertEqual(ev_eng.evaluate(snap, {"enabled": False}, lang="zh_CN", now=now), [])

        prefs_all = {
            "enabled": True,
            "cetus_night": True,
            "potato_invasion": True,
            "forma_alert": True,
            "baro_arrived": True,
        }
        first_alerts = ev_eng.evaluate(snap, prefs_all, lang="zh_CN", now=now)
        prefixes = {a.dedup_key.split(":", 1)[0] for a in first_alerts}
        self.assertIn("cetus_pre_night", prefixes)
        self.assertIn("inv", prefixes)
        self.assertIn("alert", prefixes)
        self.assertIn("baro", prefixes)
        # Re-evaluating same snapshot must emit 0 duplicates
        self.assertEqual(ev_eng.evaluate(snap, prefs_all, lang="zh_CN", now=now), [])

        # Selective preference filtering (only cetus_night enabled)
        ev_eng2 = WorldstateAlertEvaluator()
        only_cetus = ev_eng2.evaluate(
            snap,
            {"enabled": True, "cetus_night": True, "potato_invasion": False, "forma_alert": False, "baro_arrived": False},
            lang="en_US",
            now=now,
        )
        self.assertEqual([a.dedup_key.split(":", 1)[0] for a in only_cetus], ["cetus_pre_night"])
        self.assertIn("Cetus", only_cetus[0].title)

    def test_archimedea_dedup_invasion_zh_bounty_badges_and_persistent_single_alert(self) -> None:
        from src.worldstate_client import WorldstateAlertEvaluator
        from src.worldstate_tab import WorldstateTabWidget

        _ensure_qapp()
        now = datetime.now(tz=timezone.utc)
        iso = lambda dt: dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        payload = _sample_worldstate_payload(now)

        # 1. Inject duplicate CT_LAB and CT_HEX (current + upcoming next week) -> must deduplicate to 2 total
        dup_lab = dict(payload["archimedeas"][0])
        dup_lab["activation"] = iso(now + timedelta(days=2))
        dup_lab["expiry"] = iso(now + timedelta(days=9))
        dup_hex = dict(payload["archimedeas"][1])
        dup_hex["activation"] = iso(now + timedelta(days=2))
        dup_hex["expiry"] = iso(now + timedelta(days=9))
        payload["archimedeas"].extend([dup_lab, dup_hex])

        snap = parse_worldstate_payload(payload, lang="zh_CN")
        self.assertEqual(len(snap.archimedeas), 2)
        self.assertEqual([a.kind for a in snap.archimedeas], ["CT_LAB", "CT_HEX"])

        # 2. Invasion & Alert item Chinese translations (zero untranslated Wraith/Vandal/Forma parts)
        self.assertEqual(localize_item_name("Latron Wraith Barrel", "zh_CN"), "拉特昂 亡魂 枪管")
        self.assertEqual(localize_item_name("Snipetron Vandal Stock", "zh_CN"), "狙击特昂 破坏者 枪托")
        self.assertEqual(localize_item_name("Karak Wraith Blueprint", "zh_CN"), "卡拉克 亡魂 蓝图")
        self.assertEqual(localize_item_name("Forma + 10,000 Credits", "zh_CN"), "福马 + 10,000 星币")
        self.assertEqual(localize_item_name("Sheev Heatsink", "zh_CN"), "希芙 散热器")

        # 3. Zariman (The Holdfasts), Cavia & 1999 (The Hex) bounties omit Normal/SP difficulty tags
        for hub_name in ("The Holdfasts", "Cavia", "The Hex"):
            syn = next((s for s in snap.syndicates if s.syndicate == hub_name), None)
            self.assertIsNotNone(syn, f"Missing hub {hub_name}")
            self.assertTrue(all(j.difficulty == "" for j in syn.jobs))

        # 4. Persistent alert deduplication across restarts + single coalesced tray toast
        payload["voidTrader"]["active"] = True
        payload["voidTrader"]["activation"] = iso(now - timedelta(hours=1))
        payload["voidTrader"]["expiry"] = iso(now + timedelta(hours=30))
        snap_alert = parse_worldstate_payload(payload, lang="zh_CN")

        with tempfile.TemporaryDirectory() as td:
            st_path = Path(td) / "notified.json"
            prefs = {
                "enabled": True,
                "cetus_night": True,
                "potato_invasion": True,
                "forma_alert": True,
                "baro_arrived": True,
            }
            ev1 = WorldstateAlertEvaluator(state_path=st_path)
            first = ev1.evaluate(snap_alert, prefs, lang="zh_CN", now=now)
            self.assertGreaterEqual(len(first), 2)
            self.assertTrue(st_path.is_file())

            # Fresh evaluator loading persisted file (simulates app restart) -> 0 duplicate alerts!
            ev2 = WorldstateAlertEvaluator(state_path=st_path)
            self.assertEqual(ev2.evaluate(snap_alert, prefs, lang="zh_CN", now=now), [])

        # Tab coalesces multiple simultaneous new alerts into ONE single popup, and never repeats
        popups = []
        tab = WorldstateTabWidget(
            initial_lang="zh_CN",
            auto_fetch=False,
            initial_alerts={
                "enabled": True,
                "cetus_night": True,
                "potato_invasion": True,
                "forma_alert": True,
                "baro_arrived": True,
            },
        )
        tab.tray_alert_requested.connect(lambda t, b: popups.append((t, b)))
        tab._evaluate_and_emit_alerts(snap_alert)
        self.assertEqual(len(popups), 1)
        tab._evaluate_and_emit_alerts(snap_alert)
        self.assertEqual(len(popups), 1)
        tab.shutdown()

    def test_daily_weekly_circuit_descendia_calendar_and_renaming(self) -> None:
        _ensure_qapp()
        now = datetime.now(tz=timezone.utc)
        iso = lambda dt: dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        payload = _sample_worldstate_payload(now)
        payload["duviriCycle"] = {
            "state": "joy",
            "activation": iso(now - timedelta(minutes=30)),
            "expiry": iso(now + timedelta(minutes=90)),
            "choices": [
                {"categoryKey": "EXC_NORMAL", "choices": ["Excalibur", "Trinity", "Ember"]},
                {"categoryKey": "EXC_HARD", "choices": ["Torid", "DualToxocyst", "DualIchor", "Miter", "Atomos"]},
            ],
        }
        payload["descendia"] = {
            "activation": iso(now - timedelta(days=1)),
            "expiry": iso(now + timedelta(days=6)),
            "challenges": [
                {"index": i, "typeKey": "DT_EXTERMINATE" if i < 21 else "DT_PROTOFRAME", "challenge": f"Floor {i} Challenge"}
                for i in range(1, 22)
            ],
        }
        payload["_wikiExtras"] = {
            "descendia_rewards": {
                "7": ["Forma Blueprint", "Archon Shard"],
                "14": ["Exilus Weapon Adapter", "Omni Forma Blueprint"],
                "21": ["Endo", "Riven Mod"],
            },
            "coda": [
                {"weapon": "Coda Catabolyst", "element": "Heat", "pct": 60.0},
                {"weapon": "Dual Coda Torxica", "element": "Toxin", "pct": 52.0},
            ],
            "tenet": [
                {"weapon": "Tenet Ferrox", "element": "Magnetic", "pct": 58.0},
                {"weapon": "Tenet Livia", "element": "Cold", "pct": 34.0},
            ],
        }
        payload["calendar"] = {
            "season": "Spring",
            "yearIteration": 12,
            "expiry": iso(now + timedelta(days=5)),
            "days": [
                {
                    "date": "1999-01-01T00:00:00.000Z",
                    "events": [
                        {"type": "Big Prize!", "reward": "Orokin Catalyst Blueprint"},
                        {"type": "Big Prize!", "reward": "6,000 Endo"},
                    ],
                },
                {
                    "date": "1999-01-02T00:00:00.000Z",
                    "events": [
                        {"type": "Big Prize!", "reward": "3 Day Affinity Booster"},
                        {"type": "Big Prize!", "reward": "Emerald Archon Shard"},
                    ],
                },
                {
                    "date": "1999-01-03T00:00:00.000Z",
                    "events": [
                        {"type": "Big Prize!", "reward": "Arcane Enhancements: Double Pack"},
                        {"type": "Big Prize!", "reward": "Arcane Enhancements"},
                    ],
                },
                {
                    "date": "1999-01-05T00:00:00.000Z",
                    "events": [
                        {"type": "Big Prize!", "reward": "Weapon Primary Arcane Unlocker"},
                        {"type": "Big Prize!", "reward": "Forma Blueprint"},
                    ],
                },
                {
                    "date": "1999-01-04T00:00:00.000Z",
                    "events": [
                        {"type": "To Do", "challenge": {"title": "Clear the Streets", "description": "Eliminate 150 Techrot"}},
                        {"type": "Override", "upgrade": {"title": "Overclocked", "description": "+50% Fire Rate"}},
                    ],
                },
            ],
        }

        snap = parse_worldstate_payload(payload, lang="zh_CN")
        self.assertIsNotNone(snap.circuit)
        self.assertIn("Excalibur (圣剑)", snap.circuit.normal_frames)
        self.assertIn("双子毒囊", snap.circuit.steel_path_incarnons)
        self.assertIn("恶脓双斧", snap.circuit.steel_path_incarnons)

        self.assertIsNotNone(snap.descendia)
        self.assertEqual(snap.descendia.total_floors, 21)
        self.assertTrue(any("福马" in r for r in snap.descendia.normal_rewards_summary))
        self.assertTrue(any("执刑官源力石" in r or "Archon" in r for r in snap.descendia.steel_path_rewards_summary))

        self.assertIsNotNone(snap.calendar)
        self.assertEqual(snap.calendar.season, "Spring")
        self.assertEqual(len(snap.calendar.days), 5)

        tab = WorldstateTabWidget(initial_lang="zh_CN", auto_fetch=False)
        tab.set_snapshot(snap)
        self.assertEqual(tab._subview_btns["sortie"].text(), "日常 / 周常")
        self.assertFalse(tab._subview_btns["sortie"].icon().isNull())
        self.assertEqual(tab._subview_btns["invasions"].text(), "入侵 · 警报 · 活动")
        self.assertFalse(tab._subview_btns["invasions"].icon().isNull())
        self.assertEqual(tab._subview_btns["baro_news"].text(), "奸商 · 兑换 · 新闻")
        self.assertFalse(tab._subview_btns["baro_news"].icon().isNull())

        tab.set_subview("sortie")
        tab.toggle_all_sections()
        all_lbls = tab._scroll_body.findChildren(QLabel)
        body_texts = [lbl.text() for lbl in all_lbls] + [
            b.text() for b in tab._scroll_body.findChildren(QPushButton)
        ]
        joined = "\n".join(body_texts)
        self.assertIn("无尽回廊", joined)
        self.assertIn("双子毒囊", joined)
        self.assertNotIn("沉沦之地", joined)
        self.assertIn("1999 日历", joined)
        self.assertIn("奥罗金催化剂蓝图", joined)
        self.assertNotIn("银土豆", joined)
        self.assertNotIn("蓝土豆", joined)

        # Booster & Archon Shard keywords are color-highlighted in RichText
        self.assertIn("#38BDF8", joined)  # 经验值 highlight
        self.assertIn("#34D399", joined)  # 翠绿 highlight
        aff_hl, ok1 = WorldstateTabWidget._highlight_reward_rich_text("3 天经验值加成", "zh_CN")
        self.assertTrue(ok1)
        self.assertIn("#38BDF8", aff_hl)
        sh_hl, ok2 = WorldstateTabWidget._highlight_reward_rich_text("紫晶执刑官源力石", "zh_CN")
        self.assertTrue(ok2)
        self.assertIn("#C084FC", sh_hl)

        # 1999 Calendar: Overrides & To Do deleted, dates removed, rewards centered with icons
        self.assertNotIn("覆写增益", joined)
        self.assertNotIn("Overclocked", joined)
        self.assertNotIn("待办挑战", joined)
        self.assertNotIn("Clear the Streets", joined)
        self.assertNotIn("01-01", joined)

        # Circuit options are boxed in WsRewardBox with centered text and no colored pill background
        for opt_txt in ("Excalibur (圣剑)", "双子毒囊"):
            opt_lbl = next((l for l in all_lbls if l.text() == opt_txt), None)
            self.assertIsNotNone(opt_lbl)
            self.assertEqual(opt_lbl.styleSheet(), "")
            self.assertTrue(bool(opt_lbl.alignment() & Qt.AlignmentFlag.AlignHCenter))

        # Circuit (8) + Calendar (4) rewards/options are all wrapped in WsRewardBox frames (Descendia removed)
        reward_boxes = [f for f in tab._scroll_body.findChildren(QFrame) if f.objectName() == "WsRewardBox"]
        self.assertGreaterEqual(len(reward_boxes), 12)

        # Verify Catalyst, Booster, Emerald Shard, Arcane Pack, and Primary Adapter icons + compact labels
        icon_names = {l.objectName() for l in all_lbls if l.pixmap() is not None and not l.pixmap().isNull()}
        for expected_ic in (
            "ItemIcon_catalyst",
            "ItemIcon_booster_affinity",
            "ItemIcon_shard_emerald",
            "ItemIcon_arcane_icon",
            "ItemIcon_adapter_primary_arcane",
        ):
            self.assertIn(expected_ic, icon_names)
        self.assertIn("×2", joined)
        self.assertIn("主要武器", joined)
        self.assertNotIn("主要武器赋能槽连接器", joined)
        self.assertIn("源力石", joined)
        self.assertNotIn("翠绿执刑官源力石", joined)
        self.assertNotIn("1999 赋能双倍包", joined)
        self.assertNotIn("1999 赋能随机包", joined)

        # Verify "完成" buttons exist on Daily/Weekly, Alerts, Invasions, and Nightwave, and toggle cleanly
        done_btns_sortie = [
            b for b in tab._scroll_body.findChildren(QPushButton)
            if b.property("task_complete_key")
        ]
        self.assertGreaterEqual(len(done_btns_sortie), 4)
        first_key = done_btns_sortie[0].property("task_complete_key")
        done_btns_sortie[0].click()
        self.assertTrue(tab.task_completions_store.is_completed(first_key))
        tab._on_unmark_task_completed(first_key)
        self.assertFalse(tab.task_completions_store.is_completed(first_key))

        tab.set_subview("invasions")
        tab.toggle_all_sections()
        inv_done_btns = [
            b for b in tab._scroll_body.findChildren(QPushButton)
            if b.property("task_complete_key")
        ]
        self.assertGreaterEqual(len(inv_done_btns), 2)
        inv_key = inv_done_btns[0].property("task_complete_key")
        inv_done_btns[0].click()
        self.assertTrue(tab.task_completions_store.is_completed(inv_key))

        tab.set_subview("nightwave")
        tab.toggle_section("sec_nightwave")
        nw_done_btns = [
            b for b in tab._scroll_body.findChildren(QPushButton)
            if b.property("task_complete_key")
        ]
        self.assertGreaterEqual(len(nw_done_btns), 1)
        nw_key = nw_done_btns[0].property("task_complete_key")
        nw_done_btns[0].click()
        self.assertTrue(tab.task_completions_store.is_completed(nw_key))

        tab.set_subview("sortie")

        # Non-Chinese (ja_JP) must have zero Simplified Chinese character leaks in Daily/Weekly view
        tab.set_language("ja_JP")
        self.assertEqual(tab._subview_btns["sortie"].text(), "Daily & Weekly")
        self.assertFalse(tab._subview_btns["sortie"].icon().isNull())
        ja_texts = [lbl.text() for lbl in tab._scroll_body.findChildren(QLabel)] + [
            b.text() for b in tab._scroll_body.findChildren(QPushButton)
        ]
        for txt in ja_texts:
            self.assertFalse(
                any("\u4e00" <= ch <= "\u9fff" for ch in txt),
                f"Simplified Chinese leaked in ja_JP Daily/Weekly view: {txt!r}",
            )
        tab.shutdown()

    def test_weekly_vendors_claim_hide_reset_and_coda_tenet_valence(self) -> None:
        from src.weekly_vendors import (
            WeeklyVendorClaimStore,
            build_coda_and_tenet_rotations,
            build_weekly_vendor_items,
            compute_bird3_shard_key,
            parse_wiki_acrithis_offerings,
            parse_wiki_bird3_shard,
            parse_wiki_descendia_rewards,
            parse_wiki_valence_rows,
        )

        _ensure_qapp()
        # 1. Wiki wikitext parsers for Coda / Tenet valence % and Descendia reward rows
        sample_coda_wiki = """
        <tr><td>{{Weapon|Coda Catabolyst}}</td><td>{{D|Heat}}</td><td>{{ValenceBonusPercentageColor|60}}</td></tr>
        <tr><td>{{Weapon|Dual Coda Torxica}}</td><td>{{D|Toxin}}</td><td>{{ValenceBonusPercentageColor|52.4}}</td></tr>
        """
        coda_rows = parse_wiki_valence_rows(sample_coda_wiki)
        self.assertEqual(len(coda_rows), 2)
        self.assertEqual(coda_rows[0]["weapon"], "Coda Catabolyst")
        self.assertEqual(coda_rows[0]["element"], "Heat")
        self.assertEqual(coda_rows[0]["pct"], 60.0)
        self.assertAlmostEqual(coda_rows[1]["pct"], 52.4, places=1)

        sample_desc_wiki = """
        ===This Week's Missions (11/30/2026)===
        ! colspan="6" |Week Of: 11/30/2026
        ! Floor !! Tile !! Mission !! Challenge !! Normal Reward !! Steel Path Reward
        |-
        | 7 || Crypt || Exterminate || Speed || {{Item|Forma Blueprint}} || [[Archon Shard]]
        |}
        """
        desc_map = parse_wiki_descendia_rewards(
            sample_desc_wiki,
            expected_week_utc=datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(desc_map[7], ("Forma Blueprint", "Archon Shard"))

        # Stale Wiki table (marked UpdateMe or >6 days old) must be rejected so outdated drops never show
        stale_desc_wiki = """
        ===This Week's Missions (11/1/2026)===
        {{UpdateMe|Needs updating}}
        ! colspan="6" |Week Of: 11/1/2026
        ! Floor !! Tile !! Mission !! Challenge !! Normal Reward !! Steel Path Reward
        |-
        | 7 || Crypt || Exterminate || Speed || {{Item|Forma Blueprint}} || [[Archon Shard]]
        |}
        """
        self.assertEqual(
            parse_wiki_descendia_rewards(
                stale_desc_wiki,
                expected_week_utc=datetime(2026, 11, 30, 0, 0, tzinfo=timezone.utc),
            ),
            {},
        )

        # Offline fallback vs live Wiki rotations
        coda_fb, tenet_fb = build_coda_and_tenet_rotations(None, lang="zh_CN")
        self.assertFalse(coda_fb.has_live_pct)
        self.assertFalse(tenet_fb.has_live_pct)
        self.assertEqual(len(coda_fb.weapons), 7)
        self.assertEqual(len(tenet_fb.weapons), 5)

        coda_live, tenet_live = build_coda_and_tenet_rotations(
            {
                "coda": coda_rows,
                "tenet": [{"weapon": "Tenet Ferrox", "element": "Magnetic", "pct": 59.0}],
            },
            lang="zh_CN",
        )
        self.assertTrue(coda_live.has_live_pct)
        self.assertEqual(coda_live.weapons[0].weapon_zh, "终幕·异化者")
        self.assertEqual(tenet_live.weapons[0].weapon_zh, "信条·铁晶磁轨炮")

        # Bird 3 deterministic 3-week cycle (Crimson -> Azure -> Amber -> Crimson) + Wiki parser
        w_amber = datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc)
        w_crimson = w_amber + timedelta(days=7)
        w_azure = w_crimson + timedelta(days=7)
        w_amber2 = w_azure + timedelta(days=7)
        self.assertEqual(compute_bird3_shard_key(w_amber), "amber")
        self.assertEqual(compute_bird3_shard_key(w_crimson), "crimson")
        self.assertEqual(compute_bird3_shard_key(w_azure), "azure")
        self.assertEqual(compute_bird3_shard_key(w_amber2), "amber")

        sample_bird3_wiki = """
        {{#vardefine:RotatingRewardsIndex|{{#expr: floor ((({{#time: U | now }} - {{#time: U | 2022-9-12 }}) mod (604800 * 3)) / 604800)}}}}
        {{OfferingsBox|AzureArchonShard.png|Azure Archon Shard|Azure Archon Shard|Standing|30,000|styleoverride={{#ifeq: {{#var:RotatingRewardsIndex}} | 0 | border:5px solid green;}}}}
        {{OfferingsBox|AmberArchonShard.png|Amber Archon Shard|Amber Archon Shard|Standing|30,000|styleoverride={{#ifeq: {{#var:RotatingRewardsIndex}} | 1 | border:5px solid green;}}}}
        {{OfferingsBox|CrimsonArchonShard.png|Crimson Archon Shard|Crimson Archon Shard|Standing|30,000|styleoverride={{#ifeq: {{#var:RotatingRewardsIndex}} | 2 | border:5px solid green;}}}}
        """
        self.assertEqual(parse_wiki_bird3_shard(sample_bird3_wiki, now=w_amber), "amber")
        self.assertEqual(parse_wiki_bird3_shard(sample_bird3_wiki, now=w_crimson), "crimson")
        self.assertEqual(parse_wiki_bird3_shard(sample_bird3_wiki, now=w_azure), "azure")

        # All 31 icon assets load cleanly
        for icon_key in (
            "kuva", "catalyst", "reactor", "riven", "riven_cipher", "riven_transmuter",
            "forma", "forma_omni", "forma_umbra", "forma_stance", "credits", "endo",
            "arcane_icon", "shard_crimson", "shard_azure", "shard_amber",
            "shard_emerald", "shard_topaz", "shard_violet",
            "booster_affinity", "booster_credit", "booster_resource",
            "booster_resource_drop", "booster_mod_drop",
            "adapter_primary_arcane", "adapter_secondary_arcane", "adapter_melee_arcane",
            "adapter_amp_arcane", "adapter_archgun_arcane",
            "adapter_exilus_warframe", "adapter_exilus_weapon",
        ):
            self.assertFalse(load_worldstate_icon_pixmap(icon_key, 20).isNull(), f"Missing icon: {icon_key}")

        # Acrithis live weekly parser: matches current week, rejects stale previous week
        sample_ac_wiki = """
        {{#vardefine:AcrithisObserved|November 30, 2026}}
        {{#vardefine:AcrithisItem1|Orokin Catalyst}}
        {{#vardefine:AcrithisItem2|Orokin Reactor}}
        {{#vardefine:AcrithisItem3|Forma}}
        {{#vardefine:AcrithisItem4|10,000 Kuva}}
        {{#vardefine:AcrithisItem5|Shotgun Riven Mod}}
        """
        ac_live = parse_wiki_acrithis_offerings(
            sample_ac_wiki,
            expected_week_utc=datetime(2026, 11, 30, 12, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(len(ac_live), 5)
        self.assertEqual(ac_live[0], "Orokin Catalyst")
        self.assertEqual(
            parse_wiki_acrithis_offerings(
                sample_ac_wiki,
                expected_week_utc=datetime(2026, 12, 7, 1, 0, tzinfo=timezone.utc),
            ),
            [],
        )

        # 2. Weekly vendor catalog contains all requested vendors; Acrithis only populated when live
        items_no_ac = build_weekly_vendor_items(
            teshin_reward_zh="暗影福马蓝图",
            teshin_reward_en="Umbra Forma Blueprint",
            teshin_cost=150,
            acrithis_items=[],
        )
        self.assertNotIn("acrithis", {it.vendor_key for it in items_no_ac})

        items = build_weekly_vendor_items(
            teshin_reward_zh="暗影福马蓝图",
            teshin_reward_en="Umbra Forma Blueprint",
            teshin_cost=150,
            acrithis_items=ac_live,
        )
        vkeys = {it.vendor_key for it in items}
        for required in (
            "ironwake",
            "acrithis",
            "yonta",
            "bird3",
            "melica",
            "teshin",
            "flare",
            "nightcap",
            "zorba",
            "hunhow",
            "catulast",
        ):
            self.assertIn(required, vkeys)
        # Natahgasa is live-data-driven and omitted when no current-week data is fetched
        self.assertNotIn("natahgasa", vkeys)
        self.assertNotIn("kaya", vkeys)
        self.assertNotIn("cavalero", vkeys)

        # Verify Iron Wake includes 裂罅破解器, no vendor uses 未开裂罅破解器, and Nightcap uses 铁离石
        by_id = {it.item_id: it for it in items}
        self.assertIn("ironwake_cipher", by_id)
        self.assertEqual(by_id["ironwake_cipher"].item_zh, "裂罅破解器")
        self.assertNotIn("catulast_aya", by_id)
        for cid, qty in (("catulast_aya_5", 5), ("catulast_aya_10", 10), ("catulast_aya_15", 15)):
            self.assertIn(cid, by_id)
            it = by_id[cid]
            self.assertIn("卡图拉斯特", it.vendor_zh)
            self.assertEqual(it.item_zh, f"阿耶精华 ×{qty}")
            self.assertEqual(it.item_en, f"Aya ×{qty}")
            self.assertEqual(it.limit_zh, "限 1 次/周")
            self.assertEqual(it.limit_en, "1 / week")
            self.assertIn("提纯拉沙利", it.cost_zh)
            self.assertIn("450", it.cost_zh)
            self.assertIn("Distilled Lashali", it.cost_en)

        # Verify Catulast 3-tier independent claim persistence & legacy `catulast_aya` compatibility
        import json as _json

        with tempfile.TemporaryDirectory() as td_cat:
            cat_path = Path(td_cat) / "weekly_vendor_claims.json"
            cat_path.write_text(
                _json.dumps({"week_key": "2026-12-07", "claimed_ids": ["catulast_aya"]}),
                encoding="utf-8",
            )
            st_cat = WeeklyVendorClaimStore(path=cat_path)
            # Legacy key loads cleanly without error and does not mark new per-tier keys
            self.assertFalse(st_cat.is_claimed("catulast_aya_5", week_key="2026-12-07"))
            self.assertFalse(st_cat.is_claimed("catulast_aya_10", week_key="2026-12-07"))
            self.assertFalse(st_cat.is_claimed("catulast_aya_15", week_key="2026-12-07"))
            st_cat.mark_claimed("catulast_aya_5", week_key="2026-12-07")
            st_cat.mark_claimed("catulast_aya_15", week_key="2026-12-07")

            st_cat_reload = WeeklyVendorClaimStore(path=cat_path)
            self.assertTrue(st_cat_reload.is_claimed("catulast_aya_5", week_key="2026-12-07"))
            self.assertFalse(st_cat_reload.is_claimed("catulast_aya_10", week_key="2026-12-07"))
            self.assertTrue(st_cat_reload.is_claimed("catulast_aya_15", week_key="2026-12-07"))
        self.assertEqual(by_id["teshin_cipher"].item_zh, "裂罅破解器")
        self.assertFalse(any("未开裂罅破解器" in it.item_zh for it in items))
        self.assertIn("铁离石", by_id["nightcap_kuva"].cost_zh)
        self.assertNotIn("铁离石头", by_id["nightcap_kuva"].cost_zh)
        self.assertIn("墨痕", by_id["zorba_kuva"].cost_zh)
        self.assertNotIn("墨髓", by_id["zorba_kuva"].cost_zh)
        # When live weekly Natahgasa offerings are provided, render them dynamically
        from src.weekly_vendors import parse_wiki_natahgasa_offerings

        sample_natah_wiki = (
            ";Weekly Rotation - Updated December, 21st\n"
            "{{OfferingsBox|UmbraForma.png|Umbra Forma|Umbra Forma|Chimeric Distillate|32|currency2=Lastbloom Signet|cost2=214}}\n"
            "{{OfferingsBox|Kuva.png|Kuva|5 X 20000 Kuva|Hydraulystic Fluid|40|currency2=Hive-Drowned Core|cost2=200}}\n"
        )
        # Same week (2026-12-21 UTC) -> parsed with exact dual costs
        parsed_live = parse_wiki_natahgasa_offerings(
            sample_natah_wiki,
            expected_week_utc=datetime(2026, 12, 22, 12, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(len(parsed_live), 2)
        # Next week (2026-12-28 UTC) before Wiki updates -> stale, returns []
        parsed_stale = parse_wiki_natahgasa_offerings(
            sample_natah_wiki,
            expected_week_utc=datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc),
        )
        self.assertEqual(parsed_stale, [])

        live_natah_items = build_weekly_vendor_items(natahgasa_items=parsed_live)
        natah_only = [it for it in live_natah_items if it.vendor_key == "natahgasa"]
        self.assertEqual(len(natah_only), 2)
        self.assertEqual(natah_only[0].item_zh, "暗影 Forma")
        self.assertIn("32 嵌合馏出物 + 214 末绽印记", natah_only[0].cost_zh)
        self.assertIn("100,000 赤毒", natah_only[1].item_zh)
        self.assertIn("娜塔喀萨", natah_only[0].vendor_zh)

        # Verify WorldstateTaskCompletionStore persistence & automatic UTC expiry pruning
        from src.weekly_vendors import WorldstateTaskCompletionStore

        with tempfile.TemporaryDirectory() as td_tc:
            tc_path = Path(td_tc) / "completed_tasks.json"
            now_ref = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
            tc1 = WorldstateTaskCompletionStore(path=tc_path)
            tc1.mark_completed("sortie:boss:202612011700", expiry_utc=now_ref + timedelta(hours=7), now=now_ref)
            tc1.mark_completed("alert:old", expiry_utc=now_ref - timedelta(minutes=5), now=now_ref)
            tc2 = WorldstateTaskCompletionStore(path=tc_path)
            self.assertTrue(tc2.is_completed("sortie:boss:202612011700", now=now_ref))
            self.assertFalse(tc2.is_completed("alert:old", now=now_ref))
            self.assertFalse(tc2.is_completed("sortie:boss:202612011700", now=now_ref + timedelta(hours=8)))

        # 3. Persisted WeeklyVendorClaimStore: claim -> persist -> reload -> auto-reset on next Monday
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "weekly_claims.json"
            st1 = WeeklyVendorClaimStore(path=p)
            st1.mark_claimed("yonta_kuva", week_key="2026-11-23")
            st1.mark_claimed("bird3_shard", week_key="2026-11-23")
            self.assertTrue(p.is_file())

            st2 = WeeklyVendorClaimStore(path=p)
            self.assertTrue(st2.is_claimed("yonta_kuva", week_key="2026-11-23"))
            self.assertTrue(st2.is_claimed("bird3_shard", week_key="2026-11-23"))
            # Unmark one item
            st2.unmark_claimed("bird3_shard", week_key="2026-11-23")
            self.assertFalse(st2.is_claimed("bird3_shard", week_key="2026-11-23"))
            # Roll to next Monday -> all claims auto-cleared!
            self.assertFalse(st2.is_claimed("yonta_kuva", week_key="2026-11-30"))
            self.assertEqual(st2.claimed_ids(week_key="2026-11-30"), set())

        # 4. UI verification in Baro & Vendors view: claim hides vendor, Show Claimed restores it, ja_JP has 0 zh leaks
        now = datetime.now(tz=timezone.utc)
        payload = _sample_worldstate_payload(now)
        payload["_wikiExtras"] = {
            "coda": coda_rows,
            "tenet": [{"weapon": "Tenet Ferrox", "element": "Magnetic", "pct": 59.0}],
            "acrithis_items": ac_live,
        }
        snap = parse_worldstate_payload(payload, lang="zh_CN")

        tab = WorldstateTabWidget(initial_lang="zh_CN", auto_fetch=False)
        tab.set_snapshot(snap)
        tab.set_subview("baro_news")

        def _body_text() -> str:
            return "\n".join(
                [lbl.text() for lbl in tab._scroll_body.findChildren(QLabel)]
                + [b.text() for b in tab._scroll_body.findChildren(QPushButton)]
            )

        # Verify unupdated Acrithis renders ONLY `未更新` with zero placeholder wares
        payload_no_ac = dict(payload)
        payload_no_ac["_wikiExtras"] = {
            "coda": coda_rows,
            "tenet": [{"weapon": "Tenet Ferrox", "element": "Magnetic", "pct": 59.0}],
            "acrithis_items": [],
        }
        tab.set_snapshot(parse_worldstate_payload(payload_no_ac, lang="zh_CN"))
        tab.toggle_all_sections()
        txt_no_ac = _body_text()
        self.assertIn("言录使", txt_no_ac)
        self.assertIn("未更新", txt_no_ac)
        self.assertNotIn("每周稀有轮换", txt_no_ac)

        # Restore live Acrithis snapshot for full icon & claim verification
        tab.set_snapshot(snap)

        txt_before = _body_text()
        for expected in (
            "钢铁守望",
            "言录使",
            "扬塔",
            "鸟三",
            "中枢梅利卡",
            "终幕·异化者",
            "信条·铁晶磁轨炮",
            "60%",
            "59%",
        ):
            self.assertIn(expected, txt_before)
        self.assertNotIn("卡娅", txt_before)
        self.assertNotIn("卡瓦莱罗", txt_before)

        # All 8 uploaded item icons load cleanly and render inside Baro & Vendors view
        for icon_key in ("kuva", "catalyst", "reactor", "riven", "riven_cipher", "forma", "credits", "endo"):
            pm = load_worldstate_icon_pixmap(icon_key, 18)
            self.assertFalse(pm.isNull(), f"Missing icon asset: {icon_key}.png")
        from src.weekly_vendors import compute_bird3_shard_key

        rendered_icons = {
            lbl.objectName()
            for lbl in tab._scroll_body.findChildren(QLabel)
            if lbl.pixmap() is not None and not lbl.pixmap().isNull()
        }
        for exp_obj in (
            "KuvaIcon",
            "ItemIcon_riven",
            "ItemIcon_riven_cipher",
            "ItemIcon_credits",
            "ItemIcon_endo",
            "ItemIcon_catalyst",
            "ItemIcon_reactor",
            "ItemIcon_forma",
            # Bird 3 shard rotates weekly (Azure -> Amber -> Crimson); follow the live week
            f"ItemIcon_shard_{compute_bird3_shard_key()}",
        ):
            self.assertIn(exp_obj, rendered_icons)

        # Claiming a vendor item preserves scroll position (must NOT jump to bottom!)
        tab.resize(580, 420)
        tab.show()
        QApplication.processEvents()
        sb = tab._scroll_area.verticalScrollBar()
        self.assertGreater(sb.maximum(), 100)
        sb.setValue(120)
        QApplication.processEvents()
        tab._on_claim_weekly_vendor("yonta_kuva")
        for _ in range(3):
            QApplication.processEvents()
        self.assertTrue(tab.weekly_claims_store.is_claimed("yonta_kuva"))
        self.assertNotIn("扎里曼 · 羽化之穹", _body_text())
        self.assertEqual(sb.value(), 120)
        self.assertLess(sb.value(), sb.maximum())
        tab.hide()

        # Toggle Show Claimed -> Yonta reappears with Restore button
        tab._on_toggle_show_claimed_vendors()
        txt_shown = _body_text()
        self.assertIn("扎里曼 · 羽化之穹", txt_shown)
        self.assertIn("恢复", txt_shown)

        # Unclaim restores normal visibility even when Show Claimed is off
        tab._on_unclaim_weekly_vendor("yonta_kuva")
        tab._on_toggle_show_claimed_vendors()
        self.assertIn("扎里曼 · 羽化之穹", _body_text())

        # Zero Simplified Chinese leak in ja_JP on baro_news view
        tab.set_language("ja_JP")
        ja_texts = [lbl.text() for lbl in tab._scroll_body.findChildren(QLabel)] + [
            b.text() for b in tab._scroll_body.findChildren(QPushButton)
        ]
        for txt in ja_texts:
            self.assertFalse(
                any("\u4e00" <= ch <= "\u9fff" for ch in txt),
                f"Simplified Chinese leaked in ja_JP Baro & Vendors view: {txt!r}",
            )
        tab.shutdown()

    def test_draggable_main_tabs_and_worldstate_subtabs_persistence(self) -> None:
        _ensure_qapp()
        # 1. Settings sanitization + roundtrip
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "settings.json"
            s = UserSettings(
                main_tab_order=["arbitration", "invalid_key", "worldstate", "arbitration"],
                worldstate_subview_order=["baro_news", "sortie", "bogus"],
            )
            self.assertEqual(
                s.main_tab_order,
                ["arbitration", "worldstate", "settings", "my_orders", "market_price", "resource_wiki", "wishlist", "relic", "manual"],
            )
            self.assertEqual(
                s.worldstate_subview_order,
                ["baro_news", "sortie", "overview", "fissures", "invasions", "nightwave"],
            )
            save_user_settings(s, p)
            loaded = load_user_settings(p)
            self.assertEqual(loaded.main_tab_order, s.main_tab_order)
            self.assertEqual(loaded.worldstate_subview_order, s.worldstate_subview_order)

        # 2. Top-level QTabWidget is movable, tracks widget identity after move, retranslates cleanly, and persists
        moved_orders = []
        subview_orders = []
        panel = RivenControlPanel(UserSettings(), initial_ui_lang="zh_CN")
        panel._worldstate_tab._auto_fetch = False
        panel._arbitration_tab._auto_fetch = False
        panel._my_orders_tab._auto_fetch = False
        panel.main_tab_order_changed.connect(lambda o: moved_orders.append(list(o)))
        panel.worldstate_subview_order_changed.connect(lambda o: subview_orders.append(list(o)))

        self.assertTrue(panel._main_tabs.isMovable())
        self.assertEqual(
            panel.main_tab_order(),
            ["settings", "worldstate", "arbitration", "my_orders", "market_price", "resource_wiki", "wishlist", "relic", "manual"],
        )

        # Simulate mouse dragging Arbitration tab (index 2) to slot 0
        panel._main_tabs.tabBar().moveTab(2, 0)
        self.assertEqual(
            panel.main_tab_order(),
            ["arbitration", "settings", "worldstate", "my_orders", "market_price", "resource_wiki", "wishlist", "relic", "manual"],
        )
        self.assertEqual(
            moved_orders[-1],
            ["arbitration", "settings", "worldstate", "my_orders", "market_price", "resource_wiki", "wishlist", "relic", "manual"],
        )

        # Switching to index 0 now activates Arbitration (not Settings!), and index 2 activates Worldstate
        panel._main_tabs.setCurrentIndex(0)
        self.assertTrue(panel._arbitration_tab.is_tab_active)
        self.assertFalse(panel._worldstate_tab.is_tab_active)
        panel._main_tabs.setCurrentIndex(2)
        self.assertTrue(panel._worldstate_tab.is_tab_active)
        self.assertFalse(panel._arbitration_tab.is_tab_active)

        # Retranslating after drag must keep labels matched to moved widgets (never scrambled)
        panel.retranslate_ui("en_US")
        self.assertIn("Arbitration", panel._main_tabs.tabText(0))
        self.assertIn("Worldstate", panel._main_tabs.tabText(2))
        self.assertIn("Orders", panel._main_tabs.tabText(3))
        self.assertIn("Market", panel._main_tabs.tabText(4))
        self.assertIn("Codex", panel._main_tabs.tabText(5))
        self.assertIn("Wishlist", panel._main_tabs.tabText(6))
        self.assertIn("Relic", panel._main_tabs.tabText(7))
        self.assertEqual(panel._main_tabs.count(), 8)
        self.assertIn("Manual", panel._btn_header_manual.toolTip())
        self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in panel._main_tabs.tabToolTip(0)))

        # 3. Worldstate 3x2 sub-tabs reorder cleanly & emit persistence signal
        self.assertTrue(panel._worldstate_tab.reorder_subview("baro_news", "overview"))
        self.assertEqual(panel._worldstate_tab.subview_order[0], "baro_news")
        self.assertEqual(subview_orders[-1][0], "baro_news")
        # Verify grid slot (0, 0) now holds baro_news button
        top_left_item = panel._worldstate_tab._nav_grid.itemAtPosition(0, 0)
        self.assertIsNotNone(top_left_item)
        self.assertIs(top_left_item.widget(), panel._worldstate_tab._subview_btns["baro_news"])
        panel.close()

        # 4. Restoring a new ControlPanel from saved settings launches with user's exact dragged order
        saved_settings = UserSettings(
            main_tab_order=["arbitration", "my_orders", "market_price", "resource_wiki", "wishlist", "relic", "settings", "worldstate", "manual"],
            worldstate_subview_order=["baro_news", "sortie", "overview", "fissures", "invasions", "nightwave"],
        )
        panel2 = RivenControlPanel(saved_settings, initial_ui_lang="zh_CN")
        panel2._worldstate_tab._auto_fetch = False
        panel2._arbitration_tab._auto_fetch = False
        panel2._my_orders_tab._auto_fetch = False
        self.assertEqual(
            panel2.main_tab_order(),
            ["arbitration", "my_orders", "market_price", "resource_wiki", "wishlist", "relic", "settings", "worldstate", "manual"],
        )
        self.assertIn("仲裁", panel2._main_tabs.tabText(0))
        self.assertIn("挂单", panel2._main_tabs.tabText(1))
        self.assertEqual(panel2._worldstate_tab.subview_order[0], "baro_news")
        panel2.close()

    def test_wheel_never_changes_font_size_in_control_panel(self) -> None:
        from PyQt6.QtCore import QPoint, QPointF, Qt
        from PyQt6.QtGui import QWheelEvent

        _ensure_qapp()
        panel = RivenControlPanel(UserSettings(overlay_font_size=14), initial_ui_lang="zh_CN")
        panel._worldstate_tab._auto_fetch = False
        panel._arbitration_tab._auto_fetch = False

        emitted_fonts = []
        panel.font_size_changed.connect(lambda px: emitted_fonts.append(px))
        self.assertEqual(panel._slider_font.value(), 14)
        self.assertEqual(panel._spin_font.value(), 14)

        for target in (panel._slider_font, panel._spin_font):
            ev = QWheelEvent(
                QPointF(10.0, 10.0),
                QPointF(10.0, 10.0),
                QPoint(0, 0),
                QPoint(0, 120),
                Qt.MouseButton.NoButton,
                Qt.KeyboardModifier.NoModifier,
                Qt.ScrollPhase.NoScrollPhase,
                False,
            )
            QApplication.sendEvent(target, ev)
            self.assertFalse(ev.isAccepted())

        self.assertEqual(panel._slider_font.value(), 14)
        self.assertEqual(panel._spin_font.value(), 14)
        self.assertEqual(emitted_fonts, [])
        panel.close()

    def test_stale_upstream_cycle_rollover_official_sync_and_bugfixes(self) -> None:
        from src.worldstate_client import (
            CycleInfo,
            advance_cycle_to_now,
            localize_bounty_job,
            localize_modifier,
        )

        _ensure_qapp()
        ref_now = datetime(2026, 11, 30, 20, 32, 0, tzinfo=timezone.utc)
        # Simulate a 75-minute-frozen WarframeStatus payload whose 6 cycles are ALL expired
        stale_payload = _sample_worldstate_payload(ref_now)
        stale_payload["timestamp"] = "2026-11-30T19:17:42.000Z"
        stale_payload["cetusCycle"] = {
            "state": "night",
            "activation": "2026-11-30T19:15:00.000Z",
            "expiry": "2026-11-30T20:05:00.000Z",
        }
        stale_payload["vallisCycle"] = {
            "state": "cold",
            "activation": "2026-11-30T19:00:00.000Z",
            "expiry": "2026-11-30T19:20:08.000Z",
        }
        stale_payload["cambionCycle"] = {
            "state": "vome",
            "activation": "2026-11-30T19:15:00.000Z",
            "expiry": "2026-11-30T20:05:00.000Z",
        }
        stale_payload["duviriCycle"] = {
            "state": "anger",
            "activation": "2026-11-30T18:00:00.000Z",
            "expiry": "2026-11-30T20:00:00.000Z",
            "choices": [
                {"category": "hard", "choices": ["Torid", "DualToxocyst", "DualIchor", "Miter", "Atomos"]},
            ],
        }
        stale_payload["zarimanCycle"] = {
            "state": "corpus",
            "activation": "2026-11-30T17:35:00.000Z",
            "expiry": "2026-11-30T20:05:00.000Z",
        }
        stale_payload["earthCycle"] = {
            "state": "day",
            "activation": "2026-11-30T16:00:00.000Z",
            "expiry": "2026-11-30T20:00:00.000Z",
        }
        # Hub bounty dedup: put an EXPIRED Solaris United entry BEFORE the active one
        stale_payload["syndicateMissions"] = [
            {
                "syndicate": "Solaris United",
                "activation": "2026-11-30T17:35:00.000Z",
                "expiry": "2026-11-30T20:05:00.000Z",
                "jobs": [{"type": "Old Expired Bounty", "enemyLevels": [5, 15]}],
            },
            {
                "syndicate": "Solaris United",
                "activation": "2026-11-30T20:05:25.000Z",
                "expiry": "2026-11-30T22:35:23.000Z",
                "jobs": [{"type": "Scorched Earth", "enemyLevels": [10, 30]}],
            },
        ]

        # 1. Pure mathematical roll-forward (even without _officialSync)
        snap = parse_worldstate_payload(stale_payload, lang="zh_CN", now=ref_now)
        by_key = {c.key: c for c in snap.cycles}
        self.assertEqual(by_key["cetus"].state_raw, "day")
        self.assertFalse(by_key["cetus"].highlight_alert)
        self.assertGreater(by_key["cetus"].expiry_utc, ref_now)
        self.assertEqual(by_key["cambion"].state_raw, "fass")
        self.assertEqual(by_key["vallis"].state_raw, "cold")
        self.assertGreater(by_key["vallis"].expiry_utc, ref_now)
        self.assertEqual(by_key["duviri"].state_raw, "envy")
        self.assertEqual(by_key["zariman"].state_raw, "grineer")
        self.assertEqual(by_key["earth"].state_raw, "night")

        # Duviri card Incarnon note must translate CamelCase DualToxocyst / DualIchor
        self.assertIn("双子毒囊", by_key["duviri"].extra_note)
        self.assertIn("恶脓双斧", by_key["duviri"].extra_note)
        self.assertNotIn("DualToxocyst", by_key["duviri"].extra_note)
        self.assertNotIn("DualIchor", by_key["duviri"].extra_note)

        # Hub bounty dedup must select the active Solaris United entry over the expired first entry
        sol = next(s for s in snap.syndicates if s.syndicate == "Solaris United")
        self.assertEqual(sol.job_titles, ["Scorched Earth"])

        # 2. Official DE worldState.php sync anchor snaps Cetus/Cambion/Zariman to exact official window
        official_exp = datetime(2026, 11, 30, 22, 35, 23, tzinfo=timezone.utc).timestamp()
        official_act = datetime(2026, 11, 30, 20, 5, 25, tzinfo=timezone.utc).timestamp()
        stale_payload["_officialSync"] = {
            "cetus_act": official_act,
            "cetus_exp": official_exp,
            "entrati_act": official_act,
            "entrati_exp": official_exp,
            "zariman_act": official_act,
            "zariman_exp": official_exp,
        }
        snap_off = parse_worldstate_payload(stale_payload, lang="zh_CN", now=ref_now)
        self.assertTrue(snap_off.official_synced)
        off_by_key = {c.key: c for c in snap_off.cycles}
        self.assertEqual(off_by_key["cetus"].state_raw, "day")
        self.assertEqual(int(off_by_key["cetus"].expiry_utc.timestamp()), int(official_exp - 3000))
        self.assertEqual(off_by_key["zariman"].state_raw, "grineer")
        self.assertEqual(int(off_by_key["zariman"].expiry_utc.timestamp()), int(official_exp))

        # 3. Sortie Environmental Hazard & Solaris/Entrati bounty localization
        self.assertEqual(localize_modifier("Environmental Hazard: Radiation Pockets", "zh_CN"), "环境灾害：辐射区域")
        self.assertEqual(localize_bounty_job("Scorched Earth", "zh_CN"), "焦土政策")
        self.assertEqual(localize_bounty_job("Dirt Unit", "zh_CN"), "脏污小队")
        self.assertEqual(localize_bounty_job("Anomaly Retrieval (Endless)", "zh_CN"), "异象回收（无尽）")

        # 4. Live UI rollover: when a cycle reaches expiry in _tick_countdowns, it advances in 0ms (never "已结束")
        tab = WorldstateTabWidget(initial_lang="zh_CN", auto_fetch=False)
        live_now = datetime.now(tz=timezone.utc)
        live_snap = parse_worldstate_payload(_sample_worldstate_payload(live_now), lang="zh_CN", now=live_now)
        # Force cetus cycle to expire 1 second ago and ensure _render_overview / _tick_countdowns rolls it forward
        for idx, cyc in enumerate(live_snap.cycles):
            if cyc.key == "cetus":
                live_snap.cycles[idx] = CycleInfo(
                    key="cetus",
                    name_zh=cyc.name_zh,
                    name_en=cyc.name_en,
                    state_raw="night",
                    activation_utc=live_now - timedelta(minutes=50, seconds=1),
                    expiry_utc=live_now - timedelta(seconds=1),
                    highlight_alert=True,
                )
        tab.set_snapshot(live_snap)
        tab.toggle_section("ov_cycles")
        # _render_overview already advanced it to "day" with positive countdown
        cetus_after = next(c for c in tab.snapshot.cycles if c.key == "cetus")
        self.assertEqual(cetus_after.state_raw, "day")
        self.assertGreater(cetus_after.expiry_utc, live_now)
        # No cycle label should show "已结束"
        cycle_cd_texts = [lbl.text() for lbl in tab.findChildren(QLabel) if "距离切换：" in lbl.text()]
        self.assertTrue(cycle_cd_texts)
        for txt in cycle_cd_texts:
            self.assertNotIn("已结束", txt)
        tab.shutdown()

    def test_latest_ui_batch_icon_tooltips_overview_hide_sort_tiers_valence_and_manual_tab(self) -> None:
        from PyQt6.QtWidgets import QFrame, QLabel, QPushButton
        from src.weekly_vendors import (
            WeeklyVendorClaimStore,
            WorldstateTaskCompletionStore,
            get_incarnon_popularity_tier,
            get_warframe_farm_tier,
        )
        from src.worldstate_tab import CycleStateIconWidget, FactionIconWidget, RainbowBorderFrame

        _ensure_qapp()
        now = datetime.now(tz=timezone.utc)
        payload = _sample_worldstate_payload(now)
        payload["_wikiExtras"] = {
            "coda": [
                {"weapon": "Coda Sporothrix", "element": "Toxin", "pct": 60.0},
                {"weapon": "Coda Catabolyst", "element": "Heat", "pct": 56.5},
                {"weapon": "Coda Mire", "element": "Cold", "pct": 42.0},
            ],
            "tenet": [
                {"weapon": "Tenet Ferrox", "element": "Magnetic", "pct": 60.0},
                {"weapon": "Tenet Grigori", "element": "Electricity", "pct": 55.0},
                {"weapon": "Tenet Livia", "element": "Impact", "pct": 33.0},
            ],
            "acrithis_items": [],
        }
        snap = parse_worldstate_payload(payload, lang="zh_CN", now=now)

        # 1. Duviri Warframe & Incarnon tier classification helpers
        self.assertEqual(get_warframe_farm_tier("Khora"), "gold")
        self.assertEqual(get_warframe_farm_tier("Atlas"), "silver")
        self.assertEqual(get_warframe_farm_tier("Excalibur"), "bronze")
        self.assertEqual(get_incarnon_popularity_tier("Torid"), "rainbow")
        self.assertEqual(get_incarnon_popularity_tier("Lex"), "gold")
        self.assertEqual(get_incarnon_popularity_tier("Soma"), "silver")
        self.assertEqual(get_incarnon_popularity_tier("Bronco"), "bronze")
        self.assertEqual(get_incarnon_popularity_tier("Sibear"), "gray")

        with tempfile.TemporaryDirectory() as td:
            tab = WorldstateTabWidget(initial_lang="zh_CN", auto_fetch=False)
            tab._weekly_claims = WeeklyVendorClaimStore(path=Path(td) / "claims.json")
            tab._task_completions = WorldstateTaskCompletionStore(path=Path(td) / "tasks.json")
            tab.set_snapshot(snap)
            tab.toggle_all_sections()

            # 2. Zero hover tooltip black boxes on icon widgets
            for ic in tab._scroll_body.findChildren(CycleStateIconWidget):
                self.assertEqual(ic.toolTip(), "")
            for fic in tab._scroll_body.findChildren(FactionIconWidget):
                self.assertEqual(fic.toolTip(), "")

            # 3. Overview hides Steel Path & Darvo when claimed/completed, and hides completed items in ov_summary
            def _ov_text() -> str:
                return "\n".join(
                    [l.text() for l in tab._scroll_body.findChildren(QLabel)]
                    + [b.text() for b in tab._scroll_body.findChildren(QPushButton)]
                )

            txt0 = _ov_text()
            self.assertIn("本周钢铁奖励", txt0)
            self.assertIn("Darvo 特惠", txt0)
            self.assertIn("当前活跃轮换速览", txt0)

            tab._on_claim_weekly_vendor("teshin_featured")
            txt1 = _ov_text()
            self.assertNotIn("泰辛钢铁精华周常", txt1)
            self.assertIn("Darvo 特惠", txt1)

            dd = snap.daily_deals[0]
            dd_key = tab._build_task_key("darvo", dd.item, dd.expiry_utc)
            tab._on_mark_task_completed(dd_key, dd.expiry_utc)
            txt2 = _ov_text()
            self.assertNotIn("本周钢铁奖励", txt2)
            self.assertNotIn("Darvo 特惠", txt2)

            # 4. Daily/Weekly: Sortie & Archon use Archimedea-style WsBountyBox; ArchonShardIcon has no tooltip;
            #    Circuit Warframes & Incarnons carry tier_border properties; completing auto-collapses & sorts to bottom
            tab.set_subview("sortie")
            tab.toggle_all_sections()
            for sh_lbl in tab._scroll_body.findChildren(QLabel, "ArchonShardIcon"):
                self.assertEqual(sh_lbl.toolTip(), "")

            bounty_boxes = tab._scroll_body.findChildren(QFrame, "WsBountyBox")
            self.assertGreaterEqual(len(bounty_boxes), 6)

            tier_frames = [
                f for f in tab._scroll_body.findChildren(QFrame)
                if f.property("tier_border") in ("rainbow", "gold", "silver", "bronze", "gray")
            ]
            self.assertGreaterEqual(len(tier_frames), 1)

            # Mark Daily Sortie completed with collapse_section_key -> auto-collapsed AND sorted after incomplete sections
            sortie_key = tab._build_task_key("sortie", snap.sortie.boss, snap.sortie.expiry_utc)
            tab._on_mark_task_completed(sortie_key, snap.sortie.expiry_utc, collapse_section_key="sec_sortie")
            self.assertTrue(tab.is_section_collapsed("sec_sortie"))

            sec_headers = [
                b.text() for b in tab._scroll_body.findChildren(QPushButton)
                if b.objectName() == "WsSectionToggle"
            ]
            self.assertTrue(sec_headers)
            self.assertIn("每日突击", sec_headers[-1])
            self.assertIn("已完成", sec_headers[-1])

            # Undo completion expands & moves Sortie back to the top
            tab._on_unmark_task_completed(sortie_key, expand_section_key="sec_sortie")
            self.assertFalse(tab.is_section_collapsed("sec_sortie"))
            sec_headers_after = [
                b.text() for b in tab._scroll_body.findChildren(QPushButton)
                if b.objectName() == "WsSectionToggle"
            ]
            self.assertIn("每日突击", sec_headers_after[0])

            # 5. Coda & Tenet individual weapon highlights: 60% RainbowBorderFrame, 55%+ Gold, <55% Normal
            tab.set_subview("baro_news")
            tab.toggle_all_sections()
            max_boxes = tab._scroll_body.findChildren(RainbowBorderFrame, "WsValenceMaxBox")
            gold_boxes = tab._scroll_body.findChildren(QFrame, "WsValenceGoldBox")
            self.assertEqual(len(max_boxes), 2)
            self.assertEqual(len(gold_boxes), 2)
            for mb in max_boxes:
                self.assertEqual(mb.property("valence_tier"), "max")
            for gb in gold_boxes:
                self.assertEqual(gb.property("valence_tier"), "gold")

            tab.shutdown()

        # 6. User Manual moved to top-level tab + themed QToolTip rule + updated content
        panel = RivenControlPanel(UserSettings(), initial_ui_lang="zh_CN")
        panel._worldstate_tab._auto_fetch = False
        panel._arbitration_tab._auto_fetch = False
        self.assertIn("QToolTip", panel.styleSheet())
        self.assertEqual(panel._main_tabs.indexOf(panel._manual_tab), -1)
        self.assertEqual(panel._btn_header_manual.text(), "?")
        self.assertTrue(panel._btn_user_manual.isHidden())
        manual_html = panel._manual_tab._browser.toHtml()
        self.assertIn("Alt+X", manual_html)
        self.assertIn("铁离石", manual_html)
        self.assertIn("彩色流光", manual_html)
        panel.close()

    def test_duviri_circuit_weekly_relative_ranking_tiers(self) -> None:
        from src.weekly_vendors import rank_circuit_incarnons, rank_circuit_warframes

        # Weekly 3 Warframes -> strictly 1 gold (hard), 1 silver (mid), 1 bronze (easy)
        wf_tiers = rank_circuit_warframes(["Excalibur (圣剑)", "Ember (火鸡)", "Trinity (奶妈)"])
        self.assertEqual(wf_tiers, ["bronze", "silver", "gold"])

        # Weekly 5 Incarnons -> strictly 1=rainbow, 2=gold, 3=silver, 4=bronze, 5=gray
        inc_tiers = rank_circuit_incarnons(["原子矿融炮", "托里德", "米特尔", "恶脓双斧", "双子毒囊"])
        self.assertEqual(inc_tiers, ["gray", "rainbow", "bronze", "silver", "gold"])

    def test_invasions_events_dedup_layout_no_kuva_and_smart_order(self) -> None:
        from PyQt6.QtWidgets import QLabel, QPushButton
        from src.settings_manager import UserSettings, load_user_settings, save_user_settings
        from src.worldstate_tab import FactionIconWidget, WorldstateTabWidget

        _ensure_qapp()
        now = datetime.now(tz=timezone.utc)
        future_iso = (now + timedelta(hours=12)).isoformat().replace("+00:00", "Z")

        raw = {
            "events": [
                {
                    "id": "ev_thermia_1",
                    "description": "Thermia Fractures",
                    "tooltip": "Seal fractures across the Orb Vallis",
                    "node": "Orb Vallis (Venus)",
                    "expiry": future_iso,
                    "rewards": [
                        {"asString": "Opticor Vandal + Opticor Vandal"},
                    ],
                    "interimSteps": [
                        {"reward": {"asString": "Orokin Catalyst + Orokin Catalyst + 200,000 Credits"}},
                        {"reward": {"asString": "Opticor Vandal"}},
                    ],
                },
                {
                    "id": "ev_unmapped_tip_2",
                    "description": "Ghoul Purge",
                    "tooltip": "Unmapped raw English operational briefing text",
                    "node": "Plains of Eidolon (Earth)",
                    "expiry": future_iso,
                    "rewards": [{"asString": "Orokin Catalyst"}],
                },
            ],
            "alerts": [],
            "kuva": [
                {
                    "node": "Adaro (Sedna)",
                    "type": "Exterminate",
                    "enemy": "Grineer",
                    "expiry": future_iso,
                    "kuvaFlood": True,
                }
            ],
            "invasions": [
                {
                    "node": "Adaro (Sedna)",
                    "desc": "Corpus Siege",
                    "attackingFaction": "Corpus",
                    "defendingFaction": "Grineer",
                    "vsInfested": False,
                    "completion": 42.5,
                    "completed": False,
                    "attackerReward": {"asString": "3x Fieldron"},
                    "defenderReward": {"asString": "3x Detonite Injector"},
                },
                {
                    "node": "Eris Node (Eris)",
                    "desc": "Infested Outbreak",
                    "attackingFaction": "Infested",
                    "defendingFaction": "Grineer",
                    "vsInfested": True,
                    "completion": 65.0,
                    "completed": False,
                    "attackerReward": {"asString": ""},
                    "defenderReward": {"asString": "Mutalist Alad V Nav Coordinate"},
                },
            ],
        }
        snap = parse_worldstate_payload(raw)

        # 1. Event reward deduplication across `rewards` + `interimSteps`
        self.assertEqual(len(snap.events), 2)
        self.assertEqual(snap.events[0].event_id, "ev_thermia_1")
        self.assertEqual(snap.events[0].rewards, "Opticor Vandal + Orokin Catalyst + 200,000 Credits")

        # 2. UserSettings persistence for `worldstate_invasions_section_order` & stripping `sec_kuva`
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user_settings.json"
            s = UserSettings(
                worldstate_collapsed_sections=["sec_kuva", "sec_alerts"],
                worldstate_invasions_section_order=["sec_alerts", "sec_invasions"],
            )
            self.assertEqual(s.worldstate_collapsed_sections, ["sec_alerts"])
            self.assertEqual(s.worldstate_invasions_section_order, ["sec_alerts", "sec_invasions", "sec_events"])
            save_user_settings(s, p)
            loaded = load_user_settings(p)
            self.assertEqual(loaded.worldstate_invasions_section_order, ["sec_alerts", "sec_invasions", "sec_events"])
            self.assertNotIn("sec_kuva", loaded.worldstate_collapsed_sections)

        # 3. UI rendering in Invasions/Alerts/Events sub-tab
        emitted_orders = []
        tab = WorldstateTabWidget(initial_lang="zh_CN", auto_fetch=False)
        tab.invasions_section_order_changed.connect(lambda o: emitted_orders.append(list(o)))
        tab._snapshot = snap
        tab.set_subview("invasions")

        # 3a. Kuva section completely removed; Smart order puts non-empty (events, invasions) above empty (alerts)
        sec_toggles = [
            b.text()
            for b in tab._scroll_body.findChildren(QPushButton)
            if b.objectName() == "WsSectionToggle"
        ]
        self.assertEqual(len(sec_toggles), 3)
        self.assertFalse(any("赤毒" in t for t in sec_toggles))
        self.assertIn("限时活动", sec_toggles[0])
        self.assertIn("入侵任务", sec_toggles[1])
        self.assertIn("警报任务", sec_toggles[2])
        self.assertTrue(tab.is_section_collapsed("sec_alerts"))
        tab.toggle_section("sec_events")
        tab.toggle_section("sec_invasions")

        all_lbl_texts = [lbl.text() for lbl in tab._scroll_body.findChildren(QLabel)]
        joined_text = "\n".join(all_lbl_texts)

        # 3b. Timed Event localized rewards deduplicated (with inline icons) & English tooltips localized or hidden
        self.assertIn("奥堤克光子枪 破坏者", joined_text)
        self.assertEqual(joined_text.count("奥堤克光子枪 破坏者"), 1)
        self.assertIn("奥罗金催化剂", joined_text)
        self.assertIn("200,000", joined_text)
        icon_objs = {lbl.objectName() for lbl in tab._scroll_body.findChildren(QLabel)}
        self.assertIn("ItemIcon_catalyst", icon_objs)
        self.assertIn("ItemIcon_credits", icon_objs)
        self.assertNotIn("奥堤克光子枪 破坏者 + 奥堤克光子枪 破坏者", joined_text)
        self.assertNotIn("奥罗金催化剂 + 奥罗金催化剂", joined_text)
        self.assertIn("封闭奥布山谷的热美亚裂缝", joined_text)
        self.assertNotIn("Seal fractures across the Orb Vallis", joined_text)
        self.assertNotIn("Unmapped raw English operational briefing text", joined_text)

        # 3c. Timed Event has `✓ 完成` button and persists completion state
        event_btns = [
            b
            for b in tab._scroll_body.findChildren(QPushButton)
            if str(b.property("task_complete_key") or "").startswith("event:")
        ]
        self.assertEqual(len(event_btns), 2)
        ev_key = str(event_btns[0].property("task_complete_key"))
        event_btns[0].click()
        self.assertIn(ev_key, tab.task_completions_store.completed_ids(now=now))
        sec_toggles_after_done = [
            b.text()
            for b in tab._scroll_body.findChildren(QPushButton)
            if b.objectName() == "WsSectionToggle"
        ]
        self.assertIn("待完成 1/2", sec_toggles_after_done[0])

        # 3d. Invasion card 2-row layout: faction icons [att][clash][def] + clean pure rewards
        att_icons = tab._scroll_body.findChildren(FactionIconWidget, "InvasionAttackerIcon")
        clash_icons = tab._scroll_body.findChildren(FactionIconWidget, "InvasionClashIcon")
        def_icons = tab._scroll_body.findChildren(FactionIconWidget, "InvasionDefenderIcon")
        self.assertEqual(len(att_icons), 2)
        self.assertEqual(len(clash_icons), 2)
        self.assertEqual(len(def_icons), 2)
        # Invasion rewards are rendered as separate clickable-icon + label chips separated by 'vs'
        self.assertIn("3x 电磁力场装置", joined_text)
        self.assertIn("vs", joined_text)
        self.assertIn("3x 爆燃喷射器", joined_text)
        self.assertNotIn("Corpus (科普斯)", joined_text)
        self.assertNotIn("Grineer (克隆尼)", joined_text)

        # 3e. Manual ↑ / ↓ reordering persists and Reset restores Smart Order
        move_up_inv = [
            b
            for b in tab._scroll_body.findChildren(QPushButton)
            if b.objectName() == "WsSectionOrderBtn"
            and b.property("section_move_key") == "sec_invasions"
            and b.property("section_move_dir") == -1
        ]
        self.assertEqual(len(move_up_inv), 1)
        move_up_inv[0].click()
        self.assertEqual(tab.invasions_section_order, ["sec_invasions", "sec_events", "sec_alerts"])
        self.assertEqual(emitted_orders[-1], ["sec_invasions", "sec_events", "sec_alerts"])

        sec_toggles_moved = [
            b.text()
            for b in tab._scroll_body.findChildren(QPushButton)
            if b.objectName() == "WsSectionToggle"
        ]
        self.assertIn("入侵任务", sec_toggles_moved[0])
        self.assertIn("限时活动", sec_toggles_moved[1])

        reset_btns = [
            b for b in tab._scroll_body.findChildren(QPushButton) if b.property("reset_invasions_order")
        ]
        self.assertEqual(len(reset_btns), 1)
        reset_btns[0].click()
        self.assertEqual(tab.invasions_section_order, [])
        self.assertEqual(emitted_orders[-1], [])
        tab.shutdown()

    def test_nightwave_and_bounty_syndicates_reordering_and_persistence(self) -> None:
        from PyQt6.QtWidgets import QPushButton
        from src.settings_manager import UserSettings, load_user_settings, save_user_settings
        from src.worldstate_client import BountyJob, NightwaveChallenge, NightwaveInfo, SyndicateInfo, WorldstateSnapshot
        from src.worldstate_tab import WorldstateTabWidget

        _ensure_qapp()
        now = datetime.now(tz=timezone.utc)
        exp = now + timedelta(hours=2)

        def _make_snap(extra_syndicate: str = "") -> WorldstateSnapshot:
            syns = [
                SyndicateInfo(
                    syndicate="Ostrons",
                    jobs=[BountyJob(title="Capture the Grineer Commander", level_range="Lv 5-15")],
                    expiry_utc=exp,
                ),
                SyndicateInfo(
                    syndicate="Solaris United",
                    jobs=[BountyJob(title="Taxmen", level_range="Lv 10-30")],
                    expiry_utc=exp,
                ),
                SyndicateInfo(
                    syndicate="The Holdfasts",
                    jobs=[BountyJob(title="Exterminate", level_range="Lv 50-55")],
                    expiry_utc=exp,
                ),
            ]
            if extra_syndicate:
                syns.append(
                    SyndicateInfo(
                        syndicate=extra_syndicate,
                        jobs=[BountyJob(title="New Mission", level_range="Lv 80-90")],
                        expiry_utc=exp,
                    )
                )
            return WorldstateSnapshot(
                fetched_at_utc=now,
                nightwave=NightwaveInfo(
                    season=8,
                    expiry_utc=exp,
                    challenges=[NightwaveChallenge(title="Eximus Executioner", desc="Kill 30 Eximus", reputation=4500, expiry_utc=exp)],
                ),
                syndicates=syns,
            )

        # 1. Settings roundtrip persistence
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user_settings.json"
            s = UserSettings(
                worldstate_nightwave_section_order=["sec_syndicates", "sec_nightwave"],
                worldstate_bounty_syndicate_order=["The Holdfasts", "Ostrons", "Solaris United"],
            )
            save_user_settings(s, p)
            loaded = load_user_settings(p)
            self.assertEqual(loaded.worldstate_nightwave_section_order, ["sec_syndicates", "sec_nightwave"])
            self.assertEqual(loaded.worldstate_bounty_syndicate_order, ["The Holdfasts", "Ostrons", "Solaris United"])

        # 2. UI top-level section reordering + boundary buttons + no accidental collapse
        nw_orders = []
        hub_orders = []
        tab = WorldstateTabWidget(initial_lang="zh_CN", auto_fetch=False)
        tab.nightwave_section_order_changed.connect(lambda o: nw_orders.append(list(o)))
        tab.bounty_syndicate_order_changed.connect(lambda o: hub_orders.append(list(o)))
        tab._snapshot = _make_snap()
        tab.set_subview("nightwave")

        top_toggles = [
            b.text() for b in tab._scroll_body.findChildren(QPushButton) if b.objectName() == "WsSectionToggle"
        ]
        self.assertEqual(len(top_toggles), 2)
        self.assertIn("午夜电波", top_toggles[0])
        self.assertIn("开放世界与枢纽赏金", top_toggles[1])

        # Boundary checks: first ↑ disabled, last ↓ disabled
        nw_up = [
            b for b in tab._scroll_body.findChildren(QPushButton)
            if b.property("nw_section_move_key") == "sec_nightwave" and b.property("nw_section_move_dir") == -1
        ][0]
        syn_dn = [
            b for b in tab._scroll_body.findChildren(QPushButton)
            if b.property("nw_section_move_key") == "sec_syndicates" and b.property("nw_section_move_dir") == 1
        ][0]
        syn_up = [
            b for b in tab._scroll_body.findChildren(QPushButton)
            if b.property("nw_section_move_key") == "sec_syndicates" and b.property("nw_section_move_dir") == -1
        ][0]
        self.assertFalse(nw_up.isEnabled())
        self.assertFalse(syn_dn.isEnabled())
        self.assertTrue(syn_up.isEnabled())

        # Move Bounties above Nightwave; neither section's collapse state changes (both stay collapsed)
        syn_up.click()
        self.assertEqual(tab.nightwave_section_order, ["sec_syndicates", "sec_nightwave"])
        self.assertEqual(nw_orders[-1], ["sec_syndicates", "sec_nightwave"])
        self.assertTrue(tab.is_section_collapsed("sec_syndicates"))
        self.assertTrue(tab.is_section_collapsed("sec_nightwave"))
        top_toggles_after = [
            b.text() for b in tab._scroll_body.findChildren(QPushButton) if b.objectName() == "WsSectionToggle"
        ]
        self.assertIn("开放世界与枢纽赏金", top_toggles_after[0])
        self.assertIn("午夜电波", top_toggles_after[1])

        # 3. Bounty syndicate sub-item reordering + preserve collapse state + no accidental toggle
        tab.toggle_section("sec_syndicates")
        tab.toggle_section("bounty_hub_Ostrons")
        self.assertTrue(tab.is_section_collapsed("bounty_hub_The Holdfasts"))
        self.assertFalse(tab.is_section_collapsed("bounty_hub_Ostrons"))

        for _ in range(2):
            holdfast_up = [
                b for b in tab._scroll_body.findChildren(QPushButton)
                if b.property("bounty_move_key") == "The Holdfasts" and b.property("bounty_move_dir") == -1
            ][0]
            holdfast_up.click()

        self.assertEqual(tab.bounty_syndicate_order, ["The Holdfasts", "Ostrons", "Solaris United"])
        self.assertEqual(hub_orders[-1], ["The Holdfasts", "Ostrons", "Solaris United"])
        # Collapse state of The Holdfasts must remain collapsed (not toggled by clicking ↑)
        self.assertTrue(tab.is_section_collapsed("bounty_hub_The Holdfasts"))
        self.assertFalse(tab.is_section_collapsed("bounty_hub_Ostrons"))

        hub_keys_rendered = [
            str(b.property("bounty_hub_key"))
            for b in tab._scroll_body.findChildren(QPushButton)
            if b.property("bounty_hub_key")
        ]
        self.assertEqual(hub_keys_rendered, ["The Holdfasts", "Ostrons", "Solaris United"])

        # 4. Survives 1s countdown tick + manual refresh + appends brand-new unknown syndicate at tail
        tab._tick_countdowns()
        tab._on_fetch_succeeded(_make_snap(extra_syndicate="Future Syndicate 2099"))
        hub_keys_after_refresh = [
            str(b.property("bounty_hub_key"))
            for b in tab._scroll_body.findChildren(QPushButton)
            if b.property("bounty_hub_key")
        ]
        self.assertEqual(
            hub_keys_after_refresh,
            ["The Holdfasts", "Ostrons", "Solaris United", "Future Syndicate 2099"],
        )
        top_toggles_after_refresh = [
            b.text() for b in tab._scroll_body.findChildren(QPushButton) if b.objectName() == "WsSectionToggle"
        ]
        self.assertIn("开放世界与枢纽赏金", top_toggles_after_refresh[0])
        self.assertIn("午夜电波", top_toggles_after_refresh[1])
        tab.shutdown()

    def test_fissure_favorite_and_disliked_maps_context_menu_and_persistence(self) -> None:
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QFrame, QLabel, QPushButton
        from src.settings_manager import UserSettings, load_user_settings, save_user_settings
        from src.worldstate_client import FissureInfo, WorldstateSnapshot
        from src.worldstate_tab import WorldstateTabWidget

        _ensure_qapp()
        now = datetime.now(tz=timezone.utc)
        exp = now + timedelta(minutes=45)

        def _make_snap() -> WorldstateSnapshot:
            return WorldstateSnapshot(
                fetched_at_utc=now,
                fissures=[
                    FissureInfo(
                        node="Venera (Venus)",
                        mission_type="Capture",
                        tier="Lith",
                        tier_num=1,
                        enemy="Corpus",
                        expiry_utc=exp,
                    ),
                    FissureInfo(
                        node="Ukko (Void)",
                        mission_type="Capture",
                        tier="Neo",
                        tier_num=3,
                        enemy="Orokin",
                        expiry_utc=exp,
                    ),
                    FissureInfo(
                        node="Hepit (Void)",
                        mission_type="Capture",
                        tier="Lith",
                        tier_num=1,
                        enemy="Orokin",
                        expiry_utc=exp,
                    ),
                ],
            )

        # 1. Settings persistence & mutual exclusivity
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user_settings.json"
            s = UserSettings(
                fissure_favorite_nodes=["Hepit (Void)"],
                fissure_disliked_nodes=["Hepit (Void)", "Venera (Venus)"],
            )
            self.assertEqual(s.fissure_favorite_nodes, ["Hepit (Void)"])
            self.assertEqual(s.fissure_disliked_nodes, ["Venera (Venus)"])
            save_user_settings(s, p)
            loaded = load_user_settings(p)
            self.assertEqual(loaded.fissure_favorite_nodes, ["Hepit (Void)"])
            self.assertEqual(loaded.fissure_disliked_nodes, ["Venera (Venus)"])

        # 2. UI context menu, favorite pinning, disliked hiding, mutual exclusivity, hidden toggle & refresh stability
        emitted = []
        tab = WorldstateTabWidget(initial_lang="zh_CN", auto_fetch=False)
        tab.fissure_node_prefs_changed.connect(lambda fav, dis: emitted.append((list(fav), list(dis))))
        tab._snapshot = _make_snap()
        tab.set_subview("fissures")

        def _rendered_fissure_cards() -> list:
            return [
                f for f in tab._fissure_list_container.findChildren(QFrame, "WsCard")
                if f.property("fissure_node_key")
            ]

        cards_initial = _rendered_fissure_cards()
        self.assertEqual([c.property("fissure_node_key") for c in cards_initial], ["Venera (Venus)", "Ukko (Void)", "Hepit (Void)"])
        for c in cards_initial:
            self.assertEqual(c.contextMenuPolicy(), Qt.ContextMenuPolicy.CustomContextMenu)

        # 2a. Right-click menu on Hepit (Void) -> Mark as Favorite
        m_hepit = tab._build_fissure_context_menu("Hepit (Void)")
        act_texts = [a.text() for a in m_hepit.actions()]
        self.assertIn("★ 设为喜爱地图", act_texts)
        self.assertIn("🚫 设为讨厌地图（隐藏）", act_texts)
        m_hepit.actions()[0].trigger()

        self.assertEqual(tab.fissure_favorite_nodes, ["Hepit (Void)"])
        self.assertEqual(emitted[-1], (["Hepit (Void)"], []))
        cards_fav = _rendered_fissure_cards()
        # Hepit (Void) is now pinned to top with golden ★ star
        self.assertEqual(cards_fav[0].property("fissure_node_key"), "Hepit (Void)")
        self.assertTrue(cards_fav[0].property("fissure_is_favorite"))
        star = cards_fav[0].findChild(QLabel, "FissureFavoriteStar")
        self.assertIsNotNone(star)
        self.assertEqual(star.text(), "★")

        # Menu on already-favorite Hepit (Void) shows ☆ 取消喜爱
        m_hepit_fav = tab._build_fissure_context_menu("Hepit (Void)")
        self.assertEqual(m_hepit_fav.actions()[0].text(), "☆ 取消喜爱")

        # 2b. Mark Venera (Venus) as Disliked -> hidden by default, `👁 显示已隐藏 (1)` button appears
        m_venera = tab._build_fissure_context_menu("Venera (Venus)")
        m_venera.actions()[1].trigger()
        self.assertEqual(tab.fissure_disliked_nodes, ["Venera (Venus)"])
        cards_hidden = _rendered_fissure_cards()
        self.assertEqual([c.property("fissure_node_key") for c in cards_hidden], ["Hepit (Void)", "Ukko (Void)"])

        toggle_btns = [
            b for b in tab._fissure_list_container.findChildren(QPushButton)
            if b.property("toggle_hidden_fissures")
        ]
        self.assertEqual(len(toggle_btns), 1)
        self.assertIn("显示已隐藏 (1)", toggle_btns[0].text())

        # 2c. Click `👁 显示已隐藏 (1)` -> disliked card appears at tail with 🚫 badge
        toggle_btns[0].click()
        cards_revealed = _rendered_fissure_cards()
        self.assertEqual([c.property("fissure_node_key") for c in cards_revealed], ["Hepit (Void)", "Ukko (Void)", "Venera (Venus)"])
        self.assertTrue(cards_revealed[-1].property("fissure_is_disliked"))
        self.assertIsNotNone(cards_revealed[-1].findChild(QLabel, "FissureDislikedBadge"))

        # Menu on disliked Venera (Venus) shows `👁 取消隐藏`, and marking Favorite removes it from Disliked (mutual exclusion)
        m_venera_dis = tab._build_fissure_context_menu("Venera (Venus)")
        self.assertEqual(m_venera_dis.actions()[1].text(), "👁 取消隐藏")
        m_venera_dis.actions()[0].trigger()  # Mark as Favorite
        self.assertIn("Venera (Venus)", tab.fissure_favorite_nodes)
        self.assertNotIn("Venera (Venus)", tab.fissure_disliked_nodes)

        # 2d. Mutual exclusion in reverse: mark Hepit (Void) as Disliked -> removed from Favorite
        tab._build_fissure_context_menu("Hepit (Void)").actions()[1].trigger()
        self.assertNotIn("Hepit (Void)", tab.fissure_favorite_nodes)
        self.assertIn("Hepit (Void)", tab.fissure_disliked_nodes)

        # 2e. Stable across 1s countdown ticks & manual refresh
        tab._tick_countdowns()
        tab._on_fetch_succeeded(_make_snap())
        self.assertEqual(tab.fissure_favorite_nodes, ["Venera (Venus)"])
        self.assertEqual(tab.fissure_disliked_nodes, ["Hepit (Void)"])
        cards_after_refresh = _rendered_fissure_cards()
        self.assertEqual(cards_after_refresh[0].property("fissure_node_key"), "Venera (Venus)")
        self.assertEqual(cards_after_refresh[-1].property("fissure_node_key"), "Hepit (Void)")
        tab.shutdown()

    def test_nightwave_full_localization_and_all_new_currency_icons(self) -> None:
        from PyQt6.QtWidgets import QLabel
        from src.worldstate_client import (
            localize_damage_element,
            localize_nightwave_desc,
            localize_nightwave_title,
        )
        from src.worldstate_tab import WorldstateTabWidget, load_worldstate_icon_pixmap
        from src.weekly_vendors import ValenceShopRotation, ValenceWeaponOffer

        _ensure_qapp()

        # 1. Nightwave full localization (zero [PH], zero English element leaks)
        self.assertEqual(
            localize_nightwave_title("Season Weekly Hard High Ground", "zh_CN"),
            "制高点",
        )
        self.assertEqual(
            localize_nightwave_desc("[PH] Season Weekly Hard High Ground Desc", "zh_CN"),
            "在高于敌人的位置上击杀 100 名敌人",
        )
        self.assertEqual(
            localize_nightwave_title(
                "[PH] Unknown Title",
                "zh_CN",
                unique_name="/Lotus/Types/Challenges/Seasons/WeeklyHard/SeasonWeeklyHardHighGround",
            ),
            "制高点",
        )
        self.assertEqual(
            localize_nightwave_desc("Complete 5 Nightmare missions of any type", "zh_CN"),
            "完成 5 项任意类型的噩梦任务",
        )
        self.assertEqual(
            localize_nightwave_desc("Polarize a Weapon, Companion, or Warframe (not in Simulacrum).", "zh_CN"),
            "极化任意武器、同伴或战甲（幻影装置内除外）",
        )
        self.assertEqual(
            localize_nightwave_desc("Kill 150 enemies with Electricity damage", "zh_CN"),
            "使用 电击 伤害击杀 150 名敌人",
        )
        for en_el, zh_el in (
            ("Heat", "火焰"),
            ("Cold", "冰冻"),
            ("Toxin", "毒素"),
            ("Blast", "爆炸"),
            ("Corrosive", "腐蚀"),
            ("Gas", "毒气"),
            ("Magnetic", "磁力"),
            ("Radiation", "辐射"),
            ("Viral", "病毒"),
            ("Impact", "冲击"),
            ("Puncture", "穿刺"),
            ("Slash", "切割"),
        ):
            self.assertEqual(localize_damage_element(en_el, "zh_CN"), zh_el)
        self.assertEqual(localize_nightwave_title("Air It Out", "zh_CN"), "空降支援")
        self.assertEqual(
            localize_nightwave_desc("Deploy an Air Support Charge in a Mission", "zh_CN"),
            "在任务中部署一次空中支援呼叫器",
        )
        self.assertEqual(localize_nightwave_title("Trampoline", "zh_CN"), "蹦床")
        self.assertEqual(localize_nightwave_desc("Bullet Jump 150 times", "zh_CN"), "进行 150 次旋身飞跃")
        self.assertNotIn("[PH]", localize_nightwave_desc("[PH] Some Future Placeholder Desc", "zh_CN"))

        # 2. All 13 newly added currency/resource icons load cleanly & missing icon degrades safely
        new_icons = (
            "riven_sliver",
            "pathos_clamp",
            "scuttler_husk",
            "voidplume_pinion",
            "entropic_kuva",
            "steel_essence",
            "beating_heartstrings",
            "fergolyte",
            "atramentum",
            "crimson_talent",
            "emerald_talent",
            "live_heartcell",
            "void_traces",
        )
        for key in new_icons:
            pm = load_worldstate_icon_pixmap(key, 18)
            self.assertFalse(pm.isNull(), f"Icon failed to load: {key}")
        self.assertTrue(load_worldstate_icon_pixmap("non_existent_icon_xyz", 18).isNull())

        # 3. Weekly vendors render inline currency icons in `兑换消耗` & Coda renders `live_heartcell`
        now = datetime.now(tz=timezone.utc)
        exp = now + timedelta(days=2)
        snap = parse_worldstate_payload(
            {
                "fissures": [
                    {
                        "node": "Hepit (Void)",
                        "missionType": "Capture",
                        "tier": "Lith",
                        "tierNum": 1,
                        "enemy": "Orokin",
                        "expiry": exp.isoformat().replace("+00:00", "Z"),
                    }
                ]
            },
            now=now,
        )
        snap.acrithis_items = ["Orokin Catalyst"]
        snap.coda_rotation = ValenceShopRotation(
            shop_key="coda",
            vendor_zh="埃莉诺 · 终幕武器",
            vendor_en="Eleanor · Coda Weapons",
            batch_label_zh="A 组",
            batch_label_en="Batch A",
            expiry_utc=exp,
            has_live_pct=True,
            weapons=[ValenceWeaponOffer(weapon_en="Coda Hema", weapon_zh="终幕·血肢", element_en="Heat", element_zh="火焰", bonus_pct=55.0)],
        )

        tab = WorldstateTabWidget(initial_lang="zh_CN", auto_fetch=False)
        tab._snapshot = snap
        tab.set_subview("baro_news")
        tab.toggle_all_sections()
        rendered_obj_names = {lbl.objectName() for lbl in tab._scroll_body.findChildren(QLabel)}
        for expected_key in (
            "riven_sliver",
            "pathos_clamp",
            "scuttler_husk",
            "voidplume_pinion",
            "entropic_kuva",
            "steel_essence",
            "beating_heartstrings",
            "fergolyte",
            "atramentum",
            "crimson_talent",
            "emerald_talent",
            "live_heartcell",
        ):
            self.assertIn(f"ItemIcon_{expected_key}", rendered_obj_names)

        # Void Fissures header renders `void_traces` icon
        tab.set_subview("fissures")
        fissure_obj_names = {lbl.objectName() for lbl in tab._fissure_list_container.findChildren(QLabel)}
        self.assertIn("ItemIcon_void_traces", fissure_obj_names)
        tab.shutdown()

    def test_exilus_adapter_thermia_fissure_icon_and_default_all_collapsed(self) -> None:
        from PyQt6.QtWidgets import QLabel, QPushButton
        from src.weekly_vendors import localize_calendar_reward
        from src.worldstate_client import localize_item_name

        _ensure_qapp()
        # 1. 1999 Calendar `Exilus Adapter` -> `战甲特殊功能器` + inline icon
        self.assertEqual(localize_calendar_reward("Exilus Adapter", "zh_CN"), "战甲特殊功能器")
        self.assertEqual(localize_item_name("Exilus Adapter", "zh_CN"), "战甲特殊功能器")

        # 2. Thermia Fractures 6 rewards fully localized
        thermia_cases = {
            "Buried Debts Emblem": "雪藏的恩怨徽章",
            "Amalgam Shotgun Spazz": "并合 霰弹枪弹幕",
            "Amalgam Serration": "并合 膛线",
            "Amalgam Barrel Diffusion": "并合 弹头扩散",
            "Amalgam Organ Shatter": "并合 肢解",
            "Buried Debts Sigil": "雪藏的恩怨纹章",
        }
        for en_name, zh_name in thermia_cases.items():
            self.assertEqual(localize_item_name(en_name, "zh_CN"), zh_name)

        now = datetime.now(tz=timezone.utc)
        snap = parse_worldstate_payload(_sample_worldstate_payload(now), lang="zh_CN", now=now)
        tab = WorldstateTabWidget(initial_lang="zh_CN", auto_fetch=False)
        tab.set_snapshot(snap)

        # 3. Void Fissures nav button uses local PNG icon (no emoji prefix)
        fiss_btn = tab._subview_btns["fissures"]
        self.assertEqual(fiss_btn.text(), "虚空裂缝")
        self.assertFalse(fiss_btn.icon().isNull())

        # 4. Inline icon widget for `战甲特殊功能器`
        exilus_w = tab._make_item_icon_widget("战甲特殊功能器")
        self.assertIn("ItemIcon_adapter_exilus_warframe", {l.objectName() for l in exilus_w.findChildren(QLabel)})
        self.assertIn("战甲特殊功能器", " ".join(l.text() for l in exilus_w.findChildren(QLabel)))

        # 5. All 6 subviews default to ALL collapsible sections collapsed (`[展开]`)
        for subview_key in ("overview", "fissures", "sortie", "invasions", "nightwave", "baro_news"):
            tab.set_subview(subview_key)
            toggles = [
                b.text() for b in tab._scroll_body.findChildren(QPushButton) if b.objectName() == "WsSectionToggle"
            ]
            self.assertTrue(toggles, f"Expected collapsible toggles in {subview_key}")
            for t in toggles:
                self.assertIn("[展开]", t, f"Expected collapsed toggle in {subview_key}, got: {t}")
            self.assertIn("全部展开", tab._btn_toggle_all.text())

        tab.shutdown()

    def test_weekly_claims_use_server_aligned_week_key_across_monday_boundary(self) -> None:
        from src.weekly_vendors import WeeklyVendorClaimStore, current_weekly_reset_key

        # Local clock is Sunday 23:59:30 UTC, server clock is Monday 00:00:30 UTC (+60s skew)
        server_monday = datetime(2026, 12, 7, 0, 0, 30, tzinfo=timezone.utc)
        expected_week = current_weekly_reset_key(server_monday)

        with tempfile.TemporaryDirectory() as td:
            claims_path = Path(td) / "weekly_vendor_claims.json"
            snap = parse_worldstate_payload(_sample_worldstate_payload(server_monday), lang="zh_CN", now=server_monday)
            tab = WorldstateTabWidget(initial_lang="zh_CN", auto_fetch=False)
            tab._weekly_claims = WeeklyVendorClaimStore(path=claims_path)
            tab._aligned_now_utc = lambda: server_monday  # type: ignore[method-assign]
            tab.set_snapshot(snap)
            tab.set_subview("baro_news")

            tab._on_claim_weekly_vendor("yonta_kuva")
            self.assertIn("yonta_kuva", tab._weekly_claims.claimed_ids(week_key=expected_week))

            # Switching between overview and baro_news must preserve the claim (no week-key mismatch wipe)
            tab.set_subview("overview")
            tab.set_subview("baro_news")
            self.assertIn("yonta_kuva", tab._weekly_claims.claimed_ids(week_key=expected_week))
            tab.shutdown()

    def test_tau_fissure_localization_and_fornax_syndicate_hooks(self) -> None:
        from src.worldstate_client import (
            TAU_NODE_OVERRIDES,
            localize_faction,
            localize_mission_type,
            localize_planet,
            localize_planet_node,
            localize_syndicate,
            resolve_tau_node,
        )

        _ensure_qapp()
        # 1. Official DE ExportRegions Tau nodes (Fornax 102..124 / Perita 151..156) & Convoy_defense localization
        self.assertEqual(len(TAU_NODE_OVERRIDES), 12)
        self.assertEqual(resolve_tau_node("TauNode104", "TauNode104"), ("Void Cascade (Fornax)", "Fornax Drowners"))
        self.assertEqual(resolve_tau_node("TauNode124", "TauNode124"), ("Survival (Fornax)", "Fornax Drowners"))
        self.assertEqual(resolve_tau_node("TauNode155", "TauNode155"), ("Coral (Perita)", "Sentient"))
        self.assertEqual(resolve_tau_node("TauNode156", "TauNode156"), ("Basalt (Perita)", "Sentient"))
        # Unknown future TauNode fallback still maps by Region range (100-149 Fornax, 150-199 Perita)
        self.assertEqual(resolve_tau_node("TauNode199", "TauNode199"), ("TauNode199 (Perita)", "Sentient"))
        self.assertEqual(localize_mission_type("Convoy_defense", "zh_CN"), "护送车队")
        self.assertEqual(localize_mission_type("Convoy_defense", "en_US"), "Convoy Defense")
        self.assertEqual(localize_mission_type("Racket", "zh_CN"), "黑产")
        self.assertEqual(localize_mission_type("Mayhem", "zh_CN"), "作乱")
        self.assertEqual(localize_planet("Tau", "zh_CN"), "Tau 星系")
        self.assertEqual(localize_planet("Fornax", "zh_CN"), "熔城")
        self.assertEqual(localize_planet("Perita", "zh_CN"), "佩里塔")
        self.assertEqual(localize_planet_node("Void Cascade (Fornax)", "zh_CN"), "虚空覆涌 (熔城)")
        self.assertEqual(localize_planet_node("Survival (Fornax)", "zh_CN"), "生存 (熔城)")
        self.assertEqual(localize_planet_node("Coral (Perita)", "zh_CN"), "珊瑚石 (佩里塔)")
        self.assertEqual(localize_planet_node("Basalt (Perita)", "zh_CN"), "玄武岩 (佩里塔)")
        self.assertEqual(localize_faction("Fornax Drowners", "zh_CN"), "熔城溺亡者")
        self.assertEqual(localize_syndicate("TauFornaxSyndicate", "zh_CN"), "Tau 熔城 · 集团赏金")
        self.assertEqual(localize_syndicate("TauFornaxSyndicate", "en_US"), "Tau · Fornax Syndicate")

        # 2. Extensible TAU_NODE_OVERRIDES hook works when populated
        TAU_NODE_OVERRIDES["TauNode999"] = ("终末港", "Lastbloom", "Fornax", "Fornax Drowners")
        try:
            self.assertEqual(
                resolve_tau_node("TauNode999", "TauNode999"),
                ("Lastbloom (Fornax)", "Fornax Drowners"),
            )
            self.assertEqual(localize_planet_node("Lastbloom (Fornax)", "zh_CN"), "终末港 (熔城)")
        finally:
            TAU_NODE_OVERRIDES.pop("TauNode999", None)

        # 3. Parse live-like Tau fissure + TauFornaxSyndicate rotation + tier sorting (Lith..Omnia)
        now = datetime.now(tz=timezone.utc)
        payload = _sample_worldstate_payload(now)
        payload["fissures"].extend(
            [
                {
                    "node": "TauNode156",
                    "missionType": "Convoy_defense",
                    "enemy": "TauNode156",
                    "tier": "Omnia",
                    "tierNum": 6,
                    "isHard": False,
                    "isStorm": False,
                    "expired": False,
                    "expiry": (now + timedelta(minutes=40)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                },
                {
                    "node": "Kuva Fortress",
                    "missionType": "Survival",
                    "enemy": "Grineer",
                    "tier": "Requiem",
                    "tierNum": 5,
                    "isHard": False,
                    "isStorm": False,
                    "expired": False,
                    "expiry": (now + timedelta(minutes=35)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                },
                {
                    "node": "Hepit (Void)",
                    "missionType": "Extermination",
                    "enemy": "Orokin",
                    "tier": "Meso",
                    "tierNum": 2,
                    "isHard": True,
                    "isStorm": False,
                    "expired": False,
                    "expiry": (now + timedelta(minutes=35)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                },
                {
                    "node": "Mot (Void)",
                    "missionType": "Survival",
                    "enemy": "Orokin",
                    "tier": "Neo",
                    "tierNum": 3,
                    "isHard": False,
                    "isStorm": True,
                    "expired": False,
                    "expiry": (now + timedelta(minutes=35)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                },
            ]
        )
        payload["syndicateMissions"].append(
            {
                "syndicate": "TauFornaxSyndicate",
                "activation": (now - timedelta(minutes=20)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                "expiry": (now + timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                "nodes": [],
                "jobs": [],
            }
        )
        snap = parse_worldstate_payload(payload, lang="zh_CN", now=now)
        # Verify strict tier order: Lith -> Meso -> Neo -> Axi -> Requiem -> Omnia
        live_tiers = [f.tier for f in snap.fissures if f.expiry_utc and f.expiry_utc > now]
        tier_rank = {"Lith": 1, "Meso": 2, "Neo": 3, "Axi": 4, "Requiem": 5, "Omnia": 6}
        self.assertEqual([tier_rank[t] for t in live_tiers], sorted(tier_rank[t] for t in live_tiers))

        tau_fiss = next(f for f in snap.fissures if f.node == "Basalt (Perita)")
        self.assertEqual(tau_fiss.planet, "Perita")
        self.assertTrue(tau_fiss.is_tau)
        self.assertEqual(tau_fiss.enemy, "Sentient")
        fornax_syn = next(s for s in snap.syndicates if s.syndicate == "TauFornaxSyndicate")
        self.assertEqual(fornax_syn.jobs, [])
        self.assertIsNotNone(fornax_syn.expiry_utc)

        # 4. UI renders Tau mode pill next to Void Storm, removes planet multi-select,
        # renames mission filter to 任务类型, and keeps 捕获 even when no live Capture exists
        from PyQt6.QtWidgets import QCheckBox

        tab = WorldstateTabWidget(initial_lang="zh_CN", auto_fetch=False)
        snap_no_capture = parse_worldstate_payload(
            {
                **payload,
                "fissures": [f for f in payload["fissures"] if f.get("missionType") != "Capture"],
            },
            lang="zh_CN",
            now=now,
        )
        tab.set_snapshot(snap_no_capture)
        tab.set_subview("fissures")
        tab.toggle_section("fissure_filter_box")
        tab.toggle_section("fissure_missions")
        pill_texts = [
            b.text()
            for b in tab._scroll_body.findChildren(QPushButton)
            if b.objectName() == "WsFilterPill" and b.property("fissure_filter_group") == "mode"
        ]
        self.assertEqual(pill_texts, ["全部", "普通星图", "钢铁之路", "虚空风暴", "Tau"])
        link_texts = [
            b.text() for b in tab._scroll_body.findChildren(QPushButton) if b.objectName() == "WsMiniLink"
        ]
        self.assertFalse(any("星系多选" in t for t in link_texts))
        self.assertTrue(any("任务类型" in t for t in link_texts))
        mission_pill_texts = [
            b.text()
            for b in tab._scroll_body.findChildren(QPushButton)
            if b.objectName() == "WsFilterPill" and b.property("fissure_filter_group") == "mission"
        ]
        self.assertIn("捕获", mission_pill_texts)

        # Tau mode filters strictly to Tau fissures (Perita & Fornax)
        tab._set_fissure_mode("tau")
        tau_only = tab._filter_fissures([f for f in snap_no_capture.fissures if f.expiry_utc and f.expiry_utc > now])
        self.assertEqual(len(tau_only), 1)
        self.assertEqual(tau_only[0].node, "Basalt (Perita)")

        # 5. UI renders pending TauFornaxSyndicate cleanly (no `(0)` badge, shows pending hint on expand)
        tab.set_snapshot(snap)
        tab.set_subview("nightwave")
        tab.toggle_section("sec_syndicates")
        tab.toggle_section("bounty_hub_TauFornaxSyndicate")
        hub_btns = [
            b.text()
            for b in tab._scroll_body.findChildren(QPushButton)
            if b.property("bounty_hub_key") == "TauFornaxSyndicate"
        ]
        self.assertTrue(hub_btns)
        self.assertNotIn("(0)", hub_btns[0])
        labels_txt = " ".join(l.text() for l in tab._scroll_body.findChildren(QLabel))
        self.assertIn("具体赏金任务列表待上游开放后自动展示", labels_txt)
        tab.shutdown()

        # 5. Reserved oracle hook auto-activates as soon as oracle.browse.wf returns TauFornaxSyndicate
        payload["_oracleBounties"] = {
            "expiry": int((now + timedelta(hours=2)).timestamp() * 1000),
            "bounties": {
                "TauFornaxSyndicate": [
                    {"node": "TauNode156", "missionType": "Convoy_defense", "challenge": "Kill 50 enemies"},
                ]
            },
        }
        snap_oracle = parse_worldstate_payload(payload, lang="zh_CN", now=now)
        fornax_live = next(s for s in snap_oracle.syndicates if s.syndicate == "TauFornaxSyndicate")
        self.assertEqual(len(fornax_live.jobs), 1)
        self.assertEqual(fornax_live.jobs[0].mission_type, "Convoy_defense")

    def test_official_active_missions_override_stale_warframestat_fissures(self) -> None:
        now = datetime.now(tz=timezone.utc)
        payload = _sample_worldstate_payload(now)
        # WarframeStatus has stale non-storm fissures plus 1 live Void Storm
        payload["fissures"] = [
            {
                "id": "stale_ws_1",
                "node": "Narcissus (Pluto)",
                "missionType": "Extermination",
                "enemy": "Corpus",
                "tier": "Axi",
                "tierNum": 4,
                "isHard": True,
                "isStorm": False,
                "expired": False,
                "expiry": (now + timedelta(minutes=25)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            },
            {
                "id": "storm_1",
                "node": "Flexa (Veil)",
                "missionType": "Skirmish",
                "enemy": "Grineer",
                "tier": "Axi",
                "tierNum": 4,
                "isHard": False,
                "isStorm": True,
                "expired": False,
                "expiry": (now + timedelta(minutes=30)).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
            },
        ]
        # Official DE worldState.php ActiveMissions replaces stale non-storm fissures with real-time ones
        exp_ms = int((now + timedelta(minutes=45)).timestamp() * 1000)
        payload["_officialSync"] = {
            "active_missions": [
                {
                    "id": "off_sol_1",
                    "node": "SolNode102",
                    "mission_type": "MT_INTEL",
                    "modifier": "VoidT4",
                    "hard": True,
                    "expiry_ms": exp_ms,
                },
                {
                    "id": "off_tau_1",
                    "node": "TauNode156",
                    "mission_type": "MT_CONVOY_DEFENSE",
                    "modifier": "VoidT6",
                    "hard": False,
                    "expiry_ms": exp_ms,
                },
                {
                    "id": "off_tau_2",
                    "node": "TauNode124",
                    "mission_type": "MT_SURVIVAL",
                    "modifier": "VoidT6",
                    "hard": True,
                    "expiry_ms": exp_ms,
                },
            ]
        }
        snap = parse_worldstate_payload(payload, lang="zh_CN", now=now)
        nodes = [f.node for f in snap.fissures]
        # Stale warframestat non-storm fissure must be dropped
        self.assertNotIn("Narcissus (Pluto)", nodes)
        # Newly spawned official SolNode + TauNodes + retained Void Storm must all be present
        self.assertIn("Oceanum (Pluto)", nodes)
        self.assertIn("Basalt (Perita)", nodes)
        self.assertIn("Survival (Fornax)", nodes)
        self.assertIn("Flexa (Veil)", nodes)
        from src.worldstate_client import localize_planet_node

        # Verify Chinese localization & faction mapping
        f_tau_perita = next(f for f in snap.fissures if f.node == "Basalt (Perita)")
        self.assertEqual(localize_planet_node(f_tau_perita.node, "zh_CN"), "玄武岩 (佩里塔)")
        self.assertEqual(f_tau_perita.tier, "Omnia")
        self.assertTrue(f_tau_perita.is_tau)
        f_tau_fornax = next(f for f in snap.fissures if f.node == "Survival (Fornax)")
        self.assertEqual(localize_planet_node(f_tau_fornax.node, "zh_CN"), "生存 (熔城)")
        self.assertEqual(f_tau_fornax.enemy, "Fornax Drowners")
        self.assertTrue(f_tau_fornax.is_hard)
        f_sol = next(f for f in snap.fissures if f.node == "Oceanum (Pluto)")
        self.assertEqual(f_sol.mission_type, "Spy")
        self.assertEqual(f_sol.enemy, "Corpus")
        self.assertEqual(f_sol.tier, "Axi")

    def test_tau_coral_harvest_override_and_duplicate_mission_title_dedup(self) -> None:
        from src.worldstate_client import format_mission_node_title, localize_mission_type

        now = datetime(2026, 4, 10, 12, 0, tzinfo=timezone.utc)
        exp_ms = int((now + timedelta(minutes=45)).timestamp() * 1000)

        # 1. Official ActiveMissions sends MT_DEFENSE for TauNode155 (Coral, Perita) -> Harvest (采收花粉)
        payload_official = {
            "timestamp": now.isoformat(),
            "_officialSync": {
                "active_missions": [
                    {
                        "id": "tau_coral",
                        "node": "TauNode155",
                        "mission_type": "MT_DEFENSE",
                        "modifier": "VoidT6",
                        "hard": False,
                        "expiry_ms": exp_ms,
                    },
                    {
                        "id": "tau_basalt",
                        "node": "TauNode156",
                        "mission_type": "MT_CONVOY_DEFENSE",
                        "modifier": "VoidT6",
                        "hard": True,
                        "expiry_ms": exp_ms,
                    },
                    {
                        "id": "tau_surv",
                        "node": "TauNode124",
                        "mission_type": "MT_SURVIVAL",
                        "modifier": "VoidT6",
                        "hard": False,
                        "expiry_ms": exp_ms,
                    },
                    {
                        "id": "tau_cascade",
                        "node": "TauNode104",
                        "mission_type": "MT_VOID_CASCADE",
                        "modifier": "VoidT6",
                        "hard": True,
                        "expiry_ms": exp_ms,
                    },
                ]
            },
        }
        snap = parse_worldstate_payload(payload_official, lang="zh_CN", now=now)
        by_node = {f.node: f for f in snap.fissures}
        self.assertEqual(by_node["Coral (Perita)"].mission_type, "Harvest")
        self.assertEqual(localize_mission_type(by_node["Coral (Perita)"].mission_type, "zh_CN"), "采收花粉")
        self.assertEqual(
            format_mission_node_title(by_node["Coral (Perita)"].mission_type, by_node["Coral (Perita)"].node, "zh_CN"),
            "采收花粉 · 珊瑚石 (佩里塔)",
        )
        self.assertEqual(
            format_mission_node_title(by_node["Coral (Perita)"].mission_type, by_node["Coral (Perita)"].node, "en_US"),
            "Harvest · Coral (Perita)",
        )
        self.assertEqual(
            format_mission_node_title(by_node["Basalt (Perita)"].mission_type, by_node["Basalt (Perita)"].node, "zh_CN"),
            "护送车队 · 玄武岩 (佩里塔)",
        )

        # 2. Fornax nodes where mission_type == node name must deduplicate cleanly
        self.assertEqual(
            format_mission_node_title(by_node["Survival (Fornax)"].mission_type, by_node["Survival (Fornax)"].node, "zh_CN"),
            "生存 (熔城)",
        )
        self.assertEqual(
            format_mission_node_title(by_node["Void Cascade (Fornax)"].mission_type, by_node["Void Cascade (Fornax)"].node, "zh_CN"),
            "虚空覆涌 (熔城)",
        )
        self.assertEqual(
            format_mission_node_title(by_node["Void Cascade (Fornax)"].mission_type, by_node["Void Cascade (Fornax)"].node, "en_US"),
            "Void Cascade (Fornax)",
        )
        # Non-duplicate normal Star Chart node keeps `{mission} · {node}`
        self.assertEqual(format_mission_node_title("Capture", "Hepit (Void)", "zh_CN"), "捕获 · Hepit (虚空)")

        # 3. WarframeStatus fallback payload also overrides Coral (Perita) Defense -> Harvest
        payload_ws = {
            "timestamp": now.isoformat(),
            "fissures": [
                {
                    "id": "ws_coral",
                    "node": "Coral (Perita)",
                    "missionType": "Defense",
                    "enemy": "Sentient",
                    "tier": "Omnia",
                    "tierNum": 6,
                    "isHard": False,
                    "isStorm": False,
                    "expired": False,
                    "expiry": (now + timedelta(minutes=30)).isoformat(),
                }
            ],
        }
        snap_ws = parse_worldstate_payload(payload_ws, lang="zh_CN", now=now)
        self.assertEqual(snap_ws.fissures[0].mission_type, "Harvest")

    def test_fissures_before_activation_or_expired_are_filtered_out(self) -> None:
        now = datetime(2026, 4, 10, 12, 0, tzinfo=timezone.utc)
        past_ms = int((now - timedelta(minutes=10)).timestamp() * 1000)
        future_act_ms = int((now + timedelta(minutes=5)).timestamp() * 1000)
        future_exp_ms = int((now + timedelta(minutes=45)).timestamp() * 1000)
        expired_ms = int((now - timedelta(seconds=1)).timestamp() * 1000)

        # Official ActiveMissions: keep active, drop unactivated (Activation > now) & expired (Expiry <= now)
        payload_official = {
            "timestamp": now.isoformat(),
            "_officialSync": {
                "active_missions": [
                    {
                        "id": "active_ok",
                        "node": "TauNode156",
                        "mission_type": "MT_CONVOY_DEFENSE",
                        "modifier": "VoidT6",
                        "hard": True,
                        "activation_ms": past_ms,
                        "expiry_ms": future_exp_ms,
                    },
                    {
                        "id": "future_unactivated",
                        "node": "TauNode104",
                        "mission_type": "MT_VOID_CASCADE",
                        "modifier": "VoidT6",
                        "hard": True,
                        "activation_ms": future_act_ms,
                        "expiry_ms": future_exp_ms,
                    },
                    {
                        "id": "already_expired",
                        "node": "TauNode124",
                        "mission_type": "MT_SURVIVAL",
                        "modifier": "VoidT6",
                        "hard": False,
                        "activation_ms": past_ms,
                        "expiry_ms": expired_ms,
                    },
                ]
            },
        }
        snap = parse_worldstate_payload(payload_official, lang="zh_CN", now=now)
        self.assertEqual([f.node for f in snap.fissures], ["Basalt (Perita)"])

        # WarframeStatus fallback: also drop unactivated (activation > now) & expired (expiry <= now)
        payload_ws = {
            "timestamp": now.isoformat(),
            "fissures": [
                {
                    "id": "ws_ok",
                    "node": "Hepit (Void)",
                    "missionType": "Capture",
                    "enemy": "Corrupted",
                    "tier": "Lith",
                    "tierNum": 1,
                    "isHard": False,
                    "isStorm": False,
                    "expired": False,
                    "activation": (now - timedelta(minutes=5)).isoformat(),
                    "expiry": (now + timedelta(minutes=30)).isoformat(),
                },
                {
                    "id": "ws_future",
                    "node": "Ukko (Void)",
                    "missionType": "Capture",
                    "enemy": "Corrupted",
                    "tier": "Meso",
                    "tierNum": 2,
                    "isHard": False,
                    "isStorm": False,
                    "expired": False,
                    "activation": (now + timedelta(minutes=3)).isoformat(),
                    "expiry": (now + timedelta(minutes=30)).isoformat(),
                },
                {
                    "id": "ws_expired",
                    "node": "Oxomoco (Void)",
                    "missionType": "Extermination",
                    "enemy": "Corrupted",
                    "tier": "Neo",
                    "tierNum": 3,
                    "isHard": False,
                    "isStorm": False,
                    "expired": False,
                    "activation": (now - timedelta(minutes=40)).isoformat(),
                    "expiry": (now - timedelta(seconds=5)).isoformat(),
                },
            ],
        }
        snap_ws = parse_worldstate_payload(payload_ws, lang="zh_CN", now=now)
        self.assertEqual([f.node for f in snap_ws.fissures], ["Hepit (Void)"])

    def test_favorite_fissure_maps_bypass_tier_mission_and_search_filters(self) -> None:
        from PyQt6.QtWidgets import QApplication
        from src.worldstate_client import FissureInfo, WorldstateSnapshot
        from src.worldstate_tab import WorldstateTabWidget

        _app = QApplication.instance() or QApplication([])
        now = datetime.now(tz=timezone.utc)
        exp = now + timedelta(minutes=30)
        snap = WorldstateSnapshot(
            fetched_at_utc=now,
            fissures=[
                FissureInfo(
                    node="Tuvul Commons (Zariman)",
                    mission_type="Void Cascade",
                    enemy="Grineer",
                    tier="Omnia",
                    tier_num=6,
                    is_hard=True,
                    is_storm=False,
                    expiry_utc=exp,
                ),
                FissureInfo(
                    node="Hepit (Void)",
                    mission_type="Capture",
                    enemy="Corrupted",
                    tier="Lith",
                    tier_num=1,
                    is_hard=True,
                    is_storm=False,
                    expiry_utc=exp,
                ),
                FissureInfo(
                    node="Oxomoco (Void)",
                    mission_type="Extermination",
                    enemy="Corrupted",
                    tier="Meso",
                    tier_num=2,
                    is_hard=False,
                    is_storm=False,
                    expiry_utc=exp,
                ),
            ],
        )
        tab = WorldstateTabWidget(
            initial_lang="zh_CN",
            initial_fissure_favorite_nodes=["Tuvul Commons (Zariman)", "Oxomoco (Void)"],
            auto_fetch=False,
        )
        try:
            tab._snapshot = snap
            tab._fissure_mode = "sp"
            tab._fissure_tier = "Lith"
            tab._fissure_missions = {"Capture"}
            tab._fissure_search = "Hepit"
            filtered = tab._filter_fissures(snap.fissures)
            nodes = [f.node for f in filtered]
            # SP favorite bypasses tier/mission/search filters, while non-SP favorite stays in normal mode
            self.assertIn("Tuvul Commons (Zariman)", nodes)
            self.assertIn("Hepit (Void)", nodes)
            self.assertNotIn("Oxomoco (Void)", nodes)
        finally:
            tab.shutdown()

    def test_baro_grouped_ui_zh_localization_badges_and_aligned_price_icons(self) -> None:
        from PyQt6.QtWidgets import QApplication, QFrame, QLabel
        from src.worldstate_client import (
            VoidTraderInfo,
            VoidTraderItem,
            WorldstateSnapshot,
            classify_baro_item,
            get_baro_recommendation,
            group_and_sort_baro_inventory,
            localize_baro_item_name,
        )
        from src.worldstate_tab import WorldstateTabWidget, get_worldstate_icon_path

        # 1. Verify icons exist (reusing existing ducats.png & credits.png)
        self.assertTrue(get_worldstate_icon_path("ducats").is_file())
        self.assertTrue(get_worldstate_icon_path("credits").is_file())

        # 2. Verify ZH localization for internal/previously English Baro items
        expected_zh = {
            "Liset Prop Baro Ki Teer Xenoflora Pedestal": "Baro Ki'Teer 异星植物基座",
            "Primed Magazine Warp": "弹匣增幅 Prime",
            "Crash Course": "连续冲击",
            "Scattering Inferno": "炼狱轰击",
            "Tempo Royale": "皇家节奏",
            "Tn Ribbon Staff Skin": "浮萍长棍外观",
            "Baro Stalker Badge Item": "绝望徽章",
            "Baro Treasure Box": "虚空余货（奸商盲盒）",
            "Neo O1 Relic (Intact)": "中纪 O1 遗物",
        }
        for en_name, zh_name in expected_zh.items():
            self.assertEqual(localize_baro_item_name(en_name, "zh_CN"), zh_name)

        # 3. Verify categorization, recommendation tiers, and sorting
        inv = [
            VoidTraderItem(item="Liset Prop Baro Ki Teer Xenoflora Pedestal", ducats=0, credits=1000000),
            VoidTraderItem(item="Scattering Inferno", ducats=300, credits=150000),
            VoidTraderItem(item="Primed Magazine Warp", ducats=280, credits=200000),
            VoidTraderItem(item="Primed Heated Charge", ducats=350, credits=175000),
            VoidTraderItem(item="Tempo Royale", ducats=385, credits=175000),
            VoidTraderItem(item="Prisma Skana", ducats=510, credits=175000),
            VoidTraderItem(item="Prisma Arrows", ducats=350, credits=75000),
            VoidTraderItem(item="Baro Treasure Box", ducats=0, credits=50000),
            VoidTraderItem(item="Neo O1 Relic (Intact)", ducats=125, credits=55000),
        ]
        self.assertEqual(classify_baro_item("Prisma Arrows"), "cosmetic")
        self.assertEqual(classify_baro_item("Prisma Skana"), "weapon")
        self.assertEqual(get_baro_recommendation("Primed Heated Charge", "zh_CN")[0], "must_buy")
        self.assertEqual(get_baro_recommendation("Tempo Royale", "zh_CN")[0], "recommended")
        self.assertEqual(get_baro_recommendation("Scattering Inferno", "zh_CN")[0], "avoid")
        self.assertIsNone(get_baro_recommendation("Primed Magazine Warp", "zh_CN"))
        self.assertIsNone(get_baro_recommendation("Prisma Arrows", "zh_CN"))

        groups = group_and_sort_baro_inventory(inv, lang="zh_CN")
        self.assertEqual([g[0] for g in groups], ["mod", "weapon", "utility", "cosmetic"])
        mod_order = [r["raw_en"] for r in groups[0][1]]
        self.assertEqual(
            mod_order,
            ["Primed Heated Charge", "Tempo Royale", "Primed Magazine Warp", "Scattering Inferno"],
        )

        # Bilingual search hides empty groups
        filtered_groups = group_and_sort_baro_inventory(inv, query="Tempo Royale", lang="zh_CN")
        self.assertEqual([g[0] for g in filtered_groups], ["mod"])
        self.assertEqual(len(filtered_groups[0][1]), 1)

        # 4. UI rendering test: group headers, badges, fixed-width aligned price columns
        _app = QApplication.instance() or QApplication([])
        now = datetime.now(tz=timezone.utc)
        snap = WorldstateSnapshot(
            fetched_at_utc=now,
            void_trader=VoidTraderInfo(
                character="Baro Ki'Teer",
                location="Larunda Relay (Mercury)",
                is_active=True,
                activation_utc=now - timedelta(hours=1),
                expiry_utc=now + timedelta(hours=40),
                inventory=inv,
            ),
        )
        tab = WorldstateTabWidget(
            initial_lang="zh_CN",
            initial_collapsed_sections=["expanded:sec_baro"],
            auto_fetch=False,
        )
        try:
            tab._snapshot = snap
            tab._active_subview = "baro_news"
            tab._render_current_view()

            grp_hdrs = [
                f.property("baro_group_key")
                for f in tab.findChildren(QFrame)
                if f.objectName() == "WsBaroGroupHeader"
            ]
            self.assertEqual(grp_hdrs, ["mod", "weapon", "utility", "cosmetic"])

            badges = [lbl.text() for lbl in tab.findChildren(QLabel) if lbl.objectName() == "WsBaroRecBadge"]
            self.assertIn("必买", badges)
            self.assertIn("推荐", badges)
            self.assertIn("避坑", badges)

            duc_widths = {lbl.width() for lbl in tab.findChildren(QLabel) if lbl.objectName() == "WsBaroDucatsNum"}
            cr_widths = {lbl.width() for lbl in tab.findChildren(QLabel) if lbl.objectName() == "WsBaroCreditsNum"}
            self.assertEqual(len(duc_widths), 1)
            self.assertEqual(len(cr_widths), 1)

            # Adaptive name width: on a wide window (900px), long names must NOT wrap prematurely
            tab.resize(900, 700)
            tab.show()
            _app.processEvents()
            long_lbls = [
                lbl
                for lbl in tab.findChildren(QLabel)
                if lbl.property("baro_item_name_lbl") and "异星植物基座" in lbl.text()
            ]
            self.assertEqual(len(long_lbls), 1)
            lbl_long = long_lbls[0]
            single_w = lbl_long.fontMetrics().horizontalAdvance(lbl_long.text())
            self.assertGreaterEqual(lbl_long.width(), single_w)
            self.assertLess(lbl_long.height(), lbl_long.fontMetrics().height() * 2)

            # Search filter dynamically hides empty groups
            tab._on_baro_search_edited("Baro Treasure Box")
            grp_hdrs_filtered = [
                f.property("baro_group_key")
                for f in tab.findChildren(QFrame)
                if f.objectName() == "WsBaroGroupHeader"
            ]
            self.assertEqual(grp_hdrs_filtered, ["utility"])
        finally:
            tab.shutdown()

    def test_baro_owned_marking_auto_hide_group_collapse_and_persistence(self) -> None:
        from PyQt6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton, QWidget
        from src.settings_manager import UserSettings, load_user_settings, save_user_settings
        from src.worldstate_client import (
            VoidTraderInfo,
            VoidTraderItem,
            WorldstateSnapshot,
            baro_item_stable_id,
            parse_worldstate_payload,
        )
        from src.worldstate_tab import WorldstateTabWidget

        # 1. Stable ID prefers uniqueName, falls back to normalized lowercase English (never ZH)
        self.assertEqual(
            baro_item_stable_id("Primed Heated Charge", "/Lotus/Upgrades/Mods/Pistol/Expert/WeaponFireDamageModExpert"),
            "/Lotus/Upgrades/Mods/Pistol/Expert/WeaponFireDamageModExpert",
        )
        self.assertEqual(
            baro_item_stable_id("  Liset Prop   Baro Ki Teer Xenoflora Pedestal "),
            "liset prop baro ki teer xenoflora pedestal",
        )

        # 2. Payload parsing preserves uniqueName
        now = datetime.now(tz=timezone.utc)
        raw_payload = {
            "voidTrader": {
                "character": "Baro Ki'Teer",
                "location": "Larunda Relay (Mercury)",
                "active": True,
                "activation": (now - timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
                "expiry": (now + timedelta(hours=40)).isoformat().replace("+00:00", "Z"),
                "inventory": [
                    {
                        "item": "Primed Heated Charge",
                        "uniqueName": "/Lotus/Upgrades/Mods/Pistol/Expert/WeaponFireDamageModExpert",
                        "ducats": 350,
                        "credits": 175000,
                    },
                    {
                        "item": "Liset Prop Baro Ki Teer Xenoflora Pedestal",
                        "ducats": 0,
                        "credits": 1000000,
                    },
                    {
                        "item": "Prisma Arrows",
                        "uniqueName": "/Lotus/Upgrades/Skins/Arrow/PrismaArrowSkin",
                        "ducats": 350,
                        "credits": 75000,
                    },
                ],
            }
        }
        snap = parse_worldstate_payload(raw_payload, lang="zh_CN")
        assert snap.void_trader is not None
        self.assertEqual(
            snap.void_trader.inventory[0].unique_name,
            "/Lotus/Upgrades/Mods/Pistol/Expert/WeaponFireDamageModExpert",
        )
        self.assertEqual(snap.void_trader.inventory[1].unique_name, "")

        # 3. Settings persistence roundtrip (default baro_hide_owned=True)
        with tempfile.TemporaryDirectory() as tmpdir:
            cfg_path = Path(tmpdir) / "user_settings.json"
            s0 = UserSettings()
            self.assertTrue(s0.baro_hide_owned)
            self.assertEqual(s0.baro_owned_items, [])

            _app = QApplication.instance() or QApplication([])
            emitted: List[tuple] = []
            tab = WorldstateTabWidget(
                initial_lang="zh_CN",
                initial_collapsed_sections=["expanded:sec_baro"],
                initial_baro_owned_items=[],
                initial_baro_hide_owned=True,
                auto_fetch=False,
            )
            tab.baro_owned_prefs_changed.connect(lambda items, hide: emitted.append((list(items), bool(hide))))
            try:
                tab._snapshot = snap
                tab._active_subview = "baro_news"
                tab._render_current_view()

                # Mark one cosmetic item ("Prisma Arrows") as owned
                own_btns = [
                    b for b in tab.findChildren(QPushButton)
                    if b.objectName() == "WsBaroOwnedBtn" and b.property("baro_item_en") == "Prisma Arrows"
                ]
                self.assertEqual(len(own_btns), 1)
                own_btns[0].click()
                _app.processEvents()

                # Signal emitted with stable uniqueName (not Chinese)
                self.assertTrue(emitted)
                saved_items, saved_hide = emitted[-1]
                self.assertEqual(saved_items, ["/Lotus/Upgrades/Skins/Arrow/PrismaArrowSkin"])
                self.assertTrue(saved_hide)

                # Top summary & group header reflect 1 hidden item
                sum_lbl = tab.findChild(QLabel, "WsBaroHiddenSummary")
                self.assertIsNotNone(sum_lbl)
                self.assertIn("已隐藏 1 项", sum_lbl.text())
                cos_hdr = [
                    b for b in tab.findChildren(QPushButton)
                    if b.objectName() == "WsBaroGroupToggleBtn" and b.property("baro_group_key") == "cosmetic"
                ][0]
                self.assertIn("显示 1 / 2 · 已隐藏 1 项", cos_hdr.text())

                # Mark the second cosmetic item too -> 0 / 2 visible, only header + expand bar remain
                own_ped = [
                    b for b in tab.findChildren(QPushButton)
                    if b.objectName() == "WsBaroOwnedBtn"
                    and b.property("baro_item_en") == "Liset Prop Baro Ki Teer Xenoflora Pedestal"
                ][0]
                own_ped.click()
                _app.processEvents()

                cos_rows_hidden = [
                    w for w in tab.findChildren(QWidget)
                    if w.property("baro_category") == "cosmetic" and w.property("baro_item_en")
                ]
                self.assertEqual(cos_rows_hidden, [])
                exp_btns = [
                    b for b in tab.findChildren(QPushButton)
                    if b.objectName() == "WsBaroExpandHiddenBtn" and b.property("baro_expand_group") == "cosmetic"
                ]
                self.assertEqual(len(exp_btns), 1)
                self.assertIn("+ 展开 2 项已隐藏物品", exp_btns[0].text())

                # Save to disk and simulate app restart with a fresh tab
                s1 = UserSettings(
                    baro_owned_items=emitted[-1][0],
                    baro_hide_owned=emitted[-1][1],
                )
                save_user_settings(s1, cfg_path)
                reloaded = load_user_settings(cfg_path)
                self.assertEqual(sorted(reloaded.baro_owned_items), sorted(emitted[-1][0]))
                self.assertTrue(reloaded.baro_hide_owned)
            finally:
                tab.shutdown()

            tab2 = WorldstateTabWidget(
                initial_lang="zh_CN",
                initial_collapsed_sections=["expanded:sec_baro"],
                initial_baro_owned_items=reloaded.baro_owned_items,
                initial_baro_hide_owned=reloaded.baro_hide_owned,
                auto_fetch=False,
            )
            try:
                tab2._snapshot = snap
                tab2._active_subview = "baro_news"
                tab2._render_current_view()

                # Still hidden after restart
                cos_rows_after = [
                    w for w in tab2.findChildren(QWidget)
                    if w.property("baro_category") == "cosmetic" and w.property("baro_item_en")
                ]
                self.assertEqual(cos_rows_after, [])

                # Click "+ 展开 2 项已隐藏物品" -> dimmed rows appear inline
                exp_btn2 = [
                    b for b in tab2.findChildren(QPushButton)
                    if b.objectName() == "WsBaroExpandHiddenBtn" and b.property("baro_expand_group") == "cosmetic"
                ][0]
                exp_btn2.click()
                _app.processEvents()
                dimmed_rows = [
                    w for w in tab2.findChildren(QWidget)
                    if w.property("baro_category") == "cosmetic" and w.property("baro_dimmed") is True
                ]
                self.assertEqual(len(dimmed_rows), 2)

                # Unmark "Prisma Arrows" directly from inline expanded view -> becomes unowned & visible
                unmark_btn = [
                    b for b in tab2.findChildren(QPushButton)
                    if b.objectName() == "WsBaroOwnedBtn" and b.property("baro_item_en") == "Prisma Arrows"
                ][0]
                unmark_btn.click()
                _app.processEvents()
                self.assertNotIn("/Lotus/Upgrades/Skins/Arrow/PrismaArrowSkin", tab2._baro_owned_items)

                # Click group header -> collapses entire cosmetic group (no rows and no expand bar)
                cos_hdr2 = [
                    b for b in tab2.findChildren(QPushButton)
                    if b.objectName() == "WsBaroGroupToggleBtn" and b.property("baro_group_key") == "cosmetic"
                ][0]
                cos_hdr2.click()
                _app.processEvents()
                self.assertIn("cosmetic", tab2._baro_collapsed_groups)
                self.assertEqual(
                    [w for w in tab2.findChildren(QWidget) if w.property("baro_category") == "cosmetic" and w.property("baro_item_en")],
                    [],
                )

                # Uncollapse and uncheck "隐藏已拥有" -> owned items show dimmed, summary hidden
                cos_hdr3 = [
                    b for b in tab2.findChildren(QPushButton)
                    if b.objectName() == "WsBaroGroupToggleBtn" and b.property("baro_group_key") == "cosmetic"
                ][0]
                cos_hdr3.click()
                _app.processEvents()
                chk_hide = tab2.findChild(QCheckBox, "WsBaroHideOwnedChk")
                self.assertIsNotNone(chk_hide)
                chk_hide.setChecked(False)
                _app.processEvents()
                self.assertFalse(tab2._baro_hide_owned)
                sum_lbl2 = tab2.findChild(QLabel, "WsBaroHiddenSummary")
                self.assertTrue(sum_lbl2.isHidden())
                dimmed_after_unhide = [
                    w for w in tab2.findChildren(QWidget)
                    if w.property("baro_category") == "cosmetic" and w.property("baro_dimmed") is True
                ]
                self.assertEqual(len(dimmed_after_unhide), 1)

                # Layout alignment & non-premature-wrap check on wide window (900px)
                tab2.resize(900, 700)
                tab2.show()
                _app.processEvents()
                own_widths = {
                    b.width() for b in tab2.findChildren(QPushButton) if b.objectName() == "WsBaroOwnedBtn"
                }
                self.assertEqual(own_widths, {18})
                long_lbls = [
                    lbl for lbl in tab2.findChildren(QLabel)
                    if lbl.property("baro_item_name_lbl") and "异星植物基座" in lbl.text()
                ]
                self.assertEqual(len(long_lbls), 1)
                self.assertLess(long_lbls[0].height(), long_lbls[0].fontMetrics().height() * 2)
            finally:
                tab2.shutdown()

    def test_baro_scroll_position_preserved_on_owned_toggle_and_expand_hidden(self) -> None:
        from PyQt6.QtWidgets import QApplication, QPushButton
        from src.worldstate_client import VoidTraderInfo, VoidTraderItem, WorldstateSnapshot
        from src.worldstate_tab import WorldstateTabWidget

        _app = QApplication.instance() or QApplication([])
        now = datetime.now(tz=timezone.utc)
        # Build a tall Baro inventory (10 mods + 18 cosmetics) so the scroll area has substantial scroll range
        inv = [
            VoidTraderItem(item=f"Primed Test Mod {i}", ducats=300 + i, credits=150000, unique_name=f"/Mod/{i}")
            for i in range(10)
        ] + [
            VoidTraderItem(
                item=f"Ki'Teer Cosmetic Pedestal {i}",
                ducats=100 + i,
                credits=100000,
                unique_name=f"/Cosmetic/{i}",
            )
            for i in range(18)
        ]
        owned_initial = [f"/Cosmetic/{i}" for i in range(12, 18)]
        snap = WorldstateSnapshot(
            fetched_at_utc=now,
            void_trader=VoidTraderInfo(
                character="Baro Ki'Teer",
                location="Larunda Relay (Mercury)",
                is_active=True,
                activation_utc=now - timedelta(hours=1),
                expiry_utc=now + timedelta(hours=40),
                inventory=inv,
            ),
        )
        tab = WorldstateTabWidget(
            initial_lang="zh_CN",
            initial_collapsed_sections=["expanded:sec_baro"],
            initial_baro_owned_items=owned_initial,
            initial_baro_hide_owned=True,
            auto_fetch=False,
        )
        try:
            tab.resize(640, 420)
            tab._snapshot = snap
            tab._active_subview = "baro_news"
            tab._render_current_view()
            tab.show()
            _app.processEvents()

            sb = tab._scroll_area.verticalScrollBar()
            self.assertGreater(sb.maximum(), 150)

            # Scroll to bottom and click "+ 展开 6 项已隐藏物品" with focus on that button
            target_scroll = sb.maximum()
            sb.setValue(target_scroll)
            _app.processEvents()
            exp_btn = [
                b for b in tab.findChildren(QPushButton)
                if b.objectName() == "WsBaroExpandHiddenBtn" and b.property("baro_expand_group") == "cosmetic"
            ][0]
            exp_btn.setFocus()
            exp_btn.click()
            _app.processEvents()
            _app.processEvents()
            # Must stay at the exact saved pixel offset (since list grew, target_scroll <= new max)
            self.assertEqual(sb.value(), target_scroll)

            # Now scroll down to the newly expanded bottom and mark an item as owned
            bottom_scroll = sb.maximum() - 20
            sb.setValue(bottom_scroll)
            _app.processEvents()
            own_btn = [
                b for b in tab.findChildren(QPushButton)
                if b.objectName() == "WsBaroOwnedBtn" and b.property("baro_item_id") == "/Cosmetic/11"
            ][0]
            own_btn.setFocus()
            own_btn.click()
            _app.processEvents()
            _app.processEvents()
            expected_after_mark = min(bottom_scroll, sb.maximum())
            self.assertGreater(sb.value(), 100)
            self.assertEqual(sb.value(), expected_after_mark)

            # Switching subview right after a Baro click cancels pending restore timers and lands at 0
            tab.set_subview("overview")
            _app.processEvents()
            _app.processEvents()
            self.assertIsNone(tab._baro_items_container)
            self.assertFalse(tab._baro_scroll_restore_timer.isActive())
            self.assertEqual(sb.value(), 0)
        finally:
            tab.shutdown()

    def test_fissure_multiselect_filters_or_within_and_across(self):
        from PyQt6.QtCore import Qt
        from PyQt6.QtWidgets import QApplication, QPushButton
        from src.worldstate_client import FissureInfo, WorldstateSnapshot
        from src.worldstate_tab import WorldstateTabWidget

        _app = QApplication.instance() or QApplication([])
        now = datetime.now(tz=timezone.utc)
        exp = now + timedelta(minutes=45)
        fissures = [
            FissureInfo(node="Hepit (Void)", mission_type="Capture", tier="Lith", tier_num=1, enemy="Corrupted", expiry_utc=exp, is_hard=False, is_storm=False),
            FissureInfo(node="Oxomoco (Void)", mission_type="Extermination", tier="Axi", tier_num=4, enemy="Corrupted", expiry_utc=exp, is_hard=True, is_storm=False),
            FissureInfo(node="Hydron (Sedna)", mission_type="Defense", tier="Neo", tier_num=3, enemy="Grineer", expiry_utc=exp, is_hard=True, is_storm=False),
            FissureInfo(node="Flexa (Veil)", mission_type="Skirmish", tier="Axi", tier_num=4, enemy="Grineer", expiry_utc=exp, is_hard=False, is_storm=True),
        ]
        snap = WorldstateSnapshot(fetched_at_utc=now, fissures=fissures)
        tab = WorldstateTabWidget(
            initial_lang="zh_CN",
            initial_collapsed_sections=["expanded:fissure_filter_box", "expanded:fissure_missions"],
            auto_fetch=False,
        )
        try:
            tab._snapshot = snap
            tab._active_subview = "fissures"
            tab._render_current_view()

            # All WsFilterPill buttons must be checkable & NoFocus
            pills = [b for b in tab.findChildren(QPushButton) if b.objectName() == "WsFilterPill"]
            self.assertGreater(len(pills), 10)
            for p in pills:
                self.assertTrue(p.isCheckable())
                self.assertEqual(p.focusPolicy(), Qt.FocusPolicy.NoFocus)

            # Empty sets = All
            self.assertEqual(len(tab._filter_fissures(fissures)), 4)

            # Multi-select modes (OR within dimension): normal + storm -> Hepit, Flexa
            tab._toggle_fissure_mode("normal")
            tab._toggle_fissure_mode("storm")
            self.assertEqual({f.node for f in tab._filter_fissures(fissures)}, {"Hepit (Void)", "Flexa (Veil)"})

            # Add multi-select tiers (AND across dimensions, OR within tiers): Lith + Axi -> still Hepit, Flexa
            tab._toggle_fissure_tier("Lith")
            tab._toggle_fissure_tier("Axi")
            self.assertEqual({f.node for f in tab._filter_fissures(fissures)}, {"Hepit (Void)", "Flexa (Veil)"})

            # Narrow by missions (OR within missions): Capture + Extermination -> only Hepit
            tab._toggle_fissure_mission("Capture", True)
            tab._toggle_fissure_mission("Extermination", True)
            self.assertEqual({f.node for f in tab._filter_fissures(fissures)}, {"Hepit (Void)"})

            # Add sp mode -> now Hepit (normal/Lith/Capture) and Oxomoco (sp/Axi/Extermination) both match!
            tab._toggle_fissure_mode("sp")
            self.assertEqual({f.node for f in tab._filter_fissures(fissures)}, {"Hepit (Void)", "Oxomoco (Void)"})

            # Summary tags reflect all active multi-select selections
            tags = tab._active_fissure_filter_tags()
            self.assertIn("普通星图", tags)
            self.assertIn("钢铁之路", tags)
            self.assertIn("古纪", tags)
            self.assertIn("后纪", tags)
            self.assertIn("捕获", tags)
            self.assertIn("歼灭", tags)

            # Persistence round-trip
            exported = tab.export_fissure_filters()
            self.assertEqual(exported["modes"], ["normal", "sp", "storm"])
            self.assertEqual(exported["tiers"], ["Lith", "Axi"])
            self.assertEqual(exported["missions"], ["Capture", "Extermination"])

            tab._reset_fissure_filters()
            self.assertEqual(len(tab._filter_fissures(fissures)), 4)
            self.assertEqual(tab._active_fissure_filter_tags(), [])

            tab.apply_saved_preferences(fissure_filters=exported)
            self.assertEqual({f.node for f in tab._filter_fissures(fissures)}, {"Hepit (Void)", "Oxomoco (Void)"})
        finally:
            tab.shutdown()


if __name__ == "__main__":
    unittest.main()
