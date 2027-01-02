"""Dummy-proof (防呆) runtime safeguards for 裂罅透镜 (Riven Lens).

Provides:
  1. `SingleInstanceGuard`: Prevents accidental double/triple launches from spawning
     duplicate processes that fight over F8/F9 hotkeys; forwards a `SHOW_PANEL` signal
     to the running instance so double-clicking the EXE smoothly opens its Control Panel.
  2. `relaunch_as_admin_windows`: One-click UAC elevation relaunch for Windows users
     running Warframe as Administrator.
  3. `is_safe_global_hotkey`: Blocks bare single-key bindings on letters, digits, and
     Space (preventing accidental hijacking of WASD / E / Space in Warframe).
  4. `rotate_log_if_needed`: Keeps `裂罅透镜.log` bounded (<2 MB) with `.1` rotation.
  5. `format_friendly_network_error`: Translates raw socket / urllib / SSL exceptions
     into clear, actionable Simplified Chinese / English guidance.
  6. `compute_contrast_ratio` / `is_readable_theme_contrast`: Guards against invisible
     black-on-black / white-on-white custom theme color combinations.
"""

from __future__ import annotations

import ctypes
import socket
import ssl
import sys
import tempfile
import threading
import urllib.error
from pathlib import Path
from typing import Optional, Tuple

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtGui import QColor

from src.hotkey_manager import ParsedHotkey, VK_ESCAPE

SINGLE_INSTANCE_SERVER_NAME = "RivenLens_SingleInstance_IPC_v1"
MAX_LOG_BYTES = 2 * 1024 * 1024  # 2 MB

# Safe bare single-key Win32 VKs allowed without Ctrl/Alt/Shift modifiers:
# F1..F12 (0x70..0x7B), ESC (0x1B), Pause (0x13), PageUp/Down/End/Home/Ins/Del (0x21..0x24, 0x2D, 0x2E)
SAFE_BARE_SINGLE_VKS = frozenset(
    set(range(0x70, 0x7C))
    | {VK_ESCAPE, 0x13, 0x21, 0x22, 0x23, 0x24, 0x2D, 0x2E}
)


def is_safe_global_hotkey(parsed: ParsedHotkey, lang: str = "zh_CN") -> Tuple[bool, str]:
    """Reject bare single-key bindings on common gameplay keys (A-Z, 0-9, Space, Tab, punctuation)."""
    if parsed.win_mods != 0:
        return True, ""
    if parsed.win_vk in SAFE_BARE_SINGLE_VKS:
        return True, ""
    if lang in ("zh_CN", "zh_TW"):
        return (
            False,
            f"为防误触游戏按键，不能单独绑定「{parsed.display}」；请搭配 Ctrl / Alt / Shift 组合，或使用 F1~F12 / ESC 等功能键。",
        )
    return (
        False,
        f"Bare key '{parsed.display}' is blocked to avoid hijacking gameplay controls; combine with Ctrl / Alt / Shift or use F1-F12 / ESC.",
    )


def rotate_log_if_needed(log_path: Path, max_bytes: int = MAX_LOG_BYTES) -> bool:
    """Rotate `log_path` to `log_path.1` if it exceeds `max_bytes`. Returns True if rotated."""
    try:
        if not log_path.is_file():
            return False
        if log_path.stat().st_size <= max(1024, int(max_bytes)):
            return False
        backup = log_path.with_name(log_path.name + ".1")
        if backup.exists():
            try:
                backup.unlink()
            except Exception:
                pass
        log_path.replace(backup)
        return True
    except Exception:
        return False


