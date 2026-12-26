"""Shared low-level HTTP fetching and atomic JSON persistence utilities.

Centralizes:
  - `http_get_bytes` / `http_get_json`: urllib GET with gzip decompression,
    configurable User-Agent/headers, and retry with exponential backoff.
  - `atomic_write_json`: crash-safe `NamedTemporaryFile -> fsync -> os.replace`
    with Windows transient `PermissionError` retry and cleanup.
"""

from __future__ import annotations

import gzip
import json
import os
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

DEFAULT_HTTP_USER_AGENT = "RivenLens/3.0"
DEFAULT_HTTP_TIMEOUT_SEC = 20


def http_get_bytes(
    url: str,
    *,
    timeout: int | float = DEFAULT_HTTP_TIMEOUT_SEC,
    headers: Optional[Dict[str, str]] = None,
    retries: int = 1,
    retry_delay: float = 0.5,
    accept_gzip: bool = True,
) -> bytes:
    """Fetch raw bytes from *url* via urllib with optional gzip & retry on transient errors.

    Does NOT retry HTTP 4xx client errors (except 429 when retries > 1).
    """
    hdrs: Dict[str, str] = {"User-Agent": DEFAULT_HTTP_USER_AGENT}
    if accept_gzip:
        hdrs["Accept-Encoding"] = "gzip"
    if headers:
        hdrs.update(headers)

    attempts = max(1, int(retries))
    last_exc: Optional[BaseException] = None
    for attempt in range(attempts):
        req = urllib.request.Request(url, headers=hdrs)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                encoding = (resp.headers.get("Content-Encoding") or "").strip().lower()
                if encoding == "gzip":
                    raw = gzip.decompress(raw)
                return raw
        except urllib.error.HTTPError as exc:
            last_exc = exc
            if exc.code < 500 and exc.code != 429:
                raise
            if attempt + 1 < attempts:
                time.sleep(retry_delay * (attempt + 1))
        except Exception as exc:
            last_exc = exc
            if attempt + 1 < attempts:
                time.sleep(retry_delay * (attempt + 1))
    assert last_exc is not None
    raise last_exc


def http_get_json(
    url: str,
    *,
    timeout: int | float = DEFAULT_HTTP_TIMEOUT_SEC,
    headers: Optional[Dict[str, str]] = None,
    retries: int = 1,
    retry_delay: float = 0.5,
    strict: bool = True,
) -> Any:
    """Fetch and parse JSON from *url* with gzip support and optional retries."""
    hdrs: Dict[str, str] = {"Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    raw = http_get_bytes(
        url,
        timeout=timeout,
        headers=hdrs,
        retries=retries,
        retry_delay=retry_delay,
        accept_gzip=True,
    )
    return json.loads(raw.decode("utf-8", errors="replace"), strict=strict)


def build_github_cdn_urls(owner_repo: str, branch: str, rel_path: str) -> Tuple[str, ...]:
    """Return ordered China-friendly multi-mirror URLs for a GitHub repository file.

    Order: Fastly jsDelivr CDN -> Standard jsDelivr CDN -> GitHub Raw.
    """
    repo = str(owner_repo or "").strip().strip("/")
    ref = str(branch or "main").strip().strip("/")
    rel = str(rel_path or "").strip().lstrip("/")
    return (
        f"https://fastly.jsdelivr.net/gh/{repo}@{ref}/{rel}",
        f"https://cdn.jsdelivr.net/gh/{repo}@{ref}/{rel}",
        f"https://raw.githubusercontent.com/{repo}/{ref}/{rel}",
    )


def http_get_json_from_mirrors(
    urls: Sequence[str],
    *,
    timeout: int | float = DEFAULT_HTTP_TIMEOUT_SEC,
    headers: Optional[Dict[str, str]] = None,
    retries: int = 1,
    strict: bool = True,
    fetcher: Optional[Callable[[str, int | float], Any]] = None,
) -> Any:
    """Fetch JSON from an ordered mirror list, failing over on timeout/network/HTTP errors."""
    candidates = [str(u).strip() for u in urls if str(u or "").strip()]
    if not candidates:
        raise ValueError("mirrors list is empty")

    failed_hosts: List[str] = []
    last_exc: Optional[BaseException] = None
    for url in candidates:
        try:
            if fetcher is not None:
                return fetcher(url, timeout)
            return http_get_json(
                url,
                timeout=timeout,
                headers=headers,
                retries=retries,
                strict=strict,
            )
        except Exception as exc:
            last_exc = exc
            host = urlparse(url).netloc or url
            if host not in failed_hosts:
                failed_hosts.append(host)

    hosts_str = ", ".join(failed_hosts)
    raise RuntimeError(
        f"All mirrors failed ({hosts_str}): {last_exc} "
        "(如在大陆直连超时，请检查网络或开启代理/加速器后重试)"
    ) from last_exc


