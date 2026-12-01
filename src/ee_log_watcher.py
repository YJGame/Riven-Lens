"""Strictly read-only Warframe `EE.log` tail watcher for optional Relic auto-recognition.

Design & Compliance Guarantees:
  - Pure read-only file tailing (`open(..., "rb")` without locking or modifying `EE.log`).
  - Zero process memory access, zero DLL injection, zero simulated input.
  - Zero idle CPU: only calls `os.stat()` when enabled; skips file open completely when
    file size & mtime have not changed; stops all timers when disabled.
  - Safe animation delay (`1.0s` default) + cooldown (`12s`) prevents duplicate triggers
    when Warframe emits multiple log lines for the same Void Fissure reward screen.
  - Fail-silent fallback: if `EE.log` does not exist or DE changes log keywords in the
    future, it simply stays quiet while manual F9 Relic capture continues working normally.
"""

from __future__ import annotations

import os
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Union

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

DEFAULT_POLL_INTERVAL_MS = 350
DEFAULT_CAPTURE_DELAY_MS = 1000   # Wait 1.0s (within 0.8~1.2s) for 4 reward cards to animate in
DEFAULT_TRIGGER_COOLDOWN_SEC = 12.0
DEFAULT_POST_SUCCESS_SILENCE_SEC = 20.0  # Stay silent 20s after auto-capture succeeds unless manually triggered
DEFAULT_WHISPER_DEBOUNCE_SEC = 3.0
MAX_READ_CHUNK_BYTES = 262_144    # 256 KB cap per poll tick

_WHISPER_ADDTAB_RE = re.compile(
    r"ChatRedux::AddTab:\s*Adding tab with channel name:\s*(.+?)\s+to index\b",
    re.IGNORECASE,
)
_WHISPER_ALT_RE = re.compile(
    r"(?:Received whisper from|Whisper from|ChatRedux::OnWhisper[^:]*:)\s*([^\s,;:()\[\]]+)",
    re.IGNORECASE,
)
_PLATFORM_GLYPH_RE = re.compile(r"[\ue000-\uf8ff]+")
_SYSTEM_CHANNEL_CODE_RE = re.compile(r"^[A-Z]_[A-Za-z0-9_]+$")
_OBJECT_ID_CHANNEL_RE = re.compile(r"^[CASDHU][0-9a-f]{12,}$", re.IGNORECASE)
_SQUAD_ID_CHANNEL_RE = re.compile(r"^(?:S|Sq|Squad)[_-]?[0-9a-f]{8,}$", re.IGNORECASE)
_SYSTEM_CHANNEL_NAMES = frozenset(
    {
        "region",
        "trade",
        "trading",
        "recruiting",
        "q&a",
        "qa",
        "clan",
        "alliance",
        "squad",
        "council",
        "relay",
        "dojo",
        "system",
        "global",
        "general",
        "conclave",
        "区域",
        "交易",
        "招募",
        "问答",
        "氏族",
        "联盟",
        "小队",
        "中继站",
        "道场",
        "系统",
    }
)


@dataclass
class EELogStatus:
    exists: bool
    path: Path
    size_bytes: int = 0
    age_minutes: Optional[float] = None
    modified_str: str = ""


def resolve_default_ee_log_path() -> Path:
    """Return standard Windows Warframe `EE.log` path (`%LOCALAPPDATA%\\Warframe\\EE.log`)."""
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        return Path(local_app) / "Warframe" / "EE.log"
    return Path.home() / "AppData" / "Local" / "Warframe" / "EE.log"


def inspect_ee_log_status(custom_path: Optional[Union[str, Path]] = "") -> EELogStatus:
    """Read-only probe of Warframe `EE.log` existence, size, and last modified age."""
    raw = str(custom_path).strip() if custom_path is not None else ""
    target = Path(raw) if raw else resolve_default_ee_log_path()
    try:
        st = target.stat()
        mtime = float(st.st_mtime)
        age_min = max(0.0, (time.time() - mtime) / 60.0)
        mod_str = datetime.fromtimestamp(mtime).strftime("%Y-%m-%d %H:%M:%S")
        return EELogStatus(
            exists=target.is_file(),
            path=target,
            size_bytes=int(st.st_size),
            age_minutes=age_min,
            modified_str=mod_str,
        )
    except OSError:
        return EELogStatus(exists=False, path=target)


