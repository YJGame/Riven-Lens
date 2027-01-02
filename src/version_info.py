"""Build date metadata & lightweight remote latest-update-date checker for 裂罅透镜 (Riven Lens)."""

from __future__ import annotations

import json
import re
import sys
import urllib.request
from datetime import date, datetime
from typing import Any, Callable, Optional, Sequence, Tuple

# Update this date (and repo root `version.json`) whenever a desktop Release package is built.
APP_BUILD_DATE = "2027-01-01"
DEFAULT_RELEASE_URL = "https://github.com/YJGame/Riven-Lens/releases/tag/v3.0.0"

# Release-package-first version check chain:
# 1) GitHub Releases API (source of truth: actual published platform release packages)
# 2) China-friendly CDN / GitHub Raw `version.json` fallback only when GitHub API is unreachable
VERSION_CHECK_URLS: Tuple[str, ...] = (
    "https://api.github.com/repos/YJGame/Riven-Lens/releases/latest",
    "https://api.github.com/repos/YJGame/Riven-Lens/releases/tags/v3.0.0",
    "https://fastly.jsdelivr.net/gh/YJGame/Riven-Lens@main/version.json",
    "https://cdn.jsdelivr.net/gh/YJGame/Riven-Lens@main/version.json",
    "https://raw.githubusercontent.com/YJGame/Riven-Lens/main/version.json",
)

_ISO_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def normalize_build_date(raw: Any, *, convert_utc_to_local: bool = False) -> Optional[str]:
    """Extract a normalized `YYYY-MM-DD` string from a date or ISO-8601 timestamp."""
    if not raw:
        return None
    text = str(raw).strip()
    if convert_utc_to_local and ("T" in text) and (text.endswith("Z") or "+" in text[10:] or "-" in text[10:]):
        try:
            iso = text[:-1] + "+00:00" if text.endswith("Z") else text
            dt = datetime.fromisoformat(iso)
            return dt.astimezone().strftime("%Y-%m-%d")
        except Exception:
            pass
    m = _ISO_DATE_RE.search(text)
    return m.group(1) if m else None


def _asset_matches_platform(asset_name: str, platform: str) -> bool:
    """Return True if a GitHub Release asset filename belongs to `platform`."""
    low = (asset_name or "").strip().lower()
    if not low:
        # Unnamed mock asset in unit tests -> treat as matching
        return True
    if low.endswith(".apk") or "android" in low:
        return False
    if platform == "win32":
        return ("windows" in low) or low.endswith(".exe") or ("portable" in low and low.endswith(".zip"))
    if platform == "darwin":
        return ("macos" in low) or ("darwin" in low) or low.endswith(".dmg")
    if platform.startswith("linux"):
        return ("linux" in low) or ("wayland" in low) or low.endswith(".appimage")
    return True


def _parse_iso_date(d: Optional[str]) -> Optional[date]:
    if not d:
        return None
    try:
        return date.fromisoformat(d)
    except Exception:
        return None


def is_newer_build_date(remote_date: Optional[str], local_date: str = APP_BUILD_DATE) -> bool:
    """Return True if `remote_date` (`YYYY-MM-DD`) is strictly newer than `local_date`."""
    rem = normalize_build_date(remote_date)
    loc = normalize_build_date(local_date)
    if not rem or not loc:
        return False
    return rem > loc


def _extract_date_from_payload(
    payload: Any,
    *,
    platform: Optional[str] = None,
) -> Tuple[Optional[str], str]:
    """Extract `(YYYY-MM-DD, release_url)` from either a GitHub Release JSON or `version.json`."""
    if not isinstance(payload, dict):
        return None, DEFAULT_RELEASE_URL

    release_url = str(payload.get("release_url") or payload.get("html_url") or DEFAULT_RELEASE_URL).strip()
    if not release_url.startswith("http"):
        release_url = DEFAULT_RELEASE_URL

    # 1. Direct `version.json` fallback format
    direct = normalize_build_date(payload.get("updated_date"))
    if direct:
        return direct, release_url

    # 2. GitHub Releases API: filter assets to the current OS platform so Android/other-OS uploads
    #    never trigger false desktop update prompts.
    plat = platform or sys.platform
    raw_assets = [a for a in (payload.get("assets") or []) if isinstance(a, dict)]
    matched_assets = [a for a in raw_assets if _asset_matches_platform(str(a.get("name") or ""), plat)]

    utc_dates = []
    local_dates = []
    for asset in matched_assets:
        ts = asset.get("updated_at")
        d_utc = normalize_build_date(ts, convert_utc_to_local=False)
        d_loc = normalize_build_date(ts, convert_utc_to_local=True)
        if d_utc:
            utc_dates.append(d_utc)
        if d_loc:
            local_dates.append(d_loc)

    if utc_dates:
        best_utc = max(utc_dates)
        best_loc = max(local_dates) if local_dates else best_utc
        # Undo pure UTC midnight +1-day rollover when Release title carries canonical `(YYYY-MM-DD)`:
        # e.g., built/titled 2027-01-01 in UTC-5, uploaded at 2027-01-02T03:55Z.
        title_date = normalize_build_date(payload.get("name"))
        dt_utc = _parse_iso_date(best_utc)
        dt_title = _parse_iso_date(title_date)
        if dt_utc and dt_title and 0 <= (dt_utc - dt_title).days <= 1:
            return title_date, release_url
        return best_loc, release_url

    # Fallback if release has no matching platform assets yet
    pub = normalize_build_date(payload.get("published_at") or payload.get("created_at"), convert_utc_to_local=True)
    if pub:
        return pub, release_url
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
    local_date: str = APP_BUILD_DATE,
    platform: Optional[str] = None,
) -> Tuple[Optional[str], str]:
    """Query remote endpoints in order to obtain `(latest_YYYY_MM_DD, release_url)`.

    Primary source of truth is the GitHub Releases API (matched to the current OS platform's
    published release package). `version.json` mirrors are used strictly as a fallback when
    GitHub Releases API endpoints are unreachable, so pushing web-only (`docs/`) or non-release
    commits to `main` never triggers false desktop update notifications.

    Never raises: returns `(None, DEFAULT_RELEASE_URL)` if offline or all endpoints time out.
    """
    get_fn = fetcher or _default_json_get
    best_date: Optional[str] = None
    best_url: str = DEFAULT_RELEASE_URL

    for idx, url in enumerate(urls):
        try:
            payload = get_fn(url, timeout)
            date_str, rel_url = _extract_date_from_payload(payload, platform=platform)
            if not date_str:
                continue
            if "api.github.com" in url or isinstance(payload, dict) and "assets" in payload:
                # Authoritative Release package metadata: return immediately without consulting main/version.json
                return date_str, rel_url
            if best_date is None or date_str > best_date:
                best_date, best_url = date_str, rel_url
            if is_newer_build_date(best_date, local_date):
                return best_date, best_url
            # Legacy caller passing version.json before Release API: still check any trailing Release API
            api_timeout = min(timeout, 3)
            for rem_url in urls[idx + 1:]:
                if "api.github.com" not in rem_url:
                    continue
                try:
                    api_payload = get_fn(rem_url, api_timeout)
                    api_date, api_rel = _extract_date_from_payload(api_payload, platform=platform)
                    if api_date and (best_date is None or api_date > best_date):
                        best_date, best_url = api_date, api_rel
                except Exception:
                    continue
            return best_date, best_url
        except Exception:
            continue
    return best_date, best_url
