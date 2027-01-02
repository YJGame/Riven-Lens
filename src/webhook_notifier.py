"""Lightweight, zero-login mobile Webhook push notifier for 裂罅透镜 (Riven Lens).

Supports 6 providers without any third-party relay server:
  - none        : Disabled
  - bark        : iOS Bark (POST https://api.day.app/<KEY> or custom Bark server)
  - ntfy        : Android / iOS ntfy (POST https://ntfy.sh/<topic>)
  - serverchan  : WeChat ServerChan (POST https://sctapi.ftqq.com/<KEY>.send or raw SCT key)
  - pushplus    : WeChat PushPlus (POST https://www.pushplus.plus/send with token)
  - custom_json : Generic JSON Webhook with auto-adaptation for Discord / Feishu / DingTalk / WeCom

Security & threading guarantees:
  - All HTTP requests run in daemon worker threads with a strict 5s timeout (never blocks UI).
  - Webhook URLs / tokens are NEVER logged in plaintext (masked via `mask_webhook_url`).
  - Per-`dedup_key` cooldown prevents alert spam when idling.
"""

from __future__ import annotations

import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from email.header import Header
from typing import Any, Callable, Dict, Optional, Tuple

WEBHOOK_PROVIDERS: Tuple[str, ...] = (
    "none",
    "bark",
    "ntfy",
    "serverchan",
    "pushplus",
    "custom_json",
)

DEFAULT_WEBHOOK_TIMEOUT_S = 5.0
DEFAULT_DEDUP_COOLDOWN_S = 300.0

_CATEGORY_SETTING_MAP: Dict[str, str] = {
    "worldstate": "webhook_notify_worldstate",
    "alert": "webhook_notify_worldstate",
    "arbitration": "webhook_notify_arbitration",
    "wishlist": "webhook_notify_wishlist",
    "market_alert": "webhook_notify_market",
    "market": "webhook_notify_market",
    "whisper": "webhook_notify_whisper",
}

_SENSITIVE_QUERY_RE = re.compile(r"([?&](?:token|key|access_token|secret)=)([^&\s]+)", re.IGNORECASE)


def normalize_webhook_provider(value: Any) -> str:
    s = str(value or "none").strip().lower()
    return s if s in WEBHOOK_PROVIDERS else "none"


def mask_webhook_url(url_or_key: str) -> str:
    """Return a log-safe redacted representation of a webhook URL or token."""
    raw = str(url_or_key or "").strip()
    if not raw:
        return "<empty>"
    if "://" not in raw:
        if len(raw) <= 6:
            return "***"
        return f"{raw[:3]}***{raw[-2:]}"
    try:
        parsed = urllib.parse.urlsplit(raw)
        host = parsed.netloc or "<host>"
        path = parsed.path or ""
        segs = [s for s in path.split("/") if s]
        masked_path = ""
        if segs:
            masked_path = "/" + "/".join("***" for _ in segs)
        q = _SENSITIVE_QUERY_RE.sub(r"\1***", f"?{parsed.query}" if parsed.query else "")
        return f"{parsed.scheme}://{host}{masked_path}{q}"
    except Exception:
        return "<redacted-url>"


def _encode_rfc2047_header(text: str) -> str:
    """Encode non-ASCII HTTP header values safely using RFC 2047 (supported by ntfy)."""
    s = str(text or "").strip()
    if not s:
        return ""
    try:
        s.encode("latin-1")
        return s
    except UnicodeEncodeError:
        return Header(s, "utf-8").encode()