def relaunch_as_admin_windows(lang: Optional[str] = None) -> Tuple[bool, str]:
    """Trigger Windows UAC elevation to relaunch the current executable/script as Administrator."""
    eff_lang = str(lang or "").strip()
    if not eff_lang:
        try:
            from src.i18n import I18N
            eff_lang = I18N.current_lang
        except Exception:
            eff_lang = "zh_CN"
    is_zh = eff_lang in ("zh_CN", "zh_TW")
    if sys.platform != "win32":
        return False, ("仅支持 Windows 平台。" if is_zh else "Only supported on Windows.")
    try:
        if getattr(sys, "frozen", False):
            exe = str(Path(sys.executable).resolve())
            params = " ".join(f'"{a}"' for a in sys.argv[1:])
            cwd = str(Path(exe).parent)
        else:
            exe = str(Path(sys.executable).resolve())
            script = str(Path(sys.argv[0]).resolve())
            rest = [f'"{script}"'] + [f'"{a}"' for a in sys.argv[1:]]
            params = " ".join(rest)
            cwd = str(Path(script).parent)

        ret = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, cwd, 1)
        if int(ret) > 32:
            return True, ""
        return False, ("已取消管理员提权请求" if is_zh else "Administrator elevation request was cancelled.")
    except Exception as exc:
        return False, (
            f"管理员重启失败：{exc}"
            if is_zh
            else f"Failed to relaunch as Administrator: {exc}"
        )


def format_friendly_network_error(
    exc: BaseException,
    *,
    service: str = "warframe.market",
    lang: str = "zh_CN",
) -> str:
    """Convert raw urllib / socket / SSL exceptions into clear, non-scary user messages."""
    is_zh = lang in ("zh_CN", "zh_TW")
    raw = str(exc or "").strip()
    low = raw.lower()

    if isinstance(exc, urllib.error.HTTPError):
        code = getattr(exc, "code", 0)
        if code == 429:
            return (
                f"{service} 请求过于频繁 (HTTP 429)，请稍候几秒再试（已保留本地离线数据）"
                if is_zh
                else f"{service} rate limited (HTTP 429). Please retry in a few seconds (local cache preserved)."
            )
        if code in (500, 502, 503, 504):
            return (
                f"{service} 服务器暂时维护或繁忙 (HTTP {code})，已继续使用本地离线词库"
                if is_zh
                else f"{service} server temporarily unavailable (HTTP {code}). Using local offline cache."
            )
        return (
            f"{service} 返回状态异常 (HTTP {code})，已继续使用本地离线词库"
            if is_zh
            else f"{service} returned HTTP {code}. Using local offline cache."
        )

    is_timeout = (
        isinstance(exc, (TimeoutError, socket.timeout))
        or "timed out" in low
        or "timeout" in low
        or "10060" in low
    )
    if is_timeout:
        return (
            f"连接 {service} 超时，请检查网络或代理设置；已自动使用本地离线词库，不影响紫卡打分与配装"
            if is_zh
            else f"Connection to {service} timed out. Check network/proxy; local offline database remains active."
        )

    is_dns = (
        isinstance(exc, socket.gaierror)
        or "getaddrinfo" in low
        or "name or service not known" in low
        or "nodename nor servname" in low
    )
    if is_dns:
        return (
            f"无法解析 {service} 域名（可能断网或 DNS 异常）；已继续使用本地离线词库"
            if is_zh
            else f"Could not resolve {service} (offline or DNS issue). Continuing with local offline cache."
        )

    is_ssl = isinstance(exc, ssl.SSLError) or "ssl" in low or "certificate" in low
    if is_ssl:
        return (
            f"连接 {service} 时 SSL 握手异常（常见于系统代理/VPN 干扰）；已继续使用本地离线词库"
            if is_zh
            else f"SSL handshake failed connecting to {service} (check VPN/proxy). Using local offline cache."
        )

    is_reset = (
        isinstance(exc, (ConnectionResetError, ConnectionRefusedError, BrokenPipeError))
        or "10054" in low
        or "10061" in low
        or "connection reset" in low
        or "connection refused" in low
        or "remote end closed" in low
    )
    if is_reset:
        return (
            f"与 {service} 的网络连接被重置或拒绝，请检查代理/加速器；已自动使用本地离线词库"
            if is_zh
            else f"Connection to {service} was reset/refused. Check proxy/firewall; local cache preserved."
        )

    return (
        f"访问 {service} 失败，请检查网络连接；已继续使用本地离线词库"
        if is_zh
        else f"Failed to reach {service}. Check network; local offline cache remains active."
    )


