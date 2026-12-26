"""Background OCR worker threads & 2-second mode-switch debouncer.

Provides:
  - `AutoOCRModeDebouncer`: 2.0-second `QTimer` debounce guard before launching
    auto-OCR (`single_riven` / `reroll`). Rapid F8 presses cancel the pending
    timer immediately so skipping past auto-OCR modes triggers ZERO capture or OCR.
  - `MonitorWorker(QThread)`: periodic MSE change-gated RapidOCR strictly for
    `single_riven` and `reroll` modes.
  - `ManualCaptureWorker(QThread)`: one-shot F9 capture worker for `chat_riven`
    and `relic_rewards` (0% idle CPU).
"""

from __future__ import annotations

import gc
import sys
import threading
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Callable, Dict, List, Optional, Sequence, Tuple

if TYPE_CHECKING:
    import numpy as np
from PyQt6.QtCore import QObject, QThread, QTimer, pyqtSignal

from src.capture import (
    ScreenCapturer,
    compute_frame_mse,
    extract_crops_change_signature,
    is_page_exited,
)
from src.evaluator import (
    CardDataSignature,
    DualComparisonResult,
    RerollDataSignature,
    RivenEvaluation,
    RivenEvaluator,
    build_card_data_signature,
    build_reroll_data_signature,
    cards_stat_numbers_equivalent,
    compare_riven_evaluations,
    is_complete_riven_frame,
    reroll_stat_numbers_equivalent,
)
from src.ocr_engine import RivenOCREngine, detect_riven_rank_dots
from src.overlay_ui import EvaluatedRivenCard
from src.relic_prices import PrimePriceStore
from src.riven_parser import RivenData, RivenParser
from src.roi_manager import (
    MODE_CHAT_RIVEN,
    MODE_RELIC_REWARDS,
    MODE_REROLL,
    MODE_RIVEN_UNIFIED,
    ROIManager,
)

DEFAULT_AUTO_OCR_DEBOUNCE_MS = 2000


def get_ocr_models_dir() -> Path:
    """Return writable local cache directory for on-demand multilingual RapidOCR ONNX models."""
    if sys.platform == "win32":
        from src.data_updater import get_data_dir

        return get_data_dir() / "ocr_models"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "WarframeRivenOverlay" / "ocr_models"
    return Path.home() / ".config" / "WarframeRivenOverlay" / "ocr_models"


@dataclass(frozen=True)
class OCRModelSpec:
    """Metadata & download sources for one multilingual RapidOCR recognition model group."""

    group: str
    is_builtin: bool
    model_filename: str = ""
    dict_filename: str = ""
    model_urls: Tuple[str, ...] = ()
    dict_urls: Tuple[str, ...] = ()


@dataclass(frozen=True)
class OCRModelStatus:
    """Inspection result returned by `OCRModelManager.check_model_status`."""

    lang_code: str
    group: str
    is_builtin: bool
    is_ready: bool
    rec_model_path: Optional[Path] = None
    rec_keys_path: Optional[Path] = None


_MS_BASE = "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0"
_GH_DICT_BASE = "https://raw.githubusercontent.com/PaddlePaddle/PaddleOCR/release/2.7/ppocr/utils/dict"

OCR_MODEL_GROUPS: Dict[str, OCRModelSpec] = {
    "builtin_ch_en": OCRModelSpec(group="builtin_ch_en", is_builtin=True),
    "chinese_cht": OCRModelSpec(
        group="chinese_cht",
        is_builtin=False,
        model_filename="chinese_cht_PP-OCRv3_rec_mobile.onnx",
        dict_filename="chinese_cht_dict.txt",
        model_urls=(f"{_MS_BASE}/onnx/PP-OCRv4/rec/chinese_cht_PP-OCRv3_rec_mobile.onnx",),
        dict_urls=(
            f"{_MS_BASE}/paddle/PP-OCRv4/rec/chinese_cht_PP-OCRv3_rec_mobile/chinese_cht_dict.txt",
            f"{_GH_DICT_BASE}/chinese_cht_dict.txt",
        ),
    ),
    "japan": OCRModelSpec(
        group="japan",
        is_builtin=False,
        model_filename="japan_PP-OCRv4_rec_mobile.onnx",
        dict_filename="japan_dict.txt",
        model_urls=(f"{_MS_BASE}/onnx/PP-OCRv4/rec/japan_PP-OCRv4_rec_mobile.onnx",),
        dict_urls=(
            f"{_MS_BASE}/paddle/PP-OCRv4/rec/japan_PP-OCRv4_rec_mobile/japan_dict.txt",
            f"{_GH_DICT_BASE}/japan_dict.txt",
        ),
    ),
    "korean": OCRModelSpec(
        group="korean",
        is_builtin=False,
        model_filename="korean_PP-OCRv4_rec_mobile.onnx",
        dict_filename="korean_dict.txt",
        model_urls=(f"{_MS_BASE}/onnx/PP-OCRv4/rec/korean_PP-OCRv4_rec_mobile.onnx",),
        dict_urls=(
            f"{_MS_BASE}/paddle/PP-OCRv4/rec/korean_PP-OCRv4_rec_mobile/korean_dict.txt",
            f"{_GH_DICT_BASE}/korean_dict.txt",
        ),
    ),
    "cyrillic": OCRModelSpec(
        group="cyrillic",
        is_builtin=False,
        model_filename="cyrillic_PP-OCRv3_rec_mobile.onnx",
        dict_filename="cyrillic_dict.txt",
        model_urls=(f"{_MS_BASE}/onnx/PP-OCRv4/rec/cyrillic_PP-OCRv3_rec_mobile.onnx",),
        dict_urls=(
            f"{_MS_BASE}/paddle/PP-OCRv4/rec/cyrillic_PP-OCRv3_rec_mobile/cyrillic_dict.txt",
            f"{_GH_DICT_BASE}/cyrillic_dict.txt",
        ),
    ),
    "latin": OCRModelSpec(
        group="latin",
        is_builtin=False,
        model_filename="latin_PP-OCRv3_rec_mobile.onnx",
        dict_filename="latin_dict.txt",
        model_urls=(f"{_MS_BASE}/onnx/PP-OCRv4/rec/latin_PP-OCRv3_rec_mobile.onnx",),
        dict_urls=(
            f"{_MS_BASE}/paddle/PP-OCRv4/rec/latin_PP-OCRv3_rec_mobile/latin_dict.txt",
            f"{_GH_DICT_BASE}/latin_dict.txt",
        ),
    ),
    "thai": OCRModelSpec(
        group="thai",
        is_builtin=False,
        model_filename="th_PP-OCRv5_rec_mobile.onnx",
        dict_filename="ppocrv5_th_dict.txt",
        model_urls=(f"{_MS_BASE}/onnx/PP-OCRv5/rec/th_PP-OCRv5_rec_mobile.onnx",),
        dict_urls=(
            f"{_MS_BASE}/paddle/PP-OCRv5/rec/th_PP-OCRv5_rec_mobile/ppocrv5_th_dict.txt",
        ),
    ),
}

LANG_TO_OCR_GROUP: Dict[str, str] = {
    "zh_CN": "builtin_ch_en",
    "en_US": "builtin_ch_en",
    "zh_TW": "chinese_cht",
    "ja_JP": "japan",
    "ko_KR": "korean",
    "ru_RU": "cyrillic",
    "uk_UA": "cyrillic",
    "fr_FR": "latin",
    "it_IT": "latin",
    "de_DE": "latin",
    "es_ES": "latin",
    "pt_BR": "latin",
    "pl_PL": "latin",
    "tr_TR": "latin",
    "th_TH": "thai",
}


class OCRModelManager:
    """Checks local cache and downloads missing multilingual RapidOCR ONNX models on demand."""

    def __init__(self, models_dir: Optional[str | Path] = None) -> None:
        self.models_dir = Path(models_dir) if models_dir else get_ocr_models_dir()

    def get_spec(self, lang_code: str) -> OCRModelSpec:
        grp = LANG_TO_OCR_GROUP.get(lang_code, "builtin_ch_en")
        return OCR_MODEL_GROUPS[grp]

    def check_model_status(self, lang_code: str) -> OCRModelStatus:
        spec = self.get_spec(lang_code)
        if spec.is_builtin:
            return OCRModelStatus(
                lang_code=lang_code,
                group=spec.group,
                is_builtin=True,
                is_ready=True,
            )
        model_path = self.models_dir / spec.group / spec.model_filename
        dict_path = self.models_dir / spec.group / spec.dict_filename
        ready = (
            model_path.is_file()
            and model_path.stat().st_size > 0
            and dict_path.is_file()
            and dict_path.stat().st_size > 0
        )
        return OCRModelStatus(
            lang_code=lang_code,
            group=spec.group,
            is_builtin=False,
            is_ready=ready,
            rec_model_path=model_path if ready else None,
            rec_keys_path=dict_path if ready else None,
        )

    @staticmethod
    def _default_download(
        url: str,
        dest: Path,
        progress_cb: Optional[Callable[[int], None]] = None,
    ) -> None:
        req = urllib.request.Request(url, headers={"User-Agent": "RivenLens/3.0"})
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        with urllib.request.urlopen(req, timeout=30) as resp:
            total = int(resp.headers.get("Content-Length") or 0)
            read_bytes = 0
            with open(tmp, "wb") as out:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    out.write(chunk)
                    read_bytes += len(chunk)
                    if progress_cb and total > 0:
                        progress_cb(min(99, int(round(read_bytes * 100.0 / total))))
        tmp.replace(dest)

    def ensure_model(
        self,
        lang_code: str,
        *,
        progress_cb: Optional[Callable[[int], None]] = None,
        downloader: Optional[Callable[[str, Path, Optional[Callable[[int], None]]], None]] = None,
    ) -> OCRModelStatus:
        status = self.check_model_status(lang_code)
        if status.is_ready:
            if progress_cb:
                progress_cb(100)
            return status

        spec = self.get_spec(lang_code)
        model_dest = self.models_dir / spec.group / spec.model_filename
        dict_dest = self.models_dir / spec.group / spec.dict_filename
        dl_fn = downloader or self._default_download

        # Download ONNX model (0..85%) and dictionary (85..100%)
        last_err: Optional[Exception] = None
        if not (model_dest.is_file() and model_dest.stat().st_size > 0):
            for url in spec.model_urls:
                try:
                    dl_fn(
                        url,
                        model_dest,
                        (lambda pct: progress_cb(int(pct * 0.85))) if progress_cb else None,
                    )
                    last_err = None
                    break
                except Exception as exc:
                    last_err = exc
            if last_err is not None:
                raise last_err

        if not (dict_dest.is_file() and dict_dest.stat().st_size > 0):
            for url in spec.dict_urls:
                try:
                    dl_fn(
                        url,
                        dict_dest,
                        (lambda pct: progress_cb(85 + int(pct * 0.15))) if progress_cb else None,
                    )
                    last_err = None
                    break
                except Exception as exc:
                    last_err = exc
            if last_err is not None:
                raise last_err

        if progress_cb:
            progress_cb(100)
        return self.check_model_status(lang_code)