def build_webhook_request(
    provider: str,
    url_or_key: str,
    title: str,
    body: str,
) -> Tuple[str, bytes, Dict[str, str]]:
    """Build `(target_url, body_bytes, headers)` for the given provider.

    Raises `ValueError` when provider is disabled or URL/key is invalid.
    """
    prov = normalize_webhook_provider(provider)
    raw = str(url_or_key or "").strip()
    if prov == "none":
        raise ValueError("Webhook provider is disabled")
    if not raw:
        raise ValueError("Webhook URL / Key is empty")

    clean_title = str(title or "Riven Lens").strip() or "Riven Lens"
    clean_body = str(body or "").strip() or clean_title
    base_headers: Dict[str, str] = {
        "User-Agent": "RivenLens-Webhook/1.0",
    }

    if prov == "bark":
        target = raw.rstrip("/")
        if not target.lower().startswith(("http://", "https://")):
            cleaned = target.lstrip("/")
            first_seg = cleaned.split("/", 1)[0]
            if "." in first_seg or ":" in first_seg:
                target = f"https://{cleaned}"
            else:
                target = f"https://api.day.app/{cleaned}"
        payload = {
            "title": clean_title,
            "body": clean_body,
            "group": "RivenLens",
        }
        headers = {**base_headers, "Content-Type": "application/json; charset=utf-8"}
        return target, json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers

    if prov == "ntfy":
        target = raw.rstrip("/")
        if not target.lower().startswith(("http://", "https://")):
            cleaned = target.lstrip("/")
            first_seg = cleaned.split("/", 1)[0]
            if "." in first_seg or ":" in first_seg:
                target = f"https://{cleaned}"
            else:
                target = f"https://ntfy.sh/{cleaned}"
        headers = {
            **base_headers,
            "Content-Type": "text/plain; charset=utf-8",
            "Title": _encode_rfc2047_header(clean_title),
        }
        return target, clean_body.encode("utf-8"), headers

    if prov == "serverchan":
        if raw.lower().startswith(("http://", "https://")):
            target = raw
        else:
            key = raw.removesuffix(".send").strip("/")
            target = f"https://sctapi.ftqq.com/{key}.send"
        payload = {"title": clean_title, "desp": clean_body}
        headers = {**base_headers, "Content-Type": "application/json; charset=utf-8"}
        return target, json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers

    if prov == "pushplus":
        if raw.lower().startswith(("http://", "https://")):
            target = raw
            payload = {"title": clean_title, "content": clean_body}
        else:
            target = "https://www.pushplus.plus/send"
            payload = {"token": raw, "title": clean_title, "content": clean_body}
        headers = {**base_headers, "Content-Type": "application/json; charset=utf-8"}
        return target, json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers

    # custom_json (auto-adapt Discord / Feishu / Lark / DingTalk / WeCom)
    if not raw.lower().startswith(("http://", "https://")):
        raise ValueError("Custom webhook must start with http:// or https://")
    host = urllib.parse.urlsplit(raw).netloc.lower()
    if "discord.com" in host or "discordapp.com" in host:
        payload = {"content": f"**{clean_title}**\n{clean_body}"}
    elif "open.feishu.cn" in host or "open.larksuite.com" in host:
        payload = {
            "msg_type": "text",
            "content": {"text": f"{clean_title}\n{clean_body}"},
        }
    elif "oapi.dingtalk.com" in host or "qyapi.weixin.qq.com" in host:
        payload = {
            "msgtype": "text",
            "text": {"content": f"{clean_title}\n{clean_body}"},
        }
    else:
        payload = {
            "title": clean_title,
            "body": clean_body,
            "text": f"{clean_title}\n{clean_body}",
        }
    headers = {**base_headers, "Content-Type": "application/json; charset=utf-8"}
    return raw, json.dumps(payload, ensure_ascii=False).encode("utf-8"), headers


def _http_post_default(url: str, data: bytes, headers: Dict[str, str], timeout_s: float) -> Tuple[int, str]:
    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout_s) as resp:
        code = int(getattr(resp, "status", 200) or 200)
        return code, ""