def is_relic_reward_trigger_line(line: str) -> bool:
    """Return True ONLY when a Warframe `EE.log` line signals the actual Void Relic reward screen.

    Strictly rejects mission-entry asset preloads (`Resloader ... ProjectionRewardChoice.swf starting`),
    generic SWF creation (`Created /Lotus/Interface/ProjectionRewardChoice.swf` which also fires during
    in-mission endless next-relic selection), countdown finish (`Selection countdown done`), and screen
    teardown (`Relic reward screen shut down` / `Relic timer closed`).
    """
    if not line:
        return False
    low = line.lower()
    # Explicitly ignore asset preloads, screen teardown, countdown end, and in-mission relic picker lines
    if any(
        neg in low
        for neg in (
            "resloader",
            "unload",
            "destroy",
            "closing",
            "closed",
            "shut down",
            "shutdown",
            "selection countdown done",
            "relic timer closed",
        )
    ):
        return False
    # Canonical WFInfo triggers emitted strictly when Void Fissure rewards actually populate/unlock:
    # 1. `Script [Info]: ProjectionRewardChoice.lua: Got rewards` (or `... Got rewards`)
    if "got rewards" in low:
        return True
    # 2. `Script [Info]: ProjectionRewardChoice.lua: Pause countdown done`
    if "pause countdown done" in low:
        return True
    return False


def parse_whisper_line(line: str) -> Optional[str]:
    """Extract sender player name from a Warframe `EE.log` private whisper line, or None.

    Warframe writes `ChatRedux::AddTab: Adding tab with channel name: F<PlayerName> to index <N>`
    when a new private whisper tab is opened. Public/clan/squad/relay system channels are excluded.
    """
    if not line:
        return None
    raw_chan = ""
    m = _WHISPER_ADDTAB_RE.search(line)
    if m:
        raw_chan = m.group(1).strip()
    else:
        m_alt = _WHISPER_ALT_RE.search(line)
        if m_alt:
            raw_chan = m_alt.group(1).strip()
        else:
            return None

    # Strip trailing console/PC platform icon glyphs (Unicode PUA U+E000..U+F8FF)
    cleaned = _PLATFORM_GLYPH_RE.sub("", raw_chan).strip().strip("'\"")
    if not cleaned:
        return None

    low = cleaned.lower()
    if low in _SYSTEM_CHANNEL_NAMES:
        return None
    if _SYSTEM_CHANNEL_CODE_RE.match(cleaned):
        return None
    if _OBJECT_ID_CHANNEL_RE.match(cleaned) or _SQUAD_ID_CHANNEL_RE.match(cleaned):
        return None

    # Warframe prefixes private whisper channel tabs in `ChatRedux::AddTab` with leading 'F'
    # (e.g. `FTennoBuyer` -> `TennoBuyer`, `FFaker` -> `Faker`)
    if m is not None and len(cleaned) >= 2 and cleaned[0] == "F" and cleaned[1] not in ("_", " "):
        candidate = cleaned[1:].strip()
        if candidate and candidate.lower() not in _SYSTEM_CHANNEL_NAMES:
            return candidate

    return cleaned if len(cleaned) >= 2 else None


