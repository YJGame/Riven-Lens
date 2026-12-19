"""Strictly read-only Warframe `EE.log` tail watcher for Relic auto-recognition, trade whispers,
squad/dojo alerts, IGN discovery, and background game-state hibernation.

Design & Compliance Guarantees:
  - Pure read-only shared file tailing (`FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE`
    on Windows, standard read-only open on POSIX; never locks or modifies `EE.log`).
  - Zero process memory access, zero DLL injection, zero simulated input.
  - Zero idle CPU: only calls `os.stat()` when enabled; skips file open completely when
    file size & mtime have not changed; stops all timers when disabled.
  - Safe animation delay (`1.0s` default) + cooldown (`12s`) prevents duplicate triggers
    when Warframe emits multiple log lines for the same Void Fissure reward screen.
  - Fail-silent fallback: if `EE.log` does not exist or DE changes log keywords in the
    future, it simply stays quiet while manual F9 capture continues working normally.
"""

from __future__ import annotations

import codecs
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import BinaryIO, Dict, List, Optional, Tuple, Union

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

DEFAULT_POLL_INTERVAL_MS = 100
IDLE_ROTATION_CHECK_INTERVAL_SEC = 0.5   # Fast path identity / recreation check when idle
DEFAULT_CAPTURE_DELAY_MS = 1000   # Wait 1.0s (within 0.8~1.2s) for 4 reward cards to animate in
DEFAULT_TRIGGER_COOLDOWN_SEC = 12.0
DEFAULT_POST_SUCCESS_SILENCE_SEC = 20.0  # Stay silent 20s after auto-capture succeeds unless manually triggered
DEFAULT_WHISPER_DEBOUNCE_SEC = 3.0
DEFAULT_SQUAD_DEBOUNCE_SEC = 3.0
DEFAULT_MISSION_PREWARM_DEBOUNCE_SEC = 10.0
DEFAULT_LOADING_FAILSAFE_MS = 45_000     # Auto-wake if loading end line is ever missed
MAX_READ_CHUNK_BYTES = 262_144           # 256 KB cap per poll tick
MAX_IGN_HEAD_PROBE_BYTES = 524_288       # 512 KB head scan for login IGN

_PLATFORM_GLYPH_RE = re.compile(r"[\ue000-\uf8ff]+")
_SYSTEM_CHANNEL_CODE_RE = re.compile(r"^[A-Z]_[A-Za-z0-9_]+$")
_OBJECT_ID_CHANNEL_RE = re.compile(r"^[CASDHU][0-9a-f]{12,}$", re.IGNORECASE)
_SQUAD_ID_CHANNEL_RE = re.compile(r"^(?:S|Sq|Squad)[_-]?[0-9a-f]{8,}$", re.IGNORECASE)
_HEX_ONLY_RE = re.compile(r"^[0-9a-f]{16,}$", re.IGNORECASE)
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
        "host",
        "local",
        "server",
        "none",
        "null",
        "unknown",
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

# --- Whisper regexes ---
_WHISPER_ADDTAB_RE = re.compile(
    r"ChatRedux::AddTab:\s*Adding tab with channel name:\s*(.+?)\s+to index\b",
    re.IGNORECASE,
)
_WHISPER_WITH_MSG_RE = re.compile(
    r"(?:Received\s+whisper\s+from\s+|Whisper\s+from\s+|ChatRedux::OnWhisper[^:]*:\s*(?:from\s+)?|"
    r"\[Whisper\]\s*)"
    r"(?P<player>[^\s,;:()\[\]<>\"']+)"
    r"(?:\s*[:\-]\s*(?P<msg>.+))?$",
    re.IGNORECASE,
)
_WHISPER_ADDMESSAGE_RE = re.compile(
    r"ChatRedux::AddMessage[^:]*:.*?\bchannel(?:\s+name)?\s*[:=]\s*F(?P<player>[^\s,;:()\[\]<>\"']+)"
    r".*?\b(?:msg|message|text)\s*[:=]\s*(?P<msg>.+)$",
    re.IGNORECASE,
)

# --- Player IGN discovery regexes ---
_IGN_LOGGED_IN_RE = re.compile(
    r"\bLogged\s+in\s+(?:as\s+)?(?P<ign>[^\s()\[\],;:\r\n]+?)(?:\s*\([0-9a-f]{12,}\)|\s*$)",
    re.IGNORECASE,
)
_IGN_ACCOUNT_RE = re.compile(
    r"(?:Current\s+user|AccountName|UserName)\s*[:=]\s*['\"]?(?P<ign>[^\s()\[\],;:'\"\r\n]{2,32})",
    re.IGNORECASE,
)

# --- Squad invite / player join / dojo visitor regexes ---
_SQUAD_INVITE_RE_LIST = (
    re.compile(
        r"(?:Received\s+(?:a\s+)?(?:squad\s+|session\s+)?invit(?:e|ation)\s+from|"
        r"Invit(?:e|ation)\s+received\s+from|"
        r"SquadInvite\s+from|"
        r"OnInviteReceived[^:]*:\s*(?:from\s+)?)"
        r"\s*['\"]?(?P<player>[^\s,;:()\[\]<>\"']+)['\"]?",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?P<player>[A-Za-z0-9_.\-\u4e00-\u9fff]{2,32})[\ue000-\uf8ff]*\s+"
        r"(?:has\s+)?invited\s+you\s+to\s+(?:a\s+|their\s+)?(?:squad|session|mission|dojo)\b",
        re.IGNORECASE,
    ),
)