class WebhookNotifier:
    """Async, deduplicated mobile push dispatcher."""

    def __init__(
        self,
        *,
        http_sender: Optional[Callable[[str, bytes, Dict[str, str], float], Tuple[int, str]]] = None,
        clock: Optional[Callable[[], float]] = None,
    ) -> None:
        self._http_sender = http_sender or _http_post_default
        self._clock = clock or time.monotonic
        self._dedup_lock = threading.Lock()
        self._last_sent: Dict[str, float] = {}

    @staticmethod
    def should_notify(settings: Any, category: str) -> bool:
        if settings is None:
            return False
        if not bool(getattr(settings, "webhook_enabled", False)):
            return False
        provider = normalize_webhook_provider(getattr(settings, "webhook_provider", "none"))
        if provider == "none":
            return False
        url = str(getattr(settings, "webhook_url", "") or "").strip()
        if not url:
            return False
        cat = str(category or "").strip().lower()
        attr = _CATEGORY_SETTING_MAP.get(cat)
        if not attr:
            return False
        return bool(getattr(settings, attr, False))

    def _check_and_mark_dedup(self, dedup_key: str, cooldown_s: float) -> bool:
        key = str(dedup_key or "").strip()
        if not key or cooldown_s <= 0:
            return True
        now = float(self._clock())
        with self._dedup_lock:
            prev = self._last_sent.get(key)
            if prev is not None and (now - prev) < cooldown_s:
                return False
            self._last_sent[key] = now
            # Periodic prune to avoid unbounded growth
            if len(self._last_sent) > 256:
                cutoff = now - max(cooldown_s, 3600.0)
                self._last_sent = {k: ts for k, ts in self._last_sent.items() if ts >= cutoff}
            return True

    def clear_dedup(self) -> None:
        with self._dedup_lock:
            self._last_sent.clear()

    def send_sync(
        self,
        title: str,
        body: str,
        *,
        provider: str,
        url: str,
        timeout_s: float = DEFAULT_WEBHOOK_TIMEOUT_S,
    ) -> Tuple[bool, str]:
        try:
            target, payload_bytes, headers = build_webhook_request(provider, url, title, body)
        except ValueError as exc:
            return False, str(exc)

        try:
            status_code, _ = self._http_sender(target, payload_bytes, headers, float(timeout_s))
            if 200 <= int(status_code) < 300:
                return True, f"HTTP {status_code}"
            return False, f"HTTP {status_code}"
        except urllib.error.HTTPError as exc:
            return False, f"HTTP {exc.code}"
        except urllib.error.URLError as exc:
            reason = getattr(exc, "reason", exc)
            return False, f"Network error: {type(reason).__name__}"
        except TimeoutError:
            return False, "Timeout"
        except Exception as exc:
            return False, f"{type(exc).__name__}"

    def send_async(
        self,
        title: str,
        body: str,
        *,
        provider: str,
        url: str,
        category: str = "",
        dedup_key: str = "",
        cooldown_s: float = DEFAULT_DEDUP_COOLDOWN_S,
        on_done: Optional[Callable[[bool, str], None]] = None,
        timeout_s: float = DEFAULT_WEBHOOK_TIMEOUT_S,
    ) -> bool:
        """Dispatch a webhook push in a daemon thread. Returns False if suppressed by dedup."""
        if not self._check_and_mark_dedup(dedup_key, cooldown_s):
            return False

        def _worker() -> None:
            ok, msg = self.send_sync(title, body, provider=provider, url=url, timeout_s=timeout_s)
            if on_done is not None:
                try:
                    on_done(ok, msg)
                except Exception:
                    pass

        t = threading.Thread(
            target=_worker,
            name=f"WebhookPush-{category or 'test'}",
            daemon=True,
        )
        t.start()
        return True

    def send_if_enabled(
        self,
        settings: Any,
        title: str,
        body: str,
        *,
        category: str,
        dedup_key: str = "",
        cooldown_s: float = DEFAULT_DEDUP_COOLDOWN_S,
    ) -> bool:
        """Send push notification if enabled in `settings` for `category`."""
        if not self.should_notify(settings, category):
            return False
        provider = normalize_webhook_provider(getattr(settings, "webhook_provider", "none"))
        url = str(getattr(settings, "webhook_url", "") or "").strip()
        key = dedup_key or f"{category}:{title.strip()}"
        return self.send_async(
            title,
            body,
            provider=provider,
            url=url,
            category=category,
            dedup_key=key,
            cooldown_s=cooldown_s,
        )


_GLOBAL_NOTIFIER: Optional[WebhookNotifier] = None


def get_webhook_notifier() -> WebhookNotifier:
    global _GLOBAL_NOTIFIER
    if _GLOBAL_NOTIFIER is None:
        _GLOBAL_NOTIFIER = WebhookNotifier()
    return _GLOBAL_NOTIFIER


