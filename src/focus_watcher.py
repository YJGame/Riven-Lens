"""Cross-platform foreground window focus detector for smart overlay auto-hide.

Automatically hides overlays when the active foreground window is neither Warframe
nor our own Control Panel / Region Calibrator, and restores visibility the instant
the player alt-tabs back into Warframe.
"""

from __future__ import annotations

import ctypes
import subprocess
import sys
import time
from typing import Any, Callable, Optional, Sequence, Tuple


# Substrings (case-insensitive) of foreground window titles where overlays SHOULD remain visible
ALLOWED_WINDOW_TITLE_KEYWORDS = (
    "warframe",
    "裂罅透镜",
    "riven lens",
    "warframe 紫卡",
    "warframe riven",
    "校准截图",
    "calibrate",
)

# Strictly Warframe game client keywords (International edition; excludes our own tool panels & web browsers)
WARFRAME_GAME_KEYWORDS = (
    "warframe",
)
NON_GAME_TITLE_EXCLUSIONS = (
    "裂罅透镜",
    "riven lens",
    "warframe 紫卡",
    "warframe riven",
    "warframe.market",
    "warframe market",
    "wfsim",
    "wiki",
    "chrome",
    "edge",
    "firefox",
    "opera",
    "brave",
    "safari",
    "bilibili",
    "youtube",
    "discord",
    "vscode",
    "visual studio",
    "antigravity",
    "powershell",
    "cmd.exe",
    "terminal",
    "校准截图",
    "calibrate",
)


def get_foreground_window_title() -> str:
    """Return the title of the currently focused OS window (Windows, macOS & Linux safe)."""
    try:
        if sys.platform == "win32":
            user32 = ctypes.windll.user32
            user32.GetForegroundWindow.restype = ctypes.c_void_p
            user32.GetWindowTextLengthW.argtypes = [ctypes.c_void_p]
            user32.GetWindowTextW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_int]
            hwnd = user32.GetForegroundWindow()
            if not hwnd:
                return ""
            length = int(user32.GetWindowTextLengthW(hwnd))
            if length <= 0:
                return ""
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            return buf.value.strip()

        if sys.platform == "darwin":
            from src.macos_support import get_macos_foreground_app_and_title

            mac_title, mac_supported = get_macos_foreground_app_and_title()
            if mac_supported:
                return mac_title
            return ""

        # Linux Wayland: query native compositor active-window API first
        from src.wayland_support import get_wayland_foreground_title, is_linux_wayland

        if is_linux_wayland():
            wl_title, wl_supported = get_wayland_foreground_title()
            if wl_supported:
                return wl_title

        # Linux X11 / XWayland: try xdotool first, then xprop fallback
        try:
            out = subprocess.check_output(
                ["xdotool", "getactivewindow", "getwindowname"],
                stderr=subprocess.DEVNULL,
                timeout=0.6,
                text=True,
            )
            return out.strip()
        except Exception:
            pass

        try:
            root_out = subprocess.check_output(
                ["xprop", "-root", "_NET_ACTIVE_WINDOW"],
                stderr=subprocess.DEVNULL,
                timeout=0.6,
                text=True,
            )
            parts = root_out.strip().split()
            win_id = parts[-1] if parts else ""
            if win_id and win_id != "0x0":
                name_out = subprocess.check_output(
                    ["xprop", "-id", win_id, "WM_NAME"],
                    stderr=subprocess.DEVNULL,
                    timeout=0.6,
                    text=True,
                )
                if "=" in name_out:
                    return name_out.split("=", 1)[1].strip().strip('"')
        except Exception:
            pass
    except Exception:
        pass
    return ""


def is_warframe_game_title(title: str) -> bool:
    """Return True strictly when `title` is the Warframe game window itself (NOT our panels or browsers)."""
    low = (title or "").strip().lower()
    if not low:
        return False
    if any(ex in low for ex in NON_GAME_TITLE_EXCLUSIONS):
        return False
    if any(kw in low for kw in WARFRAME_GAME_KEYWORDS):
        return True
    if sys.platform == "darwin":
        from src.macos_support import MACOS_WARFRAME_HOST_KEYWORDS

        return any(kw in low for kw in MACOS_WARFRAME_HOST_KEYWORDS)
    return False


def is_overlay_allowed_for_title(title: str) -> bool:
    """Return True if `title` belongs to Warframe, macOS Warframe hosts, or our own tool UI."""
    low = (title or "").strip().lower()
    if not low:
        return False
    if any(kw in low for kw in ALLOWED_WINDOW_TITLE_KEYWORDS):
        return True
    if sys.platform == "darwin":
        from src.macos_support import MACOS_WARFRAME_HOST_KEYWORDS

        return any(kw in low for kw in MACOS_WARFRAME_HOST_KEYWORDS)
    return False


