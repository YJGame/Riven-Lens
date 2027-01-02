"""CLI & Overlay entry point for Warframe Simplified Chinese Riven OCR & Rating Tool.

Usage examples:
  1. Test OCR + Parser + Evaluator on a local screenshot:
     python main.py --image Warframe0000.jpg --preset reroll_center

  2. Preview the PyQt6 translucent rating overlay directly on a local screenshot:
     python main.py --image Warframe0000.jpg --preset reroll_center --show-overlay-preview

  3. Capture screen once and print JSON evaluation:
     python main.py --capture --preset auto

  4. Launch the click-through PyQt6 HUD overlay (F8 scan/refresh, ESC hide):
     python main.py --overlay
"""

from __future__ import annotations

import argparse
import ctypes
import faulthandler
import gc
import json
import socket
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

_PROCESS_START_PERF = time.perf_counter()
_LAST_STARTUP_PERF = _PROCESS_START_PERF
_EARLY_INSTANCE_MUTEX = None
_EARLY_MUTEX_ALREADY_EXISTS = False
_SINGLE_INSTANCE_PORT_FILE = Path(tempfile.gettempdir()) / "RivenLens_SingleInstance_IPC_v1.port"


def _has_pyi_splash() -> bool:
    """Return True when running inside a PyInstaller bundle with an active native Splash screen."""
    try:
        import pyi_splash  # type: ignore[import-not-found]
        return bool(getattr(pyi_splash, "is_alive", lambda: True)())
    except Exception:
        return False


def _close_pyi_splash() -> None:
    """Safely close PyInstaller native Splash screen if active (no-op when running from source)."""
    try:
        import pyi_splash  # type: ignore[import-not-found]
        pyi_splash.close()
    except Exception:
        pass


def _peek_saved_is_zh() -> bool:
    """Lightweight pre-Qt peek of saved language_mode so splash & duplicate-launch notices match user language."""
    try:
        base = (
            Path(sys.executable).resolve().parent
            if getattr(sys, "frozen", False)
            else Path(__file__).resolve().parent
        )
        cfg_path = base / "data" / "user_settings.json"
        if cfg_path.is_file():
            raw = json.loads(cfg_path.read_text(encoding="utf-8"))
            mode = str(raw.get("language_mode") or "auto").strip()
            if mode and mode != "auto":
                return mode in ("zh_CN", "zh_TW")
    except Exception:
        pass
    return True


def _show_duplicate_launch_notice(is_starting: bool = False) -> None:
    """Show a lightweight native notice when user double-clicks while another instance is starting."""
    if sys.platform != "win32":
        return
    try:
        is_zh = _peek_saved_is_zh()
        if is_zh:
            msg = (
                "「裂罅透镜」正在启动中，请稍候片刻，勿重复打开。"
                if is_starting
                else "「裂罅透镜」已在运行，正在为您唤醒主控面板。"
            )
            title = "裂罅透镜"
        else:
            msg = (
                "Riven Lens is already starting. Please wait a moment."
                if is_starting
                else "Riven Lens is already running. Bringing up the Control Panel."
            )
            title = "Riven Lens"
        # MB_OK (0x0) | MB_ICONINFORMATION (0x40) | MB_SETFOREGROUND (0x10000) | MB_TOPMOST (0x40000)
        ctypes.windll.user32.MessageBoxW(None, msg, title, 0x00050040)
    except Exception:
        pass


def _try_notify_running_instance_fast(timeout_s: float = 0.35) -> bool:
    """Pure-stdlib fast path to wake an already-running Riven Lens instance before importing Qt."""
    try:
        if not _SINGLE_INSTANCE_PORT_FILE.is_file():
            return False
        raw_port = int(_SINGLE_INSTANCE_PORT_FILE.read_text(encoding="utf-8").strip())
        if not (1024 <= raw_port <= 65535):
            return False
        with socket.create_connection(("127.0.0.1", raw_port), timeout=timeout_s) as cli:
            cli.sendall(b"RIVENLENS_SHOW_PANEL\n")
            cli.settimeout(timeout_s)
            ack = cli.recv(32)
            return b"OK" in ack
    except Exception:
        return False


def _release_early_instance_mutex() -> None:
    """Release the early OS-level startup mutex handle if held by this process."""
    global _EARLY_INSTANCE_MUTEX, _EARLY_MUTEX_ALREADY_EXISTS
    if _EARLY_INSTANCE_MUTEX is not None and sys.platform == "win32":
        try:
            ctypes.windll.kernel32.CloseHandle(_EARLY_INSTANCE_MUTEX)
        except Exception:
            pass
    _EARLY_INSTANCE_MUTEX = None
    _EARLY_MUTEX_ALREADY_EXISTS = False


def _early_single_instance_intercept() -> None:
    """Intercept duplicate GUI launches BEFORE importing PyQt6 or project modules.

    Closes PyInstaller's native splash within milliseconds of process start and wakes
    the existing main window without loading Qt or showing a second splash screen.
    """
    global _EARLY_INSTANCE_MUTEX, _EARLY_MUTEX_ALREADY_EXISTS
    _non_gui_flags = {"--image", "--capture", "--sync-data", "--wm-query", "--trigger", "-h", "--help"}
    if any(arg in _non_gui_flags for arg in sys.argv[1:]):
        return

    if sys.platform == "win32":
        try:
            _EARLY_INSTANCE_MUTEX = ctypes.windll.kernel32.CreateMutexW(
                None, False, "Local\\RivenLens_SingleInstanceMutex"
            )
            _EARLY_MUTEX_ALREADY_EXISTS = bool(
                _EARLY_INSTANCE_MUTEX and ctypes.windll.kernel32.GetLastError() == 183
            )
        except Exception:
            _EARLY_INSTANCE_MUTEX = None
            _EARLY_MUTEX_ALREADY_EXISTS = False

        if _EARLY_MUTEX_ALREADY_EXISTS:
            # Close PyInstaller native splash IMMEDIATELY before any socket/notice work
            _close_pyi_splash()
            if _try_notify_running_instance_fast():
                sys.exit(0)
            _show_duplicate_launch_notice(is_starting=True)
            sys.exit(0)

    # Cross-platform / fallback check if port file is already active
    if _try_notify_running_instance_fast():
        _close_pyi_splash()
        sys.exit(0)


if __name__ == "__main__":
    _early_single_instance_intercept()


def _log_startup_timing(stage: str, extra: str = "") -> None:
    global _LAST_STARTUP_PERF
    now = time.perf_counter()
    total_ms = (now - _PROCESS_START_PERF) * 1000.0
    step_ms = (now - _LAST_STARTUP_PERF) * 1000.0
    _LAST_STARTUP_PERF = now
    suffix = f" | {extra}" if extra else ""
    _debug_log(f"[StartupTiming] {stage:<28s} | total={total_ms:7.1f}ms | step=+{step_ms:6.1f}ms{suffix}")
import webbrowser
from datetime import datetime
from typing import TYPE_CHECKING, List, Optional, Tuple


def _enable_high_dpi_awareness() -> None:
    """Enable Windows Per-Monitor High-DPI awareness BEFORE mss or PyQt6 initializes.

    Ensures `mss` physical monitor coordinates match real screen pixels 1:1 even
    under Windows 125% / 150% / 200% display scaling.
    """
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


_enable_high_dpi_awareness()

if TYPE_CHECKING:
    import numpy as np
    from src.capture import ScreenRegion
    from src.ocr_engine import OCRResult, RivenOCREngine

from src.data_updater import safe_sync, start_background_sync_if_needed
from src.evaluator import (
    DualComparisonResult,
    ResultFingerprint,
    RivenEvaluation,
    RivenEvaluator,
    build_card_data_signature,
    build_reroll_data_signature,
    build_result_fingerprint,
    cards_stat_numbers_equivalent,
    compare_riven_evaluations,
    fingerprints_equivalent,
    is_complete_riven_frame,
    reroll_stat_numbers_equivalent,
)
from src.i18n import I18N, LANG_MODES, LANGUAGE_DISPLAY_NAMES, SUPPORTED_LANGS
from src.riven_parser import RivenData, RivenParser
from src.wm_client import (
    DEFAULT_WM_TOP10_CACHE_PATH,
    WMFetchError,
    WMMarketReport,
    build_wm_search_url,
    fetch_wm_exact_riven_matches,
    fetch_wm_riven_stats,
    save_wm_recommendation_to_local,
)