def create_webhook_settings_panel(settings: Any, parent: Any = None):
    """Build the compact collapsible Webhook push settings panel (lazy PyQt6 import)."""
    from PyQt6.QtCore import Qt, QTimer, pyqtSignal
    from PyQt6.QtWidgets import (
        QCheckBox,
        QComboBox,
        QFrame,
        QGridLayout,
        QHBoxLayout,
        QLabel,
        QLineEdit,
        QPushButton,
        QVBoxLayout,
    )

    class WebhookSettingsPanel(QFrame):
        settings_updated = pyqtSignal(dict)
        _test_finished = pyqtSignal(bool, str)

        def __init__(self, init_settings: Any, p: Any = None) -> None:
            super().__init__(p)
            self.setObjectName("WebhookSettingsPanel")
            self._lang = "zh_CN"
            self._syncing = False

            lay = QVBoxLayout(self)
            lay.setContentsMargins(10, 8, 10, 8)
            lay.setSpacing(6)

            # Row 1: Master switch + Provider dropdown
            row1 = QHBoxLayout()
            row1.setSpacing(8)
            self._chk_enabled = QCheckBox(self)
            self._chk_enabled.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._chk_enabled.setCursor(Qt.CursorShape.PointingHandCursor)
            self._chk_enabled.toggled.connect(self._on_field_changed)
            row1.addWidget(self._chk_enabled)

            self._cmb_provider = QComboBox(self)
            self._cmb_provider.setCursor(Qt.CursorShape.PointingHandCursor)
            for prov in WEBHOOK_PROVIDERS:
                self._cmb_provider.addItem("", prov)
            self._cmb_provider.currentIndexChanged.connect(self._on_field_changed)
            row1.addWidget(self._cmb_provider, stretch=1)
            lay.addLayout(row1)

            # Row 2: URL / Key input (PasswordEchoOnEdit) + Test button
            row2 = QHBoxLayout()
            row2.setSpacing(6)
            self._inp_url = QLineEdit(self)
            self._inp_url.setEchoMode(QLineEdit.EchoMode.PasswordEchoOnEdit)
            self._inp_url.setClearButtonEnabled(True)
            self._inp_url.editingFinished.connect(self._on_field_changed)
            row2.addWidget(self._inp_url, stretch=1)

            self._btn_test = QPushButton(self)
            self._btn_test.setObjectName("SecondaryBtn")
            self._btn_test.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._btn_test.setCursor(Qt.CursorShape.PointingHandCursor)
            self._btn_test.clicked.connect(self._on_send_test)
            row2.addWidget(self._btn_test)
            lay.addLayout(row2)

            # Row 3: 5 category checkboxes in compact 2-column grid
            grid = QGridLayout()
            grid.setContentsMargins(0, 2, 0, 2)
            grid.setHorizontalSpacing(12)
            grid.setVerticalSpacing(4)

            self._chk_worldstate = QCheckBox(self)
            self._chk_arbitration = QCheckBox(self)
            self._chk_wishlist = QCheckBox(self)
            self._chk_market = QCheckBox(self)
            self._chk_whisper = QCheckBox(self)
            for idx, chk in enumerate(
                (self._chk_worldstate, self._chk_arbitration, self._chk_wishlist, self._chk_market)
            ):
                chk.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                chk.setCursor(Qt.CursorShape.PointingHandCursor)
                chk.toggled.connect(self._on_field_changed)
                grid.addWidget(chk, idx // 2, idx % 2)
            self._chk_whisper.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self._chk_whisper.setCursor(Qt.CursorShape.PointingHandCursor)
            self._chk_whisper.toggled.connect(self._on_field_changed)
            grid.addWidget(self._chk_whisper, 2, 0, 1, 2)
            lay.addLayout(grid)

            # Row 4: Test status + privacy hint
            self._lbl_status = QLabel("", self)
            self._lbl_status.setObjectName("MutedHint")
            self._lbl_status.setWordWrap(True)
            self._lbl_status.hide()
            lay.addWidget(self._lbl_status)

            self._lbl_hint = QLabel("", self)
            self._lbl_hint.setObjectName("MutedHint")
            self._lbl_hint.setWordWrap(True)
            lay.addWidget(self._lbl_hint)

            self._test_finished.connect(self._on_test_done)
            self._status_reset_timer = QTimer(self)
            self._status_reset_timer.setSingleShot(True)
            self._status_reset_timer.timeout.connect(self._lbl_status.hide)

            self.load_from_settings(init_settings)
            self.retranslate("zh_CN")

        def load_from_settings(self, s: Any) -> None:
            self._syncing = True
            try:
                self._chk_enabled.setChecked(bool(getattr(s, "webhook_enabled", False)))
                prov = normalize_webhook_provider(getattr(s, "webhook_provider", "none"))
                idx = self._cmb_provider.findData(prov)
                if idx >= 0:
                    self._cmb_provider.setCurrentIndex(idx)
                self._inp_url.setText(str(getattr(s, "webhook_url", "") or ""))
                self._chk_worldstate.setChecked(bool(getattr(s, "webhook_notify_worldstate", True)))
                self._chk_arbitration.setChecked(bool(getattr(s, "webhook_notify_arbitration", True)))
                self._chk_wishlist.setChecked(bool(getattr(s, "webhook_notify_wishlist", False)))
                self._chk_market.setChecked(bool(getattr(s, "webhook_notify_market", False)))
                self._chk_whisper.setChecked(bool(getattr(s, "webhook_notify_whisper", False)))
            finally:
                self._syncing = False

        def current_values(self) -> Dict[str, Any]:
            return {
                "webhook_enabled": self._chk_enabled.isChecked(),
                "webhook_provider": normalize_webhook_provider(self._cmb_provider.currentData()),
                "webhook_url": self._inp_url.text().strip(),
                "webhook_notify_worldstate": self._chk_worldstate.isChecked(),
                "webhook_notify_arbitration": self._chk_arbitration.isChecked(),
                "webhook_notify_wishlist": self._chk_wishlist.isChecked(),
                "webhook_notify_market": self._chk_market.isChecked(),
                "webhook_notify_whisper": self._chk_whisper.isChecked(),
            }

        def retranslate(self, lang: str) -> None:
            self._lang = str(lang or "zh_CN")
            is_zh = self._lang in ("zh_CN", "zh_TW")
            self._chk_enabled.setText("启用手机推送" if is_zh else "Enable Mobile Push")
            labels = (
                ("关闭", "Disabled"),
                ("Bark (iOS)", "Bark (iOS)"),
                ("ntfy (Android / iOS)", "ntfy (Android / iOS)"),
                ("Server酱 (微信)", "ServerChan (WeChat)"),
                ("PushPlus (微信)", "PushPlus (WeChat)"),
                ("自定义 Webhook", "Custom Webhook"),
            )
            for i, (zh_t, en_t) in enumerate(labels):
                if i < self._cmb_provider.count():
                    self._cmb_provider.setItemText(i, zh_t if is_zh else en_t)
            self._inp_url.setPlaceholderText(
                "粘贴推送 URL 或 Key/Token（输入后自动隐藏防截图泄露）"
                if is_zh
                else "Paste Webhook URL or Key/Token (masked when unfocused)"
            )
            self._btn_test.setText("发送测试消息" if is_zh else "Send Test")
            self._chk_worldstate.setText("高价值警报 / 入侵" if is_zh else "Alerts & Invasions")
            self._chk_arbitration.setText("收藏仲裁排班" if is_zh else "Favorite Arbitrations")
            self._chk_wishlist.setText("虚空商人 / 愿望单" if is_zh else "Baro & Wishlist")
            self._chk_market.setText("市场盯盘到价" if is_zh else "Market Price Alerts")
            self._chk_whisper.setText("私聊提醒（挂机防漏单）" if is_zh else "Whispers (Trade alerts)")
            self._lbl_hint.setText(
                "需保持本软件在后台运行；数据仅直连你填写的推送地址，不经过任何第三方中转。"
                if is_zh
                else "Requires app running in background; requests go directly to your endpoint with no third-party relay."
            )

        def _on_field_changed(self, *_args: Any) -> None:
            if self._syncing:
                return
            self.settings_updated.emit(self.current_values())

        def _on_send_test(self) -> None:
            vals = self.current_values()
            is_zh = self._lang in ("zh_CN", "zh_TW")
            prov = vals["webhook_provider"]
            url = vals["webhook_url"]
            if prov == "none" or not url:
                self._show_status(
                    False,
                    "请先选择推送渠道并填写推送地址 / Key" if is_zh else "Select a provider and enter URL / Key first",
                )
                return
            self._btn_test.setEnabled(False)
            self._show_status(True, "正在发送测试消息..." if is_zh else "Sending test message...", auto_hide=False)
            title = "裂罅透镜 · 测试通知" if is_zh else "Riven Lens · Test Push"
            body = (
                "手机推送通道配置成功！挂机期间的高价值提醒将直达此设备。"
                if is_zh
                else "Mobile webhook is working! High-value alerts will be delivered here."
            )
            get_webhook_notifier().send_async(
                title,
                body,
                provider=prov,
                url=url,
                category="test",
                dedup_key="",
                cooldown_s=0.0,
                on_done=lambda ok, msg: self._test_finished.emit(ok, msg),
            )

        def _on_test_done(self, ok: bool, msg: str) -> None:
            self._btn_test.setEnabled(True)
            is_zh = self._lang in ("zh_CN", "zh_TW")
            if ok:
                self._show_status(True, "✓ 已发送测试消息" if is_zh else "✓ Test message sent")
            else:
                self._show_status(
                    False,
                    f"发送失败：{msg}" if is_zh else f"Failed: {msg}",
                )

        def _show_status(self, ok: bool, text: str, *, auto_hide: bool = True) -> None:
            self._lbl_status.setText(text)
            color = "#34D399" if ok else "#FB7185"
            self._lbl_status.setStyleSheet(f"color: {color}; background: transparent;")
            self._lbl_status.show()
            if auto_hide:
                self._status_reset_timer.start(4000)
            else:
                self._status_reset_timer.stop()

    return WebhookSettingsPanel(settings, parent)