_DOJO_JOIN_RE_LIST = (
    re.compile(
        r"Dojo::OnPlayer(?:Entered|Joined)\s*[:(]\s*['\"]?(?P<player>[^\s,;:()\[\]<>\"']+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:Player\s+)?['\"]?(?P<player>[A-Za-z0-9_.\-\u4e00-\u9fff]{2,32})[\ue000-\uf8ff]*['\"]?\s+"
        r"(?:has\s+)?(?:entered|joined)\s+(?:the\s+)?dojo\b",
        re.IGNORECASE,
    ),
)

_SQUAD_JOIN_RE_LIST = (
    re.compile(
        r"(?:(?:Session|Squad|Game)::)?OnPlayerJoined\s*[:(]\s*['\"]?(?P<player>[^\s,;:()\[\]<>\"']+)",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:Adding\s+player|Player\s+joined\s*:)\s*['\"]?(?P<player>[^\s,;:()\[\]<>\"']+)"
        r"(?:\s+to\s+(?:session|squad))?",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?:Client|Player)\s+['\"]?(?P<player>[^\s,;:()\[\]<>\"']+)['\"]?\s+"
        r"(?:has\s+joined|joined\s+(?:the\s+)?(?:squad|session)|connected\s+to\s+session)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"(?P<player>[A-Za-z0-9_.\-\u4e00-\u9fff]{2,32})[\ue000-\uf8ff]*\s+"
        r"(?:has\s+)?joined\s+(?:the\s+)?(?:squad|session)\b",
        re.IGNORECASE,
    ),
)

# --- Game restart header & loading state markers ---
_GAME_RESTART_MARKERS = (
    "sys [info]: current time:",
    "sys [info]: build label:",
    "evolution engine",
    "--- warframe",
    "sys [info]: main thread",
)

_LOADING_ENTER_MARKERS = (
    "created /lotus/interface/loading.swf",
    "level loader: loading",
    "loading /lotus/levels/",
    "sys [info]: startloading",
    "game [info]: starting load",
    "sys [info]: loading screen",
    "game [info]: traveling to",
    "hostmigration",
)

_LOADING_EXIT_MARKERS = (
    "unloading /lotus/interface/loading.swf",
    "destroy /lotus/interface/loading.swf",
    "destroyed /lotus/interface/loading.swf",
    "level loaded",
    "finished loading",
    "done loading",
    "onlevelloaded",
    "endloading",
    "zone loaded",
    "loading.lua: finished",
    "entered dojo",
)


@dataclass
class EELogStatus:
    exists: bool
    path: Path
    size_bytes: int = 0
    age_minutes: Optional[float] = None
    modified_str: str = ""


@dataclass(frozen=True)
class WhisperEvent:
    """Structured incoming Warframe private whisper parsed from `EE.log`."""

    player: str
    message: str = ""
    raw_line: str = ""


@dataclass(frozen=True)
class SquadEvent:
    """Structured squad invite / player join / dojo visitor event parsed from `EE.log`."""

    kind: str       # "invite_received" | "player_joined" | "dojo_joined"
    player: str
    raw_line: str = ""


def _open_readonly_shared(path: Path) -> BinaryIO:
    """Open `EE.log` strictly read-only with Windows `FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE`.

    Guarantees zero file-locking interference while Warframe actively writes, rotates, or
    truncates `EE.log`. Falls back gracefully to standard `open(..., 'rb')` on POSIX or error.
    """
    if sys.platform == "win32":
        try:
            import ctypes
            import msvcrt

            GENERIC_READ = 0x80000000
            FILE_SHARE_READ = 0x00000001
            FILE_SHARE_WRITE = 0x00000002
            FILE_SHARE_DELETE = 0x00000004
            OPEN_EXISTING = 3
            FILE_ATTRIBUTE_NORMAL = 0x00000080
            INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value

            kernel32 = ctypes.windll.kernel32
            kernel32.CreateFileW.argtypes = [
                ctypes.c_wchar_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_void_p,
                ctypes.c_uint32,
                ctypes.c_uint32,
                ctypes.c_void_p,
            ]
            kernel32.CreateFileW.restype = ctypes.c_void_p
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle.restype = ctypes.c_int
            handle = kernel32.CreateFileW(
                str(path),
                GENERIC_READ,
                FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                None,
                OPEN_EXISTING,
                FILE_ATTRIBUTE_NORMAL,
                None,
            )
            if handle is not None and handle != INVALID_HANDLE_VALUE:
                try:
                    fd = msvcrt.open_osfhandle(int(handle), os.O_RDONLY | os.O_BINARY)
                except Exception:
                    kernel32.CloseHandle(ctypes.c_void_p(handle))
                    raise
                try:
                    return os.fdopen(fd, "rb", buffering=0)
                except Exception:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
                    raise
        except Exception:
            pass
    return path.open("rb", buffering=0)


def _clean_player_token(raw: str) -> Optional[str]:
    """Sanitize a Warframe player name extracted from `EE.log` and filter system/ID tokens."""
    if not raw:
        return None
    cleaned = _PLATFORM_GLYPH_RE.sub("", raw).strip().strip("'\"()[]<>.,;:")
    if len(cleaned) < 2 or len(cleaned) > 36:
        return None
    low = cleaned.lower()
    if low in _SYSTEM_CHANNEL_NAMES:
        return None
    if _SYSTEM_CHANNEL_CODE_RE.match(cleaned):
        return None
    if _OBJECT_ID_CHANNEL_RE.match(cleaned) or _SQUAD_ID_CHANNEL_RE.match(cleaned):
        return None
    if _HEX_ONLY_RE.match(cleaned) or cleaned.isdigit():
        return None
    return cleaned