def _debug_log(msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
    print(f"[{ts}] [DEBUG] {msg}", flush=True)


def is_running_as_admin() -> bool:
    """Check whether current process has Windows Administrator elevation."""
    if sys.platform != "win32":
        return False
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def get_windows_desktop_name() -> Optional[str]:
    """Return current Windows desktop name (should be 'Default' for interactive user desktop)."""
    if sys.platform != "win32":
        return None
    try:
        u32 = ctypes.windll.user32
        k32 = ctypes.windll.kernel32
        hdesk = u32.GetThreadDesktop(k32.GetCurrentThreadId())
        buf = ctypes.create_unicode_buffer(256)
        needed = ctypes.c_uint(0)
        if u32.GetUserObjectInformationW(hdesk, 2, buf, 512, ctypes.byref(needed)):
            return buf.value
    except Exception:
        pass
    return None


def build_arg_parser() -> argparse.ArgumentParser:
    from src.capture import RIVEN_ROI_PRESETS_1080P
    from src.ocr_engine import RivenImagePreprocessor

    preset_choices = sorted(list(RIVEN_ROI_PRESETS_1080P.keys()) + ["auto", "reroll_dual"])
    parser = argparse.ArgumentParser(
        description="《星际战甲》简体中文紫卡屏幕识别、评级与悬浮窗工具 (纯视觉 OCR，无内存读取)",
    )
    mode_group = parser.add_mutually_exclusive_group(required=False)
    mode_group.add_argument(
        "--image",
        type=str,
        help="读取本地紫卡截图路径进行 OCR、解析与评级测试",
    )
    mode_group.add_argument(
        "--capture",
        action="store_true",
        help="执行一次屏幕截图并输出识别与评级 JSON",
    )
    mode_group.add_argument(
        "--overlay",
        action="store_true",
        help="启动 PyQt6 无边框透明鼠标穿透悬浮窗与系统托盘（默认模式，自定义热键，右键托盘设置/退出）",
    )
    mode_group.add_argument(
        "--sync-data",
        action="store_true",
        help="立即从 WFCD / warframe.market 同步最新武器裂罅倾向性与词条数据到本地 data/ 目录",
    )
    mode_group.add_argument(
        "--wm-query",
        type=str,
        default=None,
        help="命令行测试主动拉取指定简体中文武器（如 托里德）的 WM 热门词条与参考价",
    )
    mode_group.add_argument(
        "--trigger",
        type=str,
        default=None,
        choices=["toggle", "wm", "hide", "open_panel", "snip_price", "lock", "export", "quit"],
        help="Linux/Wayland/macOS 快捷键 IPC 触发器：向已运行的裂罅透镜发送动作指令（toggle/wm/hide/open_panel/snip_price/lock/export/quit）",
    )

    parser.add_argument(
        "--preset",
        type=str,
        default="auto",
        choices=preset_choices,
        help="截图区域预设：auto 自动兼容单卡与洗卡左右对比（默认 auto），或指定 reroll_center / reroll_dual / chat_link / mod_station / full",
    )
    parser.add_argument(
        "--region",
        type=str,
        default=None,
        help="自定义区域 'left,top,width,height'（优先级高于 --preset）",
    )
    parser.add_argument(
        "--no-scale",
        action="store_true",
        help="关闭分辨率自动缩放，直接使用原始像素坐标",
    )
    parser.add_argument(
        "--monitor",
        type=int,
        default=1,
        help="mss 显示器编号（1 为主显示器，默认 1）",
    )
    parser.add_argument(
        "--preprocess",
        type=str,
        default="riven_enhanced",
        choices=RivenImagePreprocessor.VALID_MODES,
        help="图像预处理模式（默认 riven_enhanced）",
    )
    parser.add_argument(
        "--no-fallback",
        action="store_true",
        help="关闭低置信度自动回退 raw 模式",
    )
    parser.add_argument(
        "--disposition",
        type=float,
        default=None,
        help="手动指定武器裂罅倾向性（覆盖词典与自动校准，例如 1.30）",
    )
    parser.add_argument(
        "--weapons-db",
        type=str,
        default=None,
        help="自定义武器倾向性词典 JSON 路径（默认 data/weapons.json）",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.85,
        help="自动连续监控截图检测间隔秒数（默认 0.85 秒，建议 0.8~1.0）",
    )
    parser.add_argument(
        "--mse-threshold",
        type=float,
        default=18.0,
        help="画面变化触发 OCR 的灰度 MSE 阈值（默认 18.0，越大越迟钝）",
    )
    parser.add_argument(
        "--miss-debounce",
        type=int,
        default=4,
        help="连续未检测到有效紫卡达到该次数后自动折叠为待命胶囊（默认 4 次）",
    )
    parser.add_argument(
        "--lang",
        type=str,
        default=None,
        choices=list(LANG_MODES),
        help="临时覆盖界面语言模式：auto / zh_CN / en_US（默认读取 data/user_settings.json）",
    )
    parser.add_argument(
        "--debug-dir",
        type=str,
        default=None,
        help="保存裁剪原图与预处理图像到指定目录以便排查识别效果",
    )
    parser.add_argument(
        "--json-out",
        type=str,
        default=None,
        help="将结构化 JSON 结果写入指定文件",
    )
    parser.add_argument(
        "--show-overlay-preview",
        action="store_true",
        help="配合 --image 或 --capture 使用：弹出右上角悬浮窗预览评级效果（按 ESC 关闭）",
    )
    return parser


def _resolve_custom_region(region_str: Optional[str]) -> Optional[ScreenRegion]:
    if not region_str:
        return None
    from src.capture import ScreenRegion

    return ScreenRegion.from_string(region_str)


def _evaluate_crops_pipeline(
    full_or_cropped_image: np.ndarray,
    preset: str,
    custom_region: Optional[ScreenRegion],
    auto_scale: bool,
    ocr: RivenOCREngine,
    parser: RivenParser,
    evaluator: RivenEvaluator,
    fallback_to_raw: bool = True,
    disposition_override: Optional[float] = None,
    debug_dir: Optional[str] = None,
) -> Tuple[str, List[Tuple[str, OCRResult, RivenData, RivenEvaluation]], float]:
    """Run layout crop selection + OCR + Parse + Evaluate.

    Returns:
        (layout_label, [(card_label, ocr_res, riven_data, evaluation), ...], total_elapsed_ms)
    """
    t0 = time.perf_counter()
    from src.capture import (
        RIVEN_ROI_PRESETS_1080P,
        ScreenCapturer,
        detect_layout_crops,
        extract_dual_crops,
    )

    results: List[Tuple[str, OCRResult, RivenData, RivenEvaluation]] = []

    def _run_one(label: str, img: np.ndarray, tag: str) -> Tuple[str, OCRResult, RivenData, RivenEvaluation]:
        sub_debug = str(Path(debug_dir) / tag) if debug_dir else None
        if sub_debug:
            ScreenCapturer.save_image(img, Path(sub_debug) / "captured_crop.png")
        ocr_res = ocr.recognize(img, fallback_to_raw=fallback_to_raw, debug_dir=sub_debug)
        riven_data = parser.parse(ocr_res.lines)
        eval_data = evaluator.evaluate(riven_data, disposition_override=disposition_override)
        return label, ocr_res, riven_data, eval_data

    # Case 1: explicit custom region or explicit non-auto single preset already cropped by caller
    if custom_region is not None or (preset not in ("auto", "reroll_dual")):
        results.append(_run_one("当前紫卡", full_or_cropped_image, "single"))
        layout_label = "单卡识别"
        return layout_label, results, (time.perf_counter() - t0) * 1000.0

    h, w = full_or_cropped_image.shape[:2]

    # Case 2: explicit dual comparison mode
    if preset == "reroll_dual":
        for idx, (lbl, crop) in enumerate(extract_dual_crops(full_or_cropped_image, auto_scale=auto_scale)):
            results.append(_run_one(lbl, crop, f"dual_{idx}"))
        return "洗卡双卡对比", results, (time.perf_counter() - t0) * 1000.0

    # Case 3: Auto-detect layout (supports single card, pre-cropped card, and dual reroll comparison)
    # If loaded image is already a tight single-card crop (aspect ratio tall or small resolution), OCR directly
    if w < 900 or h < 600:
        results.append(_run_one("当前紫卡", full_or_cropped_image, "direct"))
        return "单卡识别", results, (time.perf_counter() - t0) * 1000.0

    detected_layout, candidates = detect_layout_crops(full_or_cropped_image, auto_scale=auto_scale)
    if detected_layout == "reroll_dual":
        dual_entries = [_run_one(lbl, crop, f"dual_{idx}") for idx, (lbl, crop) in enumerate(candidates)]
        # Strict validation: both [当前] and [新循环] must pass 4-combo Riven validation
        if len(dual_entries) == 2 and dual_entries[0][2].is_valid and dual_entries[1][2].is_valid:
            return "洗卡双卡对比", dual_entries, (time.perf_counter() - t0) * 1000.0
        # If only the right active card passed strict validation, return it as single-card result
        if len(dual_entries) == 2 and dual_entries[1][2].is_valid:
            lbl_r, ocr_r, riven_r, eval_r = dual_entries[1]
            return "单卡识别", [("当前紫卡", ocr_r, riven_r, eval_r)], (time.perf_counter() - t0) * 1000.0
        # Otherwise fall back to single-card candidates
        center_reg = RIVEN_ROI_PRESETS_1080P["reroll_center"]
        chat_reg = RIVEN_ROI_PRESETS_1080P["chat_link"]
        assert center_reg is not None and chat_reg is not None
        if auto_scale:
            center_reg = center_reg.scale_for_resolution(w, h)
            chat_reg = chat_reg.scale_for_resolution(w, h)
        c_clamped = center_reg.clamp(w, h)
        ch_clamped = chat_reg.clamp(w, h)
        candidates = [
            ("当前紫卡", full_or_cropped_image[c_clamped.top : c_clamped.top + c_clamped.height, c_clamped.left : c_clamped.left + c_clamped.width].copy()),
            ("聊天/仓库预览", full_or_cropped_image[ch_clamped.top : ch_clamped.top + ch_clamped.height, ch_clamped.left : ch_clamped.left + ch_clamped.width].copy()),
        ]

    # Single-card mode: try primary candidate first; prefer a strictly valid Riven
    best_entry: Optional[Tuple[str, OCRResult, RivenData, RivenEvaluation]] = None
    for idx, (lbl, crop) in enumerate(candidates):
        entry = _run_one(lbl, crop, f"cand_{idx}")
        if best_entry is None or (entry[2].is_valid and not best_entry[2].is_valid) or (
            entry[2].is_valid == best_entry[2].is_valid and len(entry[2].stats) > len(best_entry[2].stats)
        ):
            best_entry = entry
        if entry[2].is_valid:
            break

    # Safety fallback: if single-card crops did not yield a valid Riven, probe dual reroll layout once
    if best_entry is None or not best_entry[2].is_valid:
        dual_probe = [
            _run_one(lbl, crop, f"probe_dual_{idx}")
            for idx, (lbl, crop) in enumerate(extract_dual_crops(full_or_cropped_image, auto_scale=auto_scale))
        ]
        if len(dual_probe) == 2 and dual_probe[0][2].is_valid and dual_probe[1][2].is_valid:
            return "洗卡双卡对比", dual_probe, (time.perf_counter() - t0) * 1000.0

    if best_entry is not None:
        results.append(best_entry)

    return "单卡识别", results, (time.perf_counter() - t0) * 1000.0


def run_once(args: argparse.Namespace) -> Tuple[str, List[Tuple[str, OCRResult, RivenData, RivenEvaluation]], float]:
    from src.capture import ScreenCapturer
    from src.ocr_engine import RivenOCREngine

    capturer = ScreenCapturer(monitor_index=args.monitor)
    custom_region = _resolve_custom_region(args.region)
    auto_scale = not args.no_scale
    crop_preset = None if args.preset in ("auto", "reroll_dual") else args.preset

    if args.image:
        image = capturer.load_image(
            args.image,
            region=custom_region,
            preset=crop_preset,
            auto_scale=auto_scale,
        )
        source_desc = f"local image: {args.image}"
    else:
        image, meta = capturer.capture_screen(
            region=custom_region,
            preset=crop_preset,
            auto_scale=auto_scale,
        )
        source_desc = (
            f"screen monitor={meta['monitor_index']} "
            f"({meta['monitor_width']}x{meta['monitor_height']}) "
            f"box=({meta['capture_left']},{meta['capture_top']},"
            f"{meta['capture_width']}x{meta['capture_height']})"
        )

    ocr = RivenOCREngine(preprocess_mode=args.preprocess)
    parser = RivenParser()
    evaluator = RivenEvaluator(weapons_db_path=args.weapons_db)

    layout_label, entries, total_ms = _evaluate_crops_pipeline(
        full_or_cropped_image=image,
        preset=args.preset,
        custom_region=custom_region,
        auto_scale=auto_scale,
        ocr=ocr,
        parser=parser,
        evaluator=evaluator,
        fallback_to_raw=not args.no_fallback,
        disposition_override=args.disposition,
        debug_dir=args.debug_dir,
    )

    if len(entries) == 1:
        _, ocr_res, riven_data, eval_data = entries[0]
        payload = {
            "source": source_desc,
            "layout": layout_label,
            "total_elapsed_ms": round(total_ms, 2),
            "ocr": {
                "preprocess_mode": ocr_res.preprocess_mode,
                "elapsed_ms": round(ocr_res.elapsed_ms, 2),
                "avg_confidence": round(ocr_res.avg_confidence, 4),
                "lines": ocr_res.lines,
            },
            "riven": riven_data.to_dict(),
            "evaluation": eval_data.to_dict(),
        }
    else:
        payload = {
            "source": source_desc,
            "layout": layout_label,
            "total_elapsed_ms": round(total_ms, 2),
            "comparison": compare_riven_evaluations(entries[0][3], entries[1][3]).to_dict()
            if len(entries) == 2
            else None,
            "cards": [
                {
                    "label": lbl,
                    "ocr": {
                        "preprocess_mode": ocr_res.preprocess_mode,
                        "elapsed_ms": round(ocr_res.elapsed_ms, 2),
                        "avg_confidence": round(ocr_res.avg_confidence, 4),
                        "lines": ocr_res.lines,
                    },
                    "riven": riven_data.to_dict(),
                    "evaluation": eval_data.to_dict(),
                }
                for lbl, ocr_res, riven_data, eval_data in entries
            ],
        }

    output_json = json.dumps(payload, ensure_ascii=False, indent=2)
    print(output_json)

    if args.json_out:
        out_path = Path(args.json_out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output_json, encoding="utf-8")

    return layout_label, entries, total_ms


def create_startup_splash(
    app_icon: object = None,
    *,
    title: str = "裂罅透镜",
    subtitle: str = "RIVEN LENS",
    stage_text: str = "正在加载...",
) -> object:
    """Create a lightweight frameless rounded dark-gold splash screen (zero heavy imports)."""
    from PyQt6.QtCore import QRect, QRectF, Qt
    from PyQt6.QtGui import QColor, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap
    from PyQt6.QtWidgets import QApplication, QSplashScreen

    class _StartupSplash(QSplashScreen):
        def __init__(self) -> None:
            w, h = 360, 152
            self._w = w
            self._h = h
            self._title = str(title or "裂罅透镜")
            self._subtitle = str(subtitle or "RIVEN LENS")
            self._stage = str(stage_text or "正在加载...")
            self._icon = app_icon if isinstance(app_icon, QIcon) else QIcon()
            super().__init__(QPixmap(w, h))
            self.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint
                | Qt.WindowType.SplashScreen
            )
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            self.setFixedSize(w, h)
            self._render_canvas()

        def _render_canvas(self) -> None:
            pm = QPixmap(self._w, self._h)
            pm.fill(Qt.GlobalColor.transparent)
            p = QPainter(pm)
            try:
                p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                p.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

                rect = QRectF(1.5, 1.5, self._w - 3.0, self._h - 3.0)
                path = QPainterPath()
                path.addRoundedRect(rect, 14.0, 14.0)

                grad = QLinearGradient(0, 0, self._w, self._h)
                grad.setColorAt(0.0, QColor("#0E1513"))
                grad.setColorAt(1.0, QColor("#15201C"))
                p.fillPath(path, grad)

                # Gold-trimmed border
                p.setPen(QPen(QColor("#D4AF37"), 1.6))
                p.drawPath(path)

                # Inner subtle accent line
                inner = QRectF(5.0, 5.0, self._w - 10.0, self._h - 10.0)
                inner_path = QPainterPath()
                inner_path.addRoundedRect(inner, 11.0, 11.0)
                p.setPen(QPen(QColor(212, 175, 55, 55), 1.0))
                p.drawPath(inner_path)

                # Optional app icon on the left
                text_left = 26
                if not self._icon.isNull():
                    ic_pm = self._icon.pixmap(44, 44)
                    if not ic_pm.isNull():
                        p.drawPixmap(26, 32, ic_pm)
                        text_left = 84

                # Title
                f_title = QFont("Microsoft YaHei UI")
                f_title.setPixelSize(22)
                f_title.setBold(True)
                p.setFont(f_title)
                p.setPen(QColor("#F5DF96"))
                p.drawText(QRect(text_left, 28, self._w - text_left - 22, 32), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._title)

                # Subtitle
                f_sub = QFont("Microsoft YaHei UI")
                f_sub.setPixelSize(11)
                f_sub.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.0)
                p.setFont(f_sub)
                p.setPen(QColor(212, 175, 55, 185))
                p.drawText(QRect(text_left, 60, self._w - text_left - 22, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._subtitle)

                # Thin divider
                p.setPen(QPen(QColor(212, 175, 55, 70), 1.0))
                p.drawLine(24, 96, self._w - 24, 96)

                # Stage text
                f_stage = QFont("Microsoft YaHei UI")
                f_stage.setPixelSize(12)
                p.setFont(f_stage)
                p.setPen(QColor("#CBD5E1"))
                p.drawText(QRect(24, 106, self._w - 48, 26), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._stage)
            finally:
                p.end()
            self.setPixmap(pm)

        def set_stage(self, text: str) -> None:
            self._stage = str(text or "")
            self._render_canvas()
            self.repaint()
            inst = QApplication.instance()
            if inst is not None:
                inst.processEvents()

    return _StartupSplash()


def run_overlay_mode(args: argparse.Namespace) -> None:
    """Launch click-through PyQt6 HUD overlay, system tray, control panel & hot-reloadable hotkeys."""
    # Reuse early OS-level startup mutex if already acquired at module entry; otherwise acquire now
    global _EARLY_INSTANCE_MUTEX, _EARLY_MUTEX_ALREADY_EXISTS
    _another_starting = bool(_EARLY_MUTEX_ALREADY_EXISTS)
    if sys.platform == "win32" and _EARLY_INSTANCE_MUTEX is None:
        try:
            _EARLY_INSTANCE_MUTEX = ctypes.windll.kernel32.CreateMutexW(
                None, False, "Local\\RivenLens_SingleInstanceMutex"
            )
            _another_starting = bool(
                _EARLY_INSTANCE_MUTEX and ctypes.windll.kernel32.GetLastError() == 183
            )
            _EARLY_MUTEX_ALREADY_EXISTS = _another_starting
        except Exception:
            _EARLY_INSTANCE_MUTEX = None

    if _another_starting:
        _close_pyi_splash()
        if _try_notify_running_instance_fast():
            _debug_log("Another instance of Riven Lens is already running; notified it to show Control Panel.")
            sys.exit(0)
        _debug_log("Another instance of Riven Lens is currently starting; showing duplicate-launch notice.")
        _show_duplicate_launch_notice(is_starting=True)
        sys.exit(0)

    from PyQt6.QtCore import QObject, Qt, QThread, QTimer, pyqtSignal
    from PyQt6.QtGui import QFont
    from PyQt6.QtWidgets import QApplication
    from src.dummy_proof import SingleInstanceGuard, relaunch_as_admin_windows
    from src.tray_manager import TrayManager, load_app_icon

    single_guard = SingleInstanceGuard()
    if not single_guard.try_acquire_or_notify():
        _close_pyi_splash()
        _debug_log("Another instance of Riven Lens is already running; notified it to show Control Panel.")
        sys.exit(0)

    # Create QApplication & display lightweight splash IMMEDIATELY before heavy module imports
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    is_zh_boot = _peek_saved_is_zh()
    boot_title = "裂罅透镜" if is_zh_boot else "Riven Lens"
    app = QApplication(sys.argv)
    app.setApplicationName(boot_title)
    app.setApplicationDisplayName(boot_title)
    app.setQuitOnLastWindowClosed(False)
    app_icon = load_app_icon()
    app.setWindowIcon(app_icon)

    # If PyInstaller native Splash is already visible from bootloader, skip redundant Qt splash
    splash = None
    if not _has_pyi_splash():
        splash = create_startup_splash(
            app_icon=app_icon,
            title=boot_title,
            stage_text=("正在加载模块与配置..." if is_zh_boot else "Loading modules & settings..."),
        )
        splash.show()
        app.processEvents()
    _log_startup_timing("loading_shown")

    from src.audio_cue import AUDIO_CUE
    from src.card_exporter import export_riven_showcase
    from src.companion_overlays import SnipPricePopupWindow, WhisperPopupManager
    from src.control_panel import RivenControlPanel
    from src.evaluator import analyze_reroll_synergy_alert, should_play_reroll_rare_sound
    from src.focus_watcher import SmartFocusWatcher, is_warframe_window_present
    from src.hotkey_manager import DynamicHotkeyManager, VK_ESCAPE
    from src.ocr_worker import (
        DEFAULT_AUTO_OCR_DEBOUNCE_MS,
        DEFAULT_RELIC_BURST_SCHEDULE_SEC,
        OCR_MODEL_MANAGER,
        AutoOCRModeDebouncer,
        F9PagePresenceWatcher,
        ManualCaptureWorker,
        MonitorWorker,
        OCRModelDownloadWorker,
        OCRWarmupWorker,
        QThreadRetainer,
        RelicAdaptiveCaptureWorker,
        RelicVisualWatcher,
        SnipPriceWorker,
    )
    from src.overlay_ui import EvaluatedRivenCard, RivenOverlayWindow
    from src.ee_log_watcher import EELogRelicWatcher
    from src.relic_prices import PRIME_PRICE_STORE
    from src.trade_helper import (
        LOCAL_ITEM_DICT,
        parse_trade_whisper,
        translate_trade_slang,
    )
    from src.roi_manager import (
        MODE_CHAT_RIVEN,
        MODE_PAUSED,
        MODE_RELIC_REWARDS,
        MODE_REROLL,
        MODE_RIVEN_UNIFIED,
        MODE_SINGLE_RIVEN,
        ROI_MANAGER,
        ModeStateMachine,
        format_mode_badge,
    )
    from src.settings_manager import (
        UserSettings,
        clamp_overlay_font_size,
        load_user_settings,
        normalize_ee_log_delay_ms,
        resolve_theme_colors,
        save_user_settings,
    )
    from src.build_optimizer_dialog import BuildOptimizerDialog
    from src.favorite_stats_dialog import FavoriteStatsDialog
    from src.user_manual_dialog import UserManualDialog
    from src.version_info import fetch_latest_update_date
    from src.wfsim_bridge import build_wfsim_url
    from src.wayland_support import (
        WaylandIPCServer,
        detect_wayland_capture_backend,
        detect_wayland_compositor,
        is_linux_wayland,
    )
    _log_startup_timing("import_done")

    class DataSyncWorker(QThread):
        """Asynchronous worker triggered from Tray or Control Panel to refresh Riven DB & Prime prices."""

        sync_finished = pyqtSignal(dict)

        def run(self) -> None:
            _debug_log("DataSyncWorker(QThread) started manual DB + Prime prices update...")
            res = safe_sync(force=True)
            prime_res = PRIME_PRICE_STORE.sync_from_network()
            res["prime_status"] = prime_res.get("status")
            res["prime_count"] = prime_res.get("item_count", 0)
            _debug_log(
                f"DataSyncWorker(QThread) finished: riven={res.get('status')}, "
                f"prime={res.get('prime_status')} ({res.get('prime_count')} items)"
            )
            self.sync_finished.emit(res)

    class VersionCheckWorker(QThread):
        """Lightweight startup thread fetching the latest published update date (never blocks UI)."""

        checked = pyqtSignal(object, str)  # (Optional[str], release_url)

        def run(self) -> None:
            latest_date, release_url = fetch_latest_update_date(timeout=5)
            _debug_log(f"Remote latest update date check -> date={latest_date!r}, url={release_url}")
            self.checked.emit(latest_date, release_url)

    class WMFetchWorker(QThread):
        """On-demand background thread invoked strictly by F9 / Control Panel to query Warframe.market."""

        fetched_ok = pyqtSignal(int, object)  # req_id, WMMarketReport
        fetched_err = pyqtSignal(int, str)    # req_id, user_message

        def __init__(
            self,
            req_id: int,
            weapon_name: str,
            weapon_slug: str,
            weapon_class: str,
            tiers_path: Path,
            positive_stats: Optional[List[str]] = None,
            negative_stat: Optional[str] = None,
            recommended_positives: Optional[List[str]] = None,
            recommended_negatives: Optional[List[str]] = None,
        ) -> None:
            super().__init__()
            self.req_id = req_id
            self.weapon_name = weapon_name
            self.weapon_slug = weapon_slug
            self.weapon_class = weapon_class
            self.tiers_path = tiers_path
            self.positive_stats = list(positive_stats or [])
            self.negative_stat = negative_stat
            self.recommended_positives = list(recommended_positives or [])
            self.recommended_negatives = list(recommended_negatives or [])

        def run(self) -> None:
            _debug_log(
                f"WMFetchWorker(QThread) started (req={self.req_id}, "
                f"weapon={self.weapon_name}, slug={self.weapon_slug}, "
                f"pos={self.positive_stats}, neg={self.negative_stat})"
            )
            try:
                if self.positive_stats:
                    report = fetch_wm_exact_riven_matches(
                        weapon_name=self.weapon_name,
                        weapon_slug=self.weapon_slug,
                        weapon_class=self.weapon_class,
                        positive_stats=self.positive_stats,
                        negative_stat=self.negative_stat,
                        recommended_positives=self.recommended_positives,
                        recommended_negatives=self.recommended_negatives,
                    )
                else:
                    report = fetch_wm_riven_stats(
                        weapon_name=self.weapon_name,
                        weapon_slug=self.weapon_slug,
                        weapon_class=self.weapon_class,
                    )
                saved = save_wm_recommendation_to_local(report, tiers_path=self.tiers_path)
                _debug_log(
                    f"WM fetch OK: {report.weapon_name} | match={report.match_level} | "
                    f"samples={report.sample_count} (online={report.online_count}) | "
                    f"top_listings={len(report.top_listings)} | {report.price_summary()} | saved_local={saved}"
                )
                self.fetched_ok.emit(self.req_id, report)
            except WMFetchError as exc:
                _debug_log(f"WM fetch warning: {exc}")
                self.fetched_err.emit(self.req_id, str(exc))
            except Exception as exc:
                _debug_log(f"WM fetch unexpected error: {exc!r}")
                err_msg = (
                    f"WM 拉取异常: {exc}（已保留本地推荐词条）"
                    if I18N.current_lang in ("zh_CN", "zh_TW")
                    else f"WM fetch error: {exc} (kept local recommended stats)"
                )
                self.fetched_err.emit(self.req_id, err_msg)

    # Desktop & Admin privilege check (critical for interactive visibility & Warframe UIPI)
    desktop_name = get_windows_desktop_name()
    admin = is_running_as_admin()
    _debug_log(f"Windows Desktop: {desktop_name!r}, Admin privilege (IsUserAnAdmin): {admin}")
    if desktop_name and desktop_name.lower() != "default":
        print(
            f"[WARNING] 当前进程运行在隔离桌面 ({desktop_name}) 而非交互桌面 Default！"
            "在此环境下无法显示悬浮窗或接收你的键盘 F8 按键。请在本机资源管理器中双击 `启动悬浮窗_管理员.bat` 或在自己的 PowerShell 窗口中运行。",
            flush=True,
        )
    if sys.platform == "win32" and not admin:
        print(
            "[WARNING] 当前终端未以管理员身份运行。如果 Warframe 以管理员权限运行，"
            "Windows UIPI 可能会拦截按键监听或悬浮窗置顶；若游戏内按 F8 无响应，请双击 `启动悬浮窗_管理员.bat` 以管理员身份运行。",
            flush=True,
        )
    elif sys.platform == "darwin":
        from src.macos_support import check_macos_permissions, request_screen_recording_permission

        perm = check_macos_permissions()
        _debug_log(
            f"macOS runtime: {perm.macos_summary}, "
            f"screen_recording={perm.screen_recording}, accessibility={perm.accessibility}"
        )
        if not perm.screen_recording:
            # Prompt macOS once to register/open Screen Recording permission for this bundle
            request_screen_recording_permission()
        if not perm.all_granted:
            missing_txt = "；".join(perm.missing_items_zh())
            print(
                f"[WARNING] macOS 权限未完整授予：{missing_txt}。"
                "请打开「系统设置 -> 隐私与安全性」勾选允许 裂罅透镜 / 终端，然后重新启动软件。",
                flush=True,
            )

    if sys.platform != "win32":
        app.setDesktopFileName("riven-lens")
        try:
            from src.wayland_support import is_wayland_session, refresh_qt_screen_cache

            if is_wayland_session():
                refresh_qt_screen_cache()
                app.screenAdded.connect(lambda _s: refresh_qt_screen_cache())
                app.screenRemoved.connect(lambda _s: refresh_qt_screen_cache())
        except Exception:
            pass

    settings = load_user_settings()
    if args.lang in LANG_MODES:
        settings.language_mode = args.lang

    initial_lang_mode = settings.language_mode if settings.language_mode in LANG_MODES else "auto"
    initial_ui_lang = initial_lang_mode if initial_lang_mode in SUPPORTED_LANGS else "zh_CN"
    I18N.set_current_language(initial_ui_lang)

    def _set_app_default_font(px: int) -> None:
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(clamp_overlay_font_size(px))
        app.setFont(f)

    _set_app_default_font(settings.overlay_font_size)

    AUDIO_CUE.set_enabled(settings.audio_cue_enabled)
    AUDIO_CUE.set_rare_sound_volume(settings.rare_sound_volume)
    AUDIO_CUE.set_whisper_sound_enabled(settings.whisper_sound_enabled)
    AUDIO_CUE.set_whisper_sound_volume(settings.whisper_sound_volume)
    if settings.custom_rare_sound_path:
        ok_snd, err_snd = AUDIO_CUE.set_custom_rare_sound(settings.custom_rare_sound_path)
        if not ok_snd:
            _debug_log(f"Saved custom rare sound invalid ({err_snd}); falling back to default rare_drop.wav.")
            settings.custom_rare_sound_path = ""
    if settings.custom_whisper_sound_path:
        ok_wsnd, err_wsnd = AUDIO_CUE.set_custom_whisper_sound(settings.custom_whisper_sound_path)
        if not ok_wsnd:
            _debug_log(f"Saved custom whisper sound invalid ({err_wsnd}); falling back to default beep.")
            settings.custom_whisper_sound_path = ""
    focus_watcher = SmartFocusWatcher(
        enabled=settings.auto_hide_on_focus_loss,
        focus_loss_confirm_ticks=3,
    )

    riven_rx, riven_ry = settings.get_window_pos("riven")
    window = RivenOverlayWindow(
        click_through=True,
        lang=initial_ui_lang,
        toggle_hotkey=settings.hotkey_toggle_monitor,
        wm_hotkey=settings.hotkey_fetch_wm,
        hide_hotkey=settings.hotkey_hide_overlay,
        font_size_px=settings.overlay_font_size,
        pos_x_ratio=riven_rx,
        pos_y_ratio=riven_ry,
        wm_pos=settings.get_window_pos("wm"),
        synergy_pos=settings.get_window_pos("synergy"),
        relic_pos=settings.get_window_pos("relic"),
        riven_size=settings.get_window_size("riven"),
        wm_size=settings.get_window_size("wm"),
        synergy_size=settings.get_window_size("synergy"),
        relic_size=settings.get_window_size("relic"),
        auto_collapse_seconds=0,
        theme_colors=settings.theme_colors,
        wm_top10_cache_path=DEFAULT_WM_TOP10_CACHE_PATH,
    )
    if splash is not None:
        splash.set_stage("正在初始化主控面板..." if initial_ui_lang in ("zh_CN", "zh_TW") else "Initializing Control Panel...")
    control_panel = RivenControlPanel(
        settings=settings,
        initial_ui_lang=initial_ui_lang,
        is_admin=admin,
    )
    _log_startup_timing("control_panel_ready")
    if splash is not None:
        splash.set_stage("正在准备词库与监控服务..." if initial_ui_lang in ("zh_CN", "zh_TW") else "Preparing catalogs & monitors...")
    user_manual_dialog = UserManualDialog(settings=settings, lang=initial_ui_lang)
    custom_region = _resolve_custom_region(args.region)
    auto_scale = not args.no_scale
    _lazy_ocr_lock = threading.RLock()
    _lazy_ocr_state: dict[str, object] = {
        "capturer": None,
        "ocr": None,
        "pending_ocr_lang": None,
    }

    def _get_capturer():
        with _lazy_ocr_lock:
            if _lazy_ocr_state["capturer"] is None:
                from src.capture import ScreenCapturer

                _lazy_ocr_state["capturer"] = ScreenCapturer(monitor_index=args.monitor)
            return _lazy_ocr_state["capturer"]

    def _get_ocr():
        with _lazy_ocr_lock:
            if _lazy_ocr_state["ocr"] is None:
                from src.ocr_engine import RivenOCREngine

                eng = RivenOCREngine(preprocess_mode=args.preprocess)
                pending = _lazy_ocr_state.get("pending_ocr_lang")
                if isinstance(pending, tuple) and len(pending) == 3:
                    l_code, r_path, k_path = pending
                    eng.reload_for_language(l_code, rec_model_path=r_path, rec_keys_path=k_path)
                _lazy_ocr_state["ocr"] = eng
            return _lazy_ocr_state["ocr"]

    def _apply_ocr_language_if_loaded(
        lang_code: str,
        *,
        rec_model_path: Optional[str],
        rec_keys_path: Optional[str],
    ) -> bool:
        with _lazy_ocr_lock:
            _lazy_ocr_state["pending_ocr_lang"] = (lang_code, rec_model_path, rec_keys_path)
            eng = _lazy_ocr_state["ocr"]
            if eng is None:
                return True
            return bool(eng.reload_for_language(lang_code, rec_model_path=rec_model_path, rec_keys_path=rec_keys_path))

    parser = RivenParser()
    evaluator = RivenEvaluator(weapons_db_path=args.weapons_db)
    evaluator.set_user_favorite_stats(settings.favorite_weapon_stats)
    favorite_stats_dialog = FavoriteStatsDialog(
        evaluator=evaluator,
        settings=settings,
        lang=initial_ui_lang,
    )
    build_optimizer_dialog = BuildOptimizerDialog(settings=settings, lang=initial_ui_lang)
    player_build_dialogs: dict[str, object] = {"warframe": None, "companion": None}
    whisper_popup = WhisperPopupManager(
        lang=initial_ui_lang,
        font_size_px=settings.overlay_font_size,
        theme_colors=settings.theme_colors,
    )
    snip_popup = SnipPricePopupWindow(
        lang=initial_ui_lang,
        font_size_px=settings.overlay_font_size,
        theme_colors=settings.theme_colors,
        hide_hotkey=settings.hotkey_hide_overlay,
    )

    # Silent 7-day auto-sync in background (never blocks startup; falls back to local cache on error)
    class _BgSyncBridge(QObject):
        synced = pyqtSignal(dict)

    _bg_sync_bridge = _BgSyncBridge(app)

    def _on_bg_data_synced_main(sync_res: dict) -> None:
        status = sync_res.get("status")
        if status == "updated":
            evaluator.reload_data()
            _debug_log(
                f"Background data sync completed: {sync_res.get('weapon_count')} weapons, "
                f"{sync_res.get('attribute_count')} attributes hot-reloaded."
            )
        elif status in ("fallback_cache", "failed"):
            _debug_log(f"Background data sync skipped ({status}): {sync_res.get('error')}")

    _bg_sync_bridge.synced.connect(_on_bg_data_synced_main)

    def _on_bg_data_synced(sync_res: dict) -> None:
        try:
            _bg_sync_bridge.synced.emit(dict(sync_res))
        except RuntimeError:
            pass

    def _start_deferred_background_syncs() -> None:
        _log_startup_timing("background_init_start")
        bg_sync = start_background_sync_if_needed(max_age_days=7, on_done=_on_bg_data_synced)
        if bg_sync is not None:
            _debug_log("Local data cache missing or >7 days old -> started silent background update.")
        else:
            _debug_log(f"Local data cache is fresh ({len(evaluator.weapons)} weapons loaded).")

        PRIME_PRICE_STORE.start_background_sync(on_done=_on_prime_prices_synced)
        _debug_log(
            f"Prime price cache loaded ({len(PRIME_PRICE_STORE.items)} items); silent startup refresh started."
        )

    # Defer background sync launch until after first frame to avoid GIL/disk contention during startup
    def _on_prime_prices_synced(p_res: dict) -> None:
        _debug_log(
            f"Background Prime prices sync finished: status={p_res.get('status')}, "
            f"items={p_res.get('item_count', 0)}"
        )

    mode_machine = ModeStateMachine(initial_mode=MODE_PAUSED)
    roi_manager = ROI_MANAGER
    roi_manager.reload()
    auto_ocr_debouncer = AutoOCRModeDebouncer(delay_ms=DEFAULT_AUTO_OCR_DEBOUNCE_MS)
    thread_retainer = QThreadRetainer()

    # Gentle 20s zero-detection troubleshooting hint (shown inside Control Panel only; never blocks gameplay)
    no_detect_hint_timer = QTimer()
    no_detect_hint_timer.setSingleShot(True)
    no_detect_hint_timer.setInterval(20000)

    def _on_no_detect_timeout() -> None:
        if mode_machine.is_auto_ocr() and state["monitoring"]:
            control_panel.set_no_detect_hint(True)

    no_detect_hint_timer.timeout.connect(_on_no_detect_timeout)

    def _clear_worker_slot(slot_key: str, target_worker: object) -> None:
        if state.get(slot_key) is target_worker:
            state[slot_key] = None

    # Coalesce rapid settings writes (font slider / theme scroll / geometry drag) to avoid disk stutter
    settings_save_timer = QTimer()
    settings_save_timer.setSingleShot(True)
    settings_save_timer.setInterval(250)

    def _flush_settings_save() -> None:
        if settings_save_timer.isActive():
            settings_save_timer.stop()
        save_user_settings(settings)

    def _schedule_settings_save() -> None:
        settings_save_timer.start()

    settings_save_timer.timeout.connect(_flush_settings_save)

    # Coalesce rapid overlay theme updates (e.g. fast mouse-wheel scrolling across theme presets)
    theme_apply_timer = QTimer()
    theme_apply_timer.setSingleShot(True)
    theme_apply_timer.setInterval(50)

    def _apply_pending_overlay_theme() -> None:
        window.set_theme_colors(settings.theme_colors)
        whisper_popup.set_theme_colors(settings.theme_colors)
        snip_popup.set_theme_colors(settings.theme_colors)
        user_manual_dialog.set_theme_colors(settings.theme_colors)
        favorite_stats_dialog.set_theme_colors(settings.theme_colors)
        if build_optimizer_dialog is not None:
            build_optimizer_dialog.set_theme_colors(settings.theme_colors)
        for _pbd in player_build_dialogs.values():
            if _pbd is not None:
                _pbd.apply_theme(settings.theme_colors)
        if not window.isVisible() and control_panel.isVisible():
            window.show_preview_card()

    theme_apply_timer.timeout.connect(_apply_pending_overlay_theme)

    # Coalesce rapid global font-size slider drags across all windows & dialogs
    font_apply_timer = QTimer()
    font_apply_timer.setSingleShot(True)
    font_apply_timer.setInterval(50)

    def _apply_global_font_size(px: int, *, show_overlay_preview: bool = False) -> None:
        fpx = clamp_overlay_font_size(px)
        _set_app_default_font(fpx)
        window.set_font_size(fpx)
        whisper_popup.set_font_size(fpx)
        snip_popup.set_font_size(fpx)
        control_panel.set_font_size(fpx)
        user_manual_dialog.set_font_size(fpx)
        favorite_stats_dialog.set_font_size(fpx)
        if build_optimizer_dialog is not None:
            build_optimizer_dialog.set_font_size(fpx)
        for _pbd in player_build_dialogs.values():
            if _pbd is not None:
                _pbd.apply_theme(settings.theme_colors, font_px=fpx)
        if show_overlay_preview and not window.isVisible() and control_panel.isVisible():
            window.show_preview_card()

    font_apply_timer.timeout.connect(
        lambda: _apply_global_font_size(settings.overlay_font_size, show_overlay_preview=True)
    )

    state = {
        "monitoring": False,
        "riven_detect_active": False,
        "session_id": 0,
        "worker": None,
        "manual_req_id": 0,
        "manual_worker": None,
        "f9_watch_id": 0,
        "f9_watcher": None,
        "wm_req_id": 0,
        "wm_worker": None,
        "db_worker": None,
        "ocr_warmup_worker": None,
        "relic_visual_watcher": None,
        "ocr_model_worker": None,
        "ocr_model_req_id": 0,
        "ocr_model_pending_lang": None,
        "calibrator": None,
        "snipper": None,
        "snip_req_id": 0,
        "snip_worker": None,
        "last_toggle_ts": 0.0,
        "last_wm_ts": 0.0,
        "esc_was_down": False,
        "lang_mode": initial_lang_mode,
        "active_lang": initial_ui_lang,
        "last_weapon_name": None,
        "last_weapon_name_en": "",
        "last_weapon_slug": "",
        "last_weapon_class": "rifle",
        "last_layout_label": "",
        "last_cards": [],
        "last_comparison": None,
        "last_elapsed_ms": 0.0,
        "last_wm_report": None,
        "last_rendered_signature": None,
        "awaiting_game_focus": False,
        "ee_auto_restore_mode": None,
        "ee_auto_retry_token": 0,
        "relic_overlay_active": False,
        "relic_round_wishlist_played": False,
        "in_mission": False,
        "game_loading": False,
        "tray": None,
    }

    hotkey_manager = DynamicHotkeyManager(logger=_debug_log)
    ee_log_watcher = EELogRelicWatcher(
        log_path=settings.ee_log_custom_path or None,
        capture_delay_ms=0,
    )

    def _compute_relic_burst_schedule() -> Tuple[float, ...]:
        """Build adaptive short-window capture schedule (default 0.3 -> 0.7 -> 1.2 -> 1.8 -> 2.5s)."""
        delay_ms = normalize_ee_log_delay_ms(settings.ee_log_capture_delay_ms)
        if delay_ms <= 1000:
            if delay_ms < 700:
                return (0.2, 0.5, 0.9, 1.4, 2.0)
            return DEFAULT_RELIC_BURST_SCHEDULE_SEC
        extra_sec = (delay_ms - 1000) / 1000.0
        return tuple(round(t + extra_sec, 2) for t in DEFAULT_RELIC_BURST_SCHEDULE_SEC)

    def _schedule_ocr_warmup(reason: str) -> None:
        """Silently pre-warm cv2/numpy/RapidOCR in background when entering a mission or Warframe is active."""
        with _lazy_ocr_lock:
            existing_ocr = _lazy_ocr_state.get("ocr")
            if existing_ocr is not None and getattr(existing_ocr, "is_warmed_up", False):
                return
        if QThreadRetainer.is_running(state.get("ocr_warmup_worker")):
            return
        _debug_log(f"Scheduling silent background OCR warmup (reason={reason})")
        w = OCRWarmupWorker(
            capturer_factory=_get_capturer,
            ocr_factory=_get_ocr,
            reason=reason,
            logger=_debug_log,
        )
        state["ocr_warmup_worker"] = w
        thread_retainer.track(w, on_finished=lambda th=w: _clear_worker_slot("ocr_warmup_worker", th))
        w.start()

    def _stop_manual_capture_worker() -> None:
        mw = state.get("manual_worker")
        state["manual_worker"] = None
        if mw is not None:
            stop_fn = getattr(mw, "stop_capturing", None)
            thread_retainer.retire(mw, stop_fn=stop_fn if callable(stop_fn) else None)

    def _stop_relic_visual_watcher() -> None:
        vw = state.get("relic_visual_watcher")
        state["relic_visual_watcher"] = None
        if vw is not None:
            thread_retainer.retire(vw, stop_fn=vw.stop_watching)

    def _can_poll_relic_visual() -> bool:
        if not settings.ee_log_relic_auto_enabled:
            return False
        if not state["in_mission"] or state["game_loading"]:
            return False
        if state["relic_overlay_active"] or window.relic_window.isVisible():
            return False
        if ee_log_watcher.is_silenced:
            return False
        if window.is_drag_unlocked or state["calibrator"] is not None or state["snipper"] is not None:
            return False
        if QThreadRetainer.is_running(state.get("manual_worker")):
            return False
        return focus_watcher.is_warframe_focused()

    def _maybe_play_relic_wishlist_cue(matches: list) -> None:
        if state["relic_round_wishlist_played"] or not matches:
            return
        try:
            from src.wishlist_store import WishlistStore

            _wl = WishlistStore.instance()
            if any(
                (not getattr(m, "is_forma", False))
                and _wl.match_missing_prime_part(
                    slug=str(getattr(m, "slug", "") or ""),
                    en_name=str(getattr(m, "matched_en", "") or ""),
                    zh_name=str(getattr(m, "matched_zh", "") or ""),
                )
                is not None
                for m in matches[:4]
            ):
                state["relic_round_wishlist_played"] = True
                AUDIO_CUE.play_wishlist_cue()
        except Exception:
            pass

    def _sync_relic_visual_watcher(*, force_if_warframe_active: bool = False) -> None:
        """Start 0.8s visual Relic watcher ONLY when enabled, in-mission, and Warframe is active;
        automatically hibernate (stop thread, 0% CPU) in Orbiter/Hub/Dojo/Backroom or when disabled."""
        want = bool(settings.ee_log_relic_auto_enabled and state["in_mission"])
        if want and not force_if_warframe_active and not QThreadRetainer.is_running(state.get("relic_visual_watcher")):
            if not is_warframe_window_present():
                want = False
        existing = state.get("relic_visual_watcher")
        if not want:
            if existing is not None:
                _stop_relic_visual_watcher()
            return
        if QThreadRetainer.is_running(existing):
            return
        vw = RelicVisualWatcher(
            capturer_factory=_get_capturer,
            roi_manager=roi_manager,
            ocr_factory=_get_ocr,
            prime_prices=PRIME_PRICE_STORE,
            can_poll_fn=_can_poll_relic_visual,
            interval_sec=0.8,
            fallback_to_raw=not args.no_fallback,
            logger=_debug_log,
        )
        vw.relic_detected.connect(handle_visual_relic_detected)
        state["relic_visual_watcher"] = vw
        thread_retainer.track(vw, on_finished=lambda w=vw: _clear_worker_slot("relic_visual_watcher", w))
        vw.start()

    def _effective_lang(detected: Optional[str] = None) -> str:
        mode = state["lang_mode"]
        if mode in SUPPORTED_LANGS:
            return mode
        if detected in SUPPORTED_LANGS:
            return detected
        return state["active_lang"]

    def _sync_tray_and_panel() -> None:
        cur_mode = mode_machine.current_mode
        tray_obj = state["tray"]
        if tray_obj is not None:
            tray_obj.refresh_state(
                ui_lang=state["active_lang"],
                monitoring=(cur_mode != MODE_PAUSED),
                toggle_hotkey=settings.hotkey_toggle_monitor,
                wm_hotkey=settings.hotkey_fetch_wm,
                current_mode=cur_mode,
                hotkeys_locked=hotkey_manager.hotkeys_locked,
                relic_auto=settings.ee_log_relic_auto_enabled,
            )
        control_panel.set_work_mode(cur_mode)
        control_panel.set_hotkeys_locked_ui(hotkey_manager.hotkeys_locked)

    def _display_weapon_for_lang(lang: str) -> str:
        if lang not in ("zh_CN", "zh_TW") and state["last_weapon_name_en"]:
            return state["last_weapon_name_en"]
        return state["last_weapon_name"] or ""

    ocr_model_debounce_timer = QTimer()
    ocr_model_debounce_timer.setSingleShot(True)
    ocr_model_debounce_timer.setInterval(350)

    def _ensure_ocr_model_for_language(lang_code: str) -> None:
        """Check local RapidOCR cache for `lang_code`; hot-reload immediately or download in background."""
        state["ocr_model_req_id"] += 1
        req_id = state["ocr_model_req_id"]
        status = OCR_MODEL_MANAGER.check_model_status(lang_code)
        lang_disp = LANGUAGE_DISPLAY_NAMES.get(lang_code, lang_code)
        if status.is_ready:
            rec_path = str(status.rec_model_path) if status.rec_model_path else None
            keys_path = str(status.rec_keys_path) if status.rec_keys_path else None
            if status.is_builtin:
                _apply_ocr_language_if_loaded(lang_code, rec_model_path=None, rec_keys_path=None)
                control_panel.set_ocr_model_status("")
                _debug_log(f"RapidOCR model hot-reloaded for {lang_code}: <builtin ch_PP-OCRv4>")
            else:
                ok = _apply_ocr_language_if_loaded(lang_code, rec_model_path=rec_path, rec_keys_path=keys_path)
                if ok:
                    control_panel.set_ocr_model_status(
                        I18N.t("panel.ocr_model_ready", state["active_lang"], lang_name=lang_disp)
                    )
                    _debug_log(f"RapidOCR model hot-reloaded for {lang_code}: {rec_path}")
            return

        # Missing external ONNX rec model + dict -> download asynchronously without blocking UI
        control_panel.set_ocr_model_status(
            I18N.t("panel.ocr_model_downloading", state["active_lang"], lang_name=lang_disp, pct=0)
        )
        dl_worker = OCRModelDownloadWorker(lang_code, manager=OCR_MODEL_MANAGER)

        def _on_dl_progress(target_lang: str, pct: int) -> None:
            if req_id != state["ocr_model_req_id"] or target_lang != state["active_lang"]:
                return
            l_name = LANGUAGE_DISPLAY_NAMES.get(target_lang, target_lang)
            control_panel.set_ocr_model_status(
                I18N.t("panel.ocr_model_downloading", state["active_lang"], lang_name=l_name, pct=pct)
            )

        def _on_dl_succeeded(target_lang: str, rec_p: object, keys_p: object) -> None:
            if req_id != state["ocr_model_req_id"] or target_lang != state["active_lang"]:
                _debug_log(
                    f"Ignored stale RapidOCR download for {target_lang} (active_lang={state['active_lang']}, req={req_id} != {state['ocr_model_req_id']})"
                )
                return
            l_name = LANGUAGE_DISPLAY_NAMES.get(target_lang, target_lang)
            rec_s = str(rec_p) if rec_p else None
            keys_s = str(keys_p) if keys_p else None
            _apply_ocr_language_if_loaded(
                target_lang,
                rec_model_path=rec_s,
                rec_keys_path=keys_s,
            )
            control_panel.set_ocr_model_status(
                I18N.t("panel.ocr_model_ready", state["active_lang"], lang_name=l_name)
            )
            _debug_log(f"RapidOCR model hot-reloaded for {target_lang}: {rec_s or '<builtin>'}")

        def _on_dl_failed(target_lang: str, err: str) -> None:
            if req_id != state["ocr_model_req_id"] or target_lang != state["active_lang"]:
                return
            l_name = LANGUAGE_DISPLAY_NAMES.get(target_lang, target_lang)
            control_panel.set_ocr_model_status(
                I18N.t("panel.ocr_model_failed", state["active_lang"], lang_name=l_name, err=err),
                is_error=True,
            )
            _debug_log(f"RapidOCR model download failed for {target_lang}: {err}")

        dl_worker.progress_changed.connect(_on_dl_progress)
        dl_worker.download_succeeded.connect(_on_dl_succeeded)
        dl_worker.download_failed.connect(_on_dl_failed)
        prev_dl = state["ocr_model_worker"]
        if prev_dl is not None:
            thread_retainer.retire(prev_dl)
        state["ocr_model_worker"] = dl_worker
        thread_retainer.track(dl_worker, on_finished=lambda w=dl_worker: _clear_worker_slot("ocr_model_worker", w))
        dl_worker.start()

    def _on_ocr_model_debounce_timeout() -> None:
        pending = state.get("ocr_model_pending_lang")
        if isinstance(pending, str) and pending == state["active_lang"]:
            _ensure_ocr_model_for_language(pending)

    ocr_model_debounce_timer.timeout.connect(_on_ocr_model_debounce_timeout)

    # Lightweight Win32 GetAsyncKeyState poller for plain ESC — ONLY runs while monitoring/visible
    # AND hide hotkey is plain ESC, so idle paused state uses 0% CPU and Warframe ESC is never blocked.
    esc_timer = QTimer()
    esc_timer.setInterval(60)

    def _sync_esc_timer() -> None:
        hide_is_esc = (
            hotkey_manager.active_hide is not None
            and hotkey_manager.active_hide.is_plain_esc
        )
        need_esc = snip_popup.isVisible() or (
            hide_is_esc
            and (
                state["monitoring"]
                or window.has_any_visible_overlay()
                or whisper_popup.isVisible()
            )
        )
        if need_esc:
            if not esc_timer.isActive():
                esc_timer.start()
        else:
            if esc_timer.isActive():
                esc_timer.stop()
            state["esc_was_down"] = False

    def _stop_f9_page_watcher(release_hold: bool = True) -> None:
        state["f9_watch_id"] += 1
        watcher = state["f9_watcher"]
        state["f9_watcher"] = None
        if watcher is not None:
            # Non-blocking cooperative retire: NEVER block GUI thread or destroy running QThread!
            thread_retainer.retire(watcher, stop_fn=watcher.stop_watching)
        if release_hold:
            window.set_f9_page_hold(False)

    def _start_f9_page_watcher(work_mode: str, anchor_sig: Optional[np.ndarray]) -> None:
        """Keep overlay pinned after F9 capture until the user exits the Riven or Void Relic page."""
        _stop_f9_page_watcher(release_hold=False)
        window.set_f9_page_hold(True)
        if anchor_sig is None:
            return
        wid = state["f9_watch_id"]
        watcher = F9PagePresenceWatcher(
            watch_id=wid,
            work_mode=work_mode,
            anchor_signature=anchor_sig,
            capturer=_get_capturer(),
            roi_manager=roi_manager,
            logger=_debug_log,
        )

        def on_page_exited(exited_wid: int, exited_mode: str) -> None:
            if exited_wid != state["f9_watch_id"]:
                return
            state["f9_watcher"] = None
            state["last_rendered_signature"] = None
            _debug_log(
                f"F9 captured page exited (mode={exited_mode}, watch_id={exited_wid}) -> collapsing overlay to pill."
            )
            window.release_f9_page_hold(collapse_now=True)
            if exited_mode == MODE_RELIC_REWARDS:
                state["relic_overlay_active"] = False
                state["relic_round_wishlist_played"] = False
                ee_log_watcher.release_round_silence(grace_sec=0.6)
                vw = state.get("relic_visual_watcher")
                if vw is not None:
                    vw.reset_gate()
                _restore_mode_after_ee_auto("PageExited")

        watcher.page_exited.connect(on_page_exited)
        if state["game_loading"]:
            watcher.set_hibernated(True)
        state["f9_watcher"] = watcher
        thread_retainer.track(watcher, on_finished=lambda w=watcher: _clear_worker_slot("f9_watcher", w))
        watcher.start()

    def _stop_auto_worker_only() -> None:
        auto_ocr_debouncer.cancel()
        if no_detect_hint_timer.isActive():
            no_detect_hint_timer.stop()
        control_panel.set_no_detect_hint(False)
        state["riven_detect_active"] = False
        state["session_id"] += 1  # Invalidate any in-flight MonitorWorker signals
        worker = state["worker"]
        state["worker"] = None
        if worker is not None:
            # Non-blocking cooperative retire: 0ms GUI freeze & zero QThread destruction crashes!
            thread_retainer.retire(worker, stop_fn=worker.stop_monitoring)

    def stop_monitor(reason: str = "Paused") -> None:
        was_active = mode_machine.current_mode != MODE_PAUSED
        if reason != "EELogAutoRestore":
            state["ee_auto_restore_mode"] = None
            state["ee_auto_retry_token"] += 1
        mode_machine.set_mode(MODE_PAUSED)
        state["monitoring"] = False
        state["awaiting_game_focus"] = False
        state["relic_overlay_active"] = False
        state["relic_round_wishlist_played"] = False
        state["manual_req_id"] += 1  # Discard any in-flight F9 capture result
        _stop_manual_capture_worker()
        state["last_rendered_signature"] = None
        _stop_f9_page_watcher(release_hold=True)
        _stop_auto_worker_only()
        window.set_work_mode(MODE_PAUSED, pending_debounce=False)
        if window.has_any_visible_overlay():
            window.hide_all_overlays()
        _sync_esc_timer()
        _sync_tray_and_panel()
        if was_active:
            _debug_log(f"Work mode -> PAUSED (reason={reason})")

    def _start_auto_ocr_worker(target_mode: str, *, show_waiting_pill: bool = True) -> None:
        """Launch MonitorWorker for auto/unified Riven detection."""
        if mode_machine.current_mode != target_mode or not mode_machine.is_auto_ocr(target_mode):
            return
        sid = state["session_id"]
        is_unified = target_mode == MODE_RIVEN_UNIFIED
        state["riven_detect_active"] = is_unified
        window.set_work_mode(target_mode, pending_debounce=False, detect_active=is_unified)
        if show_waiting_pill:
            window.show_monitoring_waiting(keep_pill_if_collapsed=True)
        _debug_log(f"Starting MonitorWorker(mode={target_mode}, session={sid})")

        worker = MonitorWorker(
            session_id=sid,
            work_mode=target_mode,
            roi_manager=roi_manager,
            capturer=_get_capturer(),
            ocr=_get_ocr(),
            parser=parser,
            evaluator=evaluator,
            fallback_to_raw=not args.no_fallback,
            disposition_override=args.disposition,
            debug_dir=args.debug_dir,
            interval_sec=args.interval,
            mse_threshold=args.mse_threshold,
            miss_debounce=max(2, int(args.miss_debounce or settings.miss_collapse_count)),
            logger=_debug_log,
        )

        def on_scan_started(session_id: int) -> None:
            if not mode_machine.is_auto_ocr() or session_id != state["session_id"]:
                return
            if is_unified and not show_waiting_pill:
                window.show_f9_working(MODE_RIVEN_UNIFIED)

        def on_cards(
            session_id: int,
            layout_lbl: str,
            cards: object,
            comparison: object,
            elapsed_ms: float,
        ) -> None:
            if not mode_machine.is_auto_ocr() or session_id != state["session_id"]:
                return
            if window.is_f9_page_held:
                window.set_f9_page_hold(False)
            _apply_recognized_cards(layout_lbl, list(cards), comparison, elapsed_ms)  # type: ignore[arg-type]

        def on_waiting(session_id: int, _msg: str) -> None:
            if not mode_machine.is_auto_ocr() or session_id != state["session_id"]:
                return
            state["last_rendered_signature"] = None
            window.set_f9_page_hold(False)
            window.show_monitoring_waiting(keep_pill_if_collapsed=True)

        def on_fail(session_id: int, err: str) -> None:
            if not mode_machine.is_auto_ocr() or session_id != state["session_id"]:
                return
            window.show_error(err)

        worker.scan_started.connect(on_scan_started)
        worker.cards_updated.connect(on_cards)
        worker.waiting_for_riven.connect(on_waiting)
        worker.failed.connect(on_fail)
        if state["game_loading"]:
            worker.set_hibernated(True)
        state["worker"] = worker
        thread_retainer.track(worker, on_finished=lambda w=worker: _clear_worker_slot("worker", w))
        _sync_esc_timer()
        control_panel.set_no_detect_hint(False)
        no_detect_hint_timer.start()
        worker.start()

    auto_ocr_debouncer.debounced_ready.connect(_start_auto_ocr_worker)

    def _apply_recognized_cards(
        layout_lbl: str,
        card_list: List[EvaluatedRivenCard],
        comparison: object,
        elapsed_ms: float,
        force_redraw: bool = False,
        play_audio: bool = True,
    ) -> None:
        if not card_list:
            return
        if no_detect_hint_timer.isActive():
            no_detect_hint_timer.stop()
        control_panel.set_no_detect_hint(False)

        # Strict completeness gate & structured Data-Signature dedup (zero redraw on unchanged data)
        if len(card_list) == 2:
            if not force_redraw and not (
                is_complete_riven_frame(card_list[0].riven, card_list[0].evaluation, min_stats=2)
                and is_complete_riven_frame(card_list[1].riven, card_list[1].evaluation, min_stats=2)
            ):
                return
            data_sig: object = build_reroll_data_signature(card_list[0], card_list[1])
        else:
            if not force_redraw and not is_complete_riven_frame(
                card_list[0].riven, card_list[0].evaluation, min_stats=2
            ):
                return
            data_sig = build_card_data_signature(card_list[0].riven, card_list[0].evaluation)

        if (
            not force_redraw
            and state["last_rendered_signature"] is not None
            and window.display_mode == "cards"
            and window.isVisible()
        ):
            prev_n, prev_sig = state["last_rendered_signature"]
            if prev_n == len(card_list):
                is_same = (
                    reroll_stat_numbers_equivalent(data_sig, prev_sig)
                    if len(card_list) == 2
                    else cards_stat_numbers_equivalent(data_sig, prev_sig)
                )
                if is_same:
                    return

        primary_card = card_list[-1]
        detected_lang = primary_card.riven.detected_language
        ui_lang = _effective_lang(detected_lang)
        if ui_lang != state["active_lang"]:
            state["active_lang"] = ui_lang
            control_panel.retranslate_ui(ui_lang)
            user_manual_dialog.set_language(ui_lang)
            favorite_stats_dialog.set_language(ui_lang)
        window.set_language(ui_lang)

        new_weapon = primary_card.evaluation.weapon_name or primary_card.riven.weapon_name
        if new_weapon and new_weapon != state["last_weapon_name"]:
            window.clear_wm_panel()
            state["last_wm_report"] = None
        if new_weapon:
            state["last_weapon_name"] = new_weapon
            state["last_weapon_name_en"] = primary_card.evaluation.weapon_name_en
            state["last_weapon_slug"] = primary_card.evaluation.weapon_slug
            state["last_weapon_class"] = primary_card.evaluation.weapon_class
            control_panel.set_current_weapon(_display_weapon_for_lang(ui_lang))
        state["last_layout_label"] = layout_lbl
        state["last_cards"] = card_list
        state["last_comparison"] = comparison
        state["last_elapsed_ms"] = elapsed_ms
        state["last_rendered_signature"] = (len(card_list), data_sig)

        window.update_cards(
            card_list,
            elapsed_ms=elapsed_ms,
            layout_label=layout_lbl,
            comparison=comparison,  # type: ignore[arg-type]
            lang=ui_lang,
            force_redraw=force_redraw,
        )
        # Audio cues are strictly limited to dual-card (`reroll`) mode when an UNLOCKED S positive
        # or UNLOCKED S positive-benefit negative stat appears on the newly rolled right card.
        if play_audio and should_play_reroll_rare_sound(card_list, mode_machine.current_mode):
            AUDIO_CUE.play_rare_drop_cue()
        _sync_tray_and_panel()

    def _restore_mode_after_ee_auto(reason: str) -> bool:
        """Restore the player's previous work mode after an EE.log auto Relic capture finishes."""
        prev_mode = state.get("ee_auto_restore_mode")
        if not prev_mode:
            return False
        state["ee_auto_restore_mode"] = None
        state["ee_auto_retry_token"] += 1
        if mode_machine.current_mode != MODE_RELIC_REWARDS:
            return False
        _debug_log(f"EE.log auto relic finished ({reason}) -> restoring previous mode: {prev_mode}")
        set_work_mode(prev_mode, source="EELogAutoRestore")
        return True

    def set_work_mode(new_mode: str, source: str = "F8") -> None:
        """Switch to one of the 5 work modes (`single_riven`, `reroll`, `chat_riven`, `relic_rewards`, `paused`)."""
        if source not in ("EELogAuto", "EELogAutoRestore"):
            state["ee_auto_restore_mode"] = None
            state["ee_auto_retry_token"] += 1
        if new_mode == MODE_PAUSED:
            stop_monitor(reason=source)
            return

        _stop_f9_page_watcher(release_hold=True)
        _stop_auto_worker_only()
        state["manual_req_id"] += 1  # Discard any in-flight F9 capture from previous mode
        _stop_manual_capture_worker()
        state["last_rendered_signature"] = None
        mode_machine.set_mode(new_mode)
        state["monitoring"] = True
        state["awaiting_game_focus"] = source in ("ControlPanel", "SystemTray", "LaunchPref")
        window.set_language(state["active_lang"])
        _sync_tray_and_panel()
        _debug_log(
            f"Work mode switched -> {new_mode} ({format_mode_badge(new_mode, 'zh_CN', settings.hotkey_fetch_wm)}) [source={source}]"
        )

        # Unified Riven mode (Single/Dual/Chat) & Manual F9 modes: ZERO background OCR until user presses F9!
        if new_mode == MODE_RIVEN_UNIFIED or mode_machine.is_manual_f9_capture(new_mode):
            state["riven_detect_active"] = False
            window.set_work_mode(new_mode, pending_debounce=False, detect_active=False)
            window.show_manual_mode_standby(new_mode)
            _sync_esc_timer()
            return

        # Legacy direct single/reroll mode fallback (if invoked directly)
        window.show_debounce_waiting(new_mode)
        _sync_esc_timer()
        auto_ocr_debouncer.schedule(new_mode)
        _debug_log(f"Armed 2.0s debounce timer for {new_mode} (prevents wasted OCR on rapid F8 cycling).")

    def start_monitor() -> None:
        set_work_mode(MODE_RIVEN_UNIFIED, source="LaunchPref")

    def handle_language_change(new_mode: str, persist: bool = True) -> None:
        if new_mode not in LANG_MODES:
            return
        state["lang_mode"] = new_mode
        settings.language_mode = new_mode
        if persist:
            _schedule_settings_save()

        if new_mode in SUPPORTED_LANGS:
            state["active_lang"] = new_mode
        elif state["last_cards"]:
            det = state["last_cards"][-1].riven.detected_language
            if det in SUPPORTED_LANGS:
                state["active_lang"] = det
        ui_lang = state["active_lang"]
        I18N.set_current_language(ui_lang)
        window.set_language(ui_lang)
        whisper_popup.set_language(ui_lang)
        snip_popup.set_language(ui_lang)
        control_panel.retranslate_ui(ui_lang)
        user_manual_dialog.set_language(ui_lang)
        favorite_stats_dialog.set_language(ui_lang)
        if build_optimizer_dialog is not None:
            build_optimizer_dialog.set_language(ui_lang)
        for _pbd in player_build_dialogs.values():
            if _pbd is not None:
                _pbd.retranslate_ui(ui_lang)
        _sync_tray_and_panel()
        _debug_log(f"UI language mode changed -> mode={new_mode}, active_lang={ui_lang}")
        if ui_lang in ("zh_CN", "en_US"):
            ocr_model_debounce_timer.stop()
            state["ocr_model_pending_lang"] = None
            _ensure_ocr_model_for_language(ui_lang)
        else:
            state["ocr_model_req_id"] += 1
            state["ocr_model_pending_lang"] = ui_lang
            ocr_model_debounce_timer.start()

        if window.isVisible() and state["last_cards"]:
            window.update_cards(
                state["last_cards"],
                elapsed_ms=state["last_elapsed_ms"],
                layout_label=state["last_layout_label"],
                comparison=state["last_comparison"],
                lang=ui_lang,
                force_redraw=True,
            )
            if state["last_wm_report"] is not None:
                window.show_wm_report(state["last_wm_report"], weapon_display=_display_weapon_for_lang(ui_lang))
        elif window.isVisible() and state["monitoring"]:
            window.show_monitoring_waiting()

    def handle_start_monitoring_pref(enabled: bool) -> None:
        settings.start_monitoring_on_launch = bool(enabled)
        save_user_settings(settings)
        _debug_log(f"Preference saved: start_monitoring_on_launch={settings.start_monitoring_on_launch}")

    def handle_apply_hotkeys(
        toggle_str: str,
        wm_str: str,
        hide_str: str,
        open_panel_str: Optional[str] = None,
        snip_price_str: Optional[str] = None,
    ) -> None:
        op_str = open_panel_str or settings.hotkey_open_panel
        sp_str = snip_price_str or settings.hotkey_snip_price
        report = hotkey_manager.apply_hotkeys(toggle_str, wm_str, hide_str, op_str, sp_str)
        if report.ok:
            settings.hotkey_toggle_monitor = report.toggle_hotkey
            settings.hotkey_fetch_wm = report.wm_hotkey
            settings.hotkey_hide_overlay = report.hide_hotkey
            settings.hotkey_open_panel = report.open_panel_hotkey
            settings.hotkey_snip_price = report.snip_price_hotkey
            save_user_settings(settings)
            window.set_hotkey_labels(report.toggle_hotkey, report.wm_hotkey, report.hide_hotkey)
            snip_popup.set_hide_hotkey(report.hide_hotkey)
            user_manual_dialog.refresh_hotkeys(
                report.toggle_hotkey,
                report.wm_hotkey,
                report.hide_hotkey,
                report.open_panel_hotkey,
                report.snip_price_hotkey,
            )
            control_panel.refresh_manual_hotkeys(
                report.toggle_hotkey,
                report.wm_hotkey,
                report.hide_hotkey,
                report.open_panel_hotkey,
                report.snip_price_hotkey,
            )
            _sync_esc_timer()
            _sync_tray_and_panel()
            if window.isVisible() and state["last_cards"]:
                window.update_cards(
                    state["last_cards"],
                    elapsed_ms=state["last_elapsed_ms"],
                    layout_label=state["last_layout_label"],
                    comparison=state["last_comparison"],
                    lang=state["active_lang"],
                    force_redraw=True,
                )
            elif window.isVisible() and state["monitoring"]:
                window.show_monitoring_waiting()
            _debug_log(
                f"Hotkeys hot-reloaded & saved: toggle={report.toggle_hotkey}, "
                f"wm={report.wm_hotkey}, hide={report.hide_hotkey}, "
                f"open_panel={report.open_panel_hotkey}, snip_price={report.snip_price_hotkey}"
            )
        control_panel.show_hotkey_report(report, show_dialog_on_issue=True)

    def handle_toggle(source: str) -> None:
        now = time.monotonic()
        if now - state["last_toggle_ts"] < 0.28:
            return
        state["last_toggle_ts"] = now
        if window.is_drag_unlocked:
            is_dual = window.toggle_drag_preview_mode()
            _debug_log(
                f"Drag mode preview toggled via {settings.hotkey_toggle_monitor} (source={source}) -> "
                f"{'dual' if is_dual else 'single'}"
            )
            return
        next_mode = mode_machine.cycle_next()
        _debug_log(f"Mode cycle hotkey triggered ({settings.hotkey_toggle_monitor}, source={source}) -> {next_mode}")
        set_work_mode(next_mode, source=source)

    def handle_manual_f9_capture(work_mode: str, source: str, *, retry_used: bool = False) -> None:
        """One-shot F9 capture & OCR for `chat_riven` or `relic_rewards`."""
        existing = state["manual_worker"]
        if QThreadRetainer.is_running(existing):
            _debug_log("Manual capture already running; ignoring duplicate F9.")
            return
        state["manual_worker"] = None
        state["manual_req_id"] += 1
        req_id = state["manual_req_id"]
        _debug_log(
            f"Manual F9 capture started: mode={work_mode}, source={source}, req={req_id}, retry_used={retry_used}"
        )

        m_worker = ManualCaptureWorker(
            req_id=req_id,
            work_mode=work_mode,
            capturer=_get_capturer(),
            roi_manager=roi_manager,
            ocr=_get_ocr(),
            parser=parser,
            evaluator=evaluator,
            prime_prices=PRIME_PRICE_STORE,
            fallback_to_raw=not args.no_fallback,
            disposition_override=args.disposition,
        )

        def on_chat_ready(rid: int, cards_obj: object, elapsed_ms: float) -> None:
            if rid != state["manual_req_id"] or mode_machine.current_mode != work_mode:
                return
            cards_list: List[EvaluatedRivenCard] = list(cards_obj)  # type: ignore[arg-type]
            if cards_list and cards_list[0].riven.is_valid:
                # Hold overlay indefinitely until the player exits this chat Riven screen
                window.set_f9_page_hold(True)
                _apply_recognized_cards(
                    "聊天链接紫卡",
                    cards_list,
                    None,
                    elapsed_ms,
                    force_redraw=True,
                )
                _start_f9_page_watcher(MODE_CHAT_RIVEN, m_worker.captured_anchor_signature)
                # Automatically fetch exact-stat WM price for the captured chat-link Riven!
                handle_fetch_wm("ChatRivenAutoWM")
            else:
                _stop_f9_page_watcher(release_hold=True)
                err_detail = cards_list[0].riven.validation_error if cards_list else "未识别到紫卡"
                window.show_error(f"聊天紫卡未识别：{err_detail}")

        def on_relic_ready(rid: int, lines_obj: object, elapsed_ms: float) -> None:
            if rid != state["manual_req_id"] or mode_machine.current_mode != work_mode:
                return
            matches = list(lines_obj)  # type: ignore[arg-type]
            anchor_ratios = m_worker.captured_anchor_ratios
            if matches:
                if source == "EELogAuto":
                    ee_log_watcher.silence_after_success(20.0)
                    _debug_log(
                        f"EE.log auto relic capture succeeded ({len(matches)} matches) "
                        "-> silencing auto-trigger for 20s unless manually triggered."
                    )
                # Hold Void Relic overlay open until the player leaves the 4-choice reward screen
                focus_watcher.protect_for(3.0)
                window.set_f9_page_hold(True)
                window.show_relic_rewards(
                    matches,
                    elapsed_ms=elapsed_ms,
                    anchor_ratios=anchor_ratios,
                )
                try:
                    from src.wishlist_store import WishlistStore
                    _wl = WishlistStore.instance()
                    if any(
                        (not getattr(m, "is_forma", False))
                        and _wl.match_missing_prime_part(
                            slug=str(getattr(m, "slug", "") or ""),
                            en_name=str(getattr(m, "matched_en", "") or ""),
                            zh_name=str(getattr(m, "matched_zh", "") or ""),
                        )
                        is not None
                        for m in matches[:4]
                    ):
                        AUDIO_CUE.play_wishlist_cue()
                except Exception:
                    pass
                _start_f9_page_watcher(MODE_RELIC_REWARDS, m_worker.captured_anchor_signature)
            elif source == "EELogAuto" and not retry_used:
                # Reward cards may still be animating in -> silently schedule ONE 600ms retry
                state["ee_auto_retry_token"] += 1
                retry_tok = state["ee_auto_retry_token"]
                _debug_log(
                    "EE.log auto relic capture returned 0 matches -> scheduling 1 silent retry in 600ms."
                )

                def _fire_ee_auto_retry() -> None:
                    if (
                        retry_tok != state["ee_auto_retry_token"]
                        or mode_machine.current_mode != MODE_RELIC_REWARDS
                        or not settings.ee_log_relic_auto_enabled
                    ):
                        return
                    handle_manual_f9_capture(MODE_RELIC_REWARDS, "EELogAuto", retry_used=True)

                QTimer.singleShot(600, _fire_ee_auto_retry)
            else:
                _stop_f9_page_watcher(release_hold=True)
                if source == "EELogAuto" and _restore_mode_after_ee_auto("ZeroMatchesAfterRetry"):
                    return
                window.show_relic_rewards(
                    matches,
                    elapsed_ms=elapsed_ms,
                    anchor_ratios=anchor_ratios,
                )

        def on_manual_ocr_started(rid: int, started_mode: str) -> None:
            if rid != state["manual_req_id"] or mode_machine.current_mode != work_mode:
                return
            window.show_f9_working(
                started_mode,
                anchor_ratios=m_worker.captured_anchor_ratios,
                is_auto=(source == "EELogAuto"),
            )

        def on_manual_fail(rid: int, err: str) -> None:
            if rid != state["manual_req_id"] or mode_machine.current_mode != work_mode:
                return
            _stop_f9_page_watcher(release_hold=True)
            if work_mode == MODE_RELIC_REWARDS:
                window.relic_window.clear_relic()
                if source == "EELogAuto" and _restore_mode_after_ee_auto("CaptureFailed"):
                    _debug_log(f"EE.log auto relic capture failed ({err}) -> restored previous mode.")
                    return
            window.show_error(err)

        m_worker.ocr_started.connect(on_manual_ocr_started)
        m_worker.chat_riven_ready.connect(on_chat_ready)
        m_worker.relic_ready.connect(on_relic_ready)
        m_worker.failed.connect(on_manual_fail)
        state["manual_worker"] = m_worker
        thread_retainer.track(m_worker, on_finished=lambda w=m_worker: _clear_worker_slot("manual_worker", w))
        m_worker.start()

    def handle_f9_trigger(source: str) -> None:
        """Differentiated F9 dispatcher based on active work mode."""
        action = mode_machine.f9_action_type()
        if action == "riven_detect_or_wm":
            if not state["riven_detect_active"] or not QThreadRetainer.is_running(state["worker"]):
                # First F9 press in Unified Riven mode arms & launches live auto-detection (Single/Dual/Chat)
                _stop_auto_worker_only()
                state["last_rendered_signature"] = None
                _start_auto_ocr_worker(MODE_RIVEN_UNIFIED, show_waiting_pill=False)
                _debug_log(f"Unified Riven auto-detection armed & started via {settings.hotkey_fetch_wm} (source={source})")
            elif state["last_cards"]:
                # Already auto-detecting and a Riven card is recognized -> pull WM market price & Top-10 stats!
                handle_fetch_wm(source)
            else:
                # Already auto-detecting but no card yet -> pulse fresh immediate scan with working spinner
                _stop_auto_worker_only()
                state["last_rendered_signature"] = None
                _start_auto_ocr_worker(MODE_RIVEN_UNIFIED, show_waiting_pill=False)
        elif action == "capture_chat_riven":
            handle_manual_f9_capture(MODE_CHAT_RIVEN, source)
        elif action == "capture_relic_rewards":
            ee_log_watcher.notify_manual_capture()
            handle_manual_f9_capture(MODE_RELIC_REWARDS, source)
        else:
            handle_fetch_wm(source)

    def handle_open_calibrator() -> None:
        """Launch fullscreen single-mode visual region calibrator (pausing global hotkeys cleanly)."""
        if state["calibrator"] is not None:
            return
        prev_mode = mode_machine.current_mode
        stop_monitor(reason="Calibration")
        control_panel.hide()
        hotkey_manager.unregister_all()

        from src.region_calibrator import RegionCalibratorOverlay

        cap = _get_capturer()
        if args.monitor == 1:
            cap.sync_monitor_to_target_screen()
        init_cal_mode = prev_mode if prev_mode not in (MODE_PAUSED, MODE_RIVEN_UNIFIED) else MODE_SINGLE_RIVEN
        cal = RegionCalibratorOverlay(
            roi_manager=roi_manager,
            capturer=cap,
            ocr=_get_ocr(),
            initial_mode=init_cal_mode,
            lang=state["active_lang"],
        )

        def _finish_cal(saved: bool) -> None:
            state["calibrator"] = None
            if saved:
                roi_manager.reload()
                _debug_log("ROI profiles saved & hot-reloaded from RegionCalibratorOverlay.")
            hotkey_manager.apply_hotkeys(
                settings.hotkey_toggle_monitor,
                settings.hotkey_fetch_wm,
                settings.hotkey_hide_overlay,
                settings.hotkey_open_panel,
                settings.hotkey_snip_price,
            )
            control_panel.show_and_activate()

        cal.calibration_saved.connect(lambda: _finish_cal(True))
        cal.calibration_cancelled.connect(lambda: _finish_cal(False))
        state["calibrator"] = cal
        if sys.platform == "darwin":
            from src.macos_support import apply_macos_overlay_window_style

            cal.setGeometry(cal._logical_geo)
            cal.show()
            apply_macos_overlay_window_style(int(cal.winId()), click_through=False)
        else:
            cal.showFullScreen()
        cal.raise_()
        cal.activateWindow()

    def handle_fetch_wm(source: str, manual_weapon: str = "") -> None:
        now = time.monotonic()
        if source != "ControlPanel" and now - state["last_wm_ts"] < 0.8:
            return
        state["last_wm_ts"] = now
        _debug_log(f"WM-fetch triggered (source={source}, manual_weapon={manual_weapon!r})")
        ui_lang = state["active_lang"]

        manual_clean = (manual_weapon or "").strip()
        prev_weapon = state["last_weapon_name"]
        if manual_clean:
            canon, w_cls, _, _ = evaluator.resolve_weapon(manual_clean, [])
            weapon_name = canon or manual_clean
            weapon_slug = evaluator.resolve_wm_slug(weapon_name)
            weapon_class = w_cls or "rifle"
            w_meta = evaluator.weapons.get(weapon_name) or {}
            weapon_en = str(w_meta.get("en_name") or "")
            state["last_weapon_name"] = weapon_name
            state["last_weapon_name_en"] = weapon_en
            state["last_weapon_slug"] = weapon_slug
            state["last_weapon_class"] = weapon_class
        else:
            weapon_name = state["last_weapon_name"]
            if not weapon_name:
                msg = I18N.t("wm_need_weapon", ui_lang)
                _debug_log("WM fetch requested before any weapon was recognized.")
                if source == "ControlPanel":
                    control_panel.set_wm_error(msg)
                else:
                    window.show_wm_notice(msg, is_warning=True)
                return
            weapon_slug = state["last_weapon_slug"] or evaluator.resolve_wm_slug(weapon_name)
            weapon_class = state["last_weapon_class"] or "rifle"

        # Extract current card's positive/negative stats for exact-stat WM matching when weapon matches
        pos_stats: List[str] = []
        neg_stat: Optional[str] = None
        rec_pos: List[str] = []
        rec_neg: List[str] = []
        if state["last_cards"] and (not manual_clean or weapon_name == prev_weapon):
            active_card = state["last_cards"][-1]
            pos_stats = [s.stat_name for s in active_card.riven.positive_stats]
            if active_card.riven.negative_stats:
                neg_stat = active_card.riven.negative_stats[0].stat_name
            rec_pos = list(active_card.evaluation.recommended_positives)
            rec_neg = list(active_card.evaluation.recommended_negatives)

        current_wm = state["wm_worker"]
        if QThreadRetainer.is_running(current_wm):
            _debug_log("WM fetch already in progress; ignoring duplicate request.")
            return
        state["wm_worker"] = None

        state["wm_req_id"] += 1
        req_id = state["wm_req_id"]
        weapon_disp = _display_weapon_for_lang(ui_lang) or weapon_name
        control_panel.set_wm_loading(weapon_disp)
        if source not in ("ControlPanel", "ChatRivenAutoWM") and mode_machine.is_auto_ocr() and state["last_cards"]:
            # In single_riven/reroll mode, pressing F9 pins the card + WM popup until exiting the Riven screen
            window.set_f9_page_hold(True)
        if source != "ControlPanel" or window.isVisible():
            window.show_wm_loading(weapon_disp)

        wm_worker = WMFetchWorker(
            req_id=req_id,
            weapon_name=weapon_name,
            weapon_slug=weapon_slug,
            weapon_class=weapon_class,
            tiers_path=evaluator.tiers_path,
            positive_stats=pos_stats,
            negative_stat=neg_stat,
            recommended_positives=rec_pos,
            recommended_negatives=rec_neg,
        )

        def on_wm_ok(rid: int, report_obj: object) -> None:
            if rid != state["wm_req_id"]:
                return
            report: WMMarketReport = report_obj  # type: ignore[arg-type]
            state["last_wm_report"] = report
            cur_lang = state["active_lang"]
            w_disp = _display_weapon_for_lang(cur_lang) or report.weapon_name
            if report.saved_to_local:
                evaluator.reload_recommendations()
                if state["last_cards"] and window.isVisible():
                    refreshed_cards = [
                        EvaluatedRivenCard(
                            label=c.label,
                            riven=c.riven,
                            evaluation=evaluator.evaluate(c.riven, disposition_override=args.disposition),
                            avg_confidence=c.avg_confidence,
                        )
                        for c in state["last_cards"]
                    ]
                    state["last_cards"] = refreshed_cards
                    comp = (
                        compare_riven_evaluations(refreshed_cards[0].evaluation, refreshed_cards[1].evaluation)
                        if len(refreshed_cards) == 2
                        else None
                    )
                    state["last_comparison"] = comp
                    window.update_cards(
                        refreshed_cards,
                        elapsed_ms=state["last_elapsed_ms"],
                        layout_label=state["last_layout_label"],
                        comparison=comp,
                        lang=cur_lang,
                        force_redraw=True,
                    )
            control_panel.set_wm_report(report, weapon_display=w_disp)
            window.cache_wm_top10_from_report(report)
            if source != "ControlPanel" or window.isVisible():
                window.show_wm_report(report, weapon_display=w_disp)

        def on_wm_err(rid: int, err_msg: str) -> None:
            if rid != state["wm_req_id"]:
                return
            control_panel.set_wm_error(err_msg)
            if source != "ControlPanel" or window.isVisible():
                window.show_wm_notice(err_msg, is_warning=True)

        wm_worker.fetched_ok.connect(on_wm_ok)
        wm_worker.fetched_err.connect(on_wm_err)
        state["wm_worker"] = wm_worker
        thread_retainer.track(wm_worker, on_finished=lambda w=wm_worker: _clear_worker_slot("wm_worker", w))
        wm_worker.start()

    def _safe_open_url(url: str) -> bool:
        """Open URL in system browser; if default browser fails, copy URL to clipboard with a friendly notice."""
        ok = False
        try:
            ok = bool(webbrowser.open(url))
        except Exception as exc:
            _debug_log(f"webbrowser.open failed for {url}: {exc}")
            ok = False
        if not ok:
            try:
                cb = app.clipboard()
                if cb is not None:
                    cb.setText(url)
            except Exception:
                pass
            ui_lang = state["active_lang"]
            msg = (
                "未能自动唤起系统默认浏览器，链接已复制到剪贴板，请直接粘贴到浏览器打开。"
                if ui_lang in ("zh_CN", "zh_TW")
                else "Could not launch default browser; the link was copied to your clipboard."
            )
            control_panel.set_wm_error(msg)
            whisper_popup.show_notification(
                I18N.t("app_title", ui_lang),
                msg,
                category="warning",
                duration_ms=6500,
            )
            _sync_esc_timer()
        return ok

    def handle_open_wm_browser(manual_weapon: str = "") -> None:
        ui_lang = state["active_lang"]
        manual_clean = (manual_weapon or "").strip()
        last_rep: Optional[WMMarketReport] = state["last_wm_report"]

        # If we already fetched an exact WM search for this weapon, open its exact URL
        if last_rep is not None and last_rep.search_url:
            if not manual_clean or manual_clean in (last_rep.weapon_name, state["last_weapon_name_en"]):
                _debug_log(f"Opening WM exact search URL in browser: {last_rep.search_url}")
                _safe_open_url(last_rep.search_url)
                return

        if manual_clean:
            canon, _, _, _ = evaluator.resolve_weapon(manual_clean, [])
            w_name = canon or manual_clean
            slug = evaluator.resolve_wm_slug(w_name)
        else:
            w_name = state["last_weapon_name"] or ""
            slug = state["last_weapon_slug"] or evaluator.resolve_wm_slug(w_name)

        if not slug:
            control_panel.set_wm_error(I18N.t("wm_need_weapon", ui_lang))
            return

        pos_stats: List[str] = []
        neg_stat: Optional[str] = None
        if state["last_cards"] and (not manual_clean or w_name == state["last_weapon_name"]):
            active_card = state["last_cards"][-1]
            pos_stats = [s.stat_name for s in active_card.riven.positive_stats[:3]]
            if active_card.riven.negative_stats and active_card.evaluation.matched_rec_neg:
                neg_stat = active_card.riven.negative_stats[0].stat_name

        url = build_wm_search_url(slug, positive_stats=pos_stats, negative_stat=neg_stat)
        _debug_log(f"Opening WM search URL in browser: {url}")
        _safe_open_url(url)

    def handle_open_listing_copy(card: Optional[EvaluatedRivenCard] = None) -> None:
        from src.riven_listing_dialog import RivenListingCopyDialog

        ui_lang = state["active_lang"]
        target_card = card if card is not None else (state["last_cards"][-1] if state["last_cards"] else None)
        if target_card is None:
            msg = (
                "请先识别一张紫卡，再使用「📤 上架复制」助手。"
                if ui_lang in ("zh_CN", "zh_TW")
                else "Please scan a Riven card first before opening Listing Copy Assistant."
            )
            control_panel.set_wm_error(msg)
            window.show_toast(msg, duration_ms=2200)
            if control_panel.isVisible():
                from PyQt6.QtWidgets import QMessageBox

                title = (
                    "📤 上架复制"
                    if ui_lang in ("zh_CN", "zh_TW")
                    else "📤 Listing Copy Assistant"
                )
                QMessageBox.information(control_panel, title, msg)
            return

        old_dlg = state.get("listing_copy_dialog")
        if old_dlg is not None:
            try:
                old_dlg.close()
            except RuntimeError:
                pass
            state["listing_copy_dialog"] = None

        dlg = RivenListingCopyDialog(
            target_card,
            lang=ui_lang,
            theme_colors=resolve_theme_colors(settings.theme_preset, settings.theme_colors),
            font_px=settings.overlay_font_size,
            parent=control_panel,
        )
        dlg.open_url_requested.connect(_safe_open_url)
        dlg.destroyed.connect(
            lambda _obj=None, d=dlg: (
                state.__setitem__("listing_copy_dialog", None)
                if state.get("listing_copy_dialog") is d
                else None
            )
        )
        state["listing_copy_dialog"] = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def handle_update_db(source: str) -> None:
        existing = state["db_worker"]
        if QThreadRetainer.is_running(existing):
            _debug_log("DB update already running; ignoring duplicate request.")
            return
        state["db_worker"] = None
        _debug_log(f"Manual DB update triggered (source={source})")
        ui_lang = state["active_lang"]
        control_panel.set_db_updating(True, I18N.t("panel.db_syncing", ui_lang))
        if state["tray"] is not None:
            state["tray"].set_db_updating(True)

        db_worker = DataSyncWorker()

        def on_sync_done(res: dict) -> None:
            from src.data_updater import HotDataManager
            from src.wishlist_store import clear_prime_sets_catalog_cache

            cur_lang = state["active_lang"]
            status = res.get("status")
            prime_updated = res.get("prime_status") == "updated"
            updated_mods: list[str] = []

            if status == "updated":
                evaluator.reload_data()
                updated_mods.append("riven")
                favorite_stats_dialog.reload_weapons()
                control_panel.refresh_weapon_completer(evaluator.list_weapons_for_picker(include_variants=False))
            if status == "updated" or prime_updated:
                LOCAL_ITEM_DICT.reload()
                clear_prime_sets_catalog_cache()
                control_panel.refresh_my_orders_dictionary()
            if prime_updated:
                updated_mods.append("market")
            if updated_mods:
                HotDataManager.instance().notify_external_reload(updated_mods)

            if status == "updated":
                msg = I18N.t(
                    "panel.db_done_ok",
                    cur_lang,
                    weapons=res.get("weapon_count", len(evaluator.weapons)),
                    attrs=res.get("attribute_count", 0),
                )
                control_panel.set_db_updating(False, msg, is_error=False)
                if source == "SystemTray":
                    whisper_popup.show_notification(
                        I18N.t("app_title", cur_lang),
                        msg,
                        category="info",
                        duration_ms=6000,
                    )
                    _sync_esc_timer()
            else:
                err_txt = str(res.get("error") or status or "unknown")
                msg = I18N.t("panel.db_done_fallback", cur_lang, err=err_txt)
                control_panel.set_db_updating(False, msg, is_error=True)
                if source == "SystemTray":
                    whisper_popup.show_notification(
                        I18N.t("app_title", cur_lang),
                        msg,
                        category="warning",
                        duration_ms=7000,
                    )
                    _sync_esc_timer()

            if state["tray"] is not None:
                state["tray"].set_db_updating(False)

        db_worker.sync_finished.connect(on_sync_done)
        state["db_worker"] = db_worker
        thread_retainer.track(db_worker, on_finished=lambda w=db_worker: _clear_worker_slot("db_worker", w))
        db_worker.start()

    def handle_hide(source: str) -> None:
        if snip_popup.isVisible():
            state["snip_req_id"] += 1
            prev_sw = state.get("snip_worker")
            if prev_sw is not None and hasattr(prev_sw, "cancel"):
                prev_sw.cancel()
            snip_popup.dismiss()
        if whisper_popup.isVisible():
            whisper_popup.dismiss()
        if not state["monitoring"] and not window.has_any_visible_overlay():
            _sync_esc_timer()
            return
        if window.is_drag_unlocked:
            control_panel.set_drag_unlocked_ui(False)
            window.set_drag_unlocked(False)

        cur_mode = mode_machine.current_mode
        if cur_mode == MODE_PAUSED:
            _stop_f9_page_watcher(release_hold=True)
            if window.has_any_visible_overlay():
                window.hide_all_overlays()
            _sync_esc_timer()
            return

        # Shrink into compact standby pill WITHOUT exiting the active work mode!
        # In Unified Riven mode, pressing ESC also disarms auto-detection back to 0% CPU standby until next F9.
        _stop_f9_page_watcher(release_hold=False)
        if cur_mode == MODE_RELIC_REWARDS and state.get("ee_auto_restore_mode"):
            _restore_mode_after_ee_auto(f"HideHotkey:{source}")
            return
        if cur_mode == MODE_RIVEN_UNIFIED and state["riven_detect_active"]:
            _stop_auto_worker_only()
            state["last_rendered_signature"] = None
            window.set_work_mode(MODE_RIVEN_UNIFIED, pending_debounce=False, detect_active=False)
            window.enter_standby_pill()
            _sync_esc_timer()
            return
        if mode_machine.is_manual_f9_capture(cur_mode):
            state["last_rendered_signature"] = None

        already_pill_only = (
            window.is_compact_pill
            and window.isVisible()
            and not window.wm_window.isVisible()
            and not window.synergy_window.isVisible()
            and not window.relic_window.isVisible()
        )
        if not already_pill_only:
            _debug_log(
                f"Hide hotkey pressed ({settings.hotkey_hide_overlay}, source={source}) "
                f"-> shrinking to standby pill (keeping mode={cur_mode})."
            )
            window.enter_standby_pill()
        _sync_esc_timer()

    def handle_drag_unlock_changed(unlocked: bool) -> None:
        _debug_log(f"Overlay drag unlock toggled -> {unlocked} (applies to all 4 independent windows)")
        window.set_drag_unlocked(unlocked, show_preview_if_empty=True)
        if not unlocked and not state["monitoring"] and window.display_mode == "preview":
            window.hide()
        _sync_esc_timer()

    def handle_window_position_changed(win_key: str, rx: float, ry: float) -> None:
        settings.set_window_pos(win_key, rx, ry)
        save_user_settings(settings)
        if win_key == "riven":
            control_panel.set_position_status(settings.overlay_pos_x_ratio, settings.overlay_pos_y_ratio)
        _debug_log(
            f"Saved independent overlay position [{win_key}]: x_ratio={rx:.4f}, y_ratio={ry:.4f}"
        )

    def handle_window_size_changed(win_key: str, rw: float, rh: float) -> None:
        settings.set_window_size(win_key, rw, rh)
        save_user_settings(settings)
        _debug_log(
            f"Saved independent overlay size [{win_key}]: w_ratio={rw:.4f}, h_ratio={rh:.4f}"
        )

    def handle_reset_position() -> None:
        settings.reset_all_positions()
        save_user_settings(settings)
        window.reset_position()
        control_panel.set_position_status(None, None)
        _debug_log("All 4 overlay window positions reset to defaults.")

    def handle_font_size_changed(px: int) -> None:
        settings.overlay_font_size = clamp_overlay_font_size(px)
        _schedule_settings_save()
        font_apply_timer.start()
        _debug_log(f"Global UI font size updated: {settings.overlay_font_size}px")

    def handle_auto_hide_focus_changed(enabled: bool) -> None:
        settings.auto_hide_on_focus_loss = bool(enabled)
        save_user_settings(settings)
        action = focus_watcher.set_enabled(settings.auto_hide_on_focus_loss)
        if action == "restore":
            window.restore_from_focus_loss()
        _debug_log(f"Auto-hide on focus loss updated & saved: {settings.auto_hide_on_focus_loss}")

    def handle_relic_auto_ee_log_changed(enabled: bool) -> None:
        settings.ee_log_relic_auto_enabled = bool(enabled)
        save_user_settings(settings)
        ee_log_watcher.set_enabled(settings.ee_log_relic_auto_enabled)
        window.set_relic_auto_enabled(settings.ee_log_relic_auto_enabled)
        _sync_tray_and_panel()
        _debug_log(
            f"EE.log auto relic recognition updated & saved: {settings.ee_log_relic_auto_enabled} "
            f"(path={ee_log_watcher.log_path}, burst_schedule={_compute_relic_burst_schedule()})"
        )
        if settings.ee_log_relic_auto_enabled and is_warframe_window_present():
            _schedule_ocr_warmup("RelicAutoEnabledWithWarframe")
        _sync_relic_visual_watcher()

    def handle_relic_auto_delay_changed(delay_ms: int) -> None:
        settings.ee_log_capture_delay_ms = normalize_ee_log_delay_ms(delay_ms)
        save_user_settings(settings)
        _debug_log(
            f"EE.log auto capture delay updated & saved: {settings.ee_log_capture_delay_ms}ms "
            f"(burst_schedule={_compute_relic_burst_schedule()})"
        )

    def handle_ee_log_path_changed(custom_path: str) -> None:
        settings.ee_log_custom_path = str(custom_path or "").strip()
        save_user_settings(settings)
        ee_log_watcher.set_log_path(settings.ee_log_custom_path)
        _debug_log(f"EE.log custom path updated & saved: {settings.ee_log_custom_path or '<default>'}")

    def handle_mission_activity_detected(reason: str) -> None:
        if settings.ee_log_relic_auto_enabled or state["monitoring"]:
            _schedule_ocr_warmup(f"EELogMission:{reason[:80]}")
        if settings.ee_log_relic_auto_enabled and state["in_mission"]:
            _sync_relic_visual_watcher(force_if_warframe_active=True)

    def handle_mission_zone_changed(in_mission: bool, reason: str) -> None:
        want = bool(in_mission)
        state["in_mission"] = want
        _debug_log(
            f"EE.log mission zone -> {'IN_MISSION (visual relic guard active)' if want else 'SAFE_ZONE (hibernating visual relic guard)'} ({reason})"
        )
        _sync_relic_visual_watcher(force_if_warframe_active=want)

    def handle_ee_log_relic_closed(reason: str) -> None:
        if not (state["relic_overlay_active"] or window.relic_window.isVisible()):
            return
        _debug_log(f"EE.log relic screen closed ({reason}) -> collapsing relic overlay & releasing round lock.")
        state["relic_overlay_active"] = False
        state["relic_round_wishlist_played"] = False
        _stop_manual_capture_worker()
        _stop_f9_page_watcher(release_hold=False)
        window.release_f9_page_hold(collapse_now=True)
        vw = state.get("relic_visual_watcher")
        if vw is not None:
            vw.reset_gate()
        _restore_mode_after_ee_auto("EELogScreenClosed")

    def handle_visual_relic_detected(
        matches_obj: object,
        anchor_sig: object,
        anchor_ratios: object,
        elapsed_ms: float,
    ) -> None:
        if not settings.ee_log_relic_auto_enabled:
            return
        if state["relic_overlay_active"] or ee_log_watcher.is_silenced:
            return
        if window.is_drag_unlocked or state["calibrator"] is not None or state["snipper"] is not None:
            return
        matches = list(matches_obj)  # type: ignore[arg-type]
        if not matches:
            return

        # Lock out delayed EE.log `Got rewards` flush (which may arrive 10-14s later) so it NEVER double-triggers!
        ee_log_watcher.silence_after_success(25.0)
        focus_watcher.protect_for(3.5)
        if mode_machine.current_mode != MODE_RELIC_REWARDS:
            state["ee_auto_restore_mode"] = mode_machine.current_mode
            set_work_mode(MODE_RELIC_REWARDS, source="EELogAuto")

        state["relic_overlay_active"] = True
        state["relic_round_wishlist_played"] = False
        window.set_f9_page_hold(True)
        window.show_relic_rewards(
            matches,
            elapsed_ms=elapsed_ms,
            anchor_ratios=anchor_ratios,  # type: ignore[arg-type]
        )
        _maybe_play_relic_wishlist_cue(matches)

        if len(matches) >= 4:
            _debug_log(
                f"[RelicTiming] source=visual | finalized immediately ({len(matches)} matches, {elapsed_ms:.0f}ms)"
            )
            _start_f9_page_watcher(MODE_RELIC_REWARDS, anchor_sig)  # type: ignore[arg-type]
            return

        # Caught 1-3 parts mid-fade -> seamlessly upgrade in-place to 3-4 parts without re-playing audio
        _stop_manual_capture_worker()
        state["manual_req_id"] += 1
        req_id = state["manual_req_id"]
        _debug_log(
            f"[RelicTiming] source=visual | initial={len(matches)} matches -> starting short in-place upgrade burst (req={req_id})"
        )
        up_worker = RelicAdaptiveCaptureWorker(
            req_id=req_id,
            capturer=None,
            roi_manager=roi_manager,
            ocr=None,
            prime_prices=PRIME_PRICE_STORE,
            capturer_factory=_get_capturer,
            ocr_factory=_get_ocr,
            fallback_to_raw=not args.no_fallback,
            trigger_hit_ts=time.perf_counter(),
            retry_schedule_sec=(0.45, 0.95, 1.55),
            source_tag="visual",
            initial_best_count=len(matches),
            logger=_debug_log,
        )

        def _on_upgrade_ready(rid: int, up_obj: object, up_ms: float, is_final: bool) -> None:
            if rid != state["manual_req_id"] or mode_machine.current_mode != MODE_RELIC_REWARDS:
                return
            up_matches = list(up_obj)  # type: ignore[arg-type]
            if up_matches and len(up_matches) > len(matches):
                focus_watcher.protect_for(3.0)
                window.set_f9_page_hold(True)
                window.show_relic_rewards(
                    up_matches,
                    elapsed_ms=up_ms,
                    anchor_ratios=up_worker.captured_anchor_ratios or anchor_ratios,  # type: ignore[arg-type]
                )
                _maybe_play_relic_wishlist_cue(up_matches)
            if is_final:
                final_sig = up_worker.captured_anchor_signature if up_worker.captured_anchor_signature is not None else anchor_sig
                _start_f9_page_watcher(MODE_RELIC_REWARDS, final_sig)  # type: ignore[arg-type]

        def _on_upgrade_fail(rid: int, _err: str) -> None:
            if rid != state["manual_req_id"] or mode_machine.current_mode != MODE_RELIC_REWARDS:
                return
            _start_f9_page_watcher(MODE_RELIC_REWARDS, anchor_sig)  # type: ignore[arg-type]

        up_worker.relic_ready.connect(_on_upgrade_ready)
        up_worker.failed.connect(_on_upgrade_fail)
        state["manual_worker"] = up_worker
        thread_retainer.track(up_worker, on_finished=lambda w=up_worker: _clear_worker_slot("manual_worker", w))
        up_worker.start()

    def handle_ee_log_relic_triggered(reason: str, hit_ts: float = 0.0) -> None:
        if not settings.ee_log_relic_auto_enabled:
            return
        if state["relic_overlay_active"] or ee_log_watcher.is_silenced:
            _debug_log(
                f"EE.log auto relic trigger deduplicated/suppressed "
                f"(overlay_active={state['relic_overlay_active']}, silence={ee_log_watcher.silence_remaining_sec:.1f}s)."
            )
            return
        if window.is_drag_unlocked or state["calibrator"] is not None or state["snipper"] is not None:
            _debug_log("EE.log relic trigger skipped (drag mode, calibrator, or snipper active).")
            return
        # Guard against transient fullscreen/borderless focus jitter while relic popup is opening
        focus_watcher.protect_for(3.5)
        # Ensure mode machine is in MODE_RELIC_REWARDS so capture results are never dropped
        # even if the user started Warframe in Standby or Riven mode without pressing F8.
        if mode_machine.current_mode != MODE_RELIC_REWARDS:
            state["ee_auto_restore_mode"] = mode_machine.current_mode
            set_work_mode(MODE_RELIC_REWARDS, source="EELogAuto")

        _stop_manual_capture_worker()
        state["manual_req_id"] += 1
        req_id = state["manual_req_id"]
        state["relic_overlay_active"] = True
        state["relic_round_wishlist_played"] = False
        schedule = _compute_relic_burst_schedule()
        effective_hit_ts = hit_ts if hit_ts > 0.0 else time.perf_counter()
        _debug_log(
            f"[RelicTiming] source=ee_log | firing adaptive burst {schedule} "
            f"(req={req_id}, restore_target={state.get('ee_auto_restore_mode')}): {reason}"
        )

        a_worker = RelicAdaptiveCaptureWorker(
            req_id=req_id,
            capturer=None,
            roi_manager=roi_manager,
            ocr=None,
            prime_prices=PRIME_PRICE_STORE,
            capturer_factory=_get_capturer,
            ocr_factory=_get_ocr,
            fallback_to_raw=not args.no_fallback,
            trigger_hit_ts=effective_hit_ts,
            retry_schedule_sec=schedule,
            source_tag="ee_log",
            logger=_debug_log,
        )

        def on_adaptive_started(rid: int, started_mode: str) -> None:
            if rid != state["manual_req_id"] or mode_machine.current_mode != MODE_RELIC_REWARDS:
                return
            window.show_f9_working(
                started_mode,
                anchor_ratios=a_worker.captured_anchor_ratios,
                is_auto=True,
            )

        def on_adaptive_ready(rid: int, lines_obj: object, elapsed_ms: float, is_final: bool) -> None:
            if rid != state["manual_req_id"] or mode_machine.current_mode != MODE_RELIC_REWARDS:
                return
            matches = list(lines_obj)  # type: ignore[arg-type]
            anchor_ratios = a_worker.captured_anchor_ratios
            if matches:
                focus_watcher.protect_for(3.0)
                window.set_f9_page_hold(True)
                window.show_relic_rewards(
                    matches,
                    elapsed_ms=elapsed_ms,
                    anchor_ratios=anchor_ratios,
                )
                _maybe_play_relic_wishlist_cue(matches)
                if is_final:
                    ee_log_watcher.silence_after_success(20.0)
                    _debug_log(
                        f"[RelicTiming] source=ee_log | finalized ({len(matches)} matches, "
                        f"attempts={a_worker.attempt_count}, {elapsed_ms:.0f}ms)"
                    )
                    _start_f9_page_watcher(MODE_RELIC_REWARDS, a_worker.captured_anchor_signature)
            elif is_final:
                # Zero matches across the entire adaptive burst: NEVER lock out future triggers!
                state["relic_overlay_active"] = False
                state["relic_round_wishlist_played"] = False
                ee_log_watcher.clear_trigger_cooldown()
                _stop_f9_page_watcher(release_hold=True)
                _debug_log(
                    f"[RelicTiming] source=ee_log | 0 matches after {a_worker.attempt_count} attempts "
                    "-> cleared cooldown & restoring previous mode."
                )
                if _restore_mode_after_ee_auto("ZeroMatchesAfterBurst"):
                    return
                window.show_relic_rewards(
                    matches,
                    elapsed_ms=elapsed_ms,
                    anchor_ratios=anchor_ratios,
                )

        def on_adaptive_fail(rid: int, err: str) -> None:
            if rid != state["manual_req_id"] or mode_machine.current_mode != MODE_RELIC_REWARDS:
                return
            state["relic_overlay_active"] = False
            state["relic_round_wishlist_played"] = False
            ee_log_watcher.clear_trigger_cooldown()
            _stop_f9_page_watcher(release_hold=True)
            window.relic_window.clear_relic()
            if _restore_mode_after_ee_auto("CaptureFailed"):
                _debug_log(f"EE.log auto relic capture failed ({err}) -> cleared cooldown & restored previous mode.")
                return
            window.show_error(err)

        a_worker.ocr_started.connect(on_adaptive_started)
        a_worker.relic_ready.connect(on_adaptive_ready)
        a_worker.failed.connect(on_adaptive_fail)
        state["manual_worker"] = a_worker
        thread_retainer.track(a_worker, on_finished=lambda w=a_worker: _clear_worker_slot("manual_worker", w))
        a_worker.start()

    def handle_whisper_popup_changed(enabled: bool) -> None:
        settings.whisper_popup_enabled = bool(enabled)
        save_user_settings(settings)
        ee_log_watcher.set_whisper_enabled(settings.whisper_popup_enabled)
        _debug_log(f"EE.log whisper popup notification updated & saved: {settings.whisper_popup_enabled}")

    def handle_squad_popup_changed(enabled: bool) -> None:
        settings.squad_popup_enabled = bool(enabled)
        save_user_settings(settings)
        ee_log_watcher.set_squad_enabled(settings.squad_popup_enabled)
        _debug_log(f"EE.log squad/dojo notification updated & saved: {settings.squad_popup_enabled}")

    def handle_arbitration_fav_popup_changed(enabled: bool) -> None:
        settings.arbitration_fav_popup_enabled = bool(enabled)
        save_user_settings(settings)
        _debug_log(f"Favorite Arbitration popup alert updated & saved: {settings.arbitration_fav_popup_enabled}")

    def handle_arbitration_favorite_nodes_changed(nodes: list) -> None:
        settings.arbitration_favorite_nodes = [str(x).strip() for x in (nodes or []) if str(x).strip()]
        _schedule_settings_save()
        _debug_log(f"Favorite Arbitration nodes queued: {len(settings.arbitration_favorite_nodes)}")

    def _open_panel_to_tab(
        tab_key: str,
        *,
        subview_key: str = "",
        expand_section_key: str = "",
    ) -> None:
        open_control_panel()
        control_panel.select_main_tab(tab_key)
        if tab_key == "worldstate" and subview_key:
            ws_tab = getattr(control_panel, "_worldstate_tab", None) or control_panel._tab_instances.get("worldstate")
            if ws_tab is not None:
                if hasattr(ws_tab, "set_subview"):
                    ws_tab.set_subview(subview_key)
                if expand_section_key and hasattr(ws_tab, "is_section_collapsed") and hasattr(ws_tab, "toggle_section"):
                    if ws_tab.is_section_collapsed(expand_section_key):
                        ws_tab.toggle_section(expand_section_key)

    def handle_arbitration_fav_alert_triggered(title: str, detail: str, badge_text: str) -> None:
        if not settings.arbitration_fav_popup_enabled:
            return
        ui_lang = state["active_lang"]
        view_lbl = "查看详情" if ui_lang in ("zh_CN", "zh_TW") else "View Details"
        whisper_popup.show_arbitration_alert(
            title,
            detail,
            badge_text=badge_text,
            duration_ms=9000,
            actions=[(view_lbl, lambda: _open_panel_to_tab("arbitration"))],
        )
        try:
            from src.webhook_notifier import get_webhook_notifier

            get_webhook_notifier().send_if_enabled(
                settings,
                title,
                detail,
                category="arbitration",
                dedup_key=f"arbitration:{title}:{detail}",
            )
        except Exception:
            pass
        _sync_esc_timer()
        _debug_log(f"Favorite Arbitration popup alert shown: {title} | {detail}")

    def handle_market_target_alert_triggered(title: str, detail: str, badge_text: str) -> None:
        ui_lang = state["active_lang"]
        view_lbl = "查看详情" if ui_lang in ("zh_CN", "zh_TW") else "View Details"
        whisper_popup.show_notification(
            title,
            detail,
            category="market_alert",
            badge_text=badge_text,
            duration_ms=9000,
            actions=[(view_lbl, lambda: _open_panel_to_tab("market_price"))],
        )
        try:
            from src.webhook_notifier import get_webhook_notifier

            get_webhook_notifier().send_if_enabled(
                settings,
                title,
                detail,
                category="market_alert",
                dedup_key=f"market_alert:{title}:{detail}",
            )
        except Exception:
            pass
        AUDIO_CUE.play_rare_drop_cue()
        _sync_esc_timer()
        _debug_log(f"Market watchlist target price alert shown: {title} | {detail}")

    def handle_webhook_settings_changed(vals: dict) -> None:
        from src.webhook_notifier import mask_webhook_url, normalize_webhook_provider

        settings.webhook_enabled = bool(vals.get("webhook_enabled", settings.webhook_enabled))
        settings.webhook_provider = normalize_webhook_provider(
            vals.get("webhook_provider", settings.webhook_provider)
        )
        settings.webhook_url = str(vals.get("webhook_url", settings.webhook_url) or "").strip()
        settings.webhook_notify_worldstate = bool(
            vals.get("webhook_notify_worldstate", settings.webhook_notify_worldstate)
        )
        settings.webhook_notify_arbitration = bool(
            vals.get("webhook_notify_arbitration", settings.webhook_notify_arbitration)
        )
        settings.webhook_notify_wishlist = bool(
            vals.get("webhook_notify_wishlist", settings.webhook_notify_wishlist)
        )
        settings.webhook_notify_market = bool(
            vals.get("webhook_notify_market", settings.webhook_notify_market)
        )
        settings.webhook_notify_whisper = bool(
            vals.get("webhook_notify_whisper", settings.webhook_notify_whisper)
        )
        save_user_settings(settings)
        _debug_log(
            f"Webhook settings saved: enabled={settings.webhook_enabled}, "
            f"provider={settings.webhook_provider}, target={mask_webhook_url(settings.webhook_url)}"
        )

    def handle_wm_ign_changed(ign: str) -> None:
        cleaned = str(ign or "").strip()
        settings.wm_ign = cleaned
        save_user_settings(settings)
        ee_log_watcher.set_local_ign(cleaned)
        _debug_log(f"WM IGN updated & saved: {cleaned!r}")

    def handle_ign_detected(ign: str) -> None:
        cleaned = str(ign or "").strip()
        if not cleaned:
            return
        _debug_log(f"EE.log auto-discovered player IGN: {cleaned!r}")
        if not settings.wm_ign:
            settings.wm_ign = cleaned
            save_user_settings(settings)
            control_panel.set_wm_ign(cleaned)
        ee_log_watcher.set_local_ign(settings.wm_ign or cleaned)

    def handle_game_restarted(reason: str) -> None:
        state["ee_auto_restore_mode"] = None
        state["ee_auto_retry_token"] += 1
        state["relic_overlay_active"] = False
        state["relic_round_wishlist_played"] = False
        state["in_mission"] = False
        state["last_rendered_signature"] = None
        if state["game_loading"]:
            handle_loading_state_changed(False, "GameRestartReset")
        _sync_relic_visual_watcher()
        _debug_log(f"EE.log detected Warframe restart -> session locks & state reset ({reason})")

    def handle_loading_state_changed(is_loading: bool, reason: str) -> None:
        want = bool(is_loading)
        if want == state["game_loading"]:
            return
        state["game_loading"] = want
        worker_obj = state.get("worker")
        if worker_obj is not None and hasattr(worker_obj, "set_hibernated"):
            worker_obj.set_hibernated(want)
        f9_obj = state.get("f9_watcher")
        if f9_obj is not None and hasattr(f9_obj, "set_hibernated"):
            f9_obj.set_hibernated(want)
        _debug_log(
            f"EE.log loading state -> {'HIBERNATING background polling' if want else 'RESUMED'} ({reason})"
        )

    def handle_whisper_received(player_name: str, message_text: str, raw_line: str) -> None:
        if not settings.whisper_popup_enabled:
            return
        _debug_log(
            f"Incoming Warframe whisper detected: player={player_name!r} | msg={message_text[:120]!r}"
        )
        parsed_trade = parse_trade_whisper(message_text, dictionary=LOCAL_ITEM_DICT) if message_text else None
        slang_notes = (
            parsed_trade.slang_notes
            if parsed_trade is not None
            else (translate_trade_slang(message_text) if message_text else [])
        )
        whisper_popup.show_whisper(
            player_name,
            raw_message=message_text,
            parsed_trade=parsed_trade,
            slang_notes=slang_notes,
        )
        AUDIO_CUE.play_whisper_cue()
        try:
            from src.webhook_notifier import get_webhook_notifier

            _is_zh = state["active_lang"] in ("zh_CN", "zh_TW")
            _pname = str(player_name or "").strip() or "Tenno"
            _w_title = (
                f"Warframe 私聊 · {_pname}"
                if _is_zh
                else f"Warframe Whisper · {_pname}"
            )
            _w_body = (
                f"{_pname} 发来私聊，请回到游戏查看"
                if _is_zh
                else f"{_pname} sent you a whisper. Check in-game."
            )
            get_webhook_notifier().send_if_enabled(
                settings,
                _w_title,
                _w_body,
                category="whisper",
                dedup_key=f"whisper:{_pname.lower()}",
                cooldown_s=45.0,
            )
        except Exception as _w_exc:
            _debug_log(f"Webhook whisper push error: {type(_w_exc).__name__}")
        _sync_esc_timer()

    def handle_squad_event_received(kind: str, player_name: str, raw_line: str) -> None:
        if not settings.squad_popup_enabled:
            return
        _debug_log(f"EE.log squad/dojo event: kind={kind} | player={player_name!r} | line={raw_line}")
        whisper_popup.show_squad_event(kind, player_name)
        _sync_esc_timer()

    def handle_whisper_test() -> None:
        sample_name = "TennoTrader"
        whisper_popup.show_whisper(sample_name)
        AUDIO_CUE.play_whisper_cue()
        _sync_esc_timer()
        _debug_log("Whisper popup test preview triggered from Control Panel.")

    def handle_snip_price_hotkey(source: str) -> None:
        """Freeze screen and let user drag a rectangle to query Platinum & Ducat prices."""
        if state["snipper"] is not None or state["calibrator"] is not None:
            return
        _debug_log(f"Manual snip-price hotkey triggered ({settings.hotkey_snip_price}, source={source})")
        if snip_popup.isVisible():
            state["snip_req_id"] += 1
            prev_sw = state.get("snip_worker")
            if prev_sw is not None and hasattr(prev_sw, "cancel"):
                prev_sw.cancel()
            snip_popup.dismiss()
            app.processEvents()
        use_virtual_snip = len(QApplication.screens()) > 1
        try:
            full_bgr, _meta = _get_capturer().capture_screen(
                preset="full",
                monitor_index=0 if use_virtual_snip else None,
            )
        except Exception as exc:
            _debug_log(f"Snip fullscreen capture failed: {exc!r}")
            snip_popup.show_error(str(exc))
            _sync_esc_timer()
            return

        try:
            snip_mon_info = _get_capturer().get_monitor_info(0 if use_virtual_snip else None)
            if use_virtual_snip and isinstance(snip_mon_info, dict):
                snip_mon_info = {**snip_mon_info, "is_virtual": True}
        except Exception:
            snip_mon_info = {"is_virtual": True} if use_virtual_snip else None
        from src.region_calibrator import ScreenSnipOverlay

        snipper = ScreenSnipOverlay(full_bgr, lang=state["active_lang"], monitor_info=snip_mon_info)

        def _on_snip_captured(crop_bgr: object, global_rect: object) -> None:
            state["snipper"] = None
            state["snip_req_id"] += 1
            rid = state["snip_req_id"]
            prev_sw = state.get("snip_worker")
            if prev_sw is not None and hasattr(prev_sw, "cancel"):
                prev_sw.cancel()
            snip_popup.show_loading(global_rect)  # type: ignore[arg-type]
            _sync_esc_timer()

            from src.trade_helper import LOCAL_ITEM_DICT, WM_MARKET_CACHE

            s_worker = SnipPriceWorker(
                req_id=rid,
                crop_bgr=crop_bgr,  # type: ignore[arg-type]
                logical_rect=global_rect,
                ocr=_get_ocr(),
                prime_prices=PRIME_PRICE_STORE,
                fallback_to_raw=not args.no_fallback,
                item_dict=LOCAL_ITEM_DICT,
                wm_cache=WM_MARKET_CACHE,
                fetch_live_wm=True,
            )

            def _on_snip_ready(res_rid: int, matches_obj: object, rect_obj: object, elapsed_ms: float) -> None:
                if res_rid != state["snip_req_id"]:
                    return
                matches = list(matches_obj)  # type: ignore[arg-type]
                _debug_log(f"Snip price OCR finished ({len(matches)} matches, {elapsed_ms:.0f}ms)")
                snip_popup.show_results(matches, anchor_rect=rect_obj, elapsed_ms=elapsed_ms)  # type: ignore[arg-type]
                _sync_esc_timer()

            def _on_snip_live_updated(res_rid: int, matches_obj: object, rect_obj: object, elapsed_ms: float) -> None:
                if res_rid != state["snip_req_id"] or not snip_popup.isVisible():
                    return
                matches = list(matches_obj)  # type: ignore[arg-type]
                snip_popup.show_results(matches, anchor_rect=rect_obj, elapsed_ms=elapsed_ms)  # type: ignore[arg-type]

            def _on_snip_failed(res_rid: int, err: str) -> None:
                if res_rid != state["snip_req_id"]:
                    return
                _debug_log(f"Snip price OCR failed: {err}")
                snip_popup.show_error(err, anchor_rect=global_rect)  # type: ignore[arg-type]
                _sync_esc_timer()

            s_worker.snip_ready.connect(_on_snip_ready)
            s_worker.live_prices_updated.connect(_on_snip_live_updated)
            s_worker.failed.connect(_on_snip_failed)
            state["snip_worker"] = s_worker
            thread_retainer.track(s_worker, on_finished=lambda w=s_worker: _clear_worker_slot("snip_worker", w))
            s_worker.start()

        def _on_snip_cancelled() -> None:
            state["snipper"] = None
            _debug_log("Manual snip-price cancelled by user.")

        snipper.region_captured.connect(_on_snip_captured)
        snipper.snip_cancelled.connect(_on_snip_cancelled)
        state["snipper"] = snipper
        if sys.platform == "darwin":
            from src.macos_support import apply_macos_overlay_window_style

            snipper.setGeometry(snipper._logical_geo)
            snipper.show()
            apply_macos_overlay_window_style(int(snipper.winId()), click_through=False)
        else:
            snipper.showFullScreen()
        snipper.raise_()
        snipper.activateWindow()

    def handle_audio_cue_changed(enabled: bool) -> None:
        settings.audio_cue_enabled = bool(enabled)
        save_user_settings(settings)
        AUDIO_CUE.set_enabled(settings.audio_cue_enabled)
        _debug_log(f"Audio cues updated & saved: {settings.audio_cue_enabled}")

    def handle_audio_test() -> None:
        AUDIO_CUE.play_preview()

    def handle_custom_rare_sound_changed(path: str) -> None:
        ok, info = AUDIO_CUE.set_custom_rare_sound(path)
        if not ok:
            control_panel.set_custom_sound_display(settings.custom_rare_sound_path, error=info)
            _debug_log(f"Custom rare sound rejected ({path!r}): {info}")
            return
        settings.custom_rare_sound_path = AUDIO_CUE.custom_rare_sound_path
        save_user_settings(settings)
        control_panel.set_custom_sound_display(settings.custom_rare_sound_path)
        AUDIO_CUE.play_preview()
        _debug_log(
            f"Custom rare sound updated & saved: {settings.custom_rare_sound_path or '<default rare_drop.wav>'}"
        )

    def handle_rare_sound_volume_changed(volume: int) -> None:
        clamped = AUDIO_CUE.set_rare_sound_volume(volume)
        settings.rare_sound_volume = clamped
        save_user_settings(settings)
        _debug_log(f"Rare sound volume updated & saved: {clamped}%")

    def handle_whisper_sound_changed(enabled: bool) -> None:
        settings.whisper_sound_enabled = bool(enabled)
        save_user_settings(settings)
        AUDIO_CUE.set_whisper_sound_enabled(settings.whisper_sound_enabled)
        _debug_log(f"Whisper sound cue updated & saved: {settings.whisper_sound_enabled}")

    def handle_whisper_audio_test() -> None:
        AUDIO_CUE.play_whisper_preview()

    def handle_custom_whisper_sound_changed(path: str) -> None:
        ok, info = AUDIO_CUE.set_custom_whisper_sound(path)
        if not ok:
            control_panel.set_custom_whisper_sound_display(settings.custom_whisper_sound_path, error=info)
            _debug_log(f"Custom whisper sound rejected ({path!r}): {info}")
            return
        settings.custom_whisper_sound_path = AUDIO_CUE.custom_whisper_sound_path
        save_user_settings(settings)
        control_panel.set_custom_whisper_sound_display(settings.custom_whisper_sound_path)
        AUDIO_CUE.play_whisper_preview()
        _debug_log(
            f"Custom whisper sound updated & saved: {settings.custom_whisper_sound_path or '<default double-beep>'}"
        )

    def handle_whisper_sound_volume_changed(volume: int) -> None:
        clamped = AUDIO_CUE.set_whisper_sound_volume(volume)
        settings.whisper_sound_volume = clamped
        save_user_settings(settings)
        _debug_log(f"Whisper sound volume updated & saved: {clamped}%")

    def handle_toggle_hotkey_lock(source: str) -> None:
        locked = hotkey_manager.toggle_hotkeys_locked()
        window.set_hotkeys_locked(locked)
        _sync_tray_and_panel()
        _debug_log(f"Anti-mispress hotkeys lock -> {locked} (source={source})")

    def handle_export_card(source: str) -> None:
        ui_lang = state["active_lang"]
        if not state["last_cards"]:
            msg = I18N.t("panel.export_need_card", ui_lang)
            control_panel.set_export_feedback(msg, is_error=True)
            window.show_toast(msg, duration_ms=2200)
            return
        target_card = state["last_cards"][-1]
        res = export_riven_showcase(
            target_card,
            wm_report=state["last_wm_report"],
            lang=ui_lang,
            copy_to_clipboard=True,
        )
        if res.ok and res.path is not None:
            msg = I18N.t("panel.export_done_ok", ui_lang, path=str(res.path.name))
            control_panel.set_export_feedback(msg, is_error=False)
            whisper_popup.show_notification(
                I18N.t("app_title", ui_lang),
                msg,
                category="info",
                duration_ms=6000,
            )
            _sync_esc_timer()
            _debug_log(f"Exported Riven showcase PNG ({res.width}x{res.height}) -> {res.path} [clipboard={res.copied_to_clipboard}, source={source}]")
        else:
            err_msg = (
                f"导出失败：{res.error}"
                if ui_lang in ("zh_CN", "zh_TW")
                else f"Export failed: {res.error}"
            )
            control_panel.set_export_feedback(err_msg, is_error=True)
            _debug_log(f"Export Riven showcase failed: {res.error}")

    def handle_panel_geometry_changed(x: int, y: int, w: int, h: int) -> None:
        settings.panel_geometry = [int(x), int(y), int(w), int(h)]
        _schedule_settings_save()
        _debug_log(f"Control panel geometry queued: pos=({x},{y}), size={w}x{h}")

    def handle_worldstate_prefs_changed(mirror_url: str, fissure_filters: dict) -> None:
        settings.worldstate_mirror_url = str(mirror_url or "").strip()
        settings.worldstate_fissure_filters = dict(fissure_filters or {})
        _schedule_settings_save()
        _debug_log(f"Worldstate prefs queued: mirror={'set' if mirror_url else 'none'}, filters={fissure_filters}")

    def handle_worldstate_state_changed(collapsed_sections: list, alerts_prefs: dict) -> None:
        settings.worldstate_collapsed_sections = [
            str(x).strip() for x in (collapsed_sections or []) if str(x).strip()
        ]
        if isinstance(alerts_prefs, dict):
            settings.worldstate_alerts = {str(k): bool(v) for k, v in alerts_prefs.items()}
        _schedule_settings_save()
        _debug_log(
            f"Worldstate UI state queued: collapsed={len(settings.worldstate_collapsed_sections)}, "
            f"alerts_enabled={settings.worldstate_alerts.get('enabled', False)}"
        )

    def handle_main_tab_order_changed(order: list) -> None:
        settings.main_tab_order = [str(x).strip() for x in (order or []) if str(x).strip()]
        _schedule_settings_save()
        _debug_log(f"Main tab order queued: {settings.main_tab_order}")

    def handle_worldstate_subview_order_changed(order: list) -> None:
        settings.worldstate_subview_order = [str(x).strip() for x in (order or []) if str(x).strip()]
        _schedule_settings_save()
        _debug_log(f"Worldstate sub-tab order queued: {settings.worldstate_subview_order}")

    def handle_worldstate_invasions_section_order_changed(order: list) -> None:
        settings.worldstate_invasions_section_order = [str(x).strip() for x in (order or []) if str(x).strip()]
        _schedule_settings_save()
        _debug_log(f"Worldstate invasions section order queued: {settings.worldstate_invasions_section_order}")

    def handle_worldstate_nightwave_section_order_changed(order: list) -> None:
        settings.worldstate_nightwave_section_order = [str(x).strip() for x in (order or []) if str(x).strip()]
        _schedule_settings_save()
        _debug_log(f"Worldstate nightwave section order queued: {settings.worldstate_nightwave_section_order}")

    def handle_worldstate_bounty_syndicate_order_changed(order: list) -> None:
        settings.worldstate_bounty_syndicate_order = [str(x).strip() for x in (order or []) if str(x).strip()]
        _schedule_settings_save()
        _debug_log(f"Worldstate bounty syndicate order queued: {settings.worldstate_bounty_syndicate_order}")

    def handle_worldstate_fissure_node_prefs_changed(favorites: list, disliked: list) -> None:
        settings.fissure_favorite_nodes = [str(x).strip() for x in (favorites or []) if str(x).strip()]
        settings.fissure_disliked_nodes = [str(x).strip() for x in (disliked or []) if str(x).strip()]
        _schedule_settings_save()
        _debug_log(
            f"Worldstate fissure node prefs queued: fav={len(settings.fissure_favorite_nodes)}, "
            f"disliked={len(settings.fissure_disliked_nodes)}"
        )

    def handle_worldstate_sp_incursion_types_changed(allowed_types: object) -> None:
        if allowed_types is None:
            settings.sp_incursion_mission_types = None
        else:
            settings.sp_incursion_mission_types = [
                str(x).strip() for x in (allowed_types or []) if str(x).strip()
            ]
        _schedule_settings_save()
        _debug_log(f"Worldstate SP incursion mission types queued: {settings.sp_incursion_mission_types}")

    def handle_worldstate_baro_owned_prefs_changed(owned_items: list, hide_owned: bool) -> None:
        settings.baro_owned_items = [str(x).strip() for x in (owned_items or []) if str(x).strip()]
        settings.baro_hide_owned = bool(hide_owned)
        _schedule_settings_save()
        _debug_log(
            f"Worldstate Baro owned prefs queued: count={len(settings.baro_owned_items)}, "
            f"hide_owned={settings.baro_hide_owned}"
        )

    def handle_worldstate_tray_alert(title: str, body: str) -> None:
        from src.worldstate_tab import infer_worldstate_alert_target

        ui_lang = state["active_lang"]
        view_lbl = "查看详情" if ui_lang in ("zh_CN", "zh_TW") else "View Details"
        target_tab, target_subview, target_section = infer_worldstate_alert_target(title, body)
        cat = "wishlist" if target_tab == "wishlist" else "worldstate"
        whisper_popup.show_notification(
            title,
            body,
            category=cat,
            duration_ms=8000,
            actions=[
                (
                    view_lbl,
                    lambda t=target_tab, sv=target_subview, sec=target_section: _open_panel_to_tab(
                        t, subview_key=sv, expand_section_key=sec
                    ),
                )
            ],
        )
        try:
            from src.webhook_notifier import get_webhook_notifier

            get_webhook_notifier().send_if_enabled(
                settings,
                title,
                body,
                category=cat,
                dedup_key=f"{cat}:{title}:{body}",
            )
        except Exception:
            pass
        _sync_esc_timer()
        _debug_log(f"Worldstate popup alert dispatched [{cat}]: {title} | {body}")

    def handle_theme_changed(preset: str, colors: dict) -> None:
        settings.theme_preset = str(preset or "orokin_void")
        settings.theme_colors = dict(colors)
        _schedule_settings_save()
        theme_apply_timer.start()
        _debug_log(f"Overlay & panel color theme updated: preset={settings.theme_preset}")

    def handle_panel_closed() -> None:
        if window.is_drag_unlocked:
            window.set_drag_unlocked(False)
        if not state["monitoring"] and window.display_mode == "preview":
            window.hide()
        _sync_esc_timer()

    def _pause_mode_on_leaving_game(reason: str) -> None:
        if mode_machine.current_mode != MODE_PAUSED or state["monitoring"]:
            stop_monitor(reason=reason)

    def open_control_panel() -> None:
        _pause_mode_on_leaving_game("ControlPanelOpened")
        control_panel.set_monitoring_state(state["monitoring"])
        control_panel.show_and_activate()

    def open_user_manual() -> None:
        _pause_mode_on_leaving_game("UserManualOpened")
        user_manual_dialog.refresh_hotkeys(
            settings.hotkey_toggle_monitor,
            settings.hotkey_fetch_wm,
            settings.hotkey_hide_overlay,
            settings.hotkey_open_panel,
            settings.hotkey_snip_price,
        )
        control_panel.refresh_manual_hotkeys(
            settings.hotkey_toggle_monitor,
            settings.hotkey_fetch_wm,
            settings.hotkey_hide_overlay,
            settings.hotkey_open_panel,
            settings.hotkey_snip_price,
        )
        user_manual_dialog.show_and_activate()

    def open_favorite_stats_dialog() -> None:
        _pause_mode_on_leaving_game("FavoriteStatsOpened")
        favorite_stats_dialog.show_and_activate(preselect_weapon=state["last_weapon_name"])

    def handle_open_build_optimizer(source: str) -> None:
        """Open the local Riven-aware optimizer (or Practice Mode if no Riven has been scanned yet)."""
        if build_optimizer_dialog is None:
            return
        _pause_mode_on_leaving_game(f"BuildOptimizerOpened:{source}")
        if not state["last_cards"]:
            build_optimizer_dialog.show_practice_mode()
            _debug_log(f"Opened local build optimizer in Practice Mode (source={source}, no scanned card yet)")
            return
        target_card = state["last_cards"][-1]
        build_optimizer_dialog.show_for_card(target_card.evaluation, target_card.riven)
        _debug_log(f"Opened local Riven build optimizer (source={source}, weapon={target_card.evaluation.weapon_name})")

    def handle_open_weapon_build(name_en: str, name_zh: str) -> None:
        """Jump from Codex Weapon card directly to Build Optimizer for that weapon."""
        if build_optimizer_dialog is None:
            return
        _pause_mode_on_leaving_game("BuildOptimizerOpened:CodexWeapon")
        build_optimizer_dialog.show_practice_mode_for_weapon(name_en, name_zh)
        _debug_log(f"Opened build optimizer from Codex weapon: {name_zh or name_en} ({name_en})")

    def _open_dedicated_player_build_dialog(kind: str, name_en: str, name_zh: str) -> None:
        """Open a dedicated Warframe or Companion fixed-build dialog (separate from Weapon Build Optimizer)."""
        from src.player_builds_dialog import PlayerBuildsDialog

        _pause_mode_on_leaving_game(f"PlayerBuildOpened:{kind}")
        dlg = player_build_dialogs.get(kind)
        if dlg is None:
            dlg = PlayerBuildsDialog(
                kind=kind,
                lang=state["active_lang"],
                theme_colors=settings.theme_colors,
                font_px=getattr(settings, "overlay_font_size", 13),
            )
            player_build_dialogs[kind] = dlg
        else:
            dlg.apply_theme(settings.theme_colors, font_px=getattr(settings, "overlay_font_size", 13))
            dlg.retranslate_ui(state["active_lang"])
        dlg.show_for_entity(name_en, name_zh)
        _debug_log(f"Opened dedicated {kind} fixed-build dialog: {name_zh or name_en} ({name_en})")

    def handle_open_warframe_build(name_en: str, name_zh: str) -> None:
        _open_dedicated_player_build_dialog("warframe", name_en, name_zh)

    def handle_open_companion_build(name_en: str, name_zh: str) -> None:
        _open_dedicated_player_build_dialog("companion", name_en, name_zh)

    def handle_send_optimized_to_wfsim(ev_obj: object, riven_obj: object, opt_res: object) -> None:
        _pause_mode_on_leaving_game("WFSimOpened")
        ui_lang = state["active_lang"]
        res = build_wfsim_url(
            ev_obj,  # type: ignore[arg-type]
            riven_obj,  # type: ignore[arg-type]
            custom_mods=getattr(opt_res, "mod_ids", None),
            custom_arcanes=getattr(opt_res, "arcane_ids", None),
            custom_exilus=getattr(opt_res, "exilus_mod_id", None),
            custom_build_label=(
                "本地优化配装" if ui_lang in ("zh_CN", "zh_TW") else "Local Optimized Build"
            ),
            valence_element=getattr(opt_res, "valence_element", None),
            valence_bonus=getattr(opt_res, "valence_bonus", None),
            use_riven=bool(getattr(opt_res, "use_riven", True)),
            evolutions=(
                build_optimizer_dialog.get_active_incarnon_evo_ids()
                if build_optimizer_dialog is not None
                else None
            ),
        )
        if not res.ok:
            if build_optimizer_dialog is not None:
                build_optimizer_dialog.set_wfsim_feedback(f"⚠ {res.error}", is_error=True)
            control_panel.set_wfsim_feedback(f"⚠ {res.error}", is_error=True)
            window.show_toast(res.error, duration_ms=2400)
            return
        _safe_open_url(res.url)
        w_disp = _display_weapon_for_lang(ui_lang) or res.weapon_id
        msg = I18N.t(
            "panel.wfsim_opened_ok",
            ui_lang,
            weapon=w_disp,
            build=res.build_label,
            count=len(res.included_stats),
        )
        if build_optimizer_dialog is not None:
            build_optimizer_dialog.set_wfsim_feedback(msg, is_error=False)
        control_panel.set_wfsim_feedback(msg, is_error=False)
        window.show_toast(msg, duration_ms=2800)
        _debug_log(
            f"Opened WFSim with locally optimized build (weapon={res.weapon_id}, "
            f"mods={getattr(opt_res, 'mod_ids', [])}, arcane={getattr(opt_res, 'arcane_ids', [])})"
        )

    def handle_send_riven_only_to_wfsim(ev_obj: object, riven_obj: object) -> None:
        """Build a Riven-only WFSim v2 share link from inside the Build Optimizer dialog."""
        _pause_mode_on_leaving_game("WFSimOpened:OptimizerRivenOnly")
        ui_lang = state["active_lang"]
        res = build_wfsim_url(ev_obj, riven_obj, include_baseline_build=False)  # type: ignore[arg-type]
        if not res.ok:
            if build_optimizer_dialog is not None:
                build_optimizer_dialog.set_wfsim_feedback(f"⚠ {res.error}", is_error=True)
            control_panel.set_wfsim_feedback(f"⚠ {res.error}", is_error=True)
            window.show_toast(res.error, duration_ms=2400)
            _debug_log(f"WFSim Riven-only link build failed: {res.error}")
            return
        _safe_open_url(res.url)
        w_disp = _display_weapon_for_lang(ui_lang) or res.weapon_id
        msg = I18N.t(
            "panel.wfsim_opened_ok",
            ui_lang,
            weapon=w_disp,
            build=res.build_label,
            count=len(res.included_stats),
        )
        if build_optimizer_dialog is not None:
            build_optimizer_dialog.set_wfsim_feedback(msg, is_error=False)
        control_panel.set_wfsim_feedback(msg, is_error=False)
        window.show_toast(msg, duration_ms=2800)
        _debug_log(
            f"Opened WFSim Riven-only deep-link (weapon={res.weapon_id}, "
            f"stats={len(res.included_stats)}, url_len={len(res.url)})"
        )

    def handle_favorites_saved(favs_dict: dict) -> None:
        settings.favorite_weapon_stats = dict(favs_dict)
        evaluator.set_user_favorite_stats(settings.favorite_weapon_stats)
        save_user_settings(settings)
        control_panel.refresh_favorite_stats_count(len(settings.favorite_weapon_stats))
        # Live re-evaluate any currently displayed Riven card(s) so highlights update instantly
        if state["last_cards"]:
            re_cards: List[EvaluatedRivenCard] = []
            for old_c in state["last_cards"]:
                new_ev = evaluator.evaluate(old_c.riven, disposition_override=args.disposition)
                re_cards.append(
                    EvaluatedRivenCard(
                        label=old_c.label,
                        riven=old_c.riven,
                        evaluation=new_ev,
                        avg_confidence=old_c.avg_confidence,
                    )
                )
            new_comp = (
                compare_riven_evaluations(re_cards[0].evaluation, re_cards[1].evaluation)
                if len(re_cards) == 2
                else None
            )
            state["last_cards"] = re_cards
            state["last_comparison"] = new_comp
            if window.isVisible() and window.display_mode == "cards":
                window.update_cards(
                    re_cards,
                    elapsed_ms=state["last_elapsed_ms"],
                    layout_label=state["last_layout_label"],
                    comparison=new_comp,
                    lang=state["active_lang"],
                    force_redraw=True,
                )
        _debug_log(f"User favorite weapon stats updated & saved ({len(settings.favorite_weapon_stats)} weapons).")

    def handle_toggle_control_panel(source: str) -> None:
        _debug_log(f"Open control panel hotkey triggered ({settings.hotkey_open_panel}, source={source})")
        if control_panel.isVisible() and control_panel.isActiveWindow():
            control_panel.hide()
        else:
            open_control_panel()

    # On Linux (especially Wayland), expose a fast UNIX socket IPC server so compositor
    # native keybinds (`riven-lens --trigger toggle|wm|hide|open_panel|lock|export`) work with 0 privileges.
    class _IPCBridge(QObject):
        action_received = pyqtSignal(str)

    ipc_bridge = _IPCBridge()
    ipc_server: Optional[WaylandIPCServer] = None

    def _on_ipc_action(action_name: str) -> None:
        if action_name == "quit":
            handle_quit("WaylandIPC")
        else:
            hotkey_manager.dispatch_action_name(action_name, source="WaylandIPC")

    ipc_bridge.action_received.connect(_on_ipc_action)
    if sys.platform != "win32":
        ipc_server = WaylandIPCServer(
            on_action=lambda act: ipc_bridge.action_received.emit(act),
            logger=_debug_log,
        )
        ipc_server.start()
        if is_linux_wayland():
            _debug_log(
                f"Linux Wayland session detected: compositor={detect_wayland_compositor()}, "
                f"capture_backend={detect_wayland_capture_backend()}, "
                f"hotkey_backend={hotkey_manager.linux_hotkey_backend}"
            )
        elif sys.platform == "darwin":
            from src.macos_support import detect_macos_capture_backend, get_macos_system_summary

            _debug_log(
                f"macOS session detected: {get_macos_system_summary()}, "
                f"capture_backend={detect_macos_capture_backend()}, "
                f"hotkey_backend={hotkey_manager.macos_hotkey_backend}"
            )

    def handle_quit(source: str) -> None:
        _debug_log(f"Exit requested (source={source}) -> stopping all workers & unregistering hotkeys.")
        _flush_settings_save()
        stop_monitor(reason="Tray exit")
        _stop_relic_visual_watcher()
        ee_log_watcher.stop()
        control_panel.shutdown()
        try:
            from src.data_updater import HotDataManager

            HotDataManager.instance().shutdown()
        except Exception:
            pass
        try:
            from src.icon_manager import IconManager

            IconManager.instance().shutdown()
        except Exception:
            pass
        thread_retainer.wait_all(timeout_ms=2500)
        if ipc_server is not None:
            ipc_server.stop()
        hotkey_manager.unregister_all()
        if build_optimizer_dialog is not None:
            build_optimizer_dialog.hide()
        for _pbd in player_build_dialogs.values():
            if _pbd is not None:
                _pbd.hide()
        favorite_stats_dialog.hide()
        user_manual_dialog.hide()
        control_panel.hide()
        whisper_popup.shutdown()
        prev_sw = state.get("snip_worker")
        if prev_sw is not None and hasattr(prev_sw, "cancel"):
            prev_sw.cancel()
        snip_popup.dismiss()
        window.hide_all_overlays()
        if state["tray"] is not None:
            state["tray"].hide()
        app.quit()

    # Connect hotkeys, control panel, and system tray
    hotkey_manager.toggle_triggered.connect(handle_toggle)
    hotkey_manager.wm_triggered.connect(handle_f9_trigger)
    hotkey_manager.hide_triggered.connect(handle_hide)
    hotkey_manager.lock_toggled.connect(handle_toggle_hotkey_lock)
    hotkey_manager.export_triggered.connect(handle_export_card)
    hotkey_manager.open_panel_triggered.connect(handle_toggle_control_panel)
    hotkey_manager.snip_price_triggered.connect(handle_snip_price_hotkey)

    init_report = hotkey_manager.apply_hotkeys(
        settings.hotkey_toggle_monitor,
        settings.hotkey_fetch_wm,
        settings.hotkey_hide_overlay,
        settings.hotkey_open_panel,
        settings.hotkey_snip_price,
    )
    if init_report.ok:
        settings.hotkey_toggle_monitor = init_report.toggle_hotkey
        settings.hotkey_fetch_wm = init_report.wm_hotkey
        settings.hotkey_hide_overlay = init_report.hide_hotkey
        settings.hotkey_open_panel = init_report.open_panel_hotkey
        settings.hotkey_snip_price = init_report.snip_price_hotkey
        window.set_hotkey_labels(
            settings.hotkey_toggle_monitor,
            settings.hotkey_fetch_wm,
            settings.hotkey_hide_overlay,
        )
        snip_popup.set_hide_hotkey(settings.hotkey_hide_overlay)
    else:
        _debug_log(f"Initial hotkey registration had errors: {init_report.errors}")

    window.window_position_changed.connect(handle_window_position_changed)
    window.window_size_changed.connect(handle_window_size_changed)
    window.listing_copy_requested.connect(handle_open_listing_copy)
    control_panel.open_release_page_requested.connect(_safe_open_url)

    # Silently check remote latest update date in background
    ver_worker = VersionCheckWorker()
    ver_worker.checked.connect(control_panel.set_latest_update_info)
    thread_retainer.track(ver_worker)
    ver_worker.start()
    control_panel.hotkeys_five_apply_requested.connect(handle_apply_hotkeys)
    control_panel.wm_fetch_requested.connect(lambda q: handle_fetch_wm("ControlPanel", manual_weapon=q))
    control_panel.open_wm_browser_requested.connect(handle_open_wm_browser)
    control_panel.open_listing_copy_requested.connect(lambda: handle_open_listing_copy(None))
    control_panel.db_update_requested.connect(lambda: handle_update_db("ControlPanel"))
    control_panel.language_mode_changed.connect(lambda m: handle_language_change(m, persist=True))
    control_panel.start_monitoring_changed.connect(handle_start_monitoring_pref)
    control_panel.toggle_monitor_requested.connect(lambda: handle_toggle("ControlPanel"))
    control_panel.mode_selected.connect(lambda m: set_work_mode(m, source="ControlPanel"))
    control_panel.calibrate_regions_requested.connect(handle_open_calibrator)
    control_panel.drag_unlock_changed.connect(handle_drag_unlock_changed)
    control_panel.reset_position_requested.connect(handle_reset_position)
    control_panel.font_size_changed.connect(handle_font_size_changed)
    control_panel.auto_hide_focus_changed.connect(handle_auto_hide_focus_changed)
    control_panel.relic_auto_ee_log_changed.connect(handle_relic_auto_ee_log_changed)
    control_panel.relic_auto_delay_changed.connect(handle_relic_auto_delay_changed)
    control_panel.ee_log_path_changed.connect(handle_ee_log_path_changed)
    control_panel.whisper_popup_changed.connect(handle_whisper_popup_changed)
    control_panel.squad_popup_changed.connect(handle_squad_popup_changed)
    control_panel.arbitration_fav_popup_changed.connect(handle_arbitration_fav_popup_changed)
    control_panel.webhook_settings_changed.connect(handle_webhook_settings_changed)
    control_panel.arbitration_favorite_nodes_changed.connect(handle_arbitration_favorite_nodes_changed)
    control_panel.arbitration_fav_alert_triggered.connect(handle_arbitration_fav_alert_triggered)
    control_panel.market_target_alert_triggered.connect(handle_market_target_alert_triggered)
    control_panel.wm_ign_changed.connect(handle_wm_ign_changed)
    control_panel.whisper_test_requested.connect(handle_whisper_test)
    ee_log_watcher.relic_screen_triggered_detail.connect(handle_ee_log_relic_triggered)
    ee_log_watcher.relic_screen_closed.connect(handle_ee_log_relic_closed)
    ee_log_watcher.mission_activity_detected.connect(handle_mission_activity_detected)
    ee_log_watcher.mission_zone_changed.connect(handle_mission_zone_changed)
    ee_log_watcher.whisper_message_received.connect(handle_whisper_received)
    ee_log_watcher.squad_event_received.connect(handle_squad_event_received)
    ee_log_watcher.ign_detected.connect(handle_ign_detected)
    ee_log_watcher.game_restarted.connect(handle_game_restarted)
    ee_log_watcher.loading_state_changed.connect(handle_loading_state_changed)
    probed_ign = ee_log_watcher.probe_current_ign()
    if settings.wm_ign:
        ee_log_watcher.set_local_ign(settings.wm_ign)
    elif probed_ign:
        settings.wm_ign = probed_ign
        control_panel.set_wm_ign(probed_ign)
        ee_log_watcher.set_local_ign(probed_ign)
        _debug_log(f"Auto-discovered IGN from EE.log startup head: {probed_ign!r}")
    ee_log_watcher.set_enabled(settings.ee_log_relic_auto_enabled)
    ee_log_watcher.set_whisper_enabled(settings.whisper_popup_enabled)
    ee_log_watcher.set_squad_enabled(settings.squad_popup_enabled)
    ee_log_watcher.set_state_machine_enabled(True)
    state["in_mission"] = ee_log_watcher.in_mission
    _debug_log(
        f"Initial mission zone probed from EE.log tail: in_mission={state['in_mission']}"
    )
    window.set_relic_auto_enabled(settings.ee_log_relic_auto_enabled)
    if settings.ee_log_relic_auto_enabled:
        def _startup_relic_warm_and_watch() -> None:
            if settings.ee_log_relic_auto_enabled and is_warframe_window_present():
                _schedule_ocr_warmup("StartupWithWarframe")
                if state["in_mission"]:
                    _sync_relic_visual_watcher(force_if_warframe_active=True)

        QTimer.singleShot(1500, _startup_relic_warm_and_watch)
    control_panel.audio_cue_changed.connect(handle_audio_cue_changed)
    control_panel.audio_test_requested.connect(handle_audio_test)
    control_panel.custom_rare_sound_changed.connect(handle_custom_rare_sound_changed)
    control_panel.rare_sound_volume_changed.connect(handle_rare_sound_volume_changed)
    control_panel.whisper_sound_changed.connect(handle_whisper_sound_changed)
    control_panel.whisper_audio_test_requested.connect(handle_whisper_audio_test)
    control_panel.custom_whisper_sound_changed.connect(handle_custom_whisper_sound_changed)
    control_panel.whisper_sound_volume_changed.connect(handle_whisper_sound_volume_changed)
    control_panel.hotkey_lock_toggled.connect(lambda: handle_toggle_hotkey_lock("ControlPanel"))
    control_panel.export_card_requested.connect(lambda: handle_export_card("ControlPanel"))
    control_panel.user_manual_requested.connect(open_user_manual)
    control_panel.favorite_stats_requested.connect(open_favorite_stats_dialog)
    control_panel.open_build_optimizer_requested.connect(lambda: handle_open_build_optimizer("ControlPanel"))
    control_panel.open_weapon_build_requested.connect(handle_open_weapon_build)
    control_panel.open_warframe_build_requested.connect(handle_open_warframe_build)
    control_panel.open_companion_build_requested.connect(handle_open_companion_build)
    if build_optimizer_dialog is not None:
        build_optimizer_dialog.send_optimized_to_wfsim.connect(handle_send_optimized_to_wfsim)
        build_optimizer_dialog.send_riven_only_to_wfsim.connect(handle_send_riven_only_to_wfsim)
    favorite_stats_dialog.favorites_saved.connect(handle_favorites_saved)
    def handle_relaunch_as_admin() -> None:
        ok, err = relaunch_as_admin_windows()
        if ok:
            _debug_log("Admin UAC relaunch approved; shutting down current non-admin instance.")
            single_guard.release()
            _release_early_instance_mutex()
            handle_quit("AdminRelaunch")
        else:
            control_panel.set_wfsim_feedback(f"⚠ {err}", is_error=True)

    def handle_first_minimize_to_tray() -> None:
        settings.tray_minimize_tip_shown = True
        save_user_settings(settings)
        lang = state["active_lang"]
        whisper_popup.show_notification(
            I18N.t("panel.tray_minimized_title", lang),
            I18N.t("panel.tray_minimized_body", lang, hotkey=settings.hotkey_open_panel),
            category="info",
            duration_ms=6000,
        )
        _sync_esc_timer()

    def handle_factory_reset() -> None:
        preserved_favs = dict(settings.favorite_weapon_stats)
        fresh = UserSettings(
            first_run_guide_shown=True,
            tray_minimize_tip_shown=settings.tray_minimize_tip_shown,
            favorite_weapon_stats=preserved_favs,
        )
        for fld in fresh.__dataclass_fields__:
            setattr(settings, fld, getattr(fresh, fld))
        save_user_settings(settings)
        control_panel.sync_from_settings(settings)
        handle_apply_hotkeys(
            settings.hotkey_toggle_monitor,
            settings.hotkey_fetch_wm,
            settings.hotkey_hide_overlay,
            settings.hotkey_open_panel,
            settings.hotkey_snip_price,
        )
        _apply_global_font_size(settings.overlay_font_size, show_overlay_preview=False)
        window.reset_position()
        ee_log_watcher.set_log_path(settings.ee_log_custom_path)
        ee_log_watcher.set_enabled(settings.ee_log_relic_auto_enabled)
        ee_log_watcher.set_whisper_enabled(settings.whisper_popup_enabled)
        ee_log_watcher.set_squad_enabled(settings.squad_popup_enabled)
        ee_log_watcher.set_local_ign(settings.wm_ign)
        window.set_relic_auto_enabled(settings.ee_log_relic_auto_enabled)
        AUDIO_CUE.set_enabled(settings.audio_cue_enabled)
        AUDIO_CUE.set_rare_sound_volume(settings.rare_sound_volume)
        AUDIO_CUE.set_custom_rare_sound(settings.custom_rare_sound_path)
        AUDIO_CUE.set_whisper_sound_enabled(settings.whisper_sound_enabled)
        AUDIO_CUE.set_whisper_sound_volume(settings.whisper_sound_volume)
        AUDIO_CUE.set_custom_whisper_sound(settings.custom_whisper_sound_path)
        focus_watcher.set_enabled(settings.auto_hide_on_focus_loss)
        handle_language_change(settings.language_mode, persist=False)
        _apply_pending_overlay_theme()
        control_panel.set_export_feedback(I18N.t("panel.factory_reset_done", state["active_lang"]), is_error=False)
        _debug_log("Factory default settings restored (favorite weapon stats & ROIs preserved).")

    single_guard.activate_requested.connect(open_control_panel)
    control_panel.relaunch_admin_requested.connect(handle_relaunch_as_admin)
    control_panel.preview_overlay_requested.connect(window.show_preview_card)
    control_panel.first_minimize_to_tray.connect(handle_first_minimize_to_tray)
    control_panel.factory_reset_requested.connect(handle_factory_reset)
    control_panel.theme_changed.connect(handle_theme_changed)
    control_panel.panel_geometry_changed.connect(handle_panel_geometry_changed)
    control_panel.worldstate_prefs_changed.connect(handle_worldstate_prefs_changed)
    control_panel.worldstate_state_changed.connect(handle_worldstate_state_changed)
    control_panel.worldstate_subview_order_changed.connect(handle_worldstate_subview_order_changed)
    control_panel.worldstate_invasions_section_order_changed.connect(
        handle_worldstate_invasions_section_order_changed
    )
    control_panel.worldstate_nightwave_section_order_changed.connect(
        handle_worldstate_nightwave_section_order_changed
    )
    control_panel.worldstate_bounty_syndicate_order_changed.connect(
        handle_worldstate_bounty_syndicate_order_changed
    )
    control_panel.worldstate_fissure_node_prefs_changed.connect(
        handle_worldstate_fissure_node_prefs_changed
    )
    control_panel.worldstate_sp_incursion_types_changed.connect(
        handle_worldstate_sp_incursion_types_changed
    )
    control_panel.worldstate_baro_owned_prefs_changed.connect(
        handle_worldstate_baro_owned_prefs_changed
    )
    control_panel.main_tab_order_changed.connect(handle_main_tab_order_changed)
    control_panel.worldstate_tray_alert_requested.connect(handle_worldstate_tray_alert)
    control_panel.panel_closed.connect(handle_panel_closed)

    state["tray"] = TrayManager(
        on_toggle_monitor=lambda: handle_toggle("SystemTray"),
        on_open_panel=open_control_panel,
        on_fetch_wm=lambda: handle_f9_trigger("SystemTray"),
        on_update_db=lambda: handle_update_db("SystemTray"),
        on_quit=lambda: handle_quit("SystemTray"),
        on_select_mode=lambda m: set_work_mode(m, source="SystemTray"),
        on_toggle_lock=lambda: handle_toggle_hotkey_lock("SystemTray"),
        on_open_optimizer=lambda: handle_open_build_optimizer("SystemTray"),
        initial_ui_lang=initial_ui_lang,
        toggle_hotkey=settings.hotkey_toggle_monitor,
        wm_hotkey=settings.hotkey_fetch_wm,
        initial_mode=mode_machine.current_mode,
    )
    _sync_tray_and_panel()

    # Smart Foreground Focus Timer (450ms lightweight poll — switches mode to Standby on leaving Warframe)
    focus_timer = QTimer()
    focus_timer.setInterval(450)

    def poll_foreground_focus() -> None:
        if state["calibrator"] is not None or state["snipper"] is not None:
            return
        if state["monitoring"] and mode_machine.current_mode != MODE_PAUSED:
            pause_act, new_await = focus_watcher.evaluate_game_focus_for_standby(
                is_active_mode=True,
                drag_unlocked=window.is_drag_unlocked,
                awaiting_game_focus=state["awaiting_game_focus"],
            )
            state["awaiting_game_focus"] = new_await
            if pause_act == "pause":
                stop_monitor(reason=f"LeftGame:{focus_watcher.last_title}")
                return
        if not state["monitoring"] and not window.has_any_visible_overlay() and not focus_watcher.is_hidden_by_focus:
            return
        action = focus_watcher.evaluate_focus(drag_unlocked=window.is_drag_unlocked)
        if action == "hide":
            window.suspend_for_focus_loss()
        elif action == "restore":
            window.restore_from_focus_loss()

    focus_timer.timeout.connect(poll_foreground_focus)
    focus_timer.start()

    def poll_esc_key() -> None:
        if (
            not state["monitoring"]
            and not window.has_any_visible_overlay()
            and not snip_popup.isVisible()
            and not whisper_popup.isVisible()
        ):
            state["esc_was_down"] = False
            return
        hide_is_esc = (
            hotkey_manager.active_hide is not None
            and hotkey_manager.active_hide.is_plain_esc
        )
        if not hide_is_esc and not snip_popup.isVisible():
            return
        if sys.platform == "win32":
            esc_down = bool(ctypes.windll.user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)
            if esc_down and not state["esc_was_down"]:
                state["esc_was_down"] = True
                if hide_is_esc:
                    handle_hide("Win32 GetAsyncKeyState")
                elif snip_popup.isVisible():
                    state["snip_req_id"] += 1
                    prev_sw = state.get("snip_worker")
                    if prev_sw is not None and hasattr(prev_sw, "cancel"):
                        prev_sw.cancel()
                    snip_popup.dismiss()
                    _sync_esc_timer()
            elif not esc_down:
                state["esc_was_down"] = False

    esc_timer.timeout.connect(poll_esc_key)

    print(
        f"\n裂罅透镜已就绪（预设: {args.preset} | 语言: {state['lang_mode']} | 管理员权限: {admin}）\n"
        f"  - 本地词条库：{len(evaluator.recommended_tiers)} 把内置/已校准武器 | 官方倾向缓存：{len(evaluator.weapons)} 把武器\n"
        f"  - 全局快捷键：监控={settings.hotkey_toggle_monitor} | 拉取WM={settings.hotkey_fetch_wm} | 隐藏={settings.hotkey_hide_overlay} | 设置={settings.hotkey_open_panel}\n"
        f"  - 系统托盘：双击托盘图标或按 {settings.hotkey_open_panel} 打开设置与控制面板，右键托盘选择「退出软件」彻底退出\n",
        flush=True,
    )

    if initial_ui_lang not in ("zh_CN", "en_US"):
        _ensure_ocr_model_for_language(initial_ui_lang)

    if settings.start_monitoring_on_launch:
        _debug_log("start_monitoring_on_launch=True -> starting auto-monitor immediately.")
        start_monitor()
    else:
        _debug_log("Auto-monitor: OFF (initial standby state)")

    # Show main Control Panel UI on launch instead of starting minimized/hidden in system tray
    control_panel.set_monitoring_state(state["monitoring"])
    control_panel.show_and_activate()
    _close_pyi_splash()
    if splash is not None:
        try:
            splash.finish(control_panel)
            splash.deleteLater()
        except Exception:
            pass
    _heavy_loaded = [m for m in ("cv2", "numpy", "onnxruntime", "rapidocr_onnxruntime") if m in sys.modules]
    _log_startup_timing("first_paint", f"heavy_preloaded={_heavy_loaded}")
    _debug_log("Startup: Control Panel UI displayed.")
    QTimer.singleShot(600, _start_deferred_background_syncs)

    if not settings.first_run_guide_shown:
        settings.first_run_guide_shown = True
        save_user_settings(settings)
        _debug_log("First launch detected -> displaying User Manual dialog.")
        QTimer.singleShot(250, open_user_manual)

    try:
        sys.exit(app.exec())
    finally:
        _stop_relic_visual_watcher()
        ee_log_watcher.stop()
        control_panel.shutdown()
        try:
            from src.data_updater import HotDataManager

            HotDataManager.instance().shutdown()
        except Exception:
            pass
        try:
            from src.icon_manager import IconManager

            IconManager.instance().shutdown()
        except Exception:
            pass
        _flush_settings_save()
        stop_monitor(reason="shutdown")
        thread_retainer.wait_all(timeout_ms=2500)
        single_guard.release()
        _release_early_instance_mutex()
        if ipc_server is not None:
            ipc_server.stop()
        hotkey_manager.unregister_all()
        if state["tray"] is not None:
            state["tray"].hide()


def _setup_frozen_stdio() -> Optional[Path]:
    """Ensure stdout/stderr are valid writable streams & enable crash diagnostics in frozen mode."""
    if sys.stdout is not None and sys.stderr is not None:
        return None
    try:
        base_dir = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path.cwd()
        log_path = base_dir / "裂罅透镜.log"
        try:
            from src.dummy_proof import rotate_log_if_needed

            rotate_log_if_needed(log_path)
        except Exception:
            pass
        stream = open(log_path, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = stream
        if sys.stderr is None:
            sys.stderr = stream
        try:
            faulthandler.enable(file=stream, all_threads=True)
        except Exception:
            pass

        def _log_unhandled(exc_type, exc_value, exc_tb) -> None:
            try:
                ts = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                stream.write(f"[{ts}] [CRASH] Unhandled exception:\n")
                traceback.print_exception(exc_type, exc_value, exc_tb, file=stream)
                stream.flush()
            except Exception:
                pass

        sys.excepthook = _log_unhandled
        return log_path
    except Exception:
        return None


def main() -> None:
    # Fast-path for Linux Wayland IPC trigger (`--trigger <action>`): skips Qt/OpenCV/OCR startup!
    if "--trigger" in sys.argv:
        try:
            t_idx = sys.argv.index("--trigger")
            act = sys.argv[t_idx + 1] if t_idx + 1 < len(sys.argv) else ""
        except Exception:
            act = ""
        from src.wayland_support import send_ipc_trigger

        ok, msg = send_ipc_trigger(act)
        if not ok:
            print(msg, file=sys.stderr)
            sys.exit(1)
        print(msg)
        return

    _setup_frozen_stdio()
    arg_parser = build_arg_parser()
    args = arg_parser.parse_args()

    if args.sync_data:
        res = safe_sync(force=True)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return

    if args.wm_query:
        ev = RivenEvaluator(weapons_db_path=args.weapons_db)
        canon, w_cls, _, _ = ev.resolve_weapon(args.wm_query, [])
        w_name = canon or args.wm_query
        slug = ev.resolve_wm_slug(w_name)
        report = fetch_wm_riven_stats(w_name, slug, w_cls)
        save_wm_recommendation_to_local(report, tiers_path=ev.tiers_path)
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
        return

    # Default to overlay mode when no explicit mode flag is passed
    if args.overlay or (not args.image and not args.capture):
        run_overlay_mode(args)
        return

    layout_label, entries, total_ms = run_once(args)

    if args.show_overlay_preview:
        from PyQt6.QtCore import Qt
        from PyQt6.QtGui import QKeySequence, QShortcut
        from PyQt6.QtWidgets import QApplication
        from src.overlay_ui import EvaluatedRivenCard, RivenOverlayWindow

        app = QApplication(sys.argv)
        window = RivenOverlayWindow(click_through=False)
        cards = [
            EvaluatedRivenCard(
                label=lbl,
                riven=riven_data,
                evaluation=eval_data,
                avg_confidence=ocr_res.avg_confidence,
            )
            for lbl, ocr_res, riven_data, eval_data in entries
        ]
        window.update_cards(cards, elapsed_ms=total_ms, layout_label=layout_label)

        esc_shortcut = QShortcut(QKeySequence(Qt.Key.Key_Escape), window)
        esc_shortcut.activated.connect(app.quit)
        print("悬浮窗预览已显示在屏幕左上角，按 ESC 或关闭窗口退出预览。")
        sys.exit(app.exec())


if __name__ == "__main__":
    main()
