"""Build date metadata & lightweight remote latest-update-date checker for 裂罅透镜 (Riven Lens)."""

from __future__ import annotations

import json
import re
import urllib.request
from typing import Any, Callable, Optional, Sequence, Tuple

# Update this date (and repo root `version.json`) whenever code changes are released.
APP_BUILD_DATE = "2026-11-30"
DEFAULT_RELEASE_URL = "https://github.com/YJGame/Riven-Lens/releases/tag/v3.0.0"

# Ordered China-friendly CDN -> GitHub raw -> GitHub Release API fallback chain
VERSION_CHECK_URLS: Tuple[str, ...] = (
    "https://cdn.jsdelivr.net/gh/YJGame/Riven-Lens@main/version.json",
    "https://raw.githubusercontent.com/YJGame/Riven-Lens/main/version.json",
    "https://api.github.com/repos/YJGame/Riven-Lens/releases/tags/v3.0.0",
)

_ISO_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def normalize_build_date(raw: Any) -> Optional[str]:
    """Extract a normalized `YYYY-MM-DD` string from a date or ISO-8601 timestamp."""
    if not raw:
        return None
    m = _ISO_DATE_RE.search(str(raw).strip())
    return m.group(1) if m else None


def is_newer_build_date(remote_date: Optional[str], local_date: str = APP_BUILD_DATE) -> bool:
    """Return True if `remote_date` (`YYYY-MM-DD`) is strictly newer than `local_date`."""
    rem = normalize_build_date(remote_date)
    loc = normalize_build_date(local_date)
    if not rem or not loc:
        return False
    return rem > loc


def _extract_date_from_payload(payload: Any) -> Tuple[Optional[str], str]:
    """Extract `(YYYY-MM-DD, release_url)` from either `version.json` or GitHub Release JSON."""
    if not isinstance(payload, dict):
        return None, DEFAULT_RELEASE_URL

    release_url = str(payload.get("release_url") or payload.get("html_url") or DEFAULT_RELEASE_URL).strip()
    if not release_url.startswith("http"):
        release_url = DEFAULT_RELEASE_URL

    # 1. Direct `version.json` format
    direct = normalize_build_date(payload.get("updated_date"))
    if direct:
        return direct, release_url

    # 2. GitHub Releases API fallback: pick the newest asset `updated_at` or `published_at`
    candidates = []
    for asset in payload.get("assets") or []:
        if isinstance(asset, dict):
            d = normalize_build_date(asset.get("updated_at"))
            if d:
                candidates.append(d)
    pub = normalize_build_date(payload.get("published_at") or payload.get("created_at"))
    if pub:
        candidates.append(pub)
    if candidates:
        return max(candidates), release_url
    return None, release_url


def _default_json_get(url: str, timeout: int = 5) -> Any:
    req = urllib.request.Request(
        url,
        headers={
            "Accept": "application/json",
            "User-Agent": f"RivenLens/{APP_BUILD_DATE}",
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_latest_update_date(
    timeout: int = 5,
    urls: Sequence[str] = VERSION_CHECK_URLS,
    fetcher: Optional[Callable[[str, int], Any]] = None,
) -> Tuple[Optional[str], str]:
    """Query remote endpoints in order to obtain `(latest_YYYY_MM_DD, release_url)`.

    Never raises: returns `(None, DEFAULT_RELEASE_URL)` if offline or all endpoints time out.
    """
    get_fn = fetcher or _default_json_get
    for url in urls:
        try:
            payload = get_fn(url, timeout)
            date_str, rel_url = _extract_date_from_payload(payload)
            if date_str:
                return date_str, rel_url
        except Exception:
            continue
    return None, DEFAULT_RELEASE_URL