def resolve_default_ee_log_path() -> Path:
    """Return standard Warframe `EE.log` path (Windows `%LOCALAPPDATA%` or macOS CrossOver/Whisky/Wine bottles)."""
    local_app = os.environ.get("LOCALAPPDATA", "").strip()
    if local_app:
        return Path(local_app) / "Warframe" / "EE.log"
    if sys.platform == "darwin":
        home = Path.home()
        bottle_globs = (
            home / "Library" / "Application Support" / "CrossOver" / "Bottles",
            home / "Library" / "Containers" / "com.isaacmarovitz.Whisky" / "Bottles",
            home / ".wine",
        )
        candidates: List[Path] = []
        for base in bottle_globs:
            if not base.is_dir():
                continue
            try:
                if base.name == ".wine":
                    candidates.extend(base.glob("drive_c/users/*/AppData/Local/Warframe/EE.log"))
                else:
                    candidates.extend(base.glob("*/drive_c/users/*/AppData/Local/Warframe/EE.log"))
            except OSError:
                continue
        existing = [p for p in candidates if p.is_file()]
        if existing:
            try:
                existing.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            except OSError:
                pass
            return existing[0]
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

    Covers solo/squad standard fissures, multi-round endless fissures, and Railjack Void Storms.
    Strictly rejects mission-entry asset preloads (`Resloader ... ProjectionRewardChoice.swf starting`),
    generic SWF creation (`Created /Lotus/Interface/ProjectionRewardChoice.swf` which also fires during
    in-mission endless next-relic selection), countdown finish (`Selection countdown done`), and screen
    teardown (`Relic reward screen shut down` / `Relic timer closed`).
    """
    if not line:
        return False
    low = line.lower()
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
    if "got rewards" in low:
        return True
    if "pause countdown done" in low:
        return True
    if "projectionrewardchoice" in low and any(
        kw in low
        for kw in (
            "showing rewards",
            "displaying rewards",
            "onrewardsreceived",
        )
    ):
        return True
    return False


def is_relic_screen_closed_line(line: str) -> bool:
    """Return True when `EE.log` signals that a Void Relic reward selection round has finished/closed.

    NOTE: `ProjectionsCountdown.lua: Relic timer closed` is intentionally EXCLUDED because Warframe
    also emits it RIGHT BEFORE `Got rewards` (when closing the squad-sync pre-countdown).
    """
    if not line:
        return False
    low = line.lower()
    return any(
        marker in low
        for marker in (
            "relic reward screen shut down",
            "selection countdown done",
            "unloading /lotus/interface/projectionrewardchoice.swf",
            "destroy /lotus/interface/projectionrewardchoice.swf",
            "destroyed /lotus/interface/projectionrewardchoice.swf",
        )
    )


_SAFE_ZONE_LEVEL_MARKERS = (
    "/playership/",
    "/liset/",
    "/orbiter/",
    "/driftercamp/",
    "/backroom/",
    "/mallhub/",
    "/1999hub/",
    "/hub/",
    "/relay/",
    "/clandojo/",
    "/dojo/",
    "/ironwake/",
    "/maroo",
    "/cetus/",
    "/solarisunitedhub/",
    "/necralisk/",
    "/chrysalith/",
    "/sanctumanatomica/",
    "solarmap",
)

_SAFE_ZONE_UI_MARKERS = (
    "entered dojo",
    "lotushub hmsg_join",
    "solarmaptau.level",
    "solarmap.level",
    "created /lotus/interface/radialsolarmaplite.swf",
    "created /lotus/interface/taustarchartbutton.swf",
    "created /lotus/interface/inventory.swf",
    "created /lotus/interface/foundry.swf",
    "created /lotus/interface/voidprojection.swf",
    "created /lotus/interface/voidrelicrefinement.swf",
    "created /lotus/interface/ducatkiosk.swf",
    "created /lotus/interface/barokiteer.swf",
    "created /lotus/interface/trading.swf",
    "mapredux.lua: starchartprogress",
)

_LEVEL_TRANSITION_RE = re.compile(
    r"(?:sys\s+\[info\]:\s+(?:client\s+finished\s+)?loading|level\s+loader:\s+loading|"
    r"starting\s+new\s+background\s+region:|regionmgrimpl::setlevel|"
    r"game\s+successfully\s+connected\s+to:)\s+"
    r"(?P<level>/lotus/levels/[^\s,;]+)",
    re.IGNORECASE,
)

MAX_ZONE_TAIL_PROBE_BYTES = 262_144  # 256 KB tail scan on startup to restore in_mission accurately


def parse_mission_zone_line(line: str) -> Optional[bool]:
    """Return True when entering a combat mission level, False when in a safe hub/orbiter/starchart, or None.

    Ignores sub-tile `Spot-loading` lines so endless missions stay continuously in `in_mission=True`.
    """
    if not line:
        return None
    low = line.lower()
    if "spot-loading" in low or "resloader" in low or "unloading" in low:
        return None
    if any(marker in low for marker in _SAFE_ZONE_UI_MARKERS):
        return False
    m = _LEVEL_TRANSITION_RE.search(line)
    if not m:
        return None
    level_path = m.group("level").lower()
    if any(marker in level_path for marker in _SAFE_ZONE_LEVEL_MARKERS):
        return False
    return True


def probe_initial_mission_zone_from_ee_log(
    custom_path: Optional[Union[str, Path]] = "",
    *,
    max_tail_bytes: int = MAX_ZONE_TAIL_PROBE_BYTES,
) -> bool:
    """Scan the tail of `EE.log` (read-only shared) to restore accurate `in_mission` state at startup.

    - Last level/zone transition is Orbiter / Hub / Dojo / Backroom / Star Chart -> `False` (hibernated).
    - Last level/zone transition is a combat mission -> `True` (mid-mission seamless attach).
    - Missing `EE.log` or no zone marker in tail -> `False` (never poll blindly in menus/Orbiter).
    """
    raw = str(custom_path).strip() if custom_path is not None else ""
    target = Path(raw) if raw else resolve_default_ee_log_path()
    try:
        if not target.is_file():
            return False
        with _open_readonly_shared(target) as fh:
            fh.seek(0, os.SEEK_END)
            size = int(fh.tell())
            read_len = min(size, max(4096, int(max_tail_bytes)))
            if read_len <= 0:
                return False
            fh.seek(size - read_len, os.SEEK_SET)
            chunk = fh.read(read_len)
    except OSError:
        return False

    if not chunk:
        return False
    last_zone: Optional[bool] = None
    for ln in chunk.decode("utf-8", errors="replace").splitlines():
        z = parse_mission_zone_line(ln)
        if z is not None:
            last_zone = z
    return bool(last_zone) if last_zone is not None else False


def is_mission_or_fissure_entry_line(line: str) -> bool:
    """Return True when `EE.log` indicates entering a mission/fissure so OCR can pre-warm silently."""
    if not line:
        return False
    if parse_mission_zone_line(line) is True:
        return True
    low = line.lower()
    return any(
        marker in low
        for marker in (
            "projectionrewardchoice.swf",
            "voidfissure",
            "voidstorm",
        )
    )


def parse_whisper_event(line: str) -> Optional[WhisperEvent]:
    """Extract `(player, message, raw_line)` from a Warframe `EE.log` private whisper line, or None.

    Supports both tab-creation lines (`ChatRedux::AddTab: ... channel name: F<Player>`)
    and message-bearing whisper lines (`Received whisper from <Player>: <Message>` /
    `Whisper from <Player>: <Message>` / `ChatRedux::AddMessage` / `[Whisper] <Player>: <Message>`).
    """
    if not line:
        return None

    m_tab = _WHISPER_ADDTAB_RE.search(line)
    if m_tab:
        raw_chan = m_tab.group(1).strip()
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
        # Warframe prefixes private whisper channel tabs with leading 'F'
        if len(cleaned) >= 2 and cleaned[0] == "F" and cleaned[1] not in ("_", " "):
            candidate = cleaned[1:].strip()
            if candidate and candidate.lower() not in _SYSTEM_CHANNEL_NAMES:
                return WhisperEvent(player=candidate, message="", raw_line=line.strip())
        if len(cleaned) >= 2:
            return WhisperEvent(player=cleaned, message="", raw_line=line.strip())
        return None

    m_addmsg = _WHISPER_ADDMESSAGE_RE.search(line)
    if m_addmsg:
        player = _clean_player_token(m_addmsg.group("player"))
        if player:
            msg = (m_addmsg.group("msg") or "").strip()
            return WhisperEvent(player=player, message=msg, raw_line=line.strip())

    m_msg = _WHISPER_WITH_MSG_RE.search(line)
    if m_msg:
        player = _clean_player_token(m_msg.group("player"))
        if player:
            msg = (m_msg.group("msg") or "").strip()
            return WhisperEvent(player=player, message=msg, raw_line=line.strip())

    return None


def parse_whisper_line(line: str) -> Optional[str]:
    """Backwards-compatible helper returning only the whisper sender name, or None."""
    ev = parse_whisper_event(line)
    return ev.player if ev is not None else None


def parse_ign_line(line: str) -> Optional[str]:
    """Extract the local logged-in Warframe player's IGN from a client startup/login `EE.log` line."""
    if not line:
        return None
    low = line.lower()
    if "logged in" not in low and "current user" not in low and "accountname" not in low and "username" not in low:
        return None
    for rx in (_IGN_LOGGED_IN_RE, _IGN_ACCOUNT_RE):
        m = rx.search(line)
        if m:
            ign = _clean_player_token(m.group("ign"))
            if ign and ign.lower() not in ("to", "from", "with", "into", "successfully", "failed", "error"):
                return ign
    return None


