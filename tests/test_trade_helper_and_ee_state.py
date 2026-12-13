"""Unit tests for EE.log trade whisper translation, public WM anti-tamper price checks,
squad/dojo alerts, IGN discovery, and background game-state machine (restart & loading)."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Tuple

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication

from src.companion_overlays import WhisperPopupWindow
from src.control_panel import RivenControlPanel
from src.ee_log_watcher import (
    EELogRelicWatcher,
    is_game_restart_header_line,
    parse_ign_line,
    parse_loading_state_line,
    parse_squad_event,
    parse_whisper_event,
    probe_ign_from_ee_log,
)
from src.settings_manager import UserSettings, load_user_settings, save_user_settings
from src.trade_helper import (
    LOCAL_ITEM_DICT,
    LocalItemDictionary,
    WMItemEntry,
    WMUserOrder,
    WMUserOrderVerifier,
    parse_trade_whisper,
    parse_wm_user_orders_payload,
    translate_trade_slang,
    verify_trade_offer,
)


def _ensure_qapp() -> QApplication:
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    return app


class TestTradeHelperAndEEState(unittest.TestCase):
    def test_wm_whisper_parsing_and_local_dictionary_translation(self) -> None:
        # Bundled dictionary should load full WM items (~3,893 entries) with sub-ms lookup
        self.assertGreater(LOCAL_ITEM_DICT.item_count, 500)

        msg = 'Hi! I want to buy: "Glaive Prime Blueprint" for 45 platinum. (warframe.market) can u inv'
        parsed = parse_trade_whisper(msg, dictionary=LOCAL_ITEM_DICT)
        self.assertIsNotNone(parsed)
        assert parsed is not None
        self.assertEqual(parsed.direction, "buy")
        self.assertEqual(parsed.expected_my_order_type, "sell")
        self.assertEqual(parsed.item_name_en, "Glaive Prime Blueprint")
        self.assertTrue(parsed.item_name_zh)  # Official Chinese name found locally
        self.assertEqual(parsed.item_slug, "glaive_prime_blueprint")
        self.assertEqual(parsed.offer_platinum, 45)
        self.assertEqual(parsed.slang_notes, [("can u inv", "请求组队邀请")])

        # Ranked mod / arcane sell template
        msg_ranked = 'Hi! I want to sell: "Arcane Energize (rank 5)" for 850 platinum. (warframe.market)'
        parsed2 = parse_trade_whisper(msg_ranked, dictionary=LOCAL_ITEM_DICT)
        self.assertIsNotNone(parsed2)
        assert parsed2 is not None
        self.assertEqual(parsed2.direction, "sell")
        self.assertEqual(parsed2.expected_my_order_type, "buy")
        self.assertEqual(parsed2.requested_rank, 5)
        self.assertEqual(parsed2.offer_platinum, 850)
        self.assertEqual(parsed2.item_slug, "arcane_energize")

        # Unknown item fallback: keeps English text without raising any error
        msg_unknown = 'Hi! I want to buy: "Totally Unknown Custom Relic X99" for 12 platinum.'
        parsed_unk = parse_trade_whisper(msg_unknown, dictionary=LOCAL_ITEM_DICT)
        self.assertIsNotNone(parsed_unk)
        assert parsed_unk is not None
        self.assertEqual(parsed_unk.item_name_en, "Totally Unknown Custom Relic X99")
        self.assertEqual(parsed_unk.item_name_zh, "")
        self.assertEqual(parsed_unk.offer_platinum, 12)

    def test_trade_slang_dictionary_and_word_boundaries(self) -> None:
        slang = translate_trade_slang("can u inv, omw in 1m, ty!")
        meanings = [m for _, m in slang]
        self.assertIn("请求组队邀请", meanings)
        self.assertIn("正在路上", meanings)
        self.assertIn("稍等片刻", meanings)
        self.assertIn("谢谢", meanings)

        slang2 = translate_trade_slang("wts riven, squad full, sec")
        meanings2 = [m for _, m in slang2]
        self.assertIn("出售", meanings2)
        self.assertIn("队伍已满", meanings2)
        self.assertIn("稍等片刻", meanings2)

        # Must NOT match inside unrelated words like "invalid" or "security" or "fullness"
        self.assertEqual(translate_trade_slang("invalid security fullness"), [])

    def test_price_verification_exact_tamper_multirank_and_no_order(self) -> None:
        d = LocalItemDictionary()
        d.hydrate_for_tests(
            [
                WMItemEntry("id_bite", "bite", "Bite", "咬碎"),
                WMItemEntry("id_glaive", "glaive_prime_blueprint", "Glaive Prime Blueprint", "战刃 Prime 蓝图"),
            ]
        )

        # Parse WM v2 payload (`itemId` + `rank`)
        v2_payload = {
            "data": [
                {"id": "o1", "type": "sell", "platinum": 45, "quantity": 1, "visible": True, "itemId": "id_glaive"},
                {"id": "o2", "type": "sell", "platinum": 15, "quantity": 1, "visible": True, "itemId": "id_bite", "rank": 0},
                {"id": "o3", "type": "sell", "platinum": 80, "quantity": 1, "visible": True, "itemId": "id_bite", "rank": 10},
                {"id": "o4", "type": "buy", "platinum": 30, "quantity": 1, "visible": True, "itemId": "id_glaive"},
                {"id": "o5", "type": "sell", "platinum": 10, "quantity": 1, "visible": False, "itemId": "id_glaive"},
            ]
        }
        orders = parse_wm_user_orders_payload(v2_payload, dictionary=d)
        self.assertEqual(len(orders), 4)  # Invisible order filtered out

        # 1. Exact price match
        t_ok = parse_trade_whisper('Hi! I want to buy: "Glaive Prime Blueprint" for 45 platinum.', dictionary=d)
        assert t_ok is not None
        res_ok = verify_trade_offer(t_ok, orders)
        self.assertEqual(res_ok.status, "match")
        self.assertIn("价格一致", res_ok.summary_zh)
        self.assertIn("45p", res_ok.summary_zh)

        # 2. Tamper alert: buyer lowered price from 45p to 25p
        t_tamper = parse_trade_whisper('Hi! I want to buy: "Glaive Prime Blueprint" for 25 platinum.', dictionary=d)
        assert t_tamper is not None
        res_tamper = verify_trade_offer(t_tamper, orders)
        self.assertEqual(res_tamper.status, "mismatch")
        self.assertEqual(res_tamper.diff_platinum, -20)
        self.assertIn("疑似改价", res_tamper.summary_zh)
        self.assertIn("少 20p", res_tamper.summary_zh)

        # 3. Tamper alert (reverse): seller asking 50p vs our 30p WTB order
        t_sell_tamper = parse_trade_whisper('Hi! I want to sell: "Glaive Prime Blueprint" for 50 platinum.', dictionary=d)
        assert t_sell_tamper is not None
        res_sell = verify_trade_offer(t_sell_tamper, orders)
        self.assertEqual(res_sell.status, "mismatch")
        self.assertEqual(res_sell.diff_platinum, 20)
        self.assertIn("多 20p", res_sell.summary_zh)

        # 4. Multi-rank order reference (R0: 15p vs R10: 80p)
        t_rank_tamper = parse_trade_whisper('Hi! I want to buy: "Bite (rank 10)" for 50 platinum.', dictionary=d)
        assert t_rank_tamper is not None
        res_rank = verify_trade_offer(t_rank_tamper, orders)
        self.assertEqual(res_rank.status, "mismatch")
        self.assertEqual(res_rank.diff_platinum, -30)
        self.assertIn("R0: 15p", res_rank.rank_reference_zh)
        self.assertIn("R10: 80p", res_rank.rank_reference_zh)

        # 5. No active order
        t_none = parse_trade_whisper('Hi! I want to buy: "Missing Prime Part" for 20 platinum.', dictionary=d)
        assert t_none is not None
        res_none = verify_trade_offer(t_none, orders)
        self.assertEqual(res_none.status, "no_order")
        self.assertIn("未找到", res_none.summary_zh)

    def test_wm_verifier_cache_429_timeout_and_empty_ign_tolerance(self) -> None:
        d = LocalItemDictionary()
        d.hydrate_for_tests([WMItemEntry("id_1", "glaive_prime_blueprint", "Glaive Prime Blueprint", "战刃 Prime 蓝图")])
        trade = parse_trade_whisper('Hi! I want to buy: "Glaive Prime Blueprint" for 45 platinum.', dictionary=d)
        assert trade is not None

        # Empty IGN -> graceful no_ign without network call
        calls = []

        def _fake_http(url: str, timeout: int) -> Tuple[int, Any]:
            calls.append(url)
            return 200, {"data": [{"id": "1", "type": "sell", "platinum": 45, "quantity": 1, "visible": True, "itemId": "id_1"}]}

        verifier = WMUserOrderVerifier(
            dictionary=d,
            rate_limit_interval_sec=0.0,
            min_refresh_gap_sec=0.0,
            http_getter=_fake_http,
        )
        res_no_ign = verifier.fetch_and_verify("", trade)
        self.assertEqual(res_no_ign.status, "no_ign")
        self.assertEqual(calls, [])

        # Fetch populates memory cache -> instant verify_cached succeeds with 0 network calls
        res1 = verifier.fetch_and_verify("MyTennoIGN", trade, force_refresh=True)
        self.assertEqual(res1.status, "match")
        self.assertEqual(len(calls), 1)
        cached_res = verifier.verify_cached("MyTennoIGN", trade)
        self.assertIsNotNone(cached_res)
        assert cached_res is not None
        self.assertTrue(cached_res.from_cache)
        self.assertEqual(len(calls), 1)

        # HTTP 429 rate limit -> handled silently without exception
        def _fake_429(url: str, timeout: int) -> Tuple[int, Any]:
            return 429, None

        v429 = WMUserOrderVerifier(dictionary=d, rate_limit_interval_sec=0.0, http_getter=_fake_429)
        res_429 = v429.fetch_and_verify("RateLimitedUser", trade)
        self.assertEqual(res_429.status, "rate_limited")

        # Timeout exception -> handled silently without exception
        def _fake_timeout(url: str, timeout: int) -> Tuple[int, Any]:
            raise TimeoutError("simulated timeout")

        vto = WMUserOrderVerifier(dictionary=d, rate_limit_interval_sec=0.0, http_getter=_fake_timeout)
        res_to = vto.fetch_and_verify("TimeoutUser", trade)
        self.assertEqual(res_to.status, "error")

    def test_ee_log_ign_squad_restart_loading_and_popup_integration(self) -> None:
        app = _ensure_qapp()

        # 1. Pure line parsers: IGN, Squad, Dojo, Restart, Loading
        self.assertEqual(
            parse_ign_line("14.220 Net [Info]: Logged in SpaceNinja\ue000 (5a1b2c3d4e5f678901234567)"),
            "SpaceNinja",
        )
        self.assertEqual(
            parse_ign_line("15.000 Sys [Info]: Logged in as LotusTrader"),
            "LotusTrader",
        )

        w_ev = parse_whisper_event(
            '120.500 Script [Info]: Received whisper from BuyerZero: Hi! I want to buy: "Glaive Prime Blueprint" for 40 platinum.'
        )
        self.assertIsNotNone(w_ev)
        assert w_ev is not None
        self.assertEqual(w_ev.player, "BuyerZero")
        self.assertIn("Glaive Prime Blueprint", w_ev.message)

        inv_ev = parse_squad_event("210.000 Net [Info]: Received squad invite from SquadHost")
        self.assertIsNotNone(inv_ev)
        assert inv_ev is not None
        self.assertEqual(inv_ev.kind, "invite_received")
        self.assertEqual(inv_ev.player, "SquadHost")

        join_ev = parse_squad_event("220.000 Session [Info]: Session::OnPlayerJoined: TradeGuest", local_ign="SpaceNinja")
        self.assertIsNotNone(join_ev)
        assert join_ev is not None
        self.assertEqual(join_ev.kind, "player_joined")
        self.assertEqual(join_ev.player, "TradeGuest")
        # Ignore self joining own squad
        self.assertIsNone(
            parse_squad_event("220.000 Session [Info]: Session::OnPlayerJoined: SpaceNinja", local_ign="SpaceNinja")
        )

        dojo_ev = parse_squad_event("230.000 Game [Info]: Dojo::OnPlayerEntered: DojoBuyer")
        self.assertIsNotNone(dojo_ev)
        assert dojo_ev is not None
        self.assertEqual(dojo_ev.kind, "dojo_joined")
        self.assertEqual(dojo_ev.player, "DojoBuyer")

        self.assertTrue(is_game_restart_header_line("0.001 Sys [Info]: Current time: Tue Dec 01 2026"))
        self.assertIs(parse_loading_state_line("300.000 Sys [Info]: Created /Lotus/Interface/Loading.swf"), True)
        self.assertIs(parse_loading_state_line("308.000 Sys [Info]: Unloading /Lotus/Interface/Loading.swf"), False)
        self.assertIsNone(parse_loading_state_line("301.000 Sys [Info]: Resloader (/Lotus/Interface/Loading.swf) starting"))

        # 2. Live watcher: head IGN probe, loading hibernation, game restart resets 20s silence lock
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / "EE.log"
            log_file.write_text(
                "0.001 Sys [Info]: Current time: Tue Dec 01 2026\n"
                "10.000 Net [Info]: Logged in AutoIGNUser (5a1b2c3d4e5f678901234567)\n",
                encoding="utf-8",
            )
            self.assertEqual(probe_ign_from_ee_log(log_file), "AutoIGNUser")

            watcher = EELogRelicWatcher(log_file, poll_interval_ms=40, whisper_debounce_sec=0.5, squad_debounce_sec=0.5)
            restarts = []
            load_states = []
            squad_events = []
            whispers = []
            watcher.game_restarted.connect(restarts.append)
            watcher.loading_state_changed.connect(lambda ld, _r: load_states.append(ld))
            watcher.squad_event_received.connect(lambda k, p, _r: squad_events.append((k, p)))
            watcher.whisper_message_received.connect(lambda p, m, _r: whispers.append((p, m)))

            watcher.set_whisper_enabled(True)
            watcher.set_squad_enabled(True)
            watcher.set_state_machine_enabled(True)
            watcher.silence_after_success(20.0)
            self.assertTrue(watcher.is_silenced)

            # Append loading + whisper + squad invite
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("50.000 Sys [Info]: Created /Lotus/Interface/Loading.swf\n")
                fh.write('51.000 Script [Info]: Received whisper from BuyerA: Hi! I want to buy: "Glaive Prime Blueprint" for 30 platinum.\n')
                fh.write("52.000 Net [Info]: Received squad invite from HostB\n")
            QApplication.processEvents()
            loop = QEventLoop()
            QTimer.singleShot(260, loop.quit)
            loop.exec()
            self.assertEqual(load_states, [True])
            self.assertEqual(len(whispers), 1)
            self.assertEqual(whispers[0][0], "BuyerA")
            self.assertEqual(squad_events, [("invite_received", "HostB")])

            # Finish loading
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("60.000 Sys [Info]: Unloading /Lotus/Interface/Loading.swf\n")
            QTimer.singleShot(140, loop.quit)
            loop.exec()
            self.assertEqual(load_states, [True, False])

            # Simulate Warframe restart (EE.log truncated smaller than offset) -> clears 20s silence lock!
            log_file.write_text("0.010 Sys [Info]: Current time: Tue Dec 01 2026\n", encoding="utf-8")
            QTimer.singleShot(160, loop.quit)
            loop.exec()
            self.assertGreaterEqual(len(restarts), 1)
            self.assertFalse(watcher.is_silenced)
            watcher.stop()

        # 3. Popup UI rendering: trade translation, tamper warning, async in-place update, squad toast, invite copy
        pop = WhisperPopupWindow(lang="zh_CN", font_size_px=15)
        parsed = parse_trade_whisper('Hi! I want to buy: "Glaive Prime Blueprint" for 25 platinum. omw', dictionary=LOCAL_ITEM_DICT)
        assert parsed is not None
        loading_chk = verify_trade_offer(parsed, [WMUserOrder("1", "sell", 45, 1, True, parsed.item_id, parsed.item_slug)])
        pop.show_whisper("BuyerA", parsed_trade=parsed, price_check=loading_chk, verify_request_id=7)
        self.assertTrue(pop.isVisible())
        self.assertIn("25p", pop._trade_price_lbl.text())
        self.assertIn("疑似改价", pop._price_check_lbl.text())
        self.assertIn("正在路上", pop._slang_lbl.text())
        pop._copy_invite_cmd()
        self.assertEqual(QApplication.clipboard().text(), "/invite BuyerA")

        # Async in-place update with matching request ID
        ok_chk = verify_trade_offer(parsed, [WMUserOrder("1", "sell", 25, 1, True, parsed.item_id, parsed.item_slug)])
        self.assertTrue(pop.update_price_check(7, ok_chk))
        self.assertIn("价格一致", pop._price_check_lbl.text())
        self.assertFalse(pop.update_price_check(999, loading_chk))  # Stale request ignored

        # Squad & Dojo toast reuse
        pop.show_squad_event("dojo_joined", "DojoBuyer")
        self.assertEqual(pop.current_mode, "dojo_joined")
        self.assertIn("道场", pop._badge_lbl.text())
        pop.dismiss()

        # 4. Settings round-trip + Control Panel IGN & Squad controls (including ja_JP no-ZH check)
        with tempfile.TemporaryDirectory() as td_s:
            sp = Path(td_s) / "user_settings.json"
            st = UserSettings(wm_ign="TennoSeller", squad_popup_enabled=False)
            save_user_settings(st, sp)
            loaded = load_user_settings(sp)
            self.assertEqual(loaded.wm_ign, "TennoSeller")
            self.assertFalse(loaded.squad_popup_enabled)

            panel = RivenControlPanel(loaded, initial_ui_lang="zh_CN")
            self.assertEqual(panel._inp_wm_ign.text(), "TennoSeller")
            self.assertFalse(panel._chk_squad_popup.isChecked())
            panel.retranslate_ui("ja_JP")
            self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in panel._chk_squad_popup.text()))
            self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in panel._lbl_wm_ign.text()))
            panel.close()
            app.processEvents()


if __name__ == "__main__":
    unittest.main()