def atomic_write_json(
    path: str | Path,
    data: Any,
    *,
    compact: bool = False,
    ensure_ascii: bool = False,
    trailing_newline: bool = False,
) -> None:
    """Atomically write *data* as UTF-8 JSON to *path* via temp file + `os.replace`.

    Retries `os.replace` briefly on Windows transient `PermissionError` (e.g. AV scanner lock).
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if compact:
        text = json.dumps(data, ensure_ascii=ensure_ascii, separators=(",", ":"))
    else:
        text = json.dumps(data, ensure_ascii=ensure_ascii, indent=2)
    if trailing_newline:
        text += "\n"

    tmp_path: Optional[Path] = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=str(target.parent),
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as fp:
            tmp_path = Path(fp.name)
            fp.write(text)
            fp.flush()
            try:
                os.fsync(fp.fileno())
            except OSError:
                pass

        last_err: Optional[OSError] = None
        for attempt in range(4):
            try:
                os.replace(str(tmp_path), str(target))
                tmp_path = None
                last_err = None
                break
            except PermissionError as exc:
                last_err = exc
                time.sleep(0.03 * (attempt + 1))
        if last_err is not None:
            raise last_err
    finally:
        if tmp_path is not None:
            try:
                if tmp_path.exists():
                    tmp_path.unlink()
            except OSError:
                pass


def get_user_config_dir() -> Path:
    """Return the persistent per-user config directory (survives upgrades / dist wipes).

    - Windows: `%APPDATA%\\RivenLens`
    - Non-Windows: `$XDG_CONFIG_HOME/riven_lens` or `~/.config/riven_lens`
    """
    if os.name == "nt" or sys.platform == "win32":
        appdata = (os.environ.get("APPDATA") or "").strip()
        base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
        cfg_dir = base / "RivenLens"
    else:
        xdg = (os.environ.get("XDG_CONFIG_HOME") or "").strip()
        base = Path(xdg) if xdg else (Path.home() / ".config")
        cfg_dir = base / "riven_lens"
    try:
        cfg_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    return cfg_dir


def resolve_user_config_path(
    filename: str,
    *,
    legacy_dir: Optional[str | Path] = None,
) -> Path:
    """Resolve a personal config file in `get_user_config_dir()`, migrating once from legacy `data/`.

    Migration rules:
      - If `<user_config_dir>/<filename>` does NOT exist and `<legacy_dir>/<filename>` exists,
        atomically copy the legacy file into `<user_config_dir>/<filename>` (keeping the old file
        intact as a fallback backup).
      - If `<user_config_dir>/<filename>` already exists, return it directly without ever
        overwriting it with the legacy file.
    """
    clean_name = str(filename or "").strip()
    if not clean_name:
        raise ValueError("filename must be non-empty")
    cfg_dir = get_user_config_dir()
    target = cfg_dir / clean_name
    if target.exists():
        return target

    if legacy_dir is not None:
        old_dir = Path(legacy_dir)
    else:
        from src.data_updater import get_data_dir

        old_dir = get_data_dir()
    legacy_path = old_dir / clean_name

    if legacy_path.is_file():
        try:
            if legacy_path.resolve() == target.resolve():
                return target
        except OSError:
            pass
        tmp_path: Optional[Path] = None
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            raw_bytes = legacy_path.read_bytes()
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=str(target.parent),
                prefix=f".{target.name}.",
                suffix=".tmp",
                delete=False,
            ) as fp:
                tmp_path = Path(fp.name)
                fp.write(raw_bytes)
                fp.flush()
                try:
                    os.fsync(fp.fileno())
                except OSError:
                    pass
            os.replace(str(tmp_path), str(target))
            tmp_path = None
        except OSError:
            pass
        finally:
            if tmp_path is not None:
                try:
                    if tmp_path.exists():
                        tmp_path.unlink()
                except OSError:
                    pass

    return target