class EELogTailReader:
    """Stateless, non-locking read-only tail reader for `EE.log`.

    Never holds an open file descriptor between polls so Warframe can freely write,
    rotate, or truncate `EE.log` on restart without any sharing conflict.
    """

    def __init__(self, log_path: Optional[Path] = None) -> None:
        self._path: Path = Path(log_path) if log_path is not None else resolve_default_ee_log_path()
        self._offset: int = 0
        self._last_size: int = -1
        self._last_mtime_ns: int = -1
        self._carry: str = ""
        self._initialized: bool = False

    @property
    def path(self) -> Path:
        return self._path

    def reset_to_end(self) -> None:
        """Seek logically to current EOF so historical log lines never trigger false positives."""
        self._carry = ""
        try:
            st = self._path.stat()
            self._offset = int(st.st_size)
            self._last_size = int(st.st_size)
            self._last_mtime_ns = int(st.st_mtime_ns)
            self._initialized = True
        except OSError:
            self._offset = 0
            self._last_size = -1
            self._last_mtime_ns = -1
            self._initialized = False

    def poll_new_lines(self) -> List[str]:
        """Return newly appended complete lines since last poll, or `[]` if unchanged/missing."""
        try:
            st = self._path.stat()
        except OSError:
            self._initialized = False
            self._last_size = -1
            self._last_mtime_ns = -1
            self._offset = 0
            self._carry = ""
            return []

        cur_size = int(st.st_size)
        cur_mtime = int(st.st_mtime_ns)

        # First time file appears after startup -> start tailing from current EOF
        if not self._initialized:
            self._offset = cur_size
            self._last_size = cur_size
            self._last_mtime_ns = cur_mtime
            self._initialized = True
            return []

        # Fast path: file untouched -> zero file open, zero disk read
        if cur_size == self._last_size and cur_mtime == self._last_mtime_ns:
            return []

        # Warframe restarted & truncated EE.log -> resume cleanly from byte 0
        if cur_size < self._offset:
            self._offset = 0
            self._carry = ""

        if cur_size <= self._offset:
            self._last_size = cur_size
            self._last_mtime_ns = cur_mtime
            return []

        to_read = min(cur_size - self._offset, MAX_READ_CHUNK_BYTES)
        try:
            with self._path.open("rb") as fh:
                fh.seek(self._offset)
                chunk = fh.read(to_read)
        except OSError:
            return []

        if not chunk:
            return []

        self._offset += len(chunk)
        self._last_size = cur_size
        self._last_mtime_ns = cur_mtime

        text = self._carry + chunk.decode("utf-8", errors="replace")
        parts = text.splitlines(keepends=True)
        complete_lines: List[str] = []
        self._carry = ""
        for p in parts:
            if p.endswith(("\n", "\r")):
                complete_lines.append(p.rstrip("\r\n"))
            else:
                self._carry = p
        return complete_lines