def probe_ign_from_ee_log(
    custom_path: Optional[Union[str, Path]] = "",
    *,
    max_head_bytes: int = MAX_IGN_HEAD_PROBE_BYTES,
) -> Optional[str]:
    """Scan the startup head of `EE.log` (read-only shared) to discover the logged-in IGN silently."""
    raw = str(custom_path).strip() if custom_path is not None else ""
    target = Path(raw) if raw else resolve_default_ee_log_path()
    try:
        if not target.is_file():
            return None
        with _open_readonly_shared(target) as fh:
            chunk = fh.read(max(4096, int(max_head_bytes)))
    except OSError:
        return None

    if not chunk:
        return None
    found: Optional[str] = None
    for ln in chunk.decode("utf-8", errors="replace").splitlines():
        ign = parse_ign_line(ln)
        if ign:
            found = ign
    return found


def parse_squad_event(line: str, *, local_ign: str = "") -> Optional[SquadEvent]:
    """Parse squad invite received / player joined squad / visitor entered dojo lines from `EE.log`."""
    if not line:
        return None
    low = line.lower()
    # Fast pre-filter to skip 99.9% of unrelated engine log lines in O(1)
    if not any(kw in low for kw in ("invit", "join", "dojo", "adding player", "connected to session")):
        return None

    local_low = _PLATFORM_GLYPH_RE.sub("", local_ign or "").strip().lower()

    for rx in _SQUAD_INVITE_RE_LIST:
        m = rx.search(line)
        if m:
            player = _clean_player_token(m.group("player"))
            if player and (not local_low or player.lower() != local_low):
                return SquadEvent(kind="invite_received", player=player, raw_line=line.strip())

    for rx in _DOJO_JOIN_RE_LIST:
        m = rx.search(line)
        if m:
            player = _clean_player_token(m.group("player"))
            if player and (not local_low or player.lower() != local_low):
                return SquadEvent(kind="dojo_joined", player=player, raw_line=line.strip())

    for rx in _SQUAD_JOIN_RE_LIST:
        m = rx.search(line)
        if m:
            player = _clean_player_token(m.group("player"))
            if player and (not local_low or player.lower() != local_low):
                return SquadEvent(kind="player_joined", player=player, raw_line=line.strip())

    return None