def is_focus_query_supported() -> bool:
    """Return False when active-window queries are unavailable (e.g. locked-down Wayland or denied macOS)."""
    if sys.platform == "win32":
        return True
    if sys.platform == "darwin":
        from src.macos_support import get_macos_foreground_app_and_title

        _, mac_supported = get_macos_foreground_app_and_title()
        return mac_supported
    from src.wayland_support import get_wayland_foreground_title, is_linux_wayland

    if is_linux_wayland():
        _, wl_supported = get_wayland_foreground_title()
        if wl_supported:
            return True
        # Fall back to XWayland xdotool only if it actually returns a non-empty window title
        try:
            out = subprocess.check_output(
                ["xdotool", "getactivewindow", "getwindowname"],
                stderr=subprocess.DEVNULL,
                timeout=0.4,
                text=True,
            )
            return bool(out.strip())
        except Exception:
            return False
    return True


def is_warframe_window_present() -> bool:
    """Read-only check whether a Warframe game window currently exists (zero memory/process inspection)."""
    if sys.platform == "win32":
        try:
            user32 = ctypes.windll.user32
            user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
            user32.FindWindowW.restype = ctypes.c_void_p
            if user32.FindWindowW(None, "Warframe"):
                return True
        except Exception:
            pass
    return is_warframe_game_title(get_foreground_window_title())


class SmartFocusWatcher:
    """Stateful controller deciding when overlays should auto-hide / auto-restore by focus."""

    def __init__(
        self,
        *,
        enabled: bool = True,
        title_provider: Optional[Callable[[], str]] = None,
        support_checker: Optional[Callable[[], bool]] = None,
        focus_loss_confirm_ticks: int = 1,
    ) -> None:
        self._enabled = bool(enabled)
        self._title_provider = title_provider or get_foreground_window_title
        self._support_checker = support_checker
        self._focus_loss_confirm_ticks = max(1, int(focus_loss_confirm_ticks))
        self._focus_supported: Optional[bool] = None
        self._hidden_by_focus = False
        self._last_title = ""
        self._consecutive_focus_losses: int = 0
        self._consecutive_standby_losses: int = 0
        self._protected_until_ts: float = 0.0

    def protect_for(self, seconds: float) -> None:
        """Temporarily guard overlays against transient focus-loss hide/pause (e.g. during Relic popup)."""
        dur = max(0.0, float(seconds))
        self._protected_until_ts = max(self._protected_until_ts, time.monotonic() + dur)
        self._consecutive_focus_losses = 0
        self._consecutive_standby_losses = 0

    @property
    def is_protected(self) -> bool:
        return time.monotonic() < self._protected_until_ts

    def _is_supported(self) -> bool:
        if self._title_provider is not get_foreground_window_title:
            return True
        if self._focus_supported is None:
            checker = self._support_checker or is_focus_query_supported
            self._focus_supported = bool(checker())
        return self._focus_supported

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def is_hidden_by_focus(self) -> bool:
        return self._hidden_by_focus

    @property
    def last_title(self) -> str:
        return self._last_title

    def is_warframe_focused(self) -> bool:
        """Return True when the Warframe game client is currently the foreground window."""
        if not self._is_supported():
            return False
        title = self._title_provider() or ""
        self._last_title = title
        return is_warframe_game_title(title)

    def set_enabled(self, enabled: bool) -> str:
        """Enable or disable focus-based auto-hide; returns `'restore'` if overlays should reappear."""
        self._enabled = bool(enabled)
        if not self._enabled and self._hidden_by_focus:
            self._hidden_by_focus = False
            return "restore"
        return "noop"

    def evaluate_focus(self, *, drag_unlocked: bool = False) -> str:
        """Poll foreground window title and return `'hide'`, `'restore'`, or `'noop'`."""
        if not self._enabled or drag_unlocked or not self._is_supported():
            if self._hidden_by_focus:
                self._hidden_by_focus = False
                return "restore"
            return "noop"

        title = self._title_provider() or ""
        self._last_title = title
        allowed = is_overlay_allowed_for_title(title)

        if allowed:
            self._consecutive_focus_losses = 0
            if self._hidden_by_focus:
                self._hidden_by_focus = False
                return "restore"
            return "noop"

        if self.is_protected:
            self._consecutive_focus_losses = 0
            return "noop"

        self._consecutive_focus_losses += 1
        if not self._hidden_by_focus and self._consecutive_focus_losses >= self._focus_loss_confirm_ticks:
            self._hidden_by_focus = True
            return "hide"
        return "noop"

    def evaluate_game_focus_for_standby(
        self,
        *,
        is_active_mode: bool,
        drag_unlocked: bool = False,
        awaiting_game_focus: bool = False,
    ) -> tuple[str, bool]:
        """Check whether the user has left the Warframe game itself and should be switched to Standby.

        Returns `(action, new_awaiting_game_focus)` where `action` is `'pause'` or `'noop'`.
        Never triggers false pauses on locked-down compositors where focus cannot be queried.
        """
        if not is_active_mode or drag_unlocked or not self._is_supported():
            self._consecutive_standby_losses = 0
            return "noop", awaiting_game_focus

        title = self._title_provider() or ""
        self._last_title = title
        in_game = is_warframe_game_title(title)

        if in_game:
            self._consecutive_standby_losses = 0
            return "noop", False
        if awaiting_game_focus:
            # User just picked a mode from the Control Panel and hasn't returned to Warframe yet
            self._consecutive_standby_losses = 0
            return "noop", True
        if self.is_protected:
            self._consecutive_standby_losses = 0
            return "noop", False
        self._consecutive_standby_losses += 1
        if self._consecutive_standby_losses < self._focus_loss_confirm_ticks:
            return "noop", False
        self._consecutive_standby_losses = 0
        return "pause", False


