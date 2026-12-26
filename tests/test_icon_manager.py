"""Unit tests for Phase 1.5 `src/icon_manager.py` (Text Icons + click-to-preview, zero disk cache)."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import List, Optional

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QBuffer, QByteArray, QCoreApplication, QIODevice, QPointF, Qt
from PyQt6.QtGui import QColor, QImage, QMouseEvent
from PyQt6.QtWidgets import QApplication

from src.data_updater import extract_wm_item_thumb, resolve_icon_category
from src.icon_manager import (
    DEFAULT_MEMORY_LRU_CAPACITY,
    WFCD_CDN_BASE_URL,
    WM_ASSET_BASE_URL,
    IconManager,
    _resolve_wiki_api_image_url,
    infer_item_category_key,
    normalize_wiki_title,
)
from src.relic_prices import save_wm_items_dict_from_v2


def _make_sample_png(width: int = 240, height: int = 180, color: str = "#FFAA33") -> bytes:
    img = QImage(width, height, QImage.Format.Format_ARGB32)
    img.fill(QColor(color))
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    buf.close()
    return bytes(ba.data())


def _pump_events_until(predicate, timeout_sec: float = 3.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.015)
    QCoreApplication.processEvents()
    return bool(predicate())


class TestIconManagerPhase15(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls._app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_bundled_20_text_icons_32px_and_under_200kb(self) -> None:
        project_root = Path(__file__).resolve().parent.parent
        icons_dir = project_root / "data" / "icons"
        expected_icons = (
            # 17 exact Wiki Text_Icons <TAG> entries (Phase 1.7)
            "arcane.png",
            "warframe.png",
            "sentinel.png",
            "archwing.png",
            "rifle.png",
            "shotgun.png",
            "bow.png",
            "pistol.png",
            "melee.png",
            "modular.png",
            "amp.png",
            "operator.png",
            "relic_lith.png",
            "relic_meso.png",
            "relic_neo.png",
            "relic_axi.png",
            "relic_requiem.png",
            # Currencies, consumables & general categories (12)
            "platinum.png",
            "ducats.png",
            "credits.png",
            "aya.png",
            "steel_essence.png",
            "forma.png",
            "orokin_catalyst.png",
            "orokin_reactor.png",
            "mod.png",
            "cosmetic.png",
            "loot.png",
            "default.png",
            # Navigation monochrome icons (Void <DT_RADIANT>, Khra, Worldstate, Relic, Orders, Search, Codex, Arbitration, Wishlist)
            "void_fissure.png",
            "world_time.png",
            "nav_worldstate.png",
            "nav_relic.png",
            "nav_orders.png",
            "nav_search.png",
            "nav_codex.png",
            "nav_arbitration.png",
            "nav_wishlist.png",
            "nav_settings.png",
            "ws_invasions.png",
            "ws_weekly.png",
            "vendor_news.png",
        )
        total_bytes = 0
        for name in expected_icons:
            p = icons_dir / name
            self.assertTrue(p.is_file(), f"Missing static Text Icon: {p}")
            total_bytes += p.stat().st_size
            img = QImage(str(p))
            self.assertFalse(img.isNull(), f"Corrupt static Text Icon: {p}")
            self.assertEqual((img.width(), img.height()), (32, 32), f"Expected 32x32 for {name}")
            # Ensure icon is legible on dark themes (no pure-black / near-invisible silhouettes)
            lum_sum = 0.0
            opaque_cnt = 0
            for y in range(img.height()):
                for x in range(img.width()):
                    c = img.pixelColor(x, y)
                    if c.alpha() > 30:
                        lum_sum += 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
                        opaque_cnt += 1
            self.assertGreater(opaque_cnt, 0, f"Empty transparent icon: {name}")
            self.assertGreaterEqual(
                lum_sum / opaque_cnt,
                75.0,
                f"Icon {name} is too dark for dark themes (avg_lum={lum_sum / opaque_cnt:.1f})",
            )
        self.assertLessEqual(total_bytes, 200 * 1024, f"Total Text Icons size {total_bytes} exceeded 200KB")

        # Verify zero-network get_text_icon lookup + aliases
        mgr = IconManager(fetcher=lambda _u, _t: (_ for _ in ()).throw(AssertionError("No network expected")))
        try:
            for key in ("platinum", "ducats", "lith", "omnia", "warframe", "weapon", "mod", "arcane", "cosmetic", "resource"):
                pm = mgr.get_text_icon(key, size=20)
                self.assertFalse(pm.isNull())
                self.assertLessEqual(pm.width(), 20)
                self.assertLessEqual(pm.height(), 20)
        finally:
            mgr.shutdown()

    def test_multi_source_url_priority_and_wiki_hd_upgrade(self) -> None:
        mgr = IconManager()
        try:
            mgr.register_wm_thumb(
                slug="arcane_energize",
                en_name="Arcane Energize",
                zh_name="赋能·充沛",
                thumb="items/images/en/thumbs/arcane_energize.png",
            )
            urls = mgr.resolve_candidate_urls(
                slug="arcane_energize",
                en_name="Arcane Energize",
                image_name="arcane-energize.png",
                image_url="https://wiki.warframe.com/images/thumb/ArcaneEnergize.png/128px-ArcaneEnergize.png",
            )
            self.assertEqual(urls[0], f"{WM_ASSET_BASE_URL}items/images/en/thumbs/arcane_energize.png")
            self.assertEqual(urls[1], f"{WFCD_CDN_BASE_URL}arcane-energize.png")
            self.assertEqual(
                urls[2],
                "https://wiki.warframe.com/images/thumb/ArcaneEnergize.png/300px-ArcaneEnergize.png",
            )
            self.assertEqual(
                urls[3],
                "https://wiki.warframe.com/images/thumb/ArcaneEnergize.png/128px-ArcaneEnergize.png",
            )
            self.assertEqual(urls[4], "wiki_api://Arcane Energize")
        finally:
            mgr.shutdown()

    def test_pure_memory_lru_eviction_and_zero_disk_cache(self) -> None:
        self.assertEqual(DEFAULT_MEMORY_LRU_CAPACITY, 30)
        sample_png = _make_sample_png(220, 220, "#33CC99")
        fetch_calls: List[str] = []

        def fake_fetcher(url: str, timeout: int) -> Optional[bytes]:
            fetch_calls.append(url)
            return sample_png

        # Use small cap=3 to verify strict LRU eviction & zero disk writes
        mgr = IconManager(max_memory_items=3, fetcher=fake_fetcher)
        project_icon_cache = Path(__file__).resolve().parent.parent / "data" / "icon_cache"
        before_exists = project_icon_cache.exists()
        try:
            loaded: List[str] = []
            mgr.preview_loaded.connect(lambda k, _pm: loaded.append(k))

            for idx in range(4):
                mgr.show_preview(
                    anchor=None,
                    item_name=f"Item {idx}",
                    slug=f"item_{idx}",
                    image_url=f"https://example.test/item_{idx}.png",
                )
                self.assertTrue(_pump_events_until(lambda target=idx + 1: len(loaded) >= target))

            # Memory LRU must strictly cap at max_memory_items=3
            self.assertEqual(mgr.memory_cache_size, 3)
            self.assertEqual(len(fetch_calls), 4)

            # Re-opening item_3 (still in LRU) -> zero extra network call
            mgr.show_preview(
                anchor=None,
                item_name="Item 3",
                slug="item_3",
                image_url="https://example.test/item_3.png",
            )
            QCoreApplication.processEvents()
            self.assertEqual(len(fetch_calls), 4)

            # Re-opening item_0 (evicted by LRU) -> triggers a fresh fetch
            mgr.show_preview(
                anchor=None,
                item_name="Item 0",
                slug="item_0",
                image_url="https://example.test/item_0.png",
            )
            self.assertTrue(_pump_events_until(lambda: len(fetch_calls) == 5))
            self.assertEqual(mgr.memory_cache_size, 3)

            # Zero disk cache written
            if not before_exists:
                self.assertFalse(project_icon_cache.exists())
        finally:
            mgr.shutdown()

    def test_click_trigger_and_safe_shutdown(self) -> None:
        sample_png = _make_sample_png(200, 200, "#6699FF")
        started = threading.Event()
        release = threading.Event()

        def slow_fetcher(url: str, timeout: int) -> Optional[bytes]:
            started.set()
            release.wait(timeout=1.0)
            return sample_png

        mgr = IconManager(max_memory_items=30, fetcher=slow_fetcher)
        ic = mgr.create_clickable_icon(
            "resource",
            "氩结晶",
            image_url="https://example.test/argon.png",
            wiki_name="Argon Crystal",
            size=20,
            lang="zh_CN",
        )
        self.assertEqual(ic.width(), 20)
        self.assertEqual(ic.height(), 20)
        self.assertEqual(ic.cursor().shape(), Qt.CursorShape.PointingHandCursor)
        self.assertIn("点击预览大图", ic.toolTip())

        # Before click: no fetch started, no popup visible
        self.assertFalse(started.is_set())

        # Simulate left click on the icon
        ev = QMouseEvent(
            QMouseEvent.Type.MouseButtonPress,
            QPointF(10.0, 10.0),
            Qt.MouseButton.LeftButton,
            Qt.MouseButton.LeftButton,
            Qt.KeyboardModifier.NoModifier,
        )
        ic.mousePressEvent(ev)
        self.assertTrue(started.wait(timeout=1.0))
        self.assertIsNotNone(mgr._popup)

        # Safe shutdown while worker is active
        release.set()
        mgr.shutdown(timeout_ms=1500)
        self.assertTrue(mgr.is_shut_down)
        self.assertEqual(mgr.memory_cache_size, 0)
        self.assertIsNone(mgr._popup)

    def test_resolve_icon_category_official_tags_and_no_weapon_fallback(self) -> None:
        # Phase 1.7 exact assertions
        self.assertEqual(resolve_icon_category(["arcane_enhancement"], "Arcane Energize"), "arcane")
        self.assertEqual(resolve_icon_category(["blueprint"], "Vitrica Prime Blueprint"), "modular")
        self.assertEqual(resolve_icon_category(["component"], "Vitrica Prime Handle"), "modular")
        self.assertEqual(resolve_icon_category(["weapon", "melee", "component"], "Vitrica Prime Handle"), "modular")
        self.assertEqual(resolve_icon_category(["warframe", "component"], "Ash Prime Chassis Blueprint"), "modular")
        self.assertEqual(resolve_icon_category(["warframe", "set"], "Ash Prime Set"), "warframe")
        self.assertEqual(resolve_icon_category(["mod"], "Augur Message"), "mod")
        self.assertEqual(resolve_icon_category(["mod"], "Primed Flow"), "mod")
        self.assertEqual(resolve_icon_category(["sentinel", "set"], "Dethcube Prime Set"), "sentinel")
        self.assertEqual(resolve_icon_category(["archwing", "set"], "Odonata Prime Set"), "archwing")
        self.assertEqual(resolve_icon_category(["landing_craft", "set"], "Parallax Set"), "cosmetic")

        # Weapon set subdivision
        self.assertEqual(resolve_icon_category(["weapon", "secondary", "set"], "Vesper 77 Set"), "pistol")
        self.assertEqual(resolve_icon_category(["weapon", "primary", "set"], "Paris Prime Set"), "bow")
        self.assertEqual(resolve_icon_category(["weapon", "primary", "set"], "Strun Prime Set"), "shotgun")
        self.assertEqual(resolve_icon_category(["weapon", "melee", "set"], "Orthos Prime Set"), "melee")
        self.assertEqual(resolve_icon_category(["weapon", "primary", "set"], "Soma Prime Set"), "rifle")

        # Unified Fissure <PROJECTION_*> relic family
        self.assertEqual(resolve_icon_category(["relic"], "Lith A1 Relic"), "relic_lith")
        self.assertEqual(resolve_icon_category(["relic"], "Meso B1 Relic"), "relic_meso")
        self.assertEqual(resolve_icon_category(["relic"], "Neo C1 Relic"), "relic_neo")
        self.assertEqual(resolve_icon_category(["relic"], "Axi D1 Relic"), "relic_axi")
        self.assertEqual(resolve_icon_category(["relic"], "Requiem I Relic"), "relic_requiem")
        self.assertEqual(resolve_icon_category(["relic"], "Vanguard C1 Relic"), "relic_axi")

        # Standard Mod with mod_rank=0 and no tags -> still mod
        self.assertEqual(resolve_icon_category(None, "Augur Seeker", mod_rank=0), "mod")

        # Unknown item -> MUST be neutral `default`, NEVER weapon
        self.assertEqual(resolve_icon_category([], "Mystery Prime Set"), "default")
        self.assertEqual(resolve_icon_category(None, "Completely Unknown Item"), "default")

    def test_infer_item_category_and_wm_thumb_persistence(self) -> None:
        self.assertEqual(infer_item_category_key(slug="ash_prime_set", en_name="Ash Prime Set"), "warframe")
        self.assertEqual(infer_item_category_key(slug="augur_message", en_name="Augur Message", mod_rank=0), "mod")
        self.assertEqual(infer_item_category_key(slug="primed_flow", en_name="Primed Flow"), "mod")
        self.assertEqual(infer_item_category_key(slug="arcane_energize", en_name="Arcane Energize"), "arcane")
        self.assertEqual(infer_item_category_key(slug="dethcube_prime_set", en_name="Dethcube Prime Set"), "sentinel")
        self.assertEqual(infer_item_category_key(slug="odonata_prime_set", en_name="Odonata Prime Set"), "archwing")
        self.assertEqual(infer_item_category_key(slug="parallax_set", en_name="Parallax Set"), "cosmetic")
        self.assertEqual(infer_item_category_key(slug="vesper_77_set", en_name="Vesper 77 Set"), "pistol")
        self.assertEqual(infer_item_category_key(slug="acceltra_prime_barrel", en_name="Acceltra Prime Barrel"), "modular")
        self.assertEqual(infer_item_category_key(slug="vanguard_c1_relic", en_name="Vanguard C1 Relic"), "relic_axi")
        self.assertEqual(infer_item_category_key(slug="axi_a1_relic", en_name="Axi A1 Relic"), "relic_axi")
        self.assertEqual(infer_item_category_key(en_name="Ki'Teer Sekhara", baro_category="cosmetics"), "cosmetic")

        sample_v2 = [
            {
                "id": "abc123",
                "slug": "arcane_energize",
                "tags": ["arcane_enhancement"],
                "maxRank": 5,
                "i18n": {
                    "en": {
                        "name": "Arcane Energize",
                        "thumb": "items/images/en/thumbs/arcane_energize.128x128.png",
                    },
                    "zh-hans": {"name": "赋能·充沛"},
                },
            }
        ]
        self.assertEqual(
            extract_wm_item_thumb(sample_v2[0]),
            "items/images/en/thumbs/arcane_energize.128x128.png",
        )
        out_path = Path(self._tmp.name) / "wm_items_dict.json"
        cnt = save_wm_items_dict_from_v2(sample_v2, target_path=out_path)
        self.assertEqual(cnt, 1)
        payload = json.loads(out_path.read_text(encoding="utf-8"))
        self.assertEqual(payload["items"][0][5], "items/images/en/thumbs/arcane_energize.128x128.png")
        self.assertEqual(payload["items"][0][6], "arcane")

    def test_resources_wiki_all_have_image_url(self) -> None:
        project_root = Path(__file__).resolve().parent.parent
        wiki_json = project_root / "data" / "resources_wiki.json"
        entries = json.loads(wiki_json.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(entries), 74)
        for item in entries:
            url = str(item.get("image_url") or "")
            self.assertTrue(url.startswith("http"), f"Missing image_url for resource {item.get('id')}")

    def test_normalize_wiki_title_bilingual_and_zh_reverse_lookup(self) -> None:
        mgr = IconManager()
        try:
            # Required Phase 1.10 assertions
            self.assertEqual(normalize_wiki_title("Mag (磁力)", manager=mgr), "Mag")
            self.assertEqual(normalize_wiki_title("Loki (洛基)", manager=mgr), "Loki")
            self.assertEqual(normalize_wiki_title("月神", manager=mgr), "Soma")
            self.assertEqual(normalize_wiki_title("认知&冲击", manager=mgr), "Ack & Brunt")
            self.assertEqual(normalize_wiki_title("伯斯顿", manager=mgr), "Burston")

            # Additional display suffix cleaning & Chinese reverse lookup cases
            self.assertEqual(normalize_wiki_title("瓦斯托", manager=mgr), "Vasto")
            self.assertEqual(normalize_wiki_title("海波单剑", manager=mgr), "Nami Solo")
            self.assertEqual(normalize_wiki_title("3x 电磁力场装置", manager=mgr), "Fieldron")
            self.assertEqual(normalize_wiki_title("赋能·充沛 [满级 R10]", manager=mgr), "Arcane Energize")
            self.assertEqual(normalize_wiki_title("Ash Prime 一套", manager=mgr), "Ash Prime")
            self.assertEqual(normalize_wiki_title("Ash Prime Set [R0]", manager=mgr), "Ash Prime")

            # resolve_candidate_urls must emit normalized English wiki_api:// titles
            urls_mag = mgr.resolve_candidate_urls(wiki_name="Mag (磁力)", item_name="Mag (磁力)")
            self.assertIn("wiki_api://Mag", urls_mag)
            self.assertNotIn("wiki_api://Mag (磁力)", urls_mag)

            urls_soma = mgr.resolve_candidate_urls(wiki_name="月神", item_name="月神")
            self.assertIn("wiki_api://Soma", urls_soma)
            self.assertNotIn("wiki_api://月神", urls_soma)
        finally:
            mgr.shutdown()

    def test_wiki_api_redirects_and_search_fallback(self) -> None:
        requested: List[str] = []

        def fake_fetcher(url: str, timeout: int) -> Optional[bytes]:
            requested.append(url)
            if "prop=pageimages" in url and "titles=Ack+%26+Brunt+%28Weapon%29" in url:
                return json.dumps(
                    {
                        "query": {
                            "pages": {
                                "123": {
                                    "thumbnail": {
                                        "source": "https://wiki.warframe.com/images/thumb/AckAndBrunt.png/300px-AckAndBrunt.png"
                                    }
                                }
                            }
                        }
                    }
                ).encode("utf-8")
            if "prop=pageimages" in url and "titles=Ack+%26+Brunt" in url:
                # Simulate initial miss (no thumbnail)
                return json.dumps({"query": {"pages": {"-1": {"missing": ""}}}}).encode("utf-8")
            if "list=search" in url and "srsearch=Ack+%26+Brunt" in url:
                return json.dumps(
                    {"query": {"search": [{"title": "Ack & Brunt (Weapon)"}]}}
                ).encode("utf-8")
            return None

        src = _resolve_wiki_api_image_url("Ack & Brunt", thumb_size=300, fetcher=fake_fetcher)
        self.assertEqual(
            src,
            "https://wiki.warframe.com/images/thumb/AckAndBrunt.png/300px-AckAndBrunt.png",
        )
        self.assertEqual(len(requested), 3)
        self.assertIn("redirects=1", requested[0])
        self.assertIn("list=search", requested[1])
        self.assertIn("redirects=1", requested[2])

    def test_requiem_relic_drop_localization_and_icon_categories(self) -> None:
        from src.icon_manager import resolve_icon_category as icon_resolve_cat
        from src.relic_data import build_relic_catalog_from_sources, localize_relic_drop_name

        # 1. Icon category classification: Riven Sliver / Kuva / Ayatan -> loot (NEVER mod / default)
        self.assertEqual(icon_resolve_cat(None, "Riven Sliver"), "loot")
        self.assertEqual(icon_resolve_cat(None, "裂罅碎银"), "loot")
        self.assertEqual(icon_resolve_cat(None, "1200X Kuva"), "loot")
        self.assertEqual(icon_resolve_cat(None, "1,200 Kuva"), "loot")
        self.assertEqual(icon_resolve_cat(None, "Ayatan Amber Star"), "loot")
        self.assertEqual(icon_resolve_cat(None, "Ayatan Cyan Star"), "loot")
        self.assertEqual(icon_resolve_cat(None, "Exilus Weapon Adapter Blueprint"), "modular")
        self.assertEqual(icon_resolve_cat(None, "武器特殊功能槽连接器 蓝图"), "modular")
        for req_mod in ("Lohk", "Xata", "Jahu", "Vome", "Ris", "Fass", "Netra", "Khra", "Oull"):
            self.assertEqual(icon_resolve_cat(None, req_mod), "mod")

        # 2. Simplified Chinese drop localization
        self.assertEqual(localize_relic_drop_name("Exilus Weapon Adapter Blueprint"), ("武器特殊功能槽连接器 蓝图", "modular"))
        self.assertEqual(localize_relic_drop_name("Ayatan Amber Star"), ("阿耶檀识琥珀星", "loot"))
        self.assertEqual(localize_relic_drop_name("Ayatan Cyan Star"), ("阿耶檀识青蓝星", "loot"))
        self.assertEqual(localize_relic_drop_name("Riven Sliver"), ("裂罅碎银", "loot"))
        self.assertEqual(localize_relic_drop_name("Forma Blueprint"), ("Forma 蓝图", "forma"))
        self.assertEqual(localize_relic_drop_name("Requiem Ultimatum"), ("安魂通牒", "loot"))
        self.assertEqual(localize_relic_drop_name("1200X Kuva"), ("1200 赤毒", "loot"))
        self.assertEqual(localize_relic_drop_name("1,200 Kuva"), ("1,200 赤毒", "loot"))
        self.assertEqual(localize_relic_drop_name("Lohk")[1], "mod")

        # 3. End-to-end Requiem relic drop enrichment via build_relic_catalog_from_sources
        wfcd_req = [
            {
                "tier": "Requiem",
                "relicName": "I",
                "state": "Intact",
                "rewards": [
                    {"itemName": "Exilus Weapon Adapter Blueprint", "chance": 2.0},
                    {"itemName": "Lohk", "chance": 11.0},
                    {"itemName": "1200X Kuva", "chance": 25.33},
                    {"itemName": "Ayatan Amber Star", "chance": 25.33},
                    {"itemName": "Riven Sliver", "chance": 25.33},
                ],
            }
        ]
        recs = build_relic_catalog_from_sources(wfcd_relics=wfcd_req)
        self.assertEqual(len(recs), 1)
        by_en = {d.item_name_en: d for d in recs[0].drops}
        self.assertEqual(by_en["Exilus Weapon Adapter Blueprint"].item_name_zh, "武器特殊功能槽连接器 蓝图")
        self.assertEqual(by_en["Exilus Weapon Adapter Blueprint"].icon_category, "modular")
        self.assertEqual(by_en["1200X Kuva"].item_name_zh, "1200 赤毒")
        self.assertEqual(by_en["1200X Kuva"].icon_category, "loot")
        self.assertEqual(by_en["Ayatan Amber Star"].item_name_zh, "阿耶檀识琥珀星")
        self.assertEqual(by_en["Ayatan Amber Star"].icon_category, "loot")
        self.assertEqual(by_en["Riven Sliver"].item_name_zh, "裂罅碎银")
        self.assertEqual(by_en["Riven Sliver"].icon_category, "loot")
        self.assertEqual(by_en["Lohk"].icon_category, "mod")

    def test_void_fissure_and_world_time_monochrome_icons_zero_disk_cache(self) -> None:
        mgr = IconManager.instance()
        # Verify all navigation icon aliases & semantic separation
        expected_alias_files = {
            "void_fissure": "void_fissure.png",
            "fissure": "void_fissure.png",
            "dt_radiant": "void_fissure.png",
            "khra": "world_time.png",
            "world_time": "world_time.png",
            "nav_worldstate": "nav_worldstate.png",
            "worldstate": "nav_worldstate.png",
            "nav_relic": "nav_relic.png",
            "spectate": "nav_search.png",
            "warsalvag": "nav_codex.png",
            "hexisSigil": "nav_arbitration.png",
            "bundle": "nav_orders.png",
            "nav_wishlist": "nav_wishlist.png",
            "nav_settings": "nav_settings.png",
            "settings": "nav_settings.png",
            "ws_invasions": "ws_invasions.png",
            "ws_weekly": "ws_weekly.png",
            "vendor_news": "vendor_news.png",
            "broadcast": "vendor_news.png",
        }
        for alias, fname in expected_alias_files.items():
            p = mgr.get_static_icon_path(alias)
            self.assertIsNotNone(p, f"Missing icon for alias '{alias}'")
            self.assertEqual(p.name, fname)

        # Relic main tab icon is distinct from Void Fissure icon
        self.assertNotEqual(
            mgr.get_static_icon_path("nav_relic").name,
            mgr.get_static_icon_path("void_fissure").name,
        )
        # Semantic isolation: void_traces, fass & vome resolve to assets/icons/worldstate/
        for ws_key, ws_fname in (("void_traces", "void_traces.png"), ("fass", "fass.png"), ("vome", "vome.png")):
            ws_path = mgr.get_static_icon_path(ws_key)
            self.assertIsNotNone(ws_path, f"Missing worldstate icon: {ws_key}")
            self.assertEqual(ws_path.name, ws_fname)
            self.assertFalse(mgr.get_text_icon(ws_key, size=22).isNull())

        # Missing unknown key returns None from get_static_icon_path (no unrelated fallback)
        self.assertIsNone(mgr.get_static_icon_path("nonexistent_icon_xyz_999"))

        # Pure in-memory theme tinting & cache hit (white default + custom accent + light theme ink)
        q_white_1 = mgr.get_tinted_qicon("nav_wishlist", size=18, color_hex="#FFFFFF")
        q_white_2 = mgr.get_tinted_qicon("nav_wishlist", size=18, color_hex="#ffffff")
        self.assertFalse(q_white_1.isNull())
        self.assertIs(q_white_1, q_white_2)  # In-memory cache hit

        q_accent = mgr.get_tinted_qicon("nav_wishlist", size=18, color_hex="#FF55AA")
        self.assertFalse(q_accent.isNull())
        img_w = q_white_1.pixmap(18, 18).toImage()
        img_a = q_accent.pixmap(18, 18).toImage()
        # Center pixel of solid heart must reflect tinted color (white vs custom #FF55AA)
        cw = img_w.pixelColor(9, 9)
        ca = img_a.pixelColor(9, 9)
        self.assertGreater(cw.alpha(), 200)
        self.assertGreater(ca.alpha(), 200)
        self.assertNotEqual((cw.red(), cw.green(), cw.blue()), (ca.red(), ca.green(), ca.blue()))

        icon_cache_dir = Path(__file__).resolve().parent.parent / "data" / "icon_cache"
        self.assertFalse(icon_cache_dir.exists(), "Zero-disk-cache invariant violated: data/icon_cache/ created")

    def test_polarity_icons_normalization_codex_and_build_optimizer(self) -> None:
        from PyQt6.QtWidgets import QLabel, QPushButton

        from src.build_optimizer_dialog import BuildOptimizerDialog
        from src.icon_manager import (
            POLARITY_DEFAULT_COLOR,
            POLARITY_UMBRA_COLOR,
            get_polarity_default_color,
            normalize_polarity_key,
        )
        from src.mod_drop_data import ModRecord
        from src.mod_wiki_view import ModAccordionCard

        mgr = IconManager.instance()
        expected_pols = (
            ("AP_ATTACK", "V", "madurai", "pol_madurai.png"),
            ("AP_TACTIC", "-", "naramon", "pol_naramon.png"),
            ("AP_DEFENSE", "D", "vazarin", "pol_vazarin.png"),
            ("AP_POWER", "=", "zenurik", "pol_zenurik.png"),
            ("AP_WARD", "R", "unairu", "pol_unairu.png"),
            ("AP_PRECEPT", "Y", "penjaga", "pol_penjaga.png"),
            ("AP_UMBRA", "U", "umbra", "pol_umbra.png"),
        )
        for ap_name, sym, canon, fname in expected_pols:
            self.assertEqual(normalize_polarity_key(ap_name), canon)
            self.assertEqual(normalize_polarity_key(sym), canon)
            self.assertEqual(normalize_polarity_key(canon.upper()), canon)
            p = mgr.get_static_icon_path(f"pol_{canon}")
            self.assertIsNotNone(p, f"Missing polarity icon: {fname}")
            self.assertEqual(p.name, fname)
            qi = mgr.get_polarity_qicon(ap_name, size=16)
            self.assertFalse(qi.isNull(), f"Null QIcon for polarity {ap_name}")

        self.assertEqual(get_polarity_default_color("AP_UMBRA"), POLARITY_UMBRA_COLOR)
        self.assertEqual(get_polarity_default_color("AP_ATTACK"), POLARITY_DEFAULT_COLOR)

        # Universal / unknown polarity returns None & empty QIcon (no placeholder leak)
        for unk in ("", "Universal", "AP_UNIVERSAL", "omni", "unknown_pol_xyz"):
            self.assertIsNone(normalize_polarity_key(unk))
            self.assertTrue(mgr.get_polarity_qicon(unk, size=16).isNull())

        # Codex Mod card: known Mod shows 18x18 polarity icon; unknown Mod omits it
        from src.wishlist_store import WishlistStore

        with tempfile.TemporaryDirectory() as td:
            wl_store = WishlistStore(Path(td) / "wl.json")
            rec_known = ModRecord(slug="serration", name_en="Serration", name_zh="膛线", rarity="Uncommon")
            card_known = ModAccordionCard(rec_known, store=wl_store, lang="zh_CN")
            card_known.set_expanded(True)
            pol_labels = [w for w in card_known.findChildren(QLabel) if w.objectName() == "ModPolarityIconLabel"]
            self.assertEqual(len(pol_labels), 1)
            self.assertEqual(pol_labels[0].width(), 18)
            self.assertFalse(pol_labels[0].pixmap().isNull())
            card_known.deleteLater()

            rec_unk = ModRecord(slug="synthetic_universal_mod_xyz", name_en="Synthetic Universal Mod XYZ", name_zh="测试通用卡", rarity="Common")
            card_unk = ModAccordionCard(rec_unk, store=wl_store, lang="zh_CN")
            card_unk.set_expanded(True)
            pol_labels_unk = [w for w in card_unk.findChildren(QLabel) if w.objectName() == "ModPolarityIconLabel"]
            self.assertEqual(len(pol_labels_unk), 0)
            card_unk.deleteLater()

        # Build Optimizer Dialog: #1-#8 slot pills render 14x14 polarity icons without letter prefix;
        # #9 Exilus pill renders polarity icon when equipped
        from src.settings_manager import UserSettings

        dlg = BuildOptimizerDialog(UserSettings(), lang="zh_CN")
        dlg.show_practice_mode_for_weapon("Braton Prime")
        slot_btns = [b for b in dlg.findChildren(QPushButton) if b.objectName() == "SlotPolarityBtn"]
        self.assertEqual(len(slot_btns), 8)
        for btn in slot_btns:
            self.assertFalse(btn.icon().isNull(), f"Missing polarity icon on slot pill: {btn.text()}")
            self.assertEqual(btn.iconSize().width(), 14)
            self.assertFalse(btn.text().startswith(("V ", "D ", "— ", "= ", "R ", "U ")), btn.text())

        # Equip an Exilus Mod (#9) and verify its polarity pill displays an icon
        self.assertTrue(dlg._btn_exilus_pol.isHidden())
        dlg.set_selected_exilus("vigilante_supplies")
        self.assertFalse(dlg._btn_exilus_pol.isHidden())
        self.assertFalse(dlg._btn_exilus_pol.icon().isNull())
        self.assertEqual(dlg._btn_exilus_pol.iconSize().width(), 14)
        dlg.close()
        dlg.deleteLater()

        icon_cache_dir = Path(__file__).resolve().parent.parent / "data" / "icon_cache"
        self.assertFalse(icon_cache_dir.exists(), "Zero-disk-cache invariant violated: data/icon_cache/ created")

    def test_light_and_paper_brutal_theme_dark_tint_for_codex_and_relic_icons(self) -> None:
        from src.icon_manager import resolve_theme_icon_tint
        from src.settings_manager import resolve_theme_colors

        paper = resolve_theme_colors("paper_brutal")
        white = {"bg": "#FFFFFF", "text": "#1E293B", "accent": "#7C3AED", "border": "#7C3AED"}
        dark = resolve_theme_colors("neon_amethyst")

        # Monochrome codex icons tint to dark charcoal on paper_brutal & white, untouched on dark
        self.assertEqual(resolve_theme_icon_tint("warframe", paper), ("#181818", "paper_brutal"))
        self.assertEqual(resolve_theme_icon_tint("mod", white), ("#374151", "light"))
        self.assertEqual(resolve_theme_icon_tint("warframe", dark), ("", "dark"))

        # Relic era icons tint to distinct high-contrast dark semantic colors on light themes
        self.assertEqual(resolve_theme_icon_tint("relic_lith", paper), ("#92400E", "paper_brutal"))
        self.assertEqual(resolve_theme_icon_tint("relic_meso", white), ("#0369A1", "light"))
        self.assertEqual(resolve_theme_icon_tint("relic_neo", paper), ("#3730A3", "paper_brutal"))
        self.assertEqual(resolve_theme_icon_tint("relic_axi", paper), ("#A16207", "paper_brutal"))
        self.assertEqual(resolve_theme_icon_tint("relic_lith", dark), ("", "dark"))

        # Colorful currency icons (ducats/aya/forma) keep original palette on light themes
        self.assertEqual(resolve_theme_icon_tint("ducats", paper)[0], "")

        # Verify pixel luminance on paper_brutal is actually dark (< 0.30) vs bright (> 0.70) on dark theme
        mgr = IconManager.instance()
        pm_paper = mgr.get_tinted_pixmap("warframe", size=18, theme_colors=paper)
        pm_dark = mgr.get_tinted_pixmap("warframe", size=18, theme_colors=dark)
        self.assertFalse(pm_paper.isNull())
        self.assertFalse(pm_dark.isNull())

        def _avg_lum(pm) -> float:
            img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
            vals = []
            for y in range(img.height()):
                for x in range(img.width()):
                    c = img.pixelColor(x, y)
                    if c.alpha() > 40:
                        vals.append((0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()) / 255.0)
            return sum(vals) / len(vals) if vals else 1.0

        self.assertLess(_avg_lum(pm_paper), 0.25)
        self.assertGreater(_avg_lum(pm_dark), 0.70)

        # ClickableTextIcon dynamically updates both slot border & pixmap tint on set_theme_colors()
        ic = mgr.create_clickable_icon("mod", "Blind Rage", size=20, theme_colors=dark)
        try:
            self.assertGreater(_avg_lum(ic.pixmap()), 0.70)
            ic.set_theme_colors(paper)
            self.assertLess(_avg_lum(ic.pixmap()), 0.25)
            self.assertIn("rgba(24, 24, 24, 0.18)", ic.styleSheet())
        finally:
            ic.hide()
            ic.setParent(None)
            ic.deleteLater()


if __name__ == "__main__":
    unittest.main()
