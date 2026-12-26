"""Unit tests for Relic auto-recognition reliability, EE.log truncation recovery,
endless multi-round triggers, adaptive multi-frame burst retries, and focus guard."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication

from src.ee_log_watcher import (
    EELogRelicWatcher,
    is_mission_or_fissure_entry_line,
    is_relic_reward_trigger_line,
    is_relic_screen_closed_line,
    parse_mission_zone_line,
    probe_initial_mission_zone_from_ee_log,
)
from src.focus_watcher import SmartFocusWatcher
from src.ocr_engine import OCRResult
from src.ocr_worker import (
    RelicAdaptiveCaptureWorker,
    RelicVisualGate,
    RelicVisualWatcher,
    has_non_relic_screen_keywords,
    is_valid_visual_relic_match,
)


_QAPP_REF: QApplication | None = None


def _ensure_qapp() -> QApplication:
    global _QAPP_REF
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
    _QAPP_REF = app
    return app


def _spin_ms(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


class _FakeCapturer:
    def __init__(self) -> None:
        self.calls = 0

    def capture_mode_regions(self, work_mode: str, roi_manager=None):
        self.calls += 1
        img = np.full((60, 120, 3), min(255, self.calls * 20), dtype=np.uint8)
        return {work_mode: img}, {"region_ratios": {work_mode: (0.2, 0.2, 0.6, 0.2)}}


class _FakeSequencedOCR:
    """Returns a scripted sequence of OCR line lists across consecutive burst attempts."""

    def __init__(self, line_sequence: list[list[str]]) -> None:
        self._seq = list(line_sequence)
        self.calls = 0

    def recognize(self, img, fallback_to_raw: bool = True) -> OCRResult:
        idx = min(self.calls, len(self._seq) - 1)
        self.calls += 1
        lines = list(self._seq[idx])
        return OCRResult(
            boxes=[],
            lines=lines,
            avg_confidence=0.95 if lines else 0.0,
            elapsed_ms=5.0,
            image_width=int(img.shape[1]),
            image_height=int(img.shape[0]),
        )


class _FakePrimePrices:
    def match_ocr_boxes(self, boxes, image_width: int = 0):
        return []

    def match_ocr_lines(self, lines):
        out = []
        for ln in lines:
            s = ln.strip()
            if not s:
                continue
            low = s.lower()
            is_forma = "forma" in low
            is_prime = "prime" in low
            out.append(
                SimpleNamespace(
                    raw_text=s,
                    matched_zh=s,
                    matched_en=s,
                    slug=low.replace(" ", "_"),
                    is_forma=is_forma,
                    is_matched=is_prime or is_forma,
                    plat_price=25.0 if is_prime else None,
                    ducats=45 if is_prime else 0,
                    match_score=0.96 if (is_prime or is_forma) else 0.0,
                )
            )
        return out


class TestRelicReliability(unittest.TestCase):
    def test_ee_log_truncation_and_recreation_recovers_and_triggers_relic(self) -> None:
        _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / "EE.log"
            log_file.write_text("0.001 Boot\n" + ("X" * 2048) + "\n", encoding="utf-8")

            watcher = EELogRelicWatcher(
                log_file,
                poll_interval_ms=40,
                capture_delay_ms=0,
                cooldown_sec=5.0,
            )
            hits: list[tuple[str, float]] = []
            restarts: list[str] = []
            watcher.relic_screen_triggered_detail.connect(lambda r, ts: hits.append((r, ts)))
            watcher.game_restarted.connect(restarts.append)
            watcher.set_enabled(True)

            # Simulate Warframe restart: file is truncated smaller than previous offset
            # and immediately receives a new relic reward trigger line
            log_file.write_text(
                "0.050 Sys [Info]: Current time: Tue Dec 14\n"
                "12.345 Script [Info]: ProjectionRewardChoice.lua: Got rewards\n",
                encoding="utf-8",
            )
            _spin_ms(220)

            self.assertGreaterEqual(len(restarts), 1)
            self.assertEqual(len(hits), 1)
            self.assertIn("Got rewards", hits[0][0])
            self.assertGreater(hits[0][1], 0.0)
            watcher.stop()

    def test_endless_multi_round_relic_triggers_not_locked_by_old_cooldown(self) -> None:
        _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / "EE.log"
            log_file.write_text("0.001 Boot\n", encoding="utf-8")

            watcher = EELogRelicWatcher(
                log_file,
                poll_interval_ms=40,
                capture_delay_ms=0,
                cooldown_sec=12.0,
            )
            hits: list[str] = []
            watcher.relic_screen_triggered.connect(hits.append)
            watcher.set_enabled(True)

            # Round 1 triggers and enters 20s post-success silence
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("100.000 Script [Info]: ProjectionRewardChoice.lua: Got rewards\n")
            _spin_ms(160)
            self.assertEqual(len(hits), 1)
            watcher.silence_after_success(20.0)
            self.assertTrue(watcher.is_silenced)

            # Round 1 finishes & closes -> watcher must shorten residual silence/cooldown
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("115.000 Script [Info]: ProjectionRewardChoice.lua: Relic reward screen shut down\n")
            _spin_ms(160)
            self.assertLessEqual(watcher.silence_remaining_sec, 1.1)

            # Wait past the brief 1.0s post-close guard, then Round 2 arrives -> MUST trigger!
            _spin_ms(1150)
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("180.000 Script [Info]: ProjectionRewardChoice.lua: Pause countdown done\n")
            _spin_ms(180)
            self.assertEqual(len(hits), 2)
            self.assertIn("Pause countdown done", hits[1])
            watcher.stop()

    def test_adaptive_burst_recovers_from_empty_first_frame_and_upgrades_to_4_parts(self) -> None:
        _ensure_qapp()
        capturer = _FakeCapturer()
        # Attempt 1: fade-in blank frame (0 matches)
        # Attempt 2: partial fade-in (2 matches) -> immediate render (is_final=False)
        # Attempt 3: full 4 rewards visible (4 matches) -> in-place upgrade & stop (is_final=True)
        ocr = _FakeSequencedOCR(
            [
                [],
                ["Wisp Prime Blueprint", "Glaive Prime Blade"],
                [
                    "Wisp Prime Blueprint",
                    "Glaive Prime Blade",
                    "Gauss Prime Systems",
                    "Forma Blueprint",
                ],
            ]
        )
        prices = _FakePrimePrices()
        logs: list[str] = []

        worker = RelicAdaptiveCaptureWorker(
            req_id=42,
            capturer=capturer,
            roi_manager=None,  # type: ignore[arg-type]
            ocr=ocr,
            prime_prices=prices,  # type: ignore[arg-type]
            trigger_hit_ts=time.perf_counter(),
            retry_schedule_sec=(0.01, 0.04, 0.08, 0.14),
            logger=logs.append,
        )
        emissions: list[tuple[int, int, bool]] = []
        loop = QEventLoop()

        def _on_ready(rid: int, matches: object, _ms: float, is_final: bool) -> None:
            emissions.append((rid, len(list(matches)), bool(is_final)))  # type: ignore[arg-type]
            if is_final:
                loop.quit()

        worker.relic_ready.connect(_on_ready)
        worker.finished.connect(loop.quit)
        worker.start()
        QTimer.singleShot(2000, loop.quit)
        loop.exec()
        worker.wait(1000)

        self.assertEqual(emissions, [(42, 2, False), (42, 4, True)])
        self.assertEqual(worker.attempt_count, 3)
        self.assertTrue(any("[RelicTiming]" in ln and "matches=4" in ln for ln in logs))

    def test_mission_prewarm_signal_and_focus_guard_prevent_transient_close(self) -> None:
        _ensure_qapp()
        self.assertTrue(
            is_mission_or_fissure_entry_line(
                "835.330 Sys [Info]: Client finished loading /Lotus/Levels/Proc/Infestation/InfestedCorpusShipExterminate/abc.lp"
            )
        )
        # `Relic timer closed` fires BEFORE `Got rewards` -> MUST NOT be treated as screen close!
        self.assertFalse(is_relic_screen_closed_line("672.066 Script [Info]: ProjectionsCountdown.lua: Relic timer closed"))
        self.assertTrue(
            is_relic_screen_closed_line("687.078 Script [Info]: ProjectionRewardChoice.lua: Relic reward screen shut down")
        )
        self.assertTrue(
            is_relic_screen_closed_line("687.078 Script [Info]: ProjectionRewardChoice.lua: Selection countdown done")
        )
        self.assertTrue(
            is_relic_reward_trigger_line("200.0 Script [Info]: ProjectionRewardChoice.lua: Showing rewards")
        )

        # SmartFocusWatcher with confirm_ticks=3 & protect_for must not drop overlay on transient jitter
        cur_title = ["Warframe"]
        fw = SmartFocusWatcher(
            enabled=True,
            title_provider=lambda: cur_title[0],
            focus_loss_confirm_ticks=3,
        )
        fw.protect_for(2.0)
        cur_title[0] = ""  # Transient empty title during borderless/fullscreen popup
        act, _ = fw.evaluate_game_focus_for_standby(is_active_mode=True, awaiting_game_focus=False)
        self.assertEqual(act, "noop")
        self.assertEqual(fw.evaluate_focus(drag_unlocked=False), "noop")

        # Even without protection, single-tick focus blip must NOT trigger pause/hide
        fw2 = SmartFocusWatcher(
            enabled=True,
            title_provider=lambda: cur_title[0],
            focus_loss_confirm_ticks=3,
        )
        cur_title[0] = "Desktop"
        self.assertEqual(fw2.evaluate_game_focus_for_standby(is_active_mode=True)[0], "noop")
        self.assertEqual(fw2.evaluate_game_focus_for_standby(is_active_mode=True)[0], "noop")
        self.assertEqual(fw2.evaluate_game_focus_for_standby(is_active_mode=True)[0], "pause")

    def test_same_batch_stale_trigger_followed_by_shutdown_is_discarded(self) -> None:
        _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / "EE.log"
            log_file.write_text("0.001 Boot\n", encoding="utf-8")

            watcher = EELogRelicWatcher(
                log_file,
                poll_interval_ms=40,
                capture_delay_ms=0,
                cooldown_sec=10.0,
            )
            hits: list[str] = []
            closed: list[str] = []
            watcher.relic_screen_triggered.connect(hits.append)
            watcher.relic_screen_closed.connect(closed.append)
            watcher.set_enabled(True)

            # Delayed flush delivers BOTH `Got rewards` and `Relic reward screen shut down` in one batch
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("672.066 Script [Info]: ProjectionsCountdown.lua: Relic timer closed\n")
                fh.write("672.066 Script [Info]: ProjectionRewardChoice.lua: Got rewards\n")
                fh.write("687.078 Script [Info]: ProjectionRewardChoice.lua: Selection countdown done\n")
                fh.write("687.078 Script [Info]: ProjectionRewardChoice.lua: Relic reward screen shut down\n")

            _spin_ms(200)
            self.assertEqual(hits, [])
            self.assertEqual(len(closed), 1)
            watcher.stop()

    def test_mission_zone_state_machine_wake_endless_and_orbiter_hibernate(self) -> None:
        _ensure_qapp()
        # Direct parser checks
        self.assertIs(
            parse_mission_zone_line("4.999 Sys [Info]: Loading /Lotus/Levels/Proc/PlayerShip/AeAi.lp"),
            False,
        )
        self.assertIs(
            parse_mission_zone_line("10.0 Sys [Info]: Loading /Lotus/Levels/Hub/Backroom/Main.lp"),
            False,
        )
        self.assertIs(
            parse_mission_zone_line("12.0 Sys [Info]: Loading /Lotus/Levels/ClanDojo/Dojo.lp"),
            False,
        )
        self.assertIs(
            parse_mission_zone_line(
                "835.330 Sys [Info]: Client finished loading /Lotus/Levels/Proc/Infestation/InfestedCorpusShipExterminate/x.lp"
            ),
            True,
        )
        # Sub-tile Spot-loading must NOT flip state
        self.assertIsNone(
            parse_mission_zone_line("833.095 Sys [Info]: Spot-loading /Lotus/Levels/Backdrops/EarthRegionShip/0.bsp")
        )

        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / "EE.log"
            log_file.write_text("0.001 Boot\n", encoding="utf-8")
            watcher = EELogRelicWatcher(log_file, poll_interval_ms=40, capture_delay_ms=0)
            zones: list[bool] = []
            watcher.mission_zone_changed.connect(lambda in_m, _r: zones.append(in_m))
            watcher.set_enabled(True)
            # Default without mission line in EE.log tail -> hibernated (False)
            self.assertFalse(watcher.in_mission)

            # Enter endless Exterminate/Survival mission -> wake (True)
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(
                    "835.330 Sys [Info]: Client finished loading /Lotus/Levels/Proc/Infestation/InfestedCorpusShipExterminate/x.lp\n"
                )
            _spin_ms(160)
            self.assertTrue(watcher.in_mission)

            # Endless round-to-round transition has no safe-zone load -> stays True
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("900.000 Script [Info]: ProjectionRewardChoice.lua: Relic reward screen shut down\n")
            _spin_ms(160)
            self.assertTrue(watcher.in_mission)

            # Extract back to Orbiter -> hibernate (False)
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("924.420 Sys [Info]: Loading /Lotus/Levels/Proc/PlayerShip/AeAi.lp\n")
            _spin_ms(160)
            self.assertFalse(watcher.in_mission)
            self.assertEqual(zones, [True, False])
            watcher.stop()

    def test_visual_watcher_zero_ocr_in_combat_suppresses_static_menu_and_dedups_late_ee_log(self) -> None:
        _ensure_qapp()
        rng = np.random.default_rng(1234)
        # 1. Dynamic combat frames -> 0 OCR calls
        combat_frames = [rng.integers(0, 255, size=(60, 240, 3), dtype=np.uint8) for _ in range(5)]
        # 2. Static pause menu (high contrast stripes, non-relic) -> probed ONCE then suppressed
        pause_menu = np.zeros((60, 240, 3), dtype=np.uint8)
        pause_menu[:, ::8, :] = 220
        # 3. Static relic reward screen (distinct checkerboard pattern) -> probed & triggers immediately
        relic_screen = np.zeros((60, 240, 3), dtype=np.uint8)
        relic_screen[::4, ::6, :] = 240
        relic_screen[2::4, 3::6, :] = 180

        frame_queue = (
            combat_frames
            + [pause_menu, pause_menu, pause_menu, pause_menu]
            + [relic_screen, relic_screen]
        )
        frame_idx = [0]

        class _SeqCapturer:
            def capture_mode_regions(self, work_mode: str, roi_manager=None):
                i = min(frame_idx[0], len(frame_queue) - 1)
                frame_idx[0] += 1
                return {work_mode: frame_queue[i]}, {"region_ratios": {work_mode: (0.2, 0.2, 0.6, 0.2)}}

        # Probe 1 (pause menu) -> 0 matches; Probe 2 (relic screen) -> 3 Prime matches
        ocr = _FakeSequencedOCR(
            [
                [],
                ["Wisp Prime Blueprint", "Glaive Prime Blade", "Gauss Prime Systems"],
            ]
        )
        prices = _FakePrimePrices()
        detected: list[int] = []

        v_watcher = RelicVisualWatcher(
            capturer_factory=lambda: _SeqCapturer(),  # type: ignore[arg-type]
            roi_manager=None,  # type: ignore[arg-type]
            ocr_factory=lambda: ocr,  # type: ignore[arg-type]
            prime_prices=prices,  # type: ignore[arg-type]
            gate=RelicVisualGate(stable_confirm_frames=2),
        )
        v_watcher.relic_detected.connect(lambda matches, _s, _r, _ms: detected.append(len(list(matches))))

        # Feed 5 dynamic combat frames -> strictly 0 OCR calls
        for _ in range(5):
            v_watcher.step_once()
        self.assertEqual(ocr.calls, 0)

        # Feed 4 identical pause-menu frames -> strictly 1 OCR probe, then suppressed
        for _ in range(4):
            v_watcher.step_once()
        self.assertEqual(ocr.calls, 1)
        self.assertEqual(detected, [])

        # Feed 2 identical relic-screen frames -> triggers detection immediately
        v_watcher.step_once()
        v_watcher.step_once()
        self.assertEqual(ocr.calls, 2)
        self.assertEqual(detected, [3])

        # Verify delayed EE.log `Got rewards` is deduplicated when visual engine silences watcher
        with tempfile.TemporaryDirectory() as td:
            log_file = Path(td) / "EE.log"
            log_file.write_text("0.001 Boot\n", encoding="utf-8")
            ee_watcher = EELogRelicWatcher(log_file, poll_interval_ms=40, capture_delay_ms=0)
            ee_hits: list[str] = []
            ee_watcher.relic_screen_triggered.connect(ee_hits.append)
            ee_watcher.set_enabled(True)
            # Visual engine already triggered and silenced EE.log for this round
            ee_watcher.silence_after_success(25.0)
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write("891.659 Script [Info]: ProjectionRewardChoice.lua: Got rewards\n")
            _spin_ms(160)
            self.assertEqual(ee_hits, [])
            ee_watcher.stop()

    def test_visual_watcher_rejects_starchart_text_and_empty_shell_matches(self) -> None:
        _ensure_qapp()
        # 1. Direct validator checks: `- | -` empty shell MUST be rejected
        empty_shell = SimpleNamespace(
            raw_text="全能 裂缝",
            matched_zh="全能 裂缝",
            matched_en="全能 裂缝",
            plat_price=None,
            ducats=0,
            is_forma=False,
            is_matched=False,
            match_score=0.0,
        )
        self.assertFalse(is_valid_visual_relic_match(empty_shell))
        self.assertTrue(has_non_relic_screen_keywords(["虚空裂缝", "遗物内含 +1 钢铁精华", "珊瑚石（佩里塔）"]))

        # 2. Visual watcher scanning static Star Chart frame MUST emit 0 detections and suppress fingerprint
        starchart_frame = np.zeros((60, 240, 3), dtype=np.uint8)
        starchart_frame[:, ::6, :] = 210

        class _StaticCapturer:
            def capture_mode_regions(self, work_mode: str, roi_manager=None):
                return {work_mode: starchart_frame}, {"region_ratios": {work_mode: (0.2, 0.2, 0.6, 0.2)}}

        ocr = _FakeSequencedOCR(
            [
                ["虚空裂缝", "遗物内含 +1 钢铁精华", "采收花粉 (178-180) - 污沼派达扎纳", "珊瑚石 (佩里塔)"],
            ]
        )
        detected: list[int] = []
        vw = RelicVisualWatcher(
            capturer_factory=lambda: _StaticCapturer(),  # type: ignore[arg-type]
            roi_manager=None,  # type: ignore[arg-type]
            ocr_factory=lambda: ocr,  # type: ignore[arg-type]
            prime_prices=_FakePrimePrices(),  # type: ignore[arg-type]
            gate=RelicVisualGate(stable_confirm_frames=2),
        )
        vw.relic_detected.connect(lambda m, _s, _r, _ms: detected.append(len(list(m))))

        # 5 ticks on static Star Chart -> probed once, rejected, suppressed, ZERO popup emissions
        for _ in range(5):
            vw.step_once()
        self.assertEqual(detected, [])
        self.assertEqual(ocr.calls, 1)

    def test_startup_probe_restores_initial_mission_zone_from_ee_log_tail(self) -> None:
        _ensure_qapp()
        with tempfile.TemporaryDirectory() as td:
            # Missing EE.log -> False (hibernated)
            missing_log = Path(td) / "missing_EE.log"
            self.assertFalse(probe_initial_mission_zone_from_ee_log(missing_log))

            # Last zone is Orbiter / Star Chart (SolarMapTau) -> False
            log_safe = Path(td) / "EE_safe.log"
            log_safe.write_text(
                "835.330 Sys [Info]: Client finished loading /Lotus/Levels/Proc/Infestation/InfestedCorpusShipExterminate/x.lp\n"
                "924.420 Sys [Info]: Loading /Lotus/Levels/Proc/PlayerShip/AeAi.lp\n"
                "3348.174 Sys [Info]: Starting new background region: /Lotus/Levels/Hub/SolarMapTau.level\n",
                encoding="utf-8",
            )
            self.assertFalse(probe_initial_mission_zone_from_ee_log(log_safe))
            w_safe = EELogRelicWatcher(log_safe, poll_interval_ms=40)
            w_safe.set_enabled(True)
            self.assertFalse(w_safe.in_mission)
            w_safe.stop()

            # Last zone is combat mission (mid-mission launch) -> True
            log_mission = Path(td) / "EE_mission.log"
            log_mission.write_text(
                "924.420 Sys [Info]: Loading /Lotus/Levels/Proc/PlayerShip/AeAi.lp\n"
                "1200.500 Sys [Info]: Client finished loading /Lotus/Levels/Proc/Corpus/CorpusShipIntel/abc.lp\n",
                encoding="utf-8",
            )
            self.assertTrue(probe_initial_mission_zone_from_ee_log(log_mission))
            w_mission = EELogRelicWatcher(log_mission, poll_interval_ms=40)
            w_mission.set_enabled(True)
            self.assertTrue(w_mission.in_mission)
            w_mission.stop()

    def test_relic_page_exit_ignores_high_mse_when_corr_high_and_requires_low_corr(self) -> None:
        from unittest.mock import patch
        from src.ocr_worker import F9PagePresenceWatcher

        _ensure_qapp()
        anchor = np.linspace(40.0, 200.0, 40 * 160, dtype=np.float32).reshape(40, 160)
        watcher = F9PagePresenceWatcher(
            watch_id=1,
            work_mode="relic_rewards",
            anchor_signature=anchor,
            capturer=None,  # type: ignore[arg-type]
            roi_manager=None,  # type: ignore[arg-type]
        )
        self.assertGreaterEqual(watcher.min_hold_sec, 2.5)
        # Even with mse=2500 (> extreme_mse_threshold) and corr=0.98, MUST NOT trigger exit
        with patch("src.ocr_worker.is_page_exited", return_value=(True, 2500.0, 0.98)):
            self.assertFalse(watcher._detector.update(anchor))
            self.assertFalse(watcher._detector.update(anchor))
            self.assertFalse(watcher._detector.update(anchor))

        # Only when corr genuinely drops (< 0.60) for 2 consecutive frames does exit trigger
        with patch("src.ocr_worker.is_page_exited", return_value=(True, 2500.0, 0.25)):
            self.assertFalse(watcher._detector.update(anchor))
            self.assertTrue(watcher._detector.update(anchor))

    def test_visual_watcher_blocks_combat_mad10_and_breaks_suppression_when_fadein_text_appears(self) -> None:
        _ensure_qapp()
        base = np.zeros((60, 240, 3), dtype=np.uint8)
        base[:, ::6, :] = 100
        # Combat jitter frames: alternating brightness shift of +-10 (MAD = 10.0 > 5.5) -> 0 OCR
        combat_a = np.clip(base.astype(np.int16) + 10, 0, 255).astype(np.uint8)
        combat_b = np.clip(base.astype(np.int16), 0, 255).astype(np.uint8)
        # Fade-in frame (still blank text) -> probed once & suppressed
        fade_blank = base.copy()
        # Text appears clearly (shift > 4.5 MAD on text bands) -> breaks suppression & detects
        fade_ready = base.copy()
        fade_ready[15:45, :, :] = np.clip(fade_ready[15:45, :, :].astype(np.int16) + 16, 0, 255).astype(np.uint8)

        frames = [combat_a, combat_b, combat_a, combat_b, fade_blank, fade_blank, fade_ready, fade_ready]
        idx = [0]

        class _SeqCap:
            def capture_mode_regions(self, work_mode: str, roi_manager=None):
                f = frames[min(idx[0], len(frames) - 1)]
                idx[0] += 1
                return {work_mode: f}, {"region_ratios": {work_mode: (0.2, 0.2, 0.6, 0.2)}}

        ocr = _FakeSequencedOCR([[], ["Wisp Prime Blueprint", "Glaive Prime Blade"]])
        detected: list[int] = []
        vw = RelicVisualWatcher(
            capturer_factory=lambda: _SeqCap(),  # type: ignore[arg-type]
            roi_manager=None,  # type: ignore[arg-type]
            ocr_factory=lambda: ocr,  # type: ignore[arg-type]
            prime_prices=_FakePrimePrices(),  # type: ignore[arg-type]
        )
        vw.relic_detected.connect(lambda m, _s, _r, _ms: detected.append(len(list(m))))

        # 4 combat frames (MAD=10.0 > 5.5) -> 0 OCR calls
        for _ in range(4):
            vw.step_once()
        self.assertEqual(ocr.calls, 0)

        # 2 fade-in blank frames -> 1 probe_miss (suppressed)
        vw.step_once()
        vw.step_once()
        self.assertEqual(ocr.calls, 1)
        self.assertEqual(detected, [])

        # 2 fade-ready frames (text appears, MAD > 4.5 vs suppressed) -> breaks suppression & detects!
        vw.step_once()
        vw.step_once()
        self.assertEqual(ocr.calls, 2)
        self.assertEqual(detected, [2])

    def test_visual_watcher_rejects_inventory_header_and_allows_fissure_reward_header(self) -> None:
        from src.ocr_worker import has_non_relic_screen_keywords, is_valid_relic_header_texts

        _ensure_qapp()
        # Direct header validator checks
        self.assertFalse(is_valid_relic_header_texts(["仓库"]))
        self.assertFalse(is_valid_relic_header_texts(["Inventory"]))
        self.assertFalse(is_valid_relic_header_texts([]))
        self.assertFalse(is_valid_relic_header_texts(["虚空裂缝", "遗物内含"]))
        self.assertFalse(is_valid_relic_header_texts(["虚空裂缝 / 选择遗物"]))
        self.assertFalse(is_valid_relic_header_texts(["虚空裂缝", "选择遗物"]))
        self.assertFalse(is_valid_relic_header_texts(["VOID FISSURE / SELECT A RELIC"]))
        self.assertFalse(is_valid_relic_header_texts(["SELECT RELIC"]))
        self.assertTrue(has_non_relic_screen_keywords(["中纪 C10 遗物 - 可能获得的奖励"]))
        self.assertTrue(is_valid_relic_header_texts(["虚空裂缝 / 报酬"]))
        self.assertTrue(is_valid_relic_header_texts(["VOID FISSURE", "REWARDS"]))

        # Safe-zone EE.log checks for Dojo connect / LotusHub / Inventory SWF
        self.assertIs(
            parse_mission_zone_line(
                "9394.894 Sys [Info]: ===[ Game successfully connected to: /Lotus/Levels/ClanDojo/ClanDojoProcLevel/abc.lp ]==="
            ),
            False,
        )
        self.assertIs(
            parse_mission_zone_line("9396.407 Sys [Info]: LotusHub HMSG_JOIN: channel=abc, hubIndex=0"),
            False,
        )
        self.assertIs(
            parse_mission_zone_line("9400.000 Sys [Info]: Created /Lotus/Interface/Inventory.swf"),
            False,
        )

        static_roi = np.zeros((60, 240, 3), dtype=np.uint8)
        static_roi[:, ::6, :] = 200
        header_crop = np.zeros((40, 120, 3), dtype=np.uint8)
        header_crop[:, ::4, :] = 180

        class _HeaderCap:
            def capture_mode_regions(self, work_mode: str, roi_manager=None):
                return {work_mode: static_roi}, {
                    "monitor_width": 1920,
                    "monitor_height": 1080,
                    "region_ratios": {work_mode: (0.2, 0.2, 0.6, 0.2)},
                }

            def capture_region_box(self, region, monitor_index=None):
                return header_crop, {"capture_width": 120, "capture_height": 40}

        # Case 1: Inventory screen (4 Prime parts in ROI, but top-left header is "仓库") -> MUST reject & suppress!
        inv_logs: list[str] = []
        inv_detected: list[int] = []
        inv_ocr = _FakeSequencedOCR(
            [
                [
                    "Wisp Prime Blueprint",
                    "Glaive Prime Blade",
                    "Gauss Prime Systems",
                    "Forma Blueprint",
                ],
                ["仓库"],
            ]
        )
        vw_inv = RelicVisualWatcher(
            capturer_factory=lambda: _HeaderCap(),  # type: ignore[arg-type]
            roi_manager=None,  # type: ignore[arg-type]
            ocr_factory=lambda: inv_ocr,  # type: ignore[arg-type]
            prime_prices=_FakePrimePrices(),  # type: ignore[arg-type]
            gate=RelicVisualGate(stable_confirm_frames=2),
            logger=inv_logs.append,
        )
        vw_inv.relic_detected.connect(lambda m, _s, _r, _ms: inv_detected.append(len(list(m))))
        for _ in range(5):
            vw_inv.step_once()
        self.assertEqual(inv_detected, [])
        self.assertEqual(inv_ocr.calls, 2)  # 1 ROI OCR + 1 header OCR, then suppressed
        self.assertTrue(any("header_rejected" in ln for ln in inv_logs))

        # Case 2: Authentic Relic Reward screen (Prime parts + "虚空裂缝 / 报酬") -> MUST pass & emit!
        ok_detected: list[int] = []
        ok_ocr = _FakeSequencedOCR(
            [
                ["Wisp Prime Blueprint", "Glaive Prime Blade", "Forma Blueprint"],
                ["虚空裂缝 / 报酬"],
            ]
        )
        vw_ok = RelicVisualWatcher(
            capturer_factory=lambda: _HeaderCap(),  # type: ignore[arg-type]
            roi_manager=None,  # type: ignore[arg-type]
            ocr_factory=lambda: ok_ocr,  # type: ignore[arg-type]
            prime_prices=_FakePrimePrices(),  # type: ignore[arg-type]
            gate=RelicVisualGate(stable_confirm_frames=2),
        )
        vw_ok.relic_detected.connect(lambda m, _s, _r, _ms: ok_detected.append(len(list(m))))
        vw_ok.step_once()
        vw_ok.step_once()
        self.assertEqual(ok_detected, [3])


if __name__ == "__main__":
    unittest.main()
