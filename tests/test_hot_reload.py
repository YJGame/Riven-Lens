"""Unit tests for hot-plug data updates, runtime-first override, zero-restart reload(), & concurrency lock."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication

from src.data_updater import (
    HotDataManager,
    format_last_updated_tooltip,
    load_data_versions,
    record_data_version,
    resolve_data_file,
)
from src.mod_drop_data import (
    MOD_DROPS_CACHE_SCHEMA_VERSION,
    ModDropRepository,
    ModDropSource,
    ModRecord,
)
from src.relic_data import (
    RELIC_CACHE_SCHEMA_VERSION,
    RelicDrop,
    RelicRecord,
    RelicRepository,
)


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app  # type: ignore[return-value]


class TestHotPlugDataReload(unittest.TestCase):
    def test_runtime_dir_overrides_static_data_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            rt = Path(td)
            custom_wm = rt / "wm_items_dict.json"
            custom_wm.write_text('{"items": []}', encoding="utf-8")
            resolved = resolve_data_file("wm_items_dict.json", runtime_dir=rt)
            self.assertEqual(resolved, custom_wm)

    def test_atomic_data_versions_and_tooltip(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            vpath = Path(td) / "data_versions.json"
            self.assertIn("尚未手动更新", format_last_updated_tooltip(["mods"], lang="zh_CN", path=vpath))

            record_data_version("mods", timestamp=1765620000.0, meta={"mod_count": 1550}, path=vpath)
            loaded = load_data_versions(vpath)
            self.assertIn("mods", loaded["modules"])
            self.assertEqual(loaded["modules"]["mods"]["mod_count"], 1550)
            tip = format_last_updated_tooltip(["mods"], lang="zh_CN", path=vpath)
            self.assertIn("上次更新：", tip)
            self.assertNotIn("尚未手动更新", tip)

    def test_mod_and_relic_zero_restart_reload(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            # 1. ModDropRepository zero-restart reload
            mod_cache = Path(td) / "mod_drops_cache.json"
            rec1 = ModRecord(
                name_en="Blind Rage",
                name_zh="盲怒",
                slug="blind_rage",
                sources=[ModDropSource(group="special", location_en="Orokin Vault", location_zh="奥罗金宝库", chance=4.17)],
            )
            mod_cache.write_text(
                json.dumps(
                    {
                        "schema_version": MOD_DROPS_CACHE_SCHEMA_VERSION,
                        "fetched_at": time.time(),
                        "mods": [rec1.to_dict()],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            mod_repo = ModDropRepository(cache_path=mod_cache)
            self.assertTrue(mod_repo.load_cache())
            self.assertIsNone(mod_repo.get_mod("tau_solar_edge"))

            # Write updated cache on disk with a brand-new Mod, then hot-reload without restarting
            rec2 = ModRecord(
                name_en="Tau Solar Edge",
                name_zh="Tau 烈日之刃",
                slug="tau_solar_edge",
                sources=[ModDropSource(group="shop", location_en="Perita Shop", location_zh="佩里塔声望商店", chance=100.0)],
            )
            mod_cache.write_text(
                json.dumps(
                    {
                        "schema_version": MOD_DROPS_CACHE_SCHEMA_VERSION,
                        "fetched_at": time.time(),
                        "mods": [rec1.to_dict(), rec2.to_dict()],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self.assertEqual(mod_repo.reload(), 2)
            found_mod = mod_repo.get_mod("Tau 烈日之刃")
            self.assertIsNotNone(found_mod)
            assert found_mod is not None
            self.assertEqual(found_mod.slug, "tau_solar_edge")

            # 2. RelicRepository zero-restart reload
            relic_cache = Path(td) / "relic_catalog_cache.json"
            rel1 = RelicRecord(
                unique_name="/Lotus/Types/Game/Projections/T4VoidProjectionK1",
                tier="Axi",
                code="K1",
                name_en="Axi K1 Relic",
                name_zh="后纪 K1 遗物",
                slug="axi_k1_relic",
                base_status="active",
                status="active",
                drops=[RelicDrop(item_name_en="Kullervo Prime Blueprint", item_name_zh="Kullervo Prime 蓝图", slug="kullervo_prime_blueprint", rarity="Rare")],
            )
            relic_cache.write_text(
                json.dumps(
                    {
                        "schema_version": RELIC_CACHE_SCHEMA_VERSION,
                        "fetched_at": time.time(),
                        "source_summary": "browse.wf",
                        "relics": [rel1.to_dict()],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            relic_repo = RelicRepository(cache_path=relic_cache)
            self.assertTrue(relic_repo.load_cache())
            self.assertEqual(len(relic_repo.search_relics("后纪 Z99")), 0)

            rel2 = RelicRecord(
                unique_name="/Lotus/Types/Game/Projections/T4VoidProjectionZ99",
                tier="Axi",
                code="Z99",
                name_en="Axi Z99 Relic",
                name_zh="后纪 Z99 遗物",
                slug="axi_z99_relic",
                base_status="active",
                status="active",
                drops=[RelicDrop(item_name_en="Vitrica Prime Blade", item_name_zh="Vitrica Prime 刀刃", slug="vitrica_prime_blade", rarity="Rare")],
            )
            relic_cache.write_text(
                json.dumps(
                    {
                        "schema_version": RELIC_CACHE_SCHEMA_VERSION,
                        "fetched_at": time.time(),
                        "source_summary": "browse.wf",
                        "relics": [rel1.to_dict(), rel2.to_dict()],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self.assertEqual(relic_repo.reload(), 2)
            hits = relic_repo.search_relics("后纪 Z99")
            self.assertEqual(len(hits), 1)
            self.assertEqual(hits[0].code, "Z99")

    def test_hot_update_concurrency_lock_and_signal(self) -> None:
        _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            vpath = Path(td) / "data_versions.json"
            mgr = HotDataManager(versions_path=vpath)
            received: list[list[str]] = []
            mgr.data_hot_reloaded.connect(lambda mods: received.append(list(mods)))

            started_evt = threading.Event()
            release_evt = threading.Event()

            def _slow_mod_handler() -> dict:
                started_evt.set()
                release_evt.wait(timeout=3.0)
                return {"mod_count": 42}

            first_result: dict = {}

            def _run_first() -> None:
                res = mgr.hot_update_databases(
                    ["mods"],
                    versions_path=vpath,
                    module_handlers={"mods": _slow_mod_handler},
                )
                first_result.update(res)

            t = threading.Thread(target=_run_first)
            t.start()
            self.assertTrue(started_evt.wait(timeout=2.0))

            # Concurrent second call must be rejected cleanly with status == "busy"
            second_res = mgr.hot_update_databases(
                ["mods"],
                versions_path=vpath,
                module_handlers={"mods": lambda: {"mod_count": 99}},
            )
            self.assertEqual(second_res["status"], "busy")
            self.assertEqual(second_res["updated_modules"], [])

            release_evt.set()
            t.join(timeout=3.0)
            _ensure_qapp().processEvents()

            self.assertEqual(first_result.get("status"), "ok")
            self.assertEqual(first_result.get("updated_modules"), ["mods"])
            versions = load_data_versions(vpath)
            self.assertEqual(versions["modules"]["mods"]["mod_count"], 42)
            self.assertEqual(received, [["mods"]])


if __name__ == "__main__":
    unittest.main()