class OCRModelDownloadWorker(QThread):
    """Background worker that downloads missing multilingual RapidOCR ONNX models without blocking UI."""

    progress_changed = pyqtSignal(str, int)                 # lang_code, pct
    download_succeeded = pyqtSignal(str, object, object)    # lang_code, rec_model_path, rec_keys_path
    download_failed = pyqtSignal(str, str)                  # lang_code, error_msg

    def __init__(
        self,
        lang_code: str,
        manager: Optional[OCRModelManager] = None,
        downloader: Optional[Callable[[str, Path, Optional[Callable[[int], None]]], None]] = None,
    ) -> None:
        super().__init__()
        self.lang_code = lang_code
        self.manager = manager or OCR_MODEL_MANAGER
        self._downloader = downloader

    def run(self) -> None:
        try:
            st = self.manager.ensure_model(
                self.lang_code,
                progress_cb=lambda pct: self.progress_changed.emit(self.lang_code, int(pct)),
                downloader=self._downloader,
            )
            self.download_succeeded.emit(self.lang_code, st.rec_model_path, st.rec_keys_path)
        except Exception as exc:
            self.download_failed.emit(self.lang_code, str(exc))


OCR_MODEL_MANAGER = OCRModelManager()


class QThreadRetainer:
    """Keeps active & retiring QThread instances alive until Qt emits `finished`.

    Prevents both:
      1. Fatal Qt C++ abort `QThread: Destroyed while thread is still running` when
         users rapidly switch modes/languages/hotkeys while background OCR or
         downloads are still unwinding.
      2. Main GUI thread freezes caused by synchronous `thread.wait(...)` calls.
      3. `RuntimeError: wrapped C/C++ object ... has been deleted` when checking
         whether a previously completed worker is still running.
    """

    def __init__(self) -> None:
        self._threads: set[QThread] = set()

    @property
    def active_count(self) -> int:
        return len(self._threads)

    @staticmethod
    def is_running(thread: Optional[QThread]) -> bool:
        """Safely check `thread.isRunning()`, returning False if None or C++ object already deleted."""
        if thread is None:
            return False
        try:
            return bool(thread.isRunning())
        except RuntimeError:
            return False

    def _release(self, thread: QThread, on_finished: Optional[Callable[[], None]] = None) -> None:
        self._threads.discard(thread)
        if on_finished is not None:
            try:
                on_finished()
            except Exception:
                pass
        try:
            thread.deleteLater()
        except RuntimeError:
            pass

    def track(
        self,
        thread: Optional[QThread],
        on_finished: Optional[Callable[[], None]] = None,
    ) -> None:
        """Retain a reference to a QThread until its `finished` signal fires."""
        if thread is None:
            return
        if thread in self._threads:
            return
        self._threads.add(thread)
        try:
            thread.finished.connect(lambda t=thread, cb=on_finished: self._release(t, cb))
        except RuntimeError:
            self._release(thread, on_finished)

    def retire(
        self,
        thread: Optional[QThread],
        stop_fn: Optional[Callable[[], None]] = None,
    ) -> None:
        """Request cooperative stop WITHOUT blocking the GUI thread, retaining until finished."""
        if thread is None:
            return
        if stop_fn is not None:
            try:
                stop_fn()
            except Exception:
                pass
        if self.is_running(thread):
            self.track(thread)
            # Guard against race where thread finished right after isRunning() returned True
            if not self.is_running(thread):
                self._release(thread)
        else:
            self._release(thread)

    def wait_all(self, timeout_ms: int = 2000) -> None:
        """Bounded join used ONLY during final application shutdown."""
        deadline = time.monotonic() + max(0.05, timeout_ms / 1000.0)
        for th in list(self._threads):
            remaining_ms = max(1, int((deadline - time.monotonic()) * 1000.0))
            try:
                if self.is_running(th):
                    th.wait(remaining_ms)
            except RuntimeError:
                pass
            if not self.is_running(th):
                self._threads.discard(th)


class AutoOCRModeDebouncer(QObject):
    """Debounce guard delaying auto-OCR startup by `delay_ms` (default 2000ms) on mode switches."""

    debounced_ready = pyqtSignal(str)  # work_mode

    def __init__(
        self,
        delay_ms: int = DEFAULT_AUTO_OCR_DEBOUNCE_MS,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._delay_ms = max(0, int(delay_ms))
        self._pending_mode: Optional[str] = None
        self._generation: int = 0
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)

    @property
    def delay_ms(self) -> int:
        return self._delay_ms

    @property
    def pending_mode(self) -> Optional[str]:
        return self._pending_mode

    @property
    def is_pending(self) -> bool:
        return self._timer.isActive() and self._pending_mode is not None

    def cancel(self) -> None:
        """Immediately cancel any pending auto-OCR startup."""
        self._generation += 1
        self._pending_mode = None
        if self._timer.isActive():
            self._timer.stop()

    def schedule(self, mode: str) -> None:
        """Cancel any previous timer and arm a fresh `delay_ms` countdown for `mode`."""
        self.cancel()
        self._pending_mode = mode
        self._timer.start(self._delay_ms)

    def _on_timeout(self) -> None:
        mode = self._pending_mode
        self._pending_mode = None
        if mode is not None:
            self.debounced_ready.emit(mode)


class ManualCaptureWorker(QThread):
    """One-shot F9 capture worker for `chat_riven` & `relic_rewards` (0% background CPU)."""

    ocr_started = pyqtSignal(int, str)                  # req_id, work_mode (fired right after capture, before OCR)
    chat_riven_ready = pyqtSignal(int, object, float)   # req_id, List[EvaluatedRivenCard], elapsed_ms
    relic_ready = pyqtSignal(int, object, float)        # req_id, List[RelicRewardMatch], elapsed_ms
    failed = pyqtSignal(int, str)

    def __init__(
        self,
        req_id: int,
        work_mode: str,
        capturer: ScreenCapturer,
        roi_manager: ROIManager,
        ocr: RivenOCREngine,
        parser: RivenParser,
        evaluator: RivenEvaluator,
        prime_prices: Optional[PrimePriceStore] = None,
        fallback_to_raw: bool = True,
        disposition_override: Optional[float] = None,
    ) -> None:
        super().__init__()
        self.req_id = req_id
        self.work_mode = work_mode
        self.capturer = capturer
        self.roi_manager = roi_manager
        self.ocr = ocr
        self.parser = parser
        self.evaluator = evaluator
        self.prime_prices = prime_prices
        self.fallback_to_raw = fallback_to_raw
        self.disposition_override = disposition_override
        self.captured_anchor_signature: Optional[np.ndarray] = None
        self.captured_anchor_ratios: Optional[Tuple[float, float, float, float]] = None

    def run(self) -> None:
        t0 = time.perf_counter()
        try:
            crops, meta = self.capturer.capture_mode_regions(
                self.work_mode, roi_manager=self.roi_manager
            )
            self.captured_anchor_signature = extract_crops_change_signature(crops)
            ratios_map = meta.get("region_ratios") if isinstance(meta, dict) else None
            if isinstance(ratios_map, dict) and self.work_mode in ratios_map:
                self.captured_anchor_ratios = ratios_map[self.work_mode]
            # Notify UI right AFTER screenshot capture so working spinner never contaminates the captured ROI!
            self.ocr_started.emit(self.req_id, self.work_mode)
            if self.work_mode == MODE_CHAT_RIVEN:
                img = crops.get("chat_riven")
                if img is None:
                    raise RuntimeError("聊天紫卡区域截图为空")
                ocr_res = self.ocr.recognize(img, fallback_to_raw=self.fallback_to_raw)
                riven_data = self.parser.parse(ocr_res.lines)
                if riven_data.mod_rank is None:
                    dot_rank = detect_riven_rank_dots(
                        img,
                        ocr_boxes=ocr_res.boxes,
                        ocr_image_height=ocr_res.image_height,
                    )
                    if dot_rank is not None:
                        riven_data.mod_rank = dot_rank
                eval_data = self.evaluator.evaluate(
                    riven_data, disposition_override=self.disposition_override
                )
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                card = EvaluatedRivenCard(
                    label="聊天链接紫卡",
                    riven=riven_data,
                    evaluation=eval_data,
                    avg_confidence=ocr_res.avg_confidence,
                )
                self.chat_riven_ready.emit(self.req_id, [card], elapsed_ms)
            elif self.work_mode == MODE_RELIC_REWARDS:
                img = crops.get("relic_rewards")
                if img is None:
                    raise RuntimeError("开核桃奖励区域截图为空")
                ocr_res = self.ocr.recognize(img, fallback_to_raw=self.fallback_to_raw)
                if self.prime_prices is not None:
                    if ocr_res.boxes:
                        matches = self.prime_prices.match_ocr_boxes(
                            ocr_res.boxes,
                            image_width=ocr_res.image_width or int(img.shape[1]),
                        )
                    else:
                        matches = self.prime_prices.match_ocr_lines(ocr_res.lines)
                else:
                    matches = [ln.strip() for ln in ocr_res.lines if ln and len(ln.strip()) >= 2]
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                self.relic_ready.emit(self.req_id, matches, elapsed_ms)
        except Exception as exc:
            self.failed.emit(self.req_id, str(exc))


