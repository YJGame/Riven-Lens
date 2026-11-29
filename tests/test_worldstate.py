"""Unit tests for Warframe Live Worldstate client, localization, cache, fallback, and UI Tab."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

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


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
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
        self.assertIn("蓝土豆", localize_item_name("Orokin Catalyst Blueprint", "zh_CN"))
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

        snap = parse_worldstate_payload(_sample_worldstate_payload(now), lang="zh_CN")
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
            self.assertEqual(len(calls), 2)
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
        snap = parse_worldstate_payload(_sample_worldstate_payload(now), lang="zh_CN")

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
        shard_icons = [w for w in tab.findChildren(QLabel) if w.objectName() == "ArchonShardIcon"]
        self.assertEqual(len(shard_icons), 1)
        self.assertEqual(len(tab.findChildren(FactionIconWidget)), 0)
        self.assertFalse(any("执刑官源力石" in l.text() for l in tab.findChildren(QLabel)))
        self.assertTrue(any("侵蚀感官" in l.text() for l in tab.findChildren(QLabel)))
        self.assertTrue(any("剧毒坦克" in l.text() for l in tab.findChildren(QLabel)))

        # Verify framed individual bounty boxes + official challenge text & rewards in Nightwave & Bounties view
        tab.set_subview("nightwave")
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

        # 3. Fine-grained fissure filters (auto-hides expired StaleNode, supports planet & mission multi-select + keyword search)
        tab.set_subview("fissures")
        live = [f for f in snap.fissures if not is_expired(f.expiry_utc, now=now)]
        self.assertEqual(len(live), 3)  # StaleNode auto-filtered!
        self.assertEqual(len(tab._filter_fissures(live)), 3)

        # Multi-select Planets (Void + Lua -> 2 matches; Void only -> 1 match)
        tab._toggle_fissure_planet("Void", True)
        self.assertEqual(len(tab._filter_fissures(live)), 1)
        tab._toggle_fissure_planet("Lua", True)
        self.assertEqual(len(tab._filter_fissures(live)), 2)

        # Multi-select Missions layered with Planets (Disruption -> narrows to Apollo/Lua only)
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
        panel._worldstate_tab._toggle_fissure_planet("Void", True)
        self.assertEqual(len(emitted_prefs), 1)
        self.assertEqual(emitted_prefs[0][1]["planets"], ["Void"])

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

        # 1. One-click Collapse All / Expand All + persistence signal
        state_events = []
        tab = WorldstateTabWidget(
            initial_lang="zh_CN",
            auto_fetch=False,
            initial_collapsed_sections=["ov_baro"],
        )
        tab.state_changed.connect(lambda cols, al: state_events.append((cols, al)))
        tab.set_snapshot(snap)
        self.assertTrue(tab.is_section_collapsed("ov_baro"))
        self.assertIn("全部收起", tab._btn_toggle_all.text())

        # Click Collapse All -> every visible overview section collapses & button flips to Expand All
        tab.toggle_all_sections()
        self.assertIn("全部展开", tab._btn_toggle_all.text())
        self.assertTrue(tab.is_section_collapsed("ov_cycles"))
        self.assertTrue(tab.is_section_collapsed("ov_summary"))
        self.assertEqual(len(state_events), 1)
        self.assertIn("ov_cycles", state_events[-1][0])

        # Click Expand All -> every visible overview section expands cleanly
        tab.toggle_all_sections()
        self.assertIn("全部收起", tab._btn_toggle_all.text())
        self.assertFalse(tab.is_section_collapsed("ov_cycles"))
        self.assertFalse(tab.is_section_collapsed("ov_baro"))

        # Nested symmetry test on Nightwave & Bounties sub-view
        tab.set_subview("nightwave")
        tab.toggle_all_sections()
        self.assertTrue(tab.is_section_collapsed("sec_syndicates"))
        self.assertIn("全部展开", tab._btn_toggle_all.text())
        tab.toggle_all_sections()
        self.assertFalse(tab.is_section_collapsed("sec_syndicates"))
        for syn in snap.syndicates:
            self.assertFalse(tab.is_section_collapsed(f"bounty_hub_{syn.syndicate}"))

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


if __name__ == "__main__":
    unittest.main()