# ---- Multi-Screen Target Screen & Clamping Helpers ----


class _WinRect(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_long),
        ("top", ctypes.c_long),
        ("right", ctypes.c_long),
        ("bottom", ctypes.c_long),
    ]


def get_warframe_window_rect() -> Optional[Tuple[int, int, int, int]]:
    """Read-only query for Warframe game window `(left, top, width, height)` in Qt logical coordinates.

    Returns `None` when Warframe is not running, minimized, or on platforms without native rect lookup.
    """
    if sys.platform != "win32":
        return None
    try:
        user32 = ctypes.windll.user32
        user32.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        user32.FindWindowW.restype = ctypes.c_void_p
        hwnd = user32.FindWindowW(None, "Warframe")
        if not hwnd and is_warframe_game_title(get_foreground_window_title()):
            user32.GetForegroundWindow.restype = ctypes.c_void_p
            hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        user32.IsIconic.argtypes = [ctypes.c_void_p]
        user32.IsIconic.restype = ctypes.c_bool
        if user32.IsIconic(hwnd):
            return None
        rect = _WinRect()
        user32.GetWindowRect.argtypes = [ctypes.c_void_p, ctypes.POINTER(_WinRect)]
        user32.GetWindowRect.restype = ctypes.c_bool
        if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return None
        w = int(rect.right - rect.left)
        h = int(rect.bottom - rect.top)
        if w < 100 or h < 100:
            return None

        # Convert physical Win32 coordinates to Qt logical coordinates (supports mixed DPI & negative x)
        scale = 1.0
        try:
            user32.GetDpiForWindow.argtypes = [ctypes.c_void_p]
            user32.GetDpiForWindow.restype = ctypes.c_uint
            dpi = int(user32.GetDpiForWindow(hwnd) or 96)
            if dpi > 0:
                scale = dpi / 96.0
        except Exception:
            scale = 1.0

        left = int(round(rect.left / scale))
        top = int(round(rect.top / scale))
        lw = max(1, int(round(w / scale)))
        lh = max(1, int(round(h / scale)))
        return (left, top, lw, lh)
    except Exception:
        return None