def is_game_restart_header_line(line: str) -> bool:
    """Return True when a line represents a fresh Warframe engine startup header."""
    if not line:
        return False
    low = line.lower()
    return any(marker in low for marker in _GAME_RESTART_MARKERS)


def parse_loading_state_line(line: str) -> Optional[bool]:
    """Return True when entering a loading screen, False when loading finishes, or None."""
    if not line:
        return None
    low = line.lower()
    if "resloader" in low:
        return None
    if any(marker in low for marker in _LOADING_EXIT_MARKERS):
        return False
    if any(marker in low for marker in _LOADING_ENTER_MARKERS):
        return True
    return None


class EELogTailReader:
    """Persistent, non-locking read-only shared tail reader for `EE.log`.

    Keeps a read-only shared handle (`FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE`
    on Windows, standard read-only open on POSIX) and reads directly from the OS kernel page
    cache without gating on `os.stat().st_size` (which lags 0.5–1.5s on Windows NTFS while
    Warframe holds `EE.log` open for writing). Automatically detects truncation and log
    recreation/rotation and closes handles cleanly on stop/GC.
    """

    def __init__(
        self,
        log_path: Optional[Path] = None,
        *,
        rotation_check_interval_sec: float = IDLE_ROTATION_CHECK_INTERVAL_SEC,
    ) -> None:
        self._path: Path = Path(log_path) if log_path is not None else resolve_default_ee_log_path()
        self._fh: Optional[BinaryIO] = None
        self._file_id: Optional[Tuple[int, int]] = None
        self._offset: int = 0
        self._last_rotation_check_ts: float = 0.0
        self._rotation_check_interval_sec: float = max(0.0, float(rotation_check_interval_sec))
        self._carry: str = ""
        self._decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self._initialized: bool = False
        self._last_poll_was_reset: bool = False

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    @property
    def path(self) -> Path:
        return self._path

    @property
    def last_poll_was_reset(self) -> bool:
        """True if the most recent `poll_new_lines()` detected file truncation/recreation."""
        return self._last_poll_was_reset

    def close(self) -> None:
        """Safely close any open persistent read-only shared handle."""
        fh = self._fh
        self._fh = None
        self._file_id = None
        if fh is not None:
            try:
                fh.close()
            except Exception:
                pass

    def _open_handle(self, *, seek_end: bool) -> bool:
        """Open persistent shared read-only handle and position at EOF or `self._offset`."""
        self.close()
        fh: Optional[BinaryIO] = None
        try:
            fh = _open_readonly_shared(self._path)
            fst = os.fstat(fh.fileno())
            self._file_id = (int(fst.st_dev), int(fst.st_ino))
            if seek_end:
                fh.seek(0, os.SEEK_END)
                self._offset = int(fh.tell())
            else:
                fh.seek(self._offset, os.SEEK_SET)
            self._fh = fh
            self._initialized = True
            self._last_rotation_check_ts = time.monotonic()
            return True
        except OSError:
            if fh is not None:
                try:
                    fh.close()
                except Exception:
                    pass
            self._fh = None
            self._file_id = None
            return False

    def _decode_chunk_to_lines(self, chunk: bytes) -> List[str]:
        self._offset += len(chunk)
        text = self._carry + self._decoder.decode(chunk, final=False)
        parts = text.splitlines(keepends=True)
        complete_lines: List[str] = []
        self._carry = ""
        for p in parts:
            if p.endswith(("\n", "\r")):
                complete_lines.append(p.rstrip("\r\n"))
            else:
                self._carry = p
        return complete_lines

    def reset_to_end(self) -> None:
        """Seek to current EOF on persistent handle so historical log lines never trigger false positives."""
        self._carry = ""
        self._decoder.reset()
        self._last_poll_was_reset = False
        if not self._open_handle(seek_end=True):
            self._offset = 0
            self._initialized = False

    def poll_new_lines(self) -> List[str]:
        """Return newly appended complete lines since last poll, or `[]` if unchanged/missing."""
        self._last_poll_was_reset = False

        # Ensure persistent read-only shared handle is open
        if self._fh is None:
            was_initialized = self._initialized
            if not self._open_handle(seek_end=not was_initialized):
                self._initialized = False
                self._offset = 0
                self._carry = ""
                self._decoder.reset()
                return []
            if not was_initialized:
                # First time file appears after startup -> start tailing from current EOF
                return []

        # Fast path: verify handle-level EOF first so in-place truncation is caught immediately
        # even if Warframe already wrote fresh bytes smaller than the old offset, then read directly
        # from the OS kernel page cache at self._offset (zero Windows NTFS path stat lag!).
        chunk = b""
        read_failed = False
        truncated = False
        try:
            end_pos = int(self._fh.seek(0, os.SEEK_END))
            if end_pos < self._offset:
                truncated = True
            elif end_pos > self._offset:
                self._fh.seek(self._offset, os.SEEK_SET)
                chunk = self._fh.read(MAX_READ_CHUNK_BYTES)
        except OSError:
            read_failed = True

        if chunk and not truncated:
            return self._decode_chunk_to_lines(chunk)

        if read_failed:
            self.close()
            self._offset = 0
            self._carry = ""
            self._decoder.reset()
            self._last_poll_was_reset = True
            if not self._open_handle(seek_end=False):
                self._initialized = False
                return []
            try:
                chunk = self._fh.read(MAX_READ_CHUNK_BYTES)
            except OSError:
                self.close()
                self._initialized = False
                return []
            if chunk:
                return self._decode_chunk_to_lines(chunk)
            return []

        # Idle path (read returned empty or handle truncated):
        # Low-frequency path stat check (every ~0.5s) detects log deletion / replacement / new inode
        # or creation timestamp change (handles Windows NTFS inode reuse after quick delete+create).
        # CRITICAL: NEVER compare `st.st_size < self._offset` here! On Windows NTFS, directory-entry
        # `Path.stat().st_size` lags behind kernel page-cache reads while Warframe holds `EE.log` open;
        # comparing stale `st.st_size` against `self._offset` causes false truncation resets that rewind
        # to byte 0 and cancel pending relic auto-capture delay timers.
        recreated = False
        now = time.monotonic()
        if not truncated and (now - self._last_rotation_check_ts) >= self._rotation_check_interval_sec:
            self._last_rotation_check_ts = now
            try:
                st = self._path.stat()
            except OSError:
                self.close()
                self._initialized = False
                self._offset = 0
                self._carry = ""
                self._decoder.reset()
                return []
            path_id = (int(st.st_dev), int(st.st_ino))
            if self._file_id is not None and path_id != self._file_id and path_id != (0, 0):
                recreated = True

        if truncated or recreated:
            self.close()
            self._offset = 0
            self._carry = ""
            self._decoder.reset()
            self._last_poll_was_reset = True
            if not self._open_handle(seek_end=False):
                self._initialized = False
                return []
            try:
                chunk = self._fh.read(MAX_READ_CHUNK_BYTES)
            except OSError:
                self.close()
                self._initialized = False
                return []
            if chunk:
                return self._decode_chunk_to_lines(chunk)

        return []