DEFAULT_RELIC_BURST_SCHEDULE_SEC: Tuple[float, ...] = (0.3, 0.7, 1.2, 1.8, 2.5)


class OCRWarmupWorker(QThread):
    """Lightweight background thread that silently pre-warms cv2/numpy/RapidOCR on mission entry."""

    warmup_finished = pyqtSignal(bool, float, str)  # (ok, elapsed_ms, reason_or_error)

    def __init__(
        self,
        capturer_factory: Callable[[], ScreenCapturer],
        ocr_factory: Callable[[], RivenOCREngine],
        *,
        reason: str = "",
        logger: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__()
        self._capturer_factory = capturer_factory
        self._ocr_factory = ocr_factory
        self._reason = reason
        self._log = logger or (lambda _msg: None)

    def run(self) -> None:
        t0 = time.perf_counter()
        try:
            self._capturer_factory()
            ocr = self._ocr_factory()
            if hasattr(ocr, "warmup"):
                ocr.warmup()
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self._log(
                f"OCR silent warmup ready in {elapsed_ms:.0f}ms (reason={self._reason or 'mission'})"
            )
            self.warmup_finished.emit(True, elapsed_ms, self._reason)
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self._log(f"OCR silent warmup failed ({elapsed_ms:.0f}ms): {exc!r}")
            self.warmup_finished.emit(False, elapsed_ms, str(exc))


class RelicAdaptiveCaptureWorker(QThread):
    """Adaptive short-window multi-frame capture & OCR worker for `EE.log` auto Relic recognition.

    Handles Warframe's ~0.5–1.0s Void Fissure reward fade-in animation without missing triggers:
      - Captures along `retry_schedule_sec` (default `0.3s -> 0.7s -> 1.2s -> 1.8s -> 2.5s` from EE.log hit).
      - Emits immediately as soon as any valid Prime part is recognized so the overlay pops up fast.
      - If initial recognition only caught 1–2 parts mid-fade, continues within the short window and
        emits an in-place refresh when more parts (e.g. 3–4) appear; stops immediately at 4 parts.
      - Logs precise timing breakdown: EE.log hit -> capture start -> OCR done -> match count.
    """

    ocr_started = pyqtSignal(int, str)                       # req_id, work_mode
    relic_ready = pyqtSignal(int, object, float, bool)       # req_id, matches, elapsed_ms, is_final
    failed = pyqtSignal(int, str)

    def __init__(
        self,
        req_id: int,
        capturer: Optional[ScreenCapturer],
        roi_manager: ROIManager,
        ocr: Optional[RivenOCREngine],
        prime_prices: Optional[PrimePriceStore] = None,
        *,
        capturer_factory: Optional[Callable[[], ScreenCapturer]] = None,
        ocr_factory: Optional[Callable[[], RivenOCREngine]] = None,
        fallback_to_raw: bool = True,
        trigger_hit_ts: Optional[float] = None,
        retry_schedule_sec: Sequence[float] = DEFAULT_RELIC_BURST_SCHEDULE_SEC,
        source_tag: str = "ee_log",
        initial_best_count: int = 0,
        logger: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__()
        self.req_id = int(req_id)
        self._capturer = capturer
        self._capturer_factory = capturer_factory
        self.roi_manager = roi_manager
        self._ocr = ocr
        self._ocr_factory = ocr_factory
        self.prime_prices = prime_prices
        self.fallback_to_raw = bool(fallback_to_raw)
        self.trigger_hit_ts = float(trigger_hit_ts) if trigger_hit_ts else time.perf_counter()
        self.retry_schedule_sec: Tuple[float, ...] = tuple(
            sorted(max(0.0, float(x)) for x in (retry_schedule_sec or DEFAULT_RELIC_BURST_SCHEDULE_SEC))
        ) or DEFAULT_RELIC_BURST_SCHEDULE_SEC
        self.source_tag = str(source_tag or "ee_log")
        self._initial_best_count = max(0, int(initial_best_count))
        self._log = logger or (lambda _msg: None)
        self._stop_event = threading.Event()
        self.captured_anchor_signature: Optional[np.ndarray] = None
        self.captured_anchor_ratios: Optional[Tuple[float, float, float, float]] = None
        self.attempt_count: int = 0
        self.last_match_count: int = 0

    def stop_capturing(self) -> None:
        self._stop_event.set()

    def _resolve_capturer(self) -> ScreenCapturer:
        if self._capturer is None and self._capturer_factory is not None:
            self._capturer = self._capturer_factory()
        if self._capturer is None:
            raise RuntimeError("ScreenCapturer 未初始化")
        return self._capturer

    def _resolve_ocr(self) -> RivenOCREngine:
        if self._ocr is None and self._ocr_factory is not None:
            self._ocr = self._ocr_factory()
        if self._ocr is None:
            raise RuntimeError("RivenOCREngine 未初始化")
        return self._ocr

    def _match_relic_frame(self, img: np.ndarray, ocr: RivenOCREngine) -> List[object]:
        ocr_res = ocr.recognize(img, fallback_to_raw=self.fallback_to_raw)
        if self.prime_prices is not None:
            if ocr_res.boxes:
                raw = list(
                    self.prime_prices.match_ocr_boxes(
                        ocr_res.boxes,
                        image_width=ocr_res.image_width or int(img.shape[1]),
                    )
                )
            else:
                raw = list(self.prime_prices.match_ocr_lines(ocr_res.lines))
            return [m for m in raw if is_valid_visual_relic_match(m)]
        return [ln.strip() for ln in ocr_res.lines if ln and len(ln.strip()) >= 2]

    def run(self) -> None:
        t0 = time.perf_counter()
        hit_ts = self.trigger_hit_ts
        best_matches: List[object] = []
        best_count = self._initial_best_count
        stable_non_improving = 0
        emitted_ocr_started = self._initial_best_count > 0
        last_error: Optional[Exception] = None
        total_attempts = len(self.retry_schedule_sec)

        try:
            capturer = self._resolve_capturer()
            ocr = self._resolve_ocr()

            for idx, target_offset_sec in enumerate(self.retry_schedule_sec, start=1):
                if self._stop_event.is_set():
                    return
                wait_sec = (hit_ts + target_offset_sec) - time.perf_counter()
                if wait_sec > 0.0:
                    if self._stop_event.wait(timeout=wait_sec):
                        return

                self.attempt_count = idx
                capture_ts = time.perf_counter()
                try:
                    crops, meta = capturer.capture_mode_regions(
                        MODE_RELIC_REWARDS, roi_manager=self.roi_manager
                    )
                    img = crops.get("relic_rewards")
                    if img is None:
                        raise RuntimeError("开核桃奖励区域截图为空")
                    sig = extract_crops_change_signature(crops)
                    ratios_map = meta.get("region_ratios") if isinstance(meta, dict) else None
                    ratios = (
                        ratios_map.get(MODE_RELIC_REWARDS)
                        if isinstance(ratios_map, dict)
                        else None
                    )
                except Exception as exc:
                    last_error = exc
                    self._log(
                        f"[RelicTiming] source={self.source_tag} | attempt={idx}/{total_attempts} | "
                        f"hit->cap={(capture_ts - hit_ts) * 1000.0:.0f}ms | capture_err={exc!r}"
                    )
                    continue

                if not emitted_ocr_started:
                    if ratios is not None:
                        self.captured_anchor_ratios = ratios
                    emitted_ocr_started = True
                    self.ocr_started.emit(self.req_id, MODE_RELIC_REWARDS)

                try:
                    matches = self._match_relic_frame(img, ocr)
                except Exception as exc:
                    last_error = exc
                    self._log(
                        f"[RelicTiming] source={self.source_tag} | attempt={idx}/{total_attempts} | "
                        f"hit->cap={(capture_ts - hit_ts) * 1000.0:.0f}ms | ocr_err={exc!r}"
                    )
                    continue

                ocr_done_ts = time.perf_counter()
                match_count = len(matches)
                self.last_match_count = match_count
                self._log(
                    f"[RelicTiming] source={self.source_tag} | attempt={idx}/{total_attempts} | "
                    f"hit->cap={(capture_ts - hit_ts) * 1000.0:.0f}ms | "
                    f"cap->ocr={(ocr_done_ts - capture_ts) * 1000.0:.0f}ms | "
                    f"total={(ocr_done_ts - hit_ts) * 1000.0:.0f}ms | matches={match_count}"
                )

                if self._stop_event.is_set():
                    return

                elapsed_ms = (ocr_done_ts - t0) * 1000.0
                if match_count > best_count:
                    best_matches = matches
                    best_count = match_count
                    stable_non_improving = 0
                    self.captured_anchor_signature = sig
                    if ratios is not None:
                        self.captured_anchor_ratios = ratios
                    is_final = (best_count >= 4) or (idx == total_attempts)
                    self.relic_ready.emit(self.req_id, list(best_matches), elapsed_ms, is_final)
                    if is_final:
                        return
                elif best_count > 0:
                    stable_non_improving += 1
                    # Solo / 2-player / 3-player squads may legitimately have < 4 rewards;
                    # once count stabilizes across 2 consecutive frames past 1.0s, stop early.
                    if stable_non_improving >= 2 and (ocr_done_ts - hit_ts) >= 1.0:
                        self.relic_ready.emit(self.req_id, list(best_matches), elapsed_ms, True)
                        return

            if self._stop_event.is_set():
                return

            total_ms = (time.perf_counter() - t0) * 1000.0
            if best_count > 0:
                self.relic_ready.emit(self.req_id, list(best_matches), total_ms, True)
            elif last_error is not None:
                self.failed.emit(self.req_id, str(last_error))
            else:
                self.relic_ready.emit(self.req_id, [], total_ms, True)
        except Exception as exc:
            self.failed.emit(self.req_id, str(exc))


_NON_RELIC_SCREEN_KEYWORDS: Tuple[str, ...] = (
    "虚空裂缝",
    "选择遗物",
    "可能获得的奖励",
    "不装备遗物",
    "升级遗物",
    "装备以执行任务",
    "钢铁精华",
    "遗物内含",
    "午夜电波",
    "全能 裂缝",
    "全能裂缝",
    "星图",
    "导航",
    "军械库",
    "铸造厂",
    "佩里塔",
    "娜塔喀萨",
    "退出",
    "void fissure",
    "select a relic",
    "select relic",
    "possible rewards",
    "no relic",
    "refine relic",
    "steel essence",
    "nightwave",
    "navigation",
    "star chart",
    "starchart",
    "omnia fissure",
    "arsenal",
    "foundry",
    "perita",
)

_RELIC_REWARD_NAME_MARKERS: Tuple[str, ...] = (
    "prime",
    "蓝图",
    "blueprint",
    "forma",
)

_RELIC_HEADER_BLACKLIST: Tuple[str, ...] = (
    "仓库",
    "inventory",
    "铸造厂",
    "foundry",
    "出售",
    "遗物内含",
    "任务进度",
    "mission progress",
    "星图",
    "navigation",
    "军械库",
    "arsenal",
    "虚空遗物管理",
    "void relic",
    "选择遗物",
    "select a relic",
    "select relic",
    "equip relic",
    "杜卡德",
    "ducat",
)


def is_valid_relic_header_texts(lines: Sequence[str]) -> bool:
    """Positive whitelist check for top-left Relic Reward screen header (visual trigger only).

    Rejects Inventory / Foundry / Relic Management / Select Relic / Mission Progress / Star Chart screens even when
    Prime parts sit inside the center Relic ROI box.
    """
    if not lines:
        return False
    joined = " ".join(str(x or "") for x in lines).lower().strip()
    if not joined:
        return False
    compact = "".join(joined.split())
    if any(bad in joined or bad in compact for bad in _RELIC_HEADER_BLACKLIST):
        return False
    if any(tok in compact for tok in ("报酬", "选择奖励", "选择一份奖励")):
        return True
    if ("fissure" in joined and "reward" in joined) or "select a reward" in joined or "select reward" in joined:
        return True
    return False


def has_non_relic_screen_keywords(lines: Sequence[str]) -> bool:
    """Return True if OCR text contains obvious Star Chart / Orbiter / menu keywords."""
    if not lines:
        return False
    joined = " ".join(str(x or "") for x in lines).lower()
    if not joined.strip():
        return False
    return any(kw in joined for kw in _NON_RELIC_SCREEN_KEYWORDS)


def is_valid_visual_relic_match(match: object) -> bool:
    """Strict validity gate for visual Relic probes: rejects `- | -` empty shells & low-confidence UI noise."""
    if match is None:
        return False
    if bool(getattr(match, "is_forma", False)):
        return True
    if not bool(getattr(match, "is_matched", False)):
        return False
    plat = getattr(match, "plat_price", None)
    ducats = int(getattr(match, "ducats", 0) or 0)
    has_value = (plat is not None and float(plat) > 0.0) or (ducats > 0)
    if not has_value:
        return False
    score = float(getattr(match, "match_score", 1.0) or 0.0)
    if score < 0.72:
        return False
    name_zh = str(getattr(match, "matched_zh", "") or "").strip()
    name_en = str(getattr(match, "matched_en", "") or "").strip()
    combined_name = f"{name_zh} {name_en}".strip().lower()
    if not combined_name:
        return False
    return any(tok in combined_name for tok in _RELIC_REWARD_NAME_MARKERS)


class RelicVisualGate:
    """Three-stage zero-OCR pixel funnel deciding when to run a single visual Relic OCR probe.

    Stage 1 (Motion skip): computes MAD between consecutive `160x40` grayscale ROI thumbnails;
      fast combat movement skips immediately (0 OCR). Requires `stable_confirm_frames` (default 2)
      consecutive stable frames (with generous tolerance for reward-screen particle glow).
    Stage 2 (Contrast & edge density): skips pure black loading screens or flat bright flashes.
    Stage 3 (Static fingerprint suppression): remembers the thumbnail of the last non-relic static
      screen (e.g. pause menu) so it is probed AT MOST ONCE until the screen visibly changes.
    """

    THUMB_W = 160
    THUMB_H = 40

    def __init__(
        self,
        *,
        motion_mad_threshold: float = 5.5,
        min_frame_corr: float = 0.94,
        stable_confirm_frames: int = 2,
        min_std: float = 12.0,
        min_edge: float = 3.2,
        suppressed_mad_threshold: float = 4.5,
    ) -> None:
        self.motion_mad_threshold = float(motion_mad_threshold)
        self.min_frame_corr = float(min_frame_corr)
        self.stable_confirm_frames = max(1, int(stable_confirm_frames))
        self.min_std = float(min_std)
        self.min_edge = float(min_edge)
        self.suppressed_mad_threshold = float(suppressed_mad_threshold)
        self._prev_thumb: Optional[np.ndarray] = None
        self._stable_count: int = 0
        self._suppressed_thumb: Optional[np.ndarray] = None
        self.last_mad: float = 0.0
        self.last_corr: float = 0.0
        self.last_std: float = 0.0
        self.last_edge: float = 0.0

    @classmethod
    def make_thumb(cls, bgr_img: np.ndarray) -> np.ndarray:
        """Downsample any BGR/gray ROI crop to a tiny `(40, 160)` float32 grayscale thumbnail."""
        import numpy as _np

        arr = _np.asarray(bgr_img)
        if arr.ndim == 3 and arr.shape[2] >= 3:
            # Fast integer-weighted luma approximation (BGR -> gray) without requiring cv2
            gray = (
                0.114 * arr[:, :, 0].astype(_np.float32)
                + 0.587 * arr[:, :, 1].astype(_np.float32)
                + 0.299 * arr[:, :, 2].astype(_np.float32)
            )
        else:
            gray = arr.astype(_np.float32)
        h, w = gray.shape[:2]
        if h <= 0 or w <= 0:
            return _np.zeros((cls.THUMB_H, cls.THUMB_W), dtype=_np.float32)
        y_idx = _np.linspace(0, h - 1, cls.THUMB_H).astype(_np.intp)
        x_idx = _np.linspace(0, w - 1, cls.THUMB_W).astype(_np.intp)
        return gray[_np.ix_(y_idx, x_idx)]

    def reset(self) -> None:
        self._prev_thumb = None
        self._stable_count = 0
        self._suppressed_thumb = None

    def reset_motion_only(self) -> None:
        self._prev_thumb = None
        self._stable_count = 0

    def mark_suppressed(self, thumb: np.ndarray) -> None:
        """Remember a static non-relic screen thumbnail so we never re-OCR it until it changes."""
        self._suppressed_thumb = thumb.copy()

    def evaluate(self, thumb: np.ndarray) -> str:
        """Return `'probe'` when OCR should run, or skip reason (`'init'`/`'motion'`/`'low_contrast'`/`'suppressed'`)."""
        import numpy as _np

        if self._prev_thumb is None or self._prev_thumb.shape != thumb.shape:
            self._prev_thumb = thumb.copy()
            self._stable_count = 1
            self.last_mad = 255.0
            if self.stable_confirm_frames > 1:
                return "init"
        else:
            prev = self._prev_thumb
            mad = float(_np.mean(_np.abs(thumb - prev)))
            self.last_mad = mad
            # Normalized Pearson correlation between consecutive frames
            a0 = thumb - float(_np.mean(thumb))
            b0 = prev - float(_np.mean(prev))
            denom = float(_np.sqrt(_np.sum(a0 * a0) * _np.sum(b0 * b0)))
            corr = float(_np.sum(a0 * b0) / denom) if denom > 1e-6 else (1.0 if mad < 1e-3 else 0.0)
            self.last_corr = corr
            self._prev_thumb = thumb.copy()
            if mad > self.motion_mad_threshold or corr < self.min_frame_corr:
                # Current frame is frame #1 of the new visual state; if the next frame matches it,
                # we have 2 consecutive stable frames without waiting an extra 0.8s tick.
                self._stable_count = 1
                return "motion"
            self._stable_count += 1
            if self._stable_count < self.stable_confirm_frames:
                return "motion"

        std_val = float(_np.std(thumb))
        edge_val = float(_np.mean(_np.abs(thumb[:, 1:] - thumb[:, :-1])))
        self.last_std = std_val
        self.last_edge = edge_val
        if std_val < self.min_std or edge_val < self.min_edge:
            return "low_contrast"

        if self._suppressed_thumb is not None and self._suppressed_thumb.shape == thumb.shape:
            sup_mad = float(_np.mean(_np.abs(thumb - self._suppressed_thumb)))
            if sup_mad < self.suppressed_mad_threshold:
                return "suppressed"
            # Screen visibly changed since last suppressed frame -> clear fingerprint
            self._suppressed_thumb = None

        return "probe"


class RelicVisualWatcher(QThread):
    """Ultra-lightweight 0.8s visual trigger thread bypassing Warframe's `EE.log` stdio flush lag.

    Captures only the Relic ROI crop every 0.8s while in-mission & Warframe-focused, gates via
    `RelicVisualGate` (0 OCR during combat, max 1 probe on static pause menus), and immediately
    emits `relic_detected` as soon as >= 1 valid Prime/Forma reward is recognized.
    """

    relic_detected = pyqtSignal(object, object, object, float)  # (matches, anchor_sig, anchor_ratios, elapsed_ms)

    def __init__(
        self,
        *,
        capturer_factory: Callable[[], ScreenCapturer],
        roi_manager: ROIManager,
        ocr_factory: Callable[[], RivenOCREngine],
        prime_prices: Optional[PrimePriceStore] = None,
        can_poll_fn: Optional[Callable[[], bool]] = None,
        interval_sec: float = 0.8,
        fallback_to_raw: bool = True,
        gate: Optional[RelicVisualGate] = None,
        logger: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__()
        self._capturer_factory = capturer_factory
        self._roi_manager = roi_manager
        self._ocr_factory = ocr_factory
        self._prime_prices = prime_prices
        self._can_poll_fn = can_poll_fn or (lambda: True)
        self._interval_sec = max(0.1, float(interval_sec))
        self._fallback_to_raw = bool(fallback_to_raw)
        self._gate = gate or RelicVisualGate()
        self._log = logger or (lambda _msg: None)
        self._stop_event = threading.Event()
        self._pause_until_ts: float = 0.0
        self.probe_count: int = 0

    def stop_watching(self) -> None:
        self._stop_event.set()

    def pause_for(self, seconds: float) -> None:
        self._pause_until_ts = max(self._pause_until_ts, time.monotonic() + max(0.0, float(seconds)))
        self._gate.reset()

    def reset_gate(self) -> None:
        self._gate.reset()

    def _match_frame(self, img: np.ndarray, ocr: RivenOCREngine) -> List[object]:
        ocr_res = ocr.recognize(img, fallback_to_raw=self._fallback_to_raw)
        all_texts: List[str] = list(ocr_res.lines or [])
        if ocr_res.boxes:
            all_texts.extend(str(getattr(b, "text", "") or "") for b in ocr_res.boxes)
        if has_non_relic_screen_keywords(all_texts):
            return []
        if self._prime_prices is not None:
            if ocr_res.boxes:
                raw = list(
                    self._prime_prices.match_ocr_boxes(
                        ocr_res.boxes,
                        image_width=ocr_res.image_width or int(img.shape[1]),
                    )
                )
            else:
                raw = list(self._prime_prices.match_ocr_lines(ocr_res.lines))
            return [m for m in raw if is_valid_visual_relic_match(m)]
        return [
            ln.strip()
            for ln in ocr_res.lines
            if ln
            and len(ln.strip()) >= 4
            and any(tok in ln.lower() for tok in _RELIC_REWARD_NAME_MARKERS)
        ]

    def _verify_relic_header(
        self,
        capturer: ScreenCapturer,
        meta: object,
        ocr: RivenOCREngine,
    ) -> Tuple[bool, str]:
        """Verify top-left screen header (x: 0%-45%, y: 0%-18%) shows the Void Fissure Rewards title."""
        if not hasattr(capturer, "capture_region_box"):
            return True, "skip_no_box_api"
        mon_w = int(meta.get("monitor_width", 0)) if isinstance(meta, dict) else 0
        mon_h = int(meta.get("monitor_height", 0)) if isinstance(meta, dict) else 0
        if (mon_w <= 0 or mon_h <= 0) and hasattr(capturer, "get_monitor_info"):
            try:
                info = capturer.get_monitor_info()
                mon_w = int(info.get("width", 0) or 0)
                mon_h = int(info.get("height", 0) or 0)
            except Exception:
                mon_w, mon_h = 0, 0
        if mon_w <= 0 or mon_h <= 0:
            mon_w, mon_h = 1920, 1080
        from src.capture import ScreenRegion

        header_region = ScreenRegion(
            left=0,
            top=0,
            width=max(1, int(round(mon_w * 0.45))),
            height=max(1, int(round(mon_h * 0.18))),
        )
        try:
            header_img, _ = capturer.capture_region_box(header_region)
        except Exception as exc:
            return False, f"capture_error:{exc}"
        if header_img is None or getattr(header_img, "size", 0) == 0:
            return False, "empty_crop"
        try:
            hdr_res = ocr.recognize(header_img, fallback_to_raw=self._fallback_to_raw)
        except Exception as exc:
            return False, f"ocr_error:{exc}"
        hdr_texts: List[str] = list(hdr_res.lines or [])
        if hdr_res.boxes:
            hdr_texts.extend(str(getattr(b, "text", "") or "") for b in hdr_res.boxes)
        ok = is_valid_relic_header_texts(hdr_texts)
        sample = " / ".join(t.strip() for t in hdr_texts if t and t.strip())[:80]
        return ok, sample

    def step_once(self) -> Optional[List[object]]:
        """Execute one lightweight poll cycle (exposed for deterministic unit tests)."""
        if self._stop_event.is_set():
            return None
        if time.monotonic() < self._pause_until_ts:
            self._gate.reset_motion_only()
            return None
        if not self._can_poll_fn():
            self._gate.reset_motion_only()
            return None

        t0 = time.perf_counter()
        try:
            capturer = self._capturer_factory()
            crops, meta = capturer.capture_mode_regions(
                MODE_RELIC_REWARDS, roi_manager=self._roi_manager
            )
            img = crops.get("relic_rewards")
            if img is None:
                return None
        except Exception as exc:
            self._log(f"RelicVisualWatcher capture error (ignored): {exc}")
            return None

        thumb = self._gate.make_thumb(img)
        decision = self._gate.evaluate(thumb)
        if decision != "probe":
            return None

        self.probe_count += 1
        cap_done_ts = time.perf_counter()
        try:
            ocr = self._ocr_factory()
            matches = self._match_frame(img, ocr)
        except Exception as exc:
            self._log(f"RelicVisualWatcher OCR probe error (ignored): {exc}")
            return None

        ocr_done_ts = time.perf_counter()
        elapsed_ms = (ocr_done_ts - t0) * 1000.0
        if not matches:
            self._gate.mark_suppressed(thumb)
            self._log(
                f"[RelicTiming] source=visual | probe_miss | "
                f"ocr={(ocr_done_ts - cap_done_ts) * 1000.0:.0f}ms | matches=0 (suppressed)"
            )
            return []

        hdr_ok, hdr_sample = self._verify_relic_header(capturer, meta, ocr)
        if not hdr_ok:
            self._gate.mark_suppressed(thumb)
            self._log(
                f"[RelicTiming] source=visual | header_rejected | "
                f"matches={len(matches)} | header={hdr_sample!r} (suppressed)"
            )
            return []

        anchor_sig = extract_crops_change_signature(crops)
        ratios_map = meta.get("region_ratios") if isinstance(meta, dict) else None
        anchor_ratios = (
            ratios_map.get(MODE_RELIC_REWARDS)
            if isinstance(ratios_map, dict)
            else None
        )
        self._gate.reset()
        self._pause_until_ts = time.monotonic() + 4.0
        self._log(
            f"[RelicTiming] source=visual | detected | "
            f"cap={(cap_done_ts - t0) * 1000.0:.0f}ms | "
            f"ocr={(ocr_done_ts - cap_done_ts) * 1000.0:.0f}ms | "
            f"total={elapsed_ms:.0f}ms | matches={len(matches)}"
        )
        self.relic_detected.emit(list(matches), anchor_sig, anchor_ratios, elapsed_ms)
        return matches

    def run(self) -> None:
        self._log(f"RelicVisualWatcher started (interval={self._interval_sec:.2f}s)")
        try:
            while not self._stop_event.wait(timeout=self._interval_sec):
                self.step_once()
        finally:
            self._log("RelicVisualWatcher stopped")


class SnipPriceWorker(QThread):
    """Background OCR + local & live Warframe.market lookup worker for a snipped region.

    Recognizes Prime parts, Forma, Void Relics, Mods, and Arcanes:
      1. Emits `snip_ready` immediately after OCR + local catalog matching.
      2. Streams live Warframe.market ingame sell prices for Relics / Mods / Arcanes
         (and small Prime snips) via `live_prices_updated`, respecting the global WM
         rate limiter and cancelling promptly when the overlay is dismissed.
    """

    snip_ready = pyqtSignal(int, object, object, float)  # (req_id, matches_list, logical_rect, elapsed_ms)
    live_prices_updated = pyqtSignal(int, object, object, float)  # progressive WM live updates
    failed = pyqtSignal(int, str)

    def __init__(
        self,
        req_id: int,
        crop_bgr: np.ndarray,
        logical_rect: object,
        ocr: RivenOCREngine,
        prime_prices: PrimePriceStore,
        fallback_to_raw: bool = True,
        item_dict: Optional[object] = None,
        wm_cache: Optional[object] = None,
        fetch_live_wm: bool = True,
        max_live_queries: int = 36,
    ) -> None:
        super().__init__()
        self.req_id = req_id
        self.crop_bgr = crop_bgr
        self.logical_rect = logical_rect
        self.ocr = ocr
        self.prime_prices = prime_prices
        self.fallback_to_raw = fallback_to_raw
        self.item_dict = item_dict
        self.wm_cache = wm_cache
        self.fetch_live_wm = bool(fetch_live_wm)
        self.max_live_queries = max(1, int(max_live_queries))
        self._cancel_event = threading.Event()

    def cancel(self) -> None:
        self._cancel_event.set()

    def run(self) -> None:
        try:
            t0 = time.perf_counter()
            if self.crop_bgr is None or self.crop_bgr.size == 0:
                raise RuntimeError("截图区域为空")
            ocr_res = self.ocr.recognize(self.crop_bgr, mode="raw", fallback_to_raw=False)
            if not ocr_res.boxes:
                ocr_res = self.ocr.recognize(self.crop_bgr, fallback_to_raw=self.fallback_to_raw)

            from src.snip_price_matcher import (
                SnipCatalogMatcher,
                enrich_snip_match_with_wm_live,
                recompute_snip_highlights,
            )

            item_dict = self.item_dict
            if item_dict is None:
                from src.trade_helper import LOCAL_ITEM_DICT

                item_dict = LOCAL_ITEM_DICT

            matcher = SnipCatalogMatcher(self.prime_prices, item_dict=item_dict)  # type: ignore[arg-type]
            matches = matcher.match_snip_ocr(
                ocr_res.boxes,
                ocr_res.lines,
                image_width=ocr_res.image_width or int(self.crop_bgr.shape[1]),
                image_height=ocr_res.image_height or int(self.crop_bgr.shape[0]),
                max_items=36,
            )

            # Determine which matched items should be enriched with live WM orders
            need_live: List[object] = []
            if self.fetch_live_wm and matches:
                prime_count = sum(1 for m in matches if getattr(m, "item_category", "prime") == "prime")
                for m in matches:
                    slug = str(getattr(m, "item_slug", "") or "").strip()
                    cat = str(getattr(m, "item_category", "prime") or "prime").lower()
                    if not slug or getattr(m, "is_forma", False):
                        continue
                    if cat in ("relic", "mod", "arcane"):
                        m.wm_price_status = "loading"
                        need_live.append(m)
                    elif cat == "prime" and (getattr(m, "plat_price", None) is None or prime_count <= 6):
                        need_live.append(m)

            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            self.snip_ready.emit(self.req_id, list(matches), self.logical_rect, elapsed_ms)

            if not need_live or self._cancel_event.is_set():
                return

            wm_cache = self.wm_cache
            if wm_cache is None:
                from src.trade_helper import WM_MARKET_CACHE

                wm_cache = WM_MARKET_CACHE

            queried_slugs: set[str] = set()
            for m in need_live:
                if self._cancel_event.is_set():
                    return
                slug = str(getattr(m, "item_slug", "") or "").strip().lower()
                if not slug:
                    continue
                if slug not in queried_slugs and len(queried_slugs) >= self.max_live_queries:
                    if getattr(m, "wm_price_status", "") == "loading":
                        m.wm_price_status = ""
                    continue
                queried_slugs.add(slug)

                changed = enrich_snip_match_with_wm_live(
                    m,  # type: ignore[arg-type]
                    wm_cache,  # type: ignore[arg-type]
                    cancel_event=self._cancel_event,
                )
                if self._cancel_event.is_set():
                    return
                if changed:
                    recompute_snip_highlights(matches)
                    total_ms = (time.perf_counter() - t0) * 1000.0
                    self.live_prices_updated.emit(self.req_id, list(matches), self.logical_rect, total_ms)
        except Exception as exc:
            self.failed.emit(self.req_id, str(exc))


class PageExitDetector:
    """Stateful debounced detector checking whether the F9-captured page has been exited.

    Pure numpy logic (zero OCR, zero Qt threads) so both `F9PagePresenceWatcher` and
    headless unit tests can evaluate frames deterministically.
    """

    def __init__(
        self,
        anchor_signature: np.ndarray,
        *,
        exit_confirm_frames: int = 2,
        corr_threshold: float = 0.52,
        mse_threshold: float = 320.0,
        extreme_mse_threshold: float = 1350.0,
        require_low_corr_for_exit: bool = False,
        high_corr_guard: float = 0.70,
    ) -> None:
        self.anchor_signature = anchor_signature.copy()
        self.exit_confirm_frames = max(1, int(exit_confirm_frames))
        self.corr_threshold = float(corr_threshold)
        self.mse_threshold = float(mse_threshold)
        self.extreme_mse_threshold = float(extreme_mse_threshold)
        self.require_low_corr_for_exit = bool(require_low_corr_for_exit)
        self.high_corr_guard = float(high_corr_guard)
        self._consecutive_exits: int = 0
        self.last_mse: float = 0.0
        self.last_corr: float = 1.0

    @property
    def consecutive_exits(self) -> int:
        return self._consecutive_exits

    def update(self, curr_signature: np.ndarray) -> bool:
        """Feed one live ROI thumbnail; returns True once exit is confirmed."""
        exited, mse, corr = is_page_exited(
            self.anchor_signature,
            curr_signature,
            corr_threshold=self.corr_threshold,
            mse_threshold=self.mse_threshold,
            extreme_mse_threshold=self.extreme_mse_threshold,
        )
        self.last_mse = mse
        self.last_corr = corr
        if self.require_low_corr_for_exit:
            # Translucent in-game screens (e.g. Void Relic rewards) can have huge MSE from 3D
            # background lighting/effects while UI structure remains intact (corr >= 0.70).
            if corr >= self.high_corr_guard:
                exited = False
            else:
                exited = bool(exited and corr < self.corr_threshold)
        if exited:
            self._consecutive_exits += 1
            return self._consecutive_exits >= self.exit_confirm_frames
        self._consecutive_exits = 0
        return False


class F9PagePresenceWatcher(QThread):
    """Ultra-lightweight (zero-OCR) watcher keeping an F9 overlay pinned until page exit.

    After the player presses F9 in `chat_riven` or `relic_rewards` mode, this thread
    periodically captures only the small calibrated ROI (~2ms) and compares its blurred
    grayscale thumbnail against the F9 anchor frame. As long as the player stays on the
    Riven or Void Relic reward screen, the overlay remains pinned open indefinitely;
    once the player closes/exits that screen (confirmed across `exit_confirm_frames`),
    `page_exited` is emitted and the thread terminates immediately (back to 0% CPU).
    """

    page_exited = pyqtSignal(int, str)  # watch_id, work_mode

    def __init__(
        self,
        watch_id: int,
        work_mode: str,
        anchor_signature: np.ndarray,
        capturer: ScreenCapturer,
        roi_manager: ROIManager,
        *,
        interval_sec: float = 0.55,
        exit_confirm_frames: int = 2,
        min_hold_sec: Optional[float] = None,
        logger: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__()
        self.watch_id = int(watch_id)
        self.work_mode = work_mode
        self.capturer = capturer
        self.roi_manager = roi_manager
        self.interval_sec = max(0.25, float(interval_sec))
        is_relic = work_mode == MODE_RELIC_REWARDS
        self.min_hold_sec = (
            max(0.0, float(min_hold_sec))
            if min_hold_sec is not None
            else (2.5 if is_relic else 0.0)
        )
        self._detector = PageExitDetector(
            anchor_signature,
            exit_confirm_frames=exit_confirm_frames,
            corr_threshold=0.60 if is_relic else 0.52,
            require_low_corr_for_exit=is_relic,
            high_corr_guard=0.70,
        )
        self._log = logger or (lambda _msg: None)
        self._stop_event = threading.Event()
        self._hibernated = threading.Event()

    def stop_watching(self) -> None:
        self._stop_event.set()

    def set_hibernated(self, hibernated: bool) -> None:
        """Pause/resume lightweight ROI polling during Warframe loading screens."""
        if hibernated:
            self._hibernated.set()
        else:
            self._hibernated.clear()

    def run(self) -> None:
        started_ts = time.monotonic()
        self._log(
            f"F9PagePresenceWatcher started (watch_id={self.watch_id}, mode={self.work_mode}, "
            f"interval={self.interval_sec:.2f}s, min_hold={self.min_hold_sec:.1f}s)"
        )
        try:
            while not self._stop_event.wait(timeout=self.interval_sec):
                if self._hibernated.is_set():
                    continue
                if self.min_hold_sec > 0.0 and (time.monotonic() - started_ts) < self.min_hold_sec:
                    continue
                try:
                    crops, _meta = self.capturer.capture_mode_regions(
                        self.work_mode, roi_manager=self.roi_manager
                    )
                    curr_sig = extract_crops_change_signature(crops)
                except Exception as exc:
                    self._log(f"F9PagePresenceWatcher capture error (ignored): {exc}")
                    continue

                if self._detector.update(curr_sig):
                    self._log(
                        f"F9PagePresenceWatcher detected page exit (watch_id={self.watch_id}, "
                        f"mode={self.work_mode}, mse={self._detector.last_mse:.1f}, "
                        f"corr={self._detector.last_corr:.2f})"
                    )
                    if not self._stop_event.is_set():
                        self.page_exited.emit(self.watch_id, self.work_mode)
                    break
        finally:
            self._log(f"F9PagePresenceWatcher stopped (watch_id={self.watch_id}, mode={self.work_mode})")


class RivenFrameDeduplicator:
    """Strict structured Data-Signature deduplicator & animation-transition filter.

    Prevents overlay flicker / redraw / `adjustSize()` jitter when Warframe's
    particle effects or lighting cause slight OCR whitespace/punctuation/order
    variations on an otherwise unchanged Riven screen.

    Rules:
      1. `reroll` mode:
         - Both left and right cards MUST pass `is_complete_riven_frame(..., min_stats=2)`
           (valid weapon name + at least 2 valid stats). Otherwise the frame is treated
           as a Kuva-flip animation transition frame and silently ignored while keeping
           the previous complete dual-card display intact.
         - Computes `reroll_data_signature = (left_card_sig, right_card_sig)` where each
           card signature is `(canonical_weapon_id, reroll_count, tuple(sorted((stat_key, round(val, 1)))))`.
         - If `reroll_data_signature == last_rendered_reroll_signature`: returns `"skip_duplicate"`
           so ZERO UI signals are emitted.
      2. `single_riven` mode:
         - Same structured card data signature + completeness gate.
    """

    def __init__(
        self,
        work_mode: str,
        miss_debounce: int = 3,
        min_stats: int = 2,
        value_jitter_tol: float = 1.2,
        change_debounce_frames: int = 1,
        hold_on_unrecognized: bool = False,
    ) -> None:
        self.work_mode = work_mode
        self.miss_debounce = max(1, int(miss_debounce))
        self.min_stats = max(1, int(min_stats))
        self.value_jitter_tol = max(0.0, float(value_jitter_tol))
        self.change_debounce_frames = max(1, int(change_debounce_frames))
        self.hold_on_unrecognized = bool(hold_on_unrecognized)
        self.last_rendered_reroll_signature: Optional[RerollDataSignature] = None
        self.last_rendered_single_signature: Optional[CardDataSignature] = None
        self._pending_reroll_sig: Optional[RerollDataSignature] = None
        self._pending_single_sig: Optional[CardDataSignature] = None
        self._pending_hits: int = 0
        self._consecutive_empty: int = 0
        self._showing_waiting: bool = True

    @property
    def last_rendered_signature(self) -> Optional[object]:
        if self.work_mode == MODE_REROLL:
            return self.last_rendered_reroll_signature
        return self.last_rendered_single_signature

    @property
    def has_pending_empty_miss(self) -> bool:
        if self.hold_on_unrecognized:
            return False
        limit = max(self.miss_debounce, 6) if self.work_mode == MODE_REROLL else self.miss_debounce
        return 0 < self._consecutive_empty < limit

    @property
    def has_pending_change(self) -> bool:
        return self._pending_hits > 0

    def reset(self) -> None:
        self.last_rendered_reroll_signature = None
        self.last_rendered_single_signature = None
        self._pending_reroll_sig = None
        self._pending_single_sig = None
        self._pending_hits = 0
        self._consecutive_empty = 0
        self._showing_waiting = True

    @staticmethod
    def _has_partial_riven_signal(parsed_pairs: Sequence[Tuple[RivenData, RivenEvaluation]]) -> bool:
        """Return True if any side shows real partial Riven stats or a DB-matched weapon (flip animation)."""
        for riven, ev in parsed_pairs:
            if riven is None:
                continue
            known_weapon = bool(ev and ev.weapon_slug)
            if known_weapon or len(riven.stats) >= 1:
                return True
        return False

    def process_frame(
        self,
        parsed_pairs: Sequence[Tuple[RivenData, RivenEvaluation]],
    ) -> str:
        """Decide how to handle one OCR-parsed frame (stat-number driven + debounced).

        Returns:
          - `"emit"`: New valid complete data whose stat numbers genuinely changed (and passed debounce).
          - `"skip_duplicate"`: Stat numbers match current displayed card within jitter tolerance -> 0 redraws.
          - `"hold_transition"`: Unrecognizable, incomplete, or pending debounce frame -> keep current UI intact.
          - `"waiting"`: Sustained completely empty screen (only when `hold_on_unrecognized=False`).
        """
        is_unified_dual = self.work_mode == MODE_RIVEN_UNIFIED and len(parsed_pairs) == 2
        if self.work_mode == MODE_REROLL or is_unified_dual:
            if len(parsed_pairs) == 2:
                left_r, left_e = parsed_pairs[0]
                right_r, right_e = parsed_pairs[1]
                if is_complete_riven_frame(left_r, left_e, min_stats=self.min_stats) and is_complete_riven_frame(
                    right_r, right_e, min_stats=self.min_stats
                ):
                    self._consecutive_empty = 0
                    reroll_sig = build_reroll_data_signature((left_r, left_e), (right_r, right_e))
                    if reroll_stat_numbers_equivalent(
                        reroll_sig,
                        self.last_rendered_reroll_signature,
                        abs_tol=self.value_jitter_tol,
                    ):
                        self._pending_reroll_sig = None
                        self._pending_hits = 0
                        return "skip_duplicate"

                    # First card renders immediately; subsequent changes require debounce confirmation
                    if self.last_rendered_reroll_signature is not None and self.change_debounce_frames > 1:
                        if reroll_stat_numbers_equivalent(
                            reroll_sig,
                            self._pending_reroll_sig,
                            abs_tol=self.value_jitter_tol,
                        ):
                            self._pending_hits += 1
                        else:
                            self._pending_reroll_sig = reroll_sig
                            self._pending_hits = 1
                        if self._pending_hits < self.change_debounce_frames:
                            return "hold_transition"

                    self._pending_reroll_sig = None
                    self._pending_single_sig = None
                    self._pending_hits = 0
                    self.last_rendered_reroll_signature = reroll_sig
                    self.last_rendered_single_signature = None
                    self._showing_waiting = False
                    return "emit"

            # Unrecognizable or incomplete frame -> discard pending change & NEVER flicker displayed card
            self._pending_reroll_sig = None
            self._pending_hits = 0
            if self.hold_on_unrecognized or self._has_partial_riven_signal(parsed_pairs):
                return "hold_transition"

            self._consecutive_empty += 1
            empty_limit = max(self.miss_debounce, 6)
            if self._consecutive_empty >= empty_limit:
                if self.last_rendered_reroll_signature is not None or not self._showing_waiting:
                    self.last_rendered_reroll_signature = None
                    self.last_rendered_single_signature = None
                    self._showing_waiting = True
                    return "waiting"
            return "hold_transition"

        # Single / Chat / Unified 1-card Riven auto-OCR mode
        if len(parsed_pairs) >= 1:
            r, e = parsed_pairs[0]
            if is_complete_riven_frame(r, e, min_stats=self.min_stats):
                self._consecutive_empty = 0
                single_sig = build_card_data_signature(r, e)
                if cards_stat_numbers_equivalent(
                    single_sig,
                    self.last_rendered_single_signature,
                    abs_tol=self.value_jitter_tol,
                ):
                    self._pending_single_sig = None
                    self._pending_hits = 0
                    return "skip_duplicate"

                if self.last_rendered_single_signature is not None and self.change_debounce_frames > 1:
                    if cards_stat_numbers_equivalent(
                        single_sig,
                        self._pending_single_sig,
                        abs_tol=self.value_jitter_tol,
                    ):
                        self._pending_hits += 1
                    else:
                        self._pending_single_sig = single_sig
                        self._pending_hits = 1
                    if self._pending_hits < self.change_debounce_frames:
                        return "hold_transition"

                self._pending_single_sig = None
                self._pending_reroll_sig = None
                self._pending_hits = 0
                self.last_rendered_single_signature = single_sig
                self.last_rendered_reroll_signature = None
                self._showing_waiting = False
                return "emit"

        self._pending_single_sig = None
        self._pending_reroll_sig = None
        self._pending_hits = 0
        if self.hold_on_unrecognized or (
            (self.last_rendered_single_signature is not None or self.last_rendered_reroll_signature is not None)
            and self._has_partial_riven_signal(parsed_pairs)
        ):
            return "hold_transition"

        self._consecutive_empty += 1
        if self._consecutive_empty >= self.miss_debounce:
            if (
                self.last_rendered_single_signature is not None
                or self.last_rendered_reroll_signature is not None
                or not self._showing_waiting
            ):
                self.last_rendered_single_signature = None
                self.last_rendered_reroll_signature = None
                self._showing_waiting = True
                return "waiting"
        return "hold_transition"


class MonitorWorker(QThread):
    """Low-overhead periodic monitor running for unified/auto-OCR Riven modes."""

    scan_started = pyqtSignal(int)                               # session_id (fired right after first capture)
    cards_updated = pyqtSignal(int, str, object, object, float)  # session_id, layout_label, cards, comparison, elapsed_ms
    waiting_for_riven = pyqtSignal(int, str)                     # session_id, message
    failed = pyqtSignal(int, str)                                # session_id, error_msg

    def __init__(
        self,
        session_id: int,
        work_mode: str,
        roi_manager: ROIManager,
        capturer: ScreenCapturer,
        ocr: RivenOCREngine,
        parser: RivenParser,
        evaluator: RivenEvaluator,
        fallback_to_raw: bool = True,
        disposition_override: Optional[float] = None,
        debug_dir: Optional[str] = None,
        interval_sec: float = 0.85,
        mse_threshold: float = 18.0,
        miss_debounce: int = 3,
        logger: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__()
        self.session_id = session_id
        self.work_mode = work_mode
        self.roi_manager = roi_manager
        self.capturer = capturer
        self.ocr = ocr
        self.parser = parser
        self.evaluator = evaluator
        self.fallback_to_raw = fallback_to_raw
        self.disposition_override = disposition_override
        self.debug_dir = debug_dir
        self.interval_sec = max(0.3, float(interval_sec))
        self.mse_threshold = max(0.5, float(mse_threshold))
        self.miss_debounce = max(1, int(miss_debounce))
        self._log = logger or (lambda _msg: None)
        self._stop_event = threading.Event()
        self._hibernated = threading.Event()

    def stop_monitoring(self) -> None:
        self._stop_event.set()

    def set_hibernated(self, hibernated: bool) -> None:
        """Pause/resume screen capture & OCR polling during Warframe loading screens."""
        if hibernated:
            self._hibernated.set()
        else:
            self._hibernated.clear()

    @property
    def is_hibernated(self) -> bool:
        return self._hibernated.is_set()

    def _interruptible_sleep(self, seconds: float) -> None:
        self._stop_event.wait(timeout=max(0.0, seconds))

    def run(self) -> None:
        self._log(
            f"MonitorWorker(QThread) started (session={self.session_id}, mode={self.work_mode}, "
            f"interval={self.interval_sec:.2f}s, mse_threshold={self.mse_threshold:.1f}, "
            f"miss_debounce={self.miss_debounce})"
        )
        prev_sig: Optional[np.ndarray] = None
        first_tick = True
        deduplicator = RivenFrameDeduplicator(
            work_mode=self.work_mode,
            miss_debounce=max(2, self.miss_debounce),
            min_stats=2,
            value_jitter_tol=1.2,
            change_debounce_frames=2,
            hold_on_unrecognized=False,
        )

        def _eval_one_crop(box_key: str, lbl: str, crop_img: np.ndarray) -> Tuple[EvaluatedRivenCard, RivenData, RivenEvaluation]:
            sub_debug = str(Path(self.debug_dir) / box_key) if self.debug_dir else None
            ocr_res = self.ocr.recognize(
                crop_img,
                fallback_to_raw=self.fallback_to_raw,
                debug_dir=sub_debug,
            )
            riven_data = self.parser.parse(ocr_res.lines)
            if riven_data.mod_rank is None:
                dot_rank = detect_riven_rank_dots(
                    crop_img,
                    ocr_boxes=ocr_res.boxes,
                    ocr_image_height=ocr_res.image_height,
                )
                if dot_rank is not None:
                    riven_data.mod_rank = dot_rank
            eval_data = self.evaluator.evaluate(
                riven_data, disposition_override=self.disposition_override
            )
            self._log(
                f"OCR+Eval [{self.work_mode}/{lbl}]: valid={riven_data.is_valid}, "
                f"lines={len(ocr_res.lines)}, weapon={eval_data.weapon_name}, "
                f"grade={eval_data.overall_grade}, stats={len(riven_data.positive_stats)}+{len(riven_data.negative_stats)}-"
                + (f", err={riven_data.validation_error}" if not riven_data.is_valid and riven_data.validation_error else "")
            )
            card = EvaluatedRivenCard(
                label=lbl,
                riven=riven_data,
                evaluation=eval_data,
                avg_confidence=ocr_res.avg_confidence,
            )
            return card, riven_data, eval_data

        try:
            while not self._stop_event.is_set():
                if self._hibernated.is_set():
                    self._interruptible_sleep(0.35)
                    continue
                tick_start = time.perf_counter()
                crops: Optional[dict] = None
                curr_sig: Optional[np.ndarray] = None

                try:
                    crops, meta = self.capturer.capture_mode_regions(
                        self.work_mode, roi_manager=self.roi_manager
                    )
                    if first_tick and not self._stop_event.is_set():
                        self.scan_started.emit(self.session_id)
                    curr_sig = extract_crops_change_signature(crops)

                    confirming_miss = deduplicator.has_pending_empty_miss
                    confirming_change = deduplicator.has_pending_change
                    if prev_sig is None:
                        should_ocr = True
                        mse_val = float("inf")
                    else:
                        mse_val = compute_frame_mse(curr_sig, prev_sig)
                        should_ocr = (mse_val >= self.mse_threshold) or confirming_miss or confirming_change

                    if should_ocr and not self._stop_event.is_set():
                        t_ocr = time.perf_counter()
                        evaluated_cards: List[EvaluatedRivenCard] = []
                        parsed_pairs: List[Tuple[RivenData, RivenEvaluation]] = []
                        layout_label = "单卡识别"

                        if self.work_mode == MODE_RIVEN_UNIFIED:
                            ratios_map = meta.get("region_ratios") if isinstance(meta, dict) else {}
                            same_single_right = (
                                isinstance(ratios_map, dict)
                                and ratios_map.get("single_riven") is not None
                                and ratios_map.get("single_riven") == ratios_map.get("reroll_right")
                            )
                            rr_res: Optional[Tuple[EvaluatedRivenCard, RivenData, RivenEvaluation]] = None
                            rr_crop = crops.get("reroll_right")
                            if rr_crop is not None and not self._stop_event.is_set():
                                rr_res = _eval_one_crop("reroll_right", "[新循环]", rr_crop)

                            rr_complete = bool(
                                rr_res is not None and is_complete_riven_frame(rr_res[1], rr_res[2], min_stats=2)
                            )

                            # 1. Dual reroll check: if right card is valid, inspect left card too
                            if rr_complete and not self._stop_event.is_set():
                                rl_crop = crops.get("reroll_left")
                                if rl_crop is not None:
                                    rl_res = _eval_one_crop("reroll_left", "[当前]", rl_crop)
                                    if is_complete_riven_frame(rl_res[1], rl_res[2], min_stats=2):
                                        layout_label = "洗卡双卡对比"
                                        evaluated_cards = [rl_res[0], rr_res[0]]
                                        parsed_pairs = [(rl_res[1], rl_res[2]), (rr_res[1], rr_res[2])]

                            # 2. Single card check (reuse reroll_right result when boxes are identical!)
                            if not evaluated_cards and not self._stop_event.is_set():
                                if same_single_right and rr_complete and rr_res is not None:
                                    layout_label = "单卡识别"
                                    single_card = EvaluatedRivenCard(
                                        label="当前紫卡",
                                        riven=rr_res[1],
                                        evaluation=rr_res[2],
                                        avg_confidence=rr_res[0].avg_confidence,
                                    )
                                    evaluated_cards = [single_card]
                                    parsed_pairs = [(rr_res[1], rr_res[2])]
                                elif not same_single_right:
                                    sr_crop = crops.get("single_riven")
                                    if sr_crop is not None:
                                        sr_res = _eval_one_crop("single_riven", "当前紫卡", sr_crop)
                                        if is_complete_riven_frame(sr_res[1], sr_res[2], min_stats=2):
                                            layout_label = "单卡识别"
                                            evaluated_cards = [sr_res[0]]
                                            parsed_pairs = [(sr_res[1], sr_res[2])]

                            # 3. Chat link Riven check (only if neither dual nor single matched)
                            if not evaluated_cards and not self._stop_event.is_set():
                                ch_crop = crops.get("chat_riven")
                                if ch_crop is not None:
                                    ch_res = _eval_one_crop("chat_riven", "聊天链接紫卡", ch_crop)
                                    if is_complete_riven_frame(ch_res[1], ch_res[2], min_stats=2):
                                        layout_label = "聊天链接紫卡"
                                        evaluated_cards = [ch_res[0]]
                                        parsed_pairs = [(ch_res[1], ch_res[2])]
                                    elif rr_res is not None:
                                        parsed_pairs = [(rr_res[1], rr_res[2]), (ch_res[1], ch_res[2])]
                                    else:
                                        parsed_pairs = [(ch_res[1], ch_res[2])]
                        else:
                            if self.work_mode == MODE_REROLL:
                                layout_label = "洗卡双卡对比"
                                box_pairs = [("[当前]", "reroll_left"), ("[新循环]", "reroll_right")]
                            else:
                                layout_label = "单卡识别"
                                box_pairs = [("当前紫卡", "single_riven")]

                            for lbl, box_key in box_pairs:
                                if self._stop_event.is_set():
                                    break
                                crop_img = crops.get(box_key)
                                if crop_img is None:
                                    continue
                                c_obj, r_obj, e_obj = _eval_one_crop(box_key, lbl, crop_img)
                                if self._stop_event.is_set():
                                    break
                                evaluated_cards.append(c_obj)
                                parsed_pairs.append((r_obj, e_obj))

                        total_ms = (time.perf_counter() - t_ocr) * 1000.0
                        prev_sig = curr_sig
                        curr_sig = None
                        was_first = first_tick
                        first_tick = False

                        if not self._stop_event.is_set():
                            decision = deduplicator.process_frame(parsed_pairs)
                            if decision == "emit":
                                comp: Optional[DualComparisonResult] = (
                                    compare_riven_evaluations(
                                        evaluated_cards[0].evaluation,
                                        evaluated_cards[1].evaluation,
                                    )
                                    if len(evaluated_cards) == 2
                                    else None
                                )
                                self.cards_updated.emit(
                                    self.session_id,
                                    layout_label,
                                    evaluated_cards,
                                    comp,
                                    total_ms,
                                )
                            elif decision == "waiting" or (was_first and not evaluated_cards):
                                self.waiting_for_riven.emit(
                                    self.session_id,
                                    "● 自动监控中，等待紫卡画面...",
                                )
                            # decision in ("skip_duplicate", "hold_transition"):
                            # Silently drop without emitting any UI signal (0 redraws, 0 flicker).
                except Exception as exc:
                    self._log(f"MonitorWorker(QThread) cycle ERROR: {exc!r}")
                    if not self._stop_event.is_set():
                        self.failed.emit(self.session_id, str(exc))
                finally:
                    if crops is not None:
                        del crops
                    if curr_sig is not None:
                        del curr_sig

                elapsed = time.perf_counter() - tick_start
                remaining = max(0.05, self.interval_sec - elapsed)
                self._interruptible_sleep(remaining)
        finally:
            prev_sig = None
            deduplicator.reset()
            gc.collect()
            self._log(f"MonitorWorker(QThread) stopped (session={self.session_id}, mode={self.work_mode}).")


class WMOrderVerifyWorker(QThread):
    """Non-blocking background worker to refresh public WM orders & verify a whisper offer."""

    verified = pyqtSignal(int, object)  # (request_id, PriceCheckResult)

    def __init__(
        self,
        req_id: int,
        ign: str,
        trade: object,
        verifier: object,
        *,
        force_refresh: bool = True,
    ) -> None:
        super().__init__()
        self.req_id = int(req_id)
        self.ign = str(ign or "").strip()
        self.trade = trade
        self.verifier = verifier
        self.force_refresh = bool(force_refresh)

    def run(self) -> None:
        try:
            result = self.verifier.fetch_and_verify(  # type: ignore[attr-defined]
                self.ign,
                self.trade,
                force_refresh=self.force_refresh,
            )
            self.verified.emit(self.req_id, result)
        except Exception:
            pass

