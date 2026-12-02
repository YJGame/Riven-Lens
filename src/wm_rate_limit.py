"""Process-wide Warframe.market API rate limiter & standard HTTP client headers.

All modules in Riven Lens that talk to `api.warframe.market` (Riven auction lookup,
Void Relic/Prime sync, DB sync, whisper anti-tamper order check, My Orders Top-10
prices, and 48h historical volume statistics) MUST share `WM_GLOBAL_RATE_LIMITER`
and `WM_USER_AGENT` to stay strictly under Warframe.market's 3 req/s rate limit
(target <= 2.5 req/s, minimum 400ms spacing between requests).
"""

from __future__ import annotations

import threading
import time
import urllib.parse
from typing import Dict, Optional

WM_USER_AGENT = "RivenLens/3.0 (https://github.com/YJGame/Riven-Lens)"
DEFAULT_WM_RATE_LIMIT_INTERVAL_SEC = 0.40   # >= 400ms spacing (<= 2.5 req/s globally)
DEFAULT_WM_429_COOLDOWN_SEC = 15.0


def is_warframe_market_url(url: str) -> bool:
    """Return True if `url` targets `warframe.market` (including `api.warframe.market`)."""
    try:
        host = (urllib.parse.urlparse(str(url or "")).hostname or "").lower()
    except Exception:
        return False
    return host == "warframe.market" or host.endswith(".warframe.market")


def build_wm_headers(
    *,
    language: Optional[str] = "en",
    platform: str = "pc",
    extra: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    """Build polite, Cloudflare-friendly HTTP headers for `api.warframe.market`."""
    hdrs: Dict[str, str] = {
        "Accept": "application/json",
        "Platform": platform,
        "User-Agent": WM_USER_AGENT,
    }
    if language:
        hdrs["Language"] = language
    if extra:
        hdrs.update(extra)
    return hdrs


class WMRateLimiter:
    """Process-wide cooperative serial rate limiter enforcing <= 2.5 req/s on WM API."""

    def __init__(
        self,
        *,
        min_interval_sec: float = DEFAULT_WM_RATE_LIMIT_INTERVAL_SEC,
        cooldown_429_sec: float = DEFAULT_WM_429_COOLDOWN_SEC,
    ) -> None:
        self._min_interval_sec = max(0.0, float(min_interval_sec))
        self._cooldown_429_sec = max(1.0, float(cooldown_429_sec))
        self._lock = threading.Lock()
        self._last_http_ts: float = 0.0
        self._rate_limited_until: float = 0.0

    @property
    def min_interval_sec(self) -> float:
        return self._min_interval_sec

    def is_in_cooldown(self) -> bool:
        with self._lock:
            return time.monotonic() < self._rate_limited_until

    def mark_rate_limited(self, cooldown_sec: Optional[float] = None) -> None:
        dur = self._cooldown_429_sec if cooldown_sec is None else max(1.0, float(cooldown_sec))
        with self._lock:
            self._rate_limited_until = max(self._rate_limited_until, time.monotonic() + dur)

    def reset_for_tests(self) -> None:
        with self._lock:
            self._last_http_ts = 0.0
            self._rate_limited_until = 0.0

    def acquire(self, cancel_event: Optional[threading.Event] = None) -> bool:
        """Reserve the next rate-limited request slot.

        Returns False immediately if currently in 429 cooldown or cancelled while waiting.
        """
        while True:
            if cancel_event is not None and cancel_event.is_set():
                return False
            wait_sec = 0.0
            with self._lock:
                now = time.monotonic()
                if now < self._rate_limited_until:
                    return False
                elapsed = now - self._last_http_ts
                if self._last_http_ts <= 0.0 or elapsed >= self._min_interval_sec:
                    self._last_http_ts = now
                    return True
                wait_sec = self._min_interval_sec - elapsed
            if wait_sec > 0.0:
                if cancel_event is not None:
                    if cancel_event.wait(wait_sec):
                        return False
                else:
                    time.sleep(wait_sec)


# Single process-wide limiter shared by every module calling api.warframe.market
WM_GLOBAL_RATE_LIMITER = WMRateLimiter(
    min_interval_sec=DEFAULT_WM_RATE_LIMIT_INTERVAL_SEC,
    cooldown_429_sec=DEFAULT_WM_429_COOLDOWN_SEC,
)