class EELogRelicWatcher(QObject):
    """Read-only QTimer-driven `EE.log` watcher for Relic auto-recognition, whispers,
    squad/dojo notifications, IGN discovery, and background game-state machine."""

    relic_screen_triggered = pyqtSignal(str)
    relic_screen_triggered_detail = pyqtSignal(str, float)  # (reason, hit_perf_counter_ts)
    relic_screen_closed = pyqtSignal(str)                   # (reason) true reward screen exit
    mission_activity_detected = pyqtSignal(str)             # (reason) for silent OCR pre-warming
    mission_zone_changed = pyqtSignal(bool, str)            # (in_mission, reason) True=mission, False=orbiter/hub/dojo
    whisper_received = pyqtSignal(str, str)                # (player_name, raw_line) [backwards compatible]
    whisper_message_received = pyqtSignal(str, str, str)   # (player_name, message_text, raw_line)
    squad_event_received = pyqtSignal(str, str, str)       # (kind, player_name, raw_line)
    ign_detected = pyqtSignal(str)                         # (player_ign)
    game_restarted = pyqtSignal(str)                       # (reason)
    loading_state_changed = pyqtSignal(bool, str)          # (is_loading, reason)

    def __init__(
        self,
        log_path: Optional[Path] = None,
        *,
        poll_interval_ms: int = DEFAULT_POLL_INTERVAL_MS,
        capture_delay_ms: int = DEFAULT_CAPTURE_DELAY_MS,
        cooldown_sec: float = DEFAULT_TRIGGER_COOLDOWN_SEC,
        whisper_debounce_sec: float = DEFAULT_WHISPER_DEBOUNCE_SEC,
        squad_debounce_sec: float = DEFAULT_SQUAD_DEBOUNCE_SEC,
        loading_failsafe_ms: int = DEFAULT_LOADING_FAILSAFE_MS,
        parent: Optional[QObject] = None,
    ) -> None:
        super().__init__(parent)
        self._reader = EELogTailReader(log_path)
        self._enabled: bool = False
        self._whisper_enabled: bool = False
        self._squad_enabled: bool = False
        self._state_machine_enabled: bool = False
        self._cooldown_sec: float = max(1.0, float(cooldown_sec))
        self._whisper_debounce_sec: float = max(0.5, float(whisper_debounce_sec))
        self._squad_debounce_sec: float = max(0.5, float(squad_debounce_sec))
        self._last_trigger_ts: float = 0.0
        self._silence_until_ts: float = 0.0
        self._pending_reason: str = ""
        self._pending_hit_ts: float = 0.0
        self._last_trigger_hit_ts: float = 0.0
        self._last_mission_prewarm_ts: float = 0.0
        self._recent_whispers: Dict[Tuple[str, str], float] = {}
        self._recent_squad_events: Dict[Tuple[str, str], float] = {}
        self._local_ign: str = ""
        self._detected_ign: str = ""
        self._is_loading: bool = False
        self._in_mission: bool = False  # Restored from EE.log tail on start; never blindly poll in Orbiter/StarChart
        self._last_restart_emit_ts: float = 0.0

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(max(100, int(poll_interval_ms)))
        self._poll_timer.timeout.connect(self._on_poll_tick)

        self._delay_timer = QTimer(self)
        self._delay_timer.setSingleShot(True)
        self._delay_timer.setInterval(max(0, int(capture_delay_ms)))
        self._delay_timer.timeout.connect(self._on_delay_elapsed)

        self._loading_failsafe_timer = QTimer(self)
        self._loading_failsafe_timer.setSingleShot(True)
        self._loading_failsafe_timer.setInterval(max(5000, int(loading_failsafe_ms)))
        self._loading_failsafe_timer.timeout.connect(self._on_loading_failsafe_timeout)

    @property
    def is_enabled(self) -> bool:
        return self._enabled

    @property
    def is_whisper_enabled(self) -> bool:
        return self._whisper_enabled

    @property
    def is_squad_enabled(self) -> bool:
        return self._squad_enabled

    @property
    def is_state_machine_enabled(self) -> bool:
        return self._state_machine_enabled

    @property
    def is_loading(self) -> bool:
        return self._is_loading

    @property
    def in_mission(self) -> bool:
        """True when in a combat mission (or unknown fail-open); False in Orbiter/Hub/Dojo/Backroom."""
        return self._in_mission

    def release_round_silence(self, *, grace_sec: float = 0.5) -> None:
        """Shorten residual post-success silence & cooldown when a Relic reward round finishes."""
        now = time.monotonic()
        g = max(0.0, float(grace_sec))
        if self._silence_until_ts > now + g:
            self._silence_until_ts = now + g
        if self._last_trigger_ts > 0.0 and (now - self._last_trigger_ts) < self._cooldown_sec:
            self._last_trigger_ts = max(0.0, now - self._cooldown_sec + g)

    @property
    def detected_ign(self) -> str:
        return self._detected_ign

    @property
    def is_polling_active(self) -> bool:
        return (
            self._enabled
            or self._whisper_enabled
            or self._squad_enabled
            or self._state_machine_enabled
        )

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

    @property
    def last_trigger_hit_ts(self) -> float:
        """High-resolution `time.perf_counter()` timestamp when `EE.log` matched the latest relic trigger."""
        return self._last_trigger_hit_ts

    def clear_trigger_cooldown(self) -> None:
        """Clear cooldown & silence after a failed/empty capture so subsequent triggers are never locked out."""
        self._last_trigger_ts = 0.0
        self._silence_until_ts = 0.0

    def set_local_ign(self, ign: str) -> None:
        self._local_ign = _PLATFORM_GLYPH_RE.sub("", str(ign or "")).strip()

    def probe_current_ign(self) -> Optional[str]:
        """One-shot read-only head probe of current `EE.log` for logged-in IGN."""
        ign = probe_ign_from_ee_log(self._reader.path)
        if ign:
            self._detected_ign = ign
            if not self._local_ign:
                self._local_ign = ign
        return ign

    def silence_after_success(self, duration_sec: float = DEFAULT_POST_SUCCESS_SILENCE_SEC) -> None:
        """Suppress auto-triggers for `duration_sec` (default 20s) after a successful auto-capture."""
        if self._delay_timer.isActive():
            self._delay_timer.stop()
        self._pending_reason = ""
        dur = max(0.0, float(duration_sec))
        self._silence_until_ts = max(self._silence_until_ts, time.monotonic() + dur)

    def reset_session_state(self, reason: str = "GameRestart") -> None:
        """Reset debounce locks, 20s relic silence lock, and loading state after game restart."""
        if self._delay_timer.isActive():
            self._delay_timer.stop()
        self._pending_reason = ""
        self._silence_until_ts = 0.0
        self._last_trigger_ts = 0.0
        self._recent_whispers.clear()
        self._recent_squad_events.clear()
        self._in_mission = False
        self._set_loading_state(False, reason=f"{reason}:reset")

    def _set_loading_state(self, loading: bool, *, reason: str = "") -> None:
        want = bool(loading)
        if want:
            self._loading_failsafe_timer.start()
        else:
            if self._loading_failsafe_timer.isActive():
                self._loading_failsafe_timer.stop()
        if want == self._is_loading:
            return
        self._is_loading = want
        self.loading_state_changed.emit(want, reason)

    def _on_loading_failsafe_timeout(self) -> None:
        if self._is_loading:
            self._set_loading_state(False, reason="LoadingFailsafeTimeout")

    def set_capture_delay_ms(self, delay_ms: int) -> None:
        clamped = max(300, min(3000, int(delay_ms)))
        self._delay_timer.setInterval(clamped)

    def set_log_path(self, custom_path: Optional[Union[str, Path]] = "") -> None:
        raw = str(custom_path).strip() if custom_path is not None else ""
        target = Path(raw) if raw else resolve_default_ee_log_path()
        if target == self._reader.path:
            return
        self._reader.close()
        self._reader = EELogTailReader(target)
        if self.is_polling_active:
            self._reader.reset_to_end()

    def _sync_poll_timer(self, *, was_active: bool) -> None:
        now_active = self.is_polling_active
        if now_active and not was_active:
            self._in_mission = probe_initial_mission_zone_from_ee_log(self._reader.path)
            self._reader.reset_to_end()
            self._poll_timer.start()
        elif not now_active:
            if self._poll_timer.isActive():
                self._poll_timer.stop()
            if self._loading_failsafe_timer.isActive():
                self._loading_failsafe_timer.stop()
            self._reader.close()
            self._is_loading = False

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

    def set_squad_enabled(self, enabled: bool) -> None:
        want = bool(enabled)
        if want == self._squad_enabled:
            return
        was_active = self.is_polling_active
        self._squad_enabled = want
        if not want:
            self._recent_squad_events.clear()
        self._sync_poll_timer(was_active=was_active)

    def set_state_machine_enabled(self, enabled: bool) -> None:
        want = bool(enabled)
        if want == self._state_machine_enabled:
            return
        was_active = self.is_polling_active
        self._state_machine_enabled = want
        if not want:
            self._set_loading_state(False, reason="StateMachineDisabled")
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
        self._squad_enabled = False
        self._state_machine_enabled = False
        if self._poll_timer.isActive():
            self._poll_timer.stop()
        if self._delay_timer.isActive():
            self._delay_timer.stop()
        if self._loading_failsafe_timer.isActive():
            self._loading_failsafe_timer.stop()
        self._pending_reason = ""
        self._silence_until_ts = 0.0
        self._recent_whispers.clear()
        self._recent_squad_events.clear()
        self._reader.close()
        self._is_loading = False

    def _on_poll_tick(self) -> None:
        if not self.is_polling_active:
            return
        lines = self._reader.poll_new_lines()
        file_reset = self._reader.last_poll_was_reset
        now = time.monotonic()

        # 0. Background state machine: detect game restart (file truncated or fresh engine startup header)
        restart_reason = ""
        if file_reset:
            restart_reason = "EELogTruncated"
        elif lines:
            for ln in lines:
                if is_game_restart_header_line(ln):
                    restart_reason = ln.strip()[:120]
                    break
        if restart_reason and (now - self._last_restart_emit_ts) >= 2.0:
            self._last_restart_emit_ts = now
            self.reset_session_state(restart_reason)
            self.game_restarted.emit(restart_reason)

        if not lines:
            return

        # 0b. Background state machine: IGN discovery, Loading screen auto-hibernation, & OCR pre-warm
        for ln in lines:
            ign = parse_ign_line(ln)
            if ign and ign != self._detected_ign:
                self._detected_ign = ign
                if not self._local_ign:
                    self._local_ign = ign
                self.ign_detected.emit(ign)

            load_state = parse_loading_state_line(ln)
            if load_state is not None:
                self._set_loading_state(load_state, reason=ln.strip()[:140])

            zone_state = parse_mission_zone_line(ln)
            if zone_state is not None and zone_state != self._in_mission:
                self._in_mission = zone_state
                self.mission_zone_changed.emit(zone_state, ln.strip()[:140])

            if (
                self._enabled
                and is_mission_or_fissure_entry_line(ln)
                and (
                    self._last_mission_prewarm_ts == 0.0
                    or (now - self._last_mission_prewarm_ts) >= DEFAULT_MISSION_PREWARM_DEBOUNCE_SEC
                )
            ):
                self._last_mission_prewarm_ts = now
                self.mission_activity_detected.emit(ln.strip()[:140])

        # 1. Whisper notifications (never blocked by Relic auto-capture silence!)
        if self._whisper_enabled:
            for ln in lines:
                wev = parse_whisper_event(ln)
                if wev is not None:
                    # Debounce by (player, normalized_message) so a message line arriving right
                    # after AddTab still delivers the trade content, while duplicate lines are filtered.
                    dkey = (wev.player.lower(), wev.message.strip().lower()[:96])
                    prev_ts = self._recent_whispers.get(dkey, 0.0)
                    if (now - prev_ts) >= self._whisper_debounce_sec:
                        self._recent_whispers[dkey] = now
                        raw_short = wev.raw_line[:320]
                        self.whisper_received.emit(wev.player, raw_short)
                        self.whisper_message_received.emit(wev.player, wev.message, raw_short)
            if len(self._recent_whispers) > 64:
                self._recent_whispers = {
                    k: ts for k, ts in self._recent_whispers.items() if (now - ts) < 60.0
                }

        # 1b. Squad invite / player joined / dojo visitor alerts
        if self._squad_enabled:
            active_ign = self._local_ign or self._detected_ign
            for ln in lines:
                sev = parse_squad_event(ln, local_ign=active_ign)
                if sev is not None:
                    dedup_kind = "join" if sev.kind in ("player_joined", "dojo_joined") else sev.kind
                    skey = (dedup_kind, sev.player.lower())
                    prev_ts = self._recent_squad_events.get(skey, 0.0)
                    if (now - prev_ts) >= self._squad_debounce_sec:
                        self._recent_squad_events[skey] = now
                        self.squad_event_received.emit(sev.kind, sev.player, sev.raw_line[:240])
            if len(self._recent_squad_events) > 64:
                self._recent_squad_events = {
                    k: ts for k, ts in self._recent_squad_events.items() if (now - ts) < 60.0
                }

        # 2. Void Relic reward choice auto-trigger
        if not self._enabled:
            return
        # Scan the batch in chronological order to handle buffered/delayed flushes safely:
        #   - If a round's reward screen closed AFTER `Got rewards` in the SAME batch, that
        #     trigger is already expired/stale and MUST be discarded.
        #   - If a previous round closed before a new `Got rewards` (or alone), release residual
        #     silence/cooldown and emit `relic_screen_closed` so endless rounds never lock out.
        last_trigger_idx = -1
        last_trigger_line = ""
        last_close_idx = -1
        last_close_line = ""
        for idx, ln in enumerate(lines):
            if is_relic_reward_trigger_line(ln):
                last_trigger_idx = idx
                last_trigger_line = ln.strip()
            if is_relic_screen_closed_line(ln):
                last_close_idx = idx
                last_close_line = ln.strip()

        if last_close_idx >= 0:
            self.release_round_silence(grace_sec=1.0)
            self.relic_screen_closed.emit(last_close_line[:160])

        # Stale flush guard: trigger line followed by screen-closed line in the same flush batch
        if last_trigger_idx < 0 or (last_close_idx > last_trigger_idx):
            return

        # Drain & discard log lines during post-success silence so stale lines never fire retroactively
        if now < self._silence_until_ts:
            return

        if self._delay_timer.isActive():
            return
        if self._last_trigger_ts > 0.0 and (now - self._last_trigger_ts) < self._cooldown_sec:
            return

        self._last_trigger_ts = now
        self._pending_reason = last_trigger_line[:160]
        self._pending_hit_ts = time.perf_counter()
        self._last_trigger_hit_ts = self._pending_hit_ts
        if self._delay_timer.interval() <= 0:
            self._on_delay_elapsed()
        else:
            self._delay_timer.start()

    def _on_delay_elapsed(self) -> None:
        if not self._enabled or time.monotonic() < self._silence_until_ts:
            self._pending_reason = ""
            return
        reason = self._pending_reason or "EE.log"
        hit_ts = self._pending_hit_ts or time.perf_counter()
        self._pending_reason = ""
        self._pending_hit_ts = 0.0
        self.relic_screen_triggered.emit(reason)
        self.relic_screen_triggered_detail.emit(reason, hit_ts)