class EELogRelicWatcher(QObject):
    """Read-only QTimer-driven `EE.log` watcher for Relic auto-recognition and Whisper popups."""

    relic_screen_triggered = pyqtSignal(str)
    whisper_received = pyqtSignal(str, str)  # (player_name, raw_line)

    def __init__(
        self,
        log_path: Optional[Path] = None,
        *,
        poll_interval_ms: int = DEFAULT_POLL_INTERVAL_MS,
        capture_delay_ms: int = DEFAULT_CAPTURE_DELAY_MS,
        cooldown_sec: float = DEFAULT_TRIGGER_COOLDOWN_SEC,
        whisper_debounce_sec: float = DEFAULT_WHISPER_DEBOUNCE_SEC,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._reader = EELogTailReader(log_path)
        self._enabled: bool = False
        self._whisper_enabled: bool = False
        self._cooldown_sec: float = max(1.0, float(cooldown_sec))
        self._whisper_debounce_sec: float = max(0.5, float(whisper_debounce_sec))
        self._last_trigger_ts: float = 0.0
        self._silence_until_ts: float = 0.0
        self._pending_reason: str = ""
        self._recent_whispers: Dict[str, float] = {}

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(max(100, int(poll_interval_ms)))
        self._poll_timer.timeout.connect(self._on_poll_tick)

        self._delay_timer = QTimer(self)
        self._delay_timer.setSingleShot(True)
        self._delay_timer.setInterval(max(0, int(capture_delay_ms)))
        self._delay_timer.timeout.connect(self._on_delay_elapsed)

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    @property
    def is_whisper_enabled(self) -> bool:
        return self._whisper_enabled

    @property
    def is_polling_active(self) -> bool:
        return self._enabled or self._whisper_enabled

    @property
    def log_path(self) -> Path:
        return self._reader.path

    @property
    def capture_delay_ms(self) -> int:
        return int(self._delay_timer.interval())

    @property
    def is_silenced(self) -> bool:
        return time.monotonic() < self._silence_until_ts

    @property
    def silence_remaining_sec(self) -> float:
        return max(0.0, self._silence_until_ts - time.monotonic())

    def silence_after_success(self, duration_sec: float = DEFAULT_POST_SUCCESS_SILENCE_SEC) -> None:
        """Suppress auto-triggers for `duration_sec` (default 20s) after a successful auto-capture."""
        if self._delay_timer.isActive():
            self._delay_timer.stop()
        self._pending_reason = ""
        dur = max(0.0, float(duration_sec))
        self._silence_until_ts = max(self._silence_until_ts, time.monotonic() + dur)

    def set_capture_delay_ms(self, delay_ms: int) -> None:
        clamped = max(300, min(3000, int(delay_ms)))
        self._delay_timer.setInterval(clamped)

    def set_log_path(self, custom_path: Optional[Union[str, Path]] = "") -> None:
        raw = str(custom_path).strip() if custom_path is not None else ""
        target = Path(raw) if raw else resolve_default_ee_log_path()
        if target == self._reader.path:
            return
        self._reader = EELogTailReader(target)
        if self.is_polling_active:
            self._reader.reset_to_end()

    def _sync_poll_timer(self, *, was_active: bool) -> None:
        now_active = self.is_polling_active
        if now_active and not was_active:
            self._reader.reset_to_end()
            self._poll_timer.start()
        elif not now_active:
            if self._poll_timer.isActive():
                self._poll_timer.stop()

    def set_enabled(self, enabled: bool) -> None:
        want = bool(enabled)
        if want == self._enabled:
            return
        was_active = self.is_polling_active
        self._enabled = want
        if not want:
            if self._delay_timer.isActive():
                self._delay_timer.stop()
            self._pending_reason = ""
            self._silence_until_ts = 0.0
        self._sync_poll_timer(was_active=was_active)

    def set_whisper_enabled(self, enabled: bool) -> None:
        want = bool(enabled)
        if want == self._whisper_enabled:
            return
        was_active = self.is_polling_active
        self._whisper_enabled = want
        if not want:
            self._recent_whispers.clear()
        self._sync_poll_timer(was_active=was_active)

    def notify_manual_capture(self) -> None:
        """Called when user manually presses F9 for Relic capture; lifts 20s auto-silence and prevents imminent duplicate auto-trigger."""
        if self._delay_timer.isActive():
            self._delay_timer.stop()
        self._pending_reason = ""
        self._silence_until_ts = 0.0
        self._last_trigger_ts = time.monotonic()

    def stop(self) -> None:
        self._enabled = False
        self._whisper_enabled = False
        if self._poll_timer.isActive():
            self._poll_timer.stop()
        if self._delay_timer.isActive():
            self._delay_timer.stop()
        self._pending_reason = ""
        self._silence_until_ts = 0.0
        self._recent_whispers.clear()

    def _on_poll_tick(self) -> None:
        if not self.is_polling_active:
            return
        lines = self._reader.poll_new_lines()
        if not lines:
            return
        now = time.monotonic()

        # 1. Whisper notifications (never blocked by Relic auto-capture silence!)
        if self._whisper_enabled:
            for ln in lines:
                sender = parse_whisper_line(ln)
                if sender:
                    key = sender.lower()
                    prev_ts = self._recent_whispers.get(key, 0.0)
                    if (now - prev_ts) >= self._whisper_debounce_sec:
                        self._recent_whispers[key] = now
                        self.whisper_received.emit(sender, ln.strip()[:220])
            # Trim stale debounce entries
            if len(self._recent_whispers) > 64:
                self._recent_whispers = {
                    k: ts for k, ts in self._recent_whispers.items() if (now - ts) < 60.0
                }

        # 2. Void Relic reward choice auto-trigger
        if not self._enabled:
            return
        # Drain & discard log lines during post-success silence so stale lines never fire retroactively
        if now < self._silence_until_ts:
            return
        matched_line = ""
        for ln in lines:
            if is_relic_reward_trigger_line(ln):
                matched_line = ln.strip()
                break
        if not matched_line:
            return

        if self._delay_timer.isActive():
            return
        if self._last_trigger_ts > 0.0 and (now - self._last_trigger_ts) < self._cooldown_sec:
            return

        self._last_trigger_ts = now
        self._pending_reason = matched_line[:160]
        self._delay_timer.start()

    def _on_delay_elapsed(self) -> None:
        if not self._enabled or time.monotonic() < self._silence_until_ts:
            self._pending_reason = ""
            return
        reason = self._pending_reason or "EE.log"
        self._pending_reason = ""
        self.relic_screen_triggered.emit(reason)