def _relative_luminance(hex_color: str) -> float:
    c = QColor(hex_color)
    if not c.isValid():
        return 0.0

    def _lin(ch: int) -> float:
        s = ch / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(c.red()) + 0.7152 * _lin(c.green()) + 0.0722 * _lin(c.blue())


def compute_contrast_ratio(bg_hex: str, fg_hex: str) -> float:
    """Compute WCAG 2.1 contrast ratio between background and text colors (1.0 .. 21.0)."""
    l1 = _relative_luminance(bg_hex)
    l2 = _relative_luminance(fg_hex)
    hi, lo = (l1, l2) if l1 >= l2 else (l2, l1)
    return (hi + 0.05) / (lo + 0.05)


def is_readable_theme_contrast(bg_hex: str, fg_hex: str, min_ratio: float = 2.6) -> bool:
    """Return True if `fg_hex` has enough visual contrast against `bg_hex` to stay readable."""
    return compute_contrast_ratio(bg_hex, fg_hex) >= min_ratio


class SingleInstanceGuard(QObject):
    """Pure-stdlib cross-platform single-instance guard (zero QtNetwork DLL dependency).

    Binds a localhost loopback TCP listener and records its port in a small lockfile in temp dir.
    When a second instance starts, it sends `SHOW_PANEL` to the running instance (waking its
    Control Panel cleanly) and exits instead of spawning a duplicate process.
    """

    activate_requested = pyqtSignal()

    def __init__(
        self,
        server_name: str = SINGLE_INSTANCE_SERVER_NAME,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._server_name = server_name
        self._port_file = Path(tempfile.gettempdir()) / f"{server_name}.port"
        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop_evt = threading.Event()

    def try_acquire_or_notify(self, timeout_ms: int = 350) -> bool:
        """Acquire primary instance lock, or notify the already-running instance and return False."""
        timeout_s = max(0.1, timeout_ms / 1000.0)
        # 1. Check if a live instance is already listening on the recorded loopback port
        if self._port_file.is_file():
            try:
                raw_port = int(self._port_file.read_text(encoding="utf-8").strip())
                if 1024 <= raw_port <= 65535:
                    with socket.create_connection(("127.0.0.1", raw_port), timeout=timeout_s) as cli:
                        cli.sendall(b"RIVENLENS_SHOW_PANEL\n")
                        cli.settimeout(timeout_s)
                        ack = cli.recv(32)
                        if b"OK" in ack:
                            return False
            except Exception:
                # Stale port file from crashed process -> clean up and proceed
                try:
                    self._port_file.unlink()
                except Exception:
                    pass

        # 2. Bind a fresh loopback listener on an ephemeral OS-assigned port
        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind(("127.0.0.1", 0))
            srv.listen(4)
            srv.settimeout(0.25)
            port = int(srv.getsockname()[1])
            self._port_file.write_text(str(port), encoding="utf-8")
        except Exception:
            return True

        self._sock = srv
        self._stop_evt.clear()
        self._thread = threading.Thread(target=self._accept_loop, name="RivenSingleInstance", daemon=True)
        self._thread.start()
        return True

    def _accept_loop(self) -> None:
        srv = self._sock
        while srv is not None and not self._stop_evt.is_set():
            try:
                conn, _addr = srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(0.3)
                data = conn.recv(64)
                if b"RIVENLENS_SHOW_PANEL" in data:
                    conn.sendall(b"OK\n")
                    self.activate_requested.emit()
            except Exception:
                pass
            finally:
                try:
                    conn.close()
                except Exception:
                    pass

    def release(self) -> None:
        self._stop_evt.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=0.5)
        self._thread = None
        try:
            if self._port_file.is_file():
                self._port_file.unlink()
        except Exception:
            pass