def _extract_rect_center(rect: Any) -> Optional[Tuple[int, int]]:
    """Extract integer `(cx, cy)` center point from a QRect, `(x, y, w, h)` tuple, or rect-like object."""
    if rect is None:
        return None
    if isinstance(rect, (tuple, list)) and len(rect) == 4:
        try:
            x, y, w, h = int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3])
            if w <= 0 or h <= 0:
                return None
            return (x + w // 2, y + h // 2)
        except Exception:
            return None
    try:
        if hasattr(rect, "isValid") and not rect.isValid():
            return None
        if hasattr(rect, "center"):
            c = rect.center()
            return (int(c.x()), int(c.y()))
        if all(hasattr(rect, attr) for attr in ("left", "top", "width", "height")):
            w = int(rect.width())
            h = int(rect.height())
            if w <= 0 or h <= 0:
                return None
            return (int(rect.left()) + w // 2, int(rect.top()) + h // 2)
    except Exception:
        pass
    return None


def _extract_point_xy(pt: Any) -> Optional[Tuple[int, int]]:
    if pt is None:
        return None
    if isinstance(pt, (tuple, list)) and len(pt) == 2:
        try:
            return (int(pt[0]), int(pt[1]))
        except Exception:
            return None
    try:
        return (int(pt.x()), int(pt.y()))
    except Exception:
        return None


def _point_in_screen(screen: Any, px: int, py: int) -> bool:
    try:
        g = screen.geometry()
        return g.left() <= px <= g.right() and g.top() <= py <= g.bottom()
    except Exception:
        return False


def get_target_screen(
    game_rect: Optional[Any] = None,
    *,
    screens: Optional[Sequence[Any]] = None,
    cursor_pos: Optional[Any] = None,
    primary_screen: Optional[Any] = None,
    allow_live_game_lookup: bool = True,
) -> Optional[Any]:
    """Resolve the target QScreen for overlays & capture in multi-monitor setups.

    Priority:
      1. Screen containing the center of Warframe's window (`game_rect` or live `get_warframe_window_rect()`);
      2. Screen containing the current mouse cursor (`cursor_pos` or `QCursor.pos()`);
      3. `primary_screen` / `QGuiApplication.primaryScreen()`.
    """
    from PyQt6.QtCore import QPoint
    from PyQt6.QtGui import QCursor, QGuiApplication

    def _screen_at_xy(px: int, py: int) -> Optional[Any]:
        if screens is not None:
            for sc in screens:
                if _point_in_screen(sc, px, py):
                    return sc
            return None
        sc = QGuiApplication.screenAt(QPoint(int(px), int(py)))
        if sc is not None:
            return sc
        for cand in QGuiApplication.screens():
            if _point_in_screen(cand, px, py):
                return cand
        return None

    # 1. Warframe game window center
    eff_rect = game_rect
    if eff_rect is None and allow_live_game_lookup and screens is None:
        eff_rect = get_warframe_window_rect()
    center = _extract_rect_center(eff_rect)
    if center is not None:
        sc = _screen_at_xy(center[0], center[1])
        if sc is not None:
            return sc

    # 2. Current mouse cursor screen
    c_xy = _extract_point_xy(cursor_pos)
    if c_xy is None and screens is None:
        try:
            c_xy = _extract_point_xy(QCursor.pos())
        except Exception:
            c_xy = None
    if c_xy is not None:
        sc = _screen_at_xy(c_xy[0], c_xy[1])
        if sc is not None:
            return sc

    # 3. Primary screen fallback
    if primary_screen is not None:
        return primary_screen
    if screens is not None:
        return screens[0] if screens else None
    return QGuiApplication.primaryScreen()


def clamp_window_to_screen(window: Any, screen: Any, x: int, y: int) -> Tuple[int, int]:
    """Clamp window top-left `(x, y)` strictly inside `screen.availableGeometry()` (supports negative x)."""
    if screen is None:
        return int(x), int(y)
    try:
        geo = screen.availableGeometry() if hasattr(screen, "availableGeometry") else screen.geometry()
    except Exception:
        return int(x), int(y)

    if isinstance(window, (tuple, list)) and len(window) == 2:
        w, h = max(0, int(window[0])), max(0, int(window[1]))
    else:
        try:
            w = max(0, int(window.width()))
            h = max(0, int(window.height()))
        except Exception:
            w, h = 0, 0

    max_x = max(geo.left(), geo.right() - w + 1)
    max_y = max(geo.top(), geo.bottom() - h + 1)
    clamped_x = max(geo.left(), min(int(x), max_x))
    clamped_y = max(geo.top(), min(int(y), max_y))
    return clamped_x, clamped_y


def resolve_mss_monitor_index(screen: Any, monitors: Sequence[dict]) -> Optional[int]:
    """Map a target `QScreen` to its closest 1-based `mss` monitor index (1..N)."""
    if screen is None or not monitors or len(monitors) <= 1:
        return None
    try:
        geo = screen.geometry()
        dpr = float(screen.devicePixelRatio() or 1.0) if hasattr(screen, "devicePixelRatio") else 1.0
        phys_w = int(round(geo.width() * dpr))
        phys_h = int(round(geo.height() * dpr))
        best_idx: Optional[int] = None
        best_dist: Optional[int] = None
        for idx in range(1, len(monitors)):
            m = monitors[idx]
            if not isinstance(m, dict):
                continue
            m_left = int(m.get("left", 0))
            m_top = int(m.get("top", 0))
            m_w = max(1, int(m.get("width", 0)))
            m_h = max(1, int(m.get("height", 0)))
            dist = (
                abs(geo.left() - m_left)
                + abs(geo.top() - m_top)
                + abs(phys_w - m_w)
                + abs(phys_h - m_h)
            )
            if best_dist is None or dist < best_dist:
                best_dist = dist
                best_idx = idx
        return best_idx
    except Exception:
        return None
