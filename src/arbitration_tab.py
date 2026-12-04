"""Live Warframe Arbitration Tab (`⚖ 仲裁`) embedded inside `RivenControlPanel`.

Features:
  - Fetches `https://browse.wf/arbys.txt` strictly inside a background `QThread` (`ArbitrationFetchWorker`).
  - Zero idle CPU: 1-second countdown & progress timer ONLY runs while the Arbitration tab is active.
  - Real-time server clock alignment (HTTP `Date` offset) & automatic hour-boundary rollover from local schedule.
  - Built-in S / A / B / C / D Arbitration efficiency tier badges, tactical notes, next S-tier forecast,
    24h / 48h upcoming schedule with tier filter pills, and collapsible tier legend.
  - Full theme sync, global font-size scaling (`10px ~ 24px`), and multi-language zero-Chinese-leak support.
"""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PyQt6.QtCore import Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from src.arbitration_client import (
    ARBITRATION_SCHEDULE_URL,
    CACHE_FRESH_TTL_SEC,
    CLOCK_SKEW_WARN_THRESHOLD_SEC,
    TIER_META,
    TIER_ORDER,
    ArbitrationEntry,
    ArbitrationSchedule,
    ArbitrationWindow,
    fetch_arbitration_schedule,
    load_cached_arbitration,
    resolve_arbitration_window,
)
from src.companion_overlays import WorkingSpinnerWidget
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    clamp_overlay_font_size,
    resolve_theme_colors,
    scale_ui_font_px,
)
from src.worldstate_client import format_countdown
from src.worldstate_tab import FactionIconWidget

REFRESH_COOLDOWN_SEC = 10


def _is_zh(lang: str) -> bool:
    return lang in ("zh_CN", "zh_TW")


def _t(lang: str, zh: str, en: str) -> str:
    return zh if _is_zh(lang) else en


def _format_local_slot_range(entry: ArbitrationEntry) -> str:
    st_loc = entry.start_utc.astimezone()
    en_loc = entry.end_utc.astimezone()
    return f"{st_loc.strftime('%H:%M')} - {en_loc.strftime('%H:%M')}"


def _format_local_start_label(entry: ArbitrationEntry, *, ref_local_date: Any, lang: str) -> str:
    st_loc = entry.start_utc.astimezone()
    day_diff = (st_loc.date() - ref_local_date).days
    hhmm = st_loc.strftime("%H:%M")
    if day_diff == 0:
        return _t(lang, f"今天 {hhmm}", f"Today {hhmm}")
    if day_diff == 1:
        return _t(lang, f"明天 {hhmm}", f"Tomorrow {hhmm}")
    if day_diff == 2 and _is_zh(lang):
        return f"后天 {hhmm}"
    return st_loc.strftime("%m-%d %H:%M")


class ArbitrationFetchWorker(QThread):
    """Background worker that downloads `https://browse.wf/arbys.txt` off the GUI thread."""

    fetched = pyqtSignal(object)  # ArbitrationSchedule
    failed = pyqtSignal(str)

    def __init__(
        self,
        *,
        lang: str = "zh_CN",
        url: str = ARBITRATION_SCHEDULE_URL,
        cache_path: Optional[str | Path] = None,
        fetcher: Optional[Callable[[str, int], Tuple[str, Optional[datetime]]]] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = lang
        self._url = url
        self._cache_path = cache_path
        self._fetcher = fetcher

    def run(self) -> None:
        try:
            sched = fetch_arbitration_schedule(
                url=self._url,
                cache_path=self._cache_path,
                timeout=12,
                fetcher=self._fetcher,
                lang=self._lang,
            )
            self.fetched.emit(sched)
        except Exception as exc:
            self.failed.emit(str(exc))


class ArbitrationTabWidget(QWidget):
    """Interactive Arbitration schedule & S/A/B/C/D efficiency viewer tab."""

    def __init__(
        self,
        initial_lang: str = "zh_CN",
        theme_colors: Optional[Dict[str, str]] = None,
        *,
        font_px: int = DEFAULT_OVERLAY_FONT_PX,
        cache_path: Optional[str | Path] = None,
        fetcher: Optional[Callable[[str, int], Tuple[str, Optional[datetime]]]] = None,
        auto_fetch: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = initial_lang
        self._theme_colors = dict(theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET))
        self._font_px: int = clamp_overlay_font_size(font_px)
        self._cache_path = cache_path
        self._fetcher = fetcher
        self._auto_fetch = bool(auto_fetch)

        self._schedule: Optional[ArbitrationSchedule] = None
        self._window: Optional[ArbitrationWindow] = None
        self._tab_active: bool = False
        self._is_fetching: bool = False
        self._last_error: str = ""
        self._cooldown_remaining_sec: int = 0
        self._tier_filter: str = "all"  # "all" | "SA" | "S" | "A" | "B" | "C" | "D"
        self._upcoming_hours: int = 24  # 24 or 48
        self._legend_expanded: bool = False

        # Live 1-second UI handles (cleared on re-render)
        self._countdown_entries: List[Tuple[QLabel, datetime, str, str]] = []
        self._current_progress_bar: Optional[QProgressBar] = None
        self._active_workers: List[ArbitrationFetchWorker] = []

        self._tick_timer = QTimer(self)
        self._tick_timer.setInterval(1000)
        self._tick_timer.timeout.connect(self._on_second_tick)

        self._cooldown_timer = QTimer(self)
        self._cooldown_timer.setInterval(1000)
        self._cooldown_timer.timeout.connect(self._on_cooldown_tick)

        self._build_ui()
        self._apply_theme()
        self._retranslate_chrome()
        self._render_body()

    # ---- Public API ----

    @property
    def is_tab_active(self) -> bool:
        return self._tab_active

    @property
    def schedule(self) -> Optional[ArbitrationSchedule]:
        return self._schedule

    @property
    def current_window(self) -> Optional[ArbitrationWindow]:
        return self._window

    def _fpx(self, base_px: int) -> int:
        return scale_ui_font_px(base_px, self._font_px)

    def set_language(self, lang: str) -> None:
        if not lang:
            return
        self._lang = lang
        self._retranslate_chrome()
        self._update_status_bar()
        self._render_body()

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        if isinstance(colors, dict) and colors:
            self._theme_colors = dict(colors)
            self._apply_theme()
            self._render_body()

    def set_font_size(self, px: int) -> None:
        self._font_px = clamp_overlay_font_size(px)
        self._apply_theme()
        self._update_status_bar()
        self._render_body()

    def set_schedule(
        self,
        schedule: Optional[ArbitrationSchedule],
        *,
        now_utc: Optional[datetime] = None,
    ) -> None:
        """Inject a parsed schedule directly (used after background fetch or in deterministic tests)."""
        self._schedule = schedule
        self._last_error = ""
        self._window = (
            resolve_arbitration_window(schedule, now_utc=now_utc, upcoming_hours=self._upcoming_hours)
            if schedule is not None
            else None
        )
        self._update_status_bar()
        self._render_body()

    def set_tier_filter(self, filter_key: str) -> None:
        if filter_key not in ("all", "SA", "S", "A", "B", "C", "D"):
            return
        self._tier_filter = filter_key
        self._render_body()

    def set_upcoming_hours(self, hours: int) -> None:
        self._upcoming_hours = 48 if int(hours) >= 48 else 24
        if self._schedule is not None:
            self._window = resolve_arbitration_window(self._schedule, upcoming_hours=self._upcoming_hours)
        self._render_body()

    def activate_tab(self) -> None:
        """Called when the Arbitration tab becomes visible; starts 1s timer & loads cache/live data."""
        self._tab_active = True
        if not self._tick_timer.isActive():
            self._tick_timer.start()

        if self._schedule is None:
            cached = load_cached_arbitration(cache_path=self._cache_path)
            if cached is not None:
                self._schedule = cached
                self._window = resolve_arbitration_window(cached, upcoming_hours=self._upcoming_hours)
                self._update_status_bar()
                self._render_body()

        if self._auto_fetch:
            need_fetch = (
                self._schedule is None
                or not self._schedule.server_time_verified
                or self._schedule.from_cache
                or (self._schedule.age_minutes() * 60.0) >= CACHE_FRESH_TTL_SEC
                or (self._window is not None and not self._window.alignment_ok)
            )
            if need_fetch:
                self.refresh_now(force=True)

    def deactivate_tab(self) -> None:
        """Stop countdown timer when switching away or hiding panel (0% idle CPU)."""
        self._tab_active = False
        if self._tick_timer.isActive():
            self._tick_timer.stop()

    def shutdown(self) -> None:
        """Safely stop timers and join any in-flight QThread workers before exit."""
        self.deactivate_tab()
        if self._cooldown_timer.isActive():
            self._cooldown_timer.stop()
        self._spinner.stop()
        for w in list(self._active_workers):
            try:
                w.fetched.disconnect()
            except Exception:
                pass
            try:
                w.failed.disconnect()
            except Exception:
                pass
            if w.isRunning():
                w.setParent(None)
                w.wait(1500)
        self._active_workers.clear()

    def refresh_now(self, force: bool = False) -> None:
        """Launch asynchronous QThread fetch of `https://browse.wf/arbys.txt`."""
        if self._is_fetching:
            return
        if not force and self._cooldown_remaining_sec > 0:
            return
        self._is_fetching = True
        self._last_error = ""
        self._btn_refresh.setEnabled(False)
        self._spinner.show()
        self._spinner.start()
        self._update_status_bar()

        worker = ArbitrationFetchWorker(
            lang=self._lang,
            cache_path=self._cache_path,
            fetcher=self._fetcher,
            parent=self,
        )
        self._active_workers.append(worker)
        worker.fetched.connect(self._on_fetch_succeeded)
        worker.failed.connect(self._on_fetch_failed)
        worker.finished.connect(lambda w=worker: self._cleanup_worker(w))
        worker.start()

    # ---- UI Construction ----

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(8)

        # Status & refresh toolbar
        self._toolbar = QFrame()
        self._toolbar.setObjectName("ArbToolbar")
        tb_lay = QHBoxLayout(self._toolbar)
        tb_lay.setContentsMargins(12, 8, 12, 8)
        tb_lay.setSpacing(8)

        self._spinner = WorkingSpinnerWidget(size_px=18, parent=self._toolbar)
        self._spinner.hide()
        tb_lay.addWidget(self._spinner)

        self._lbl_status = QLabel("")
        self._lbl_status.setObjectName("ArbStatusLabel")
        self._lbl_status.setWordWrap(True)
        tb_lay.addWidget(self._lbl_status, stretch=1)

        self._btn_refresh = QPushButton("")
        self._btn_refresh.setObjectName("SecondaryBtn")
        self._btn_refresh.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_refresh.clicked.connect(lambda: self.refresh_now(force=False))
        tb_lay.addWidget(self._btn_refresh)
        root.addWidget(self._toolbar)

        # Scroll area for Hero + Next S-tier + Upcoming Schedule + Legend
        self._scroll_area = QScrollArea()
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self._scroll_body = QWidget()
        self._scroll_body.setObjectName("ArbScrollBody")
        self._body_lay = QVBoxLayout(self._scroll_body)
        self._body_lay.setContentsMargins(4, 4, 8, 12)
        self._body_lay.setSpacing(12)
        self._scroll_area.setWidget(self._scroll_body)
        root.addWidget(self._scroll_area, stretch=1)

    @staticmethod
    def _blend_hex(c1_hex: str, c2_hex: str, ratio: float) -> str:
        a = QColor(c1_hex)
        b = QColor(c2_hex)
        r = max(0, min(255, int(round(a.red() * (1.0 - ratio) + b.red() * ratio))))
        g = max(0, min(255, int(round(a.green() * (1.0 - ratio) + b.green() * ratio))))
        bl = max(0, min(255, int(round(a.blue() * (1.0 - ratio) + b.blue() * ratio))))
        return f"#{r:02X}{g:02X}{bl:02X}"

    @staticmethod
    def _rgba_str(c_hex: str, alpha: float) -> str:
        c = QColor(c_hex)
        a = max(0, min(255, int(round(alpha * 255))))
        return f"rgba({c.red()}, {c.green()}, {c.blue()}, {a})"

    @staticmethod
    def _contrast_fg(bg_hex: str) -> str:
        c = QColor(bg_hex)
        lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
        return "#0B0F19" if lum >= 150 else "#FFFFFF"

    def _apply_theme(self) -> None:
        c = self._theme_colors
        bg = c.get("bg", "#120C20")
        border = c.get("border", "#A876FF")
        accent = c.get("accent", "#FFD166")
        text = c.get("text", "#F3ECFF")

        surface = self._blend_hex(bg, "#FFFFFF", 0.055)
        surface_alt = self._blend_hex(bg, border, 0.10)
        surface_pressed = self._blend_hex(bg, "#000000", 0.16)
        border_soft = self._blend_hex(bg, border, 0.42)
        border_dim = self._blend_hex(bg, border, 0.24)
        # 3-tier text contrast hierarchy derived from theme text color
        text_tier2 = self._blend_hex(text, bg, 0.14)
        muted = self._rgba_str(text, 0.60)
        disabled_fg = self._rgba_str(text, 0.40)
        disabled_bg = self._blend_hex(bg, "#FFFFFF", 0.04)
        f11 = self._fpx(11)
        f12 = self._fpx(12)
        f13 = self._fpx(13)
        f15 = self._fpx(15)

        self.setStyleSheet(
            f"""
            QWidget#ArbScrollBody {{
                background-color: {bg};
                color: {text_tier2};
                font-size: {f12}px;
            }}
            QFrame#ArbToolbar {{
                background-color: {surface_alt};
                border: 1px solid {border_dim};
                border-radius: 8px;
            }}
            QLabel#ArbStatusLabel {{
                color: {muted};
                font-size: {f11}px;
                background: transparent;
                border: none;
            }}
            QFrame#ArbCard {{
                background-color: {surface};
                border: 1px solid {border_dim};
                border-radius: 8px;
            }}
            QFrame#ArbRowCard {{
                background-color: {surface};
                border: none;
                border-radius: 6px;
            }}
            QLabel#ArbSectionTitle {{
                color: {accent};
                font-size: {f13}px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QLabel#ArbHeroTitle {{
                color: {text};
                font-size: {f15}px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QLabel#ArbCardTitle {{
                color: {text};
                font-size: {f12}px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QLabel#ArbCardMeta {{
                color: {muted};
                font-size: {f11}px;
                background: transparent;
                border: none;
            }}
            QLabel#ArbCountdown {{
                color: {accent};
                font-size: {f12}px;
                font-weight: bold;
                background: transparent;
                border: none;
            }}
            QPushButton#ArbFilterPill {{
                background-color: {surface};
                color: {text_tier2};
                border: 1px solid {border_soft};
                border-radius: 6px;
                padding: 4px 10px;
                font-size: {f11}px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#ArbFilterPill:hover {{
                background-color: {surface_alt};
                color: {text};
                border-color: {accent};
            }}
            QPushButton#ArbFilterPill:pressed {{
                background-color: {surface_pressed};
            }}
            QPushButton#ArbFilterPill:checked {{
                background-color: {border};
                color: {self._contrast_fg(border)};
                border: 1px solid {accent};
            }}
            QPushButton#ArbFilterPill:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QPushButton#ArbLegendToggle {{
                background-color: transparent;
                color: {accent};
                border: none;
                border-bottom: 1px solid {border_soft};
                border-radius: 0px;
                padding: 4px 2px;
                font-size: {f12}px;
                font-weight: bold;
                text-align: left;
                outline: none;
            }}
            QPushButton#ArbLegendToggle:hover {{
                color: {text};
                border-bottom: 1px solid {accent};
            }}
            QPushButton#ArbLegendToggle:pressed {{
                color: {muted};
            }}
            """
        )

    def _retranslate_chrome(self) -> None:
        self._update_refresh_btn()
        self._update_status_bar()

    def _update_refresh_btn(self) -> None:
        base = _t(self._lang, "🔄 刷新", "🔄 Refresh")
        if self._cooldown_remaining_sec > 0 and not self._is_fetching:
            self._btn_refresh.setText(f"{base} ({self._cooldown_remaining_sec}s)")
        else:
            self._btn_refresh.setText(base)

    def _update_status_bar(self) -> None:
        lang = self._lang
        f11 = self._fpx(11)
        if self._is_fetching:
            self._lbl_status.setText(
                _t(lang, "正在后台拉取 browse.wf/arbys.txt 并校验服务器时间…", "Fetching browse.wf/arbys.txt & syncing server time...")
            )
            self._lbl_status.setStyleSheet(f"color: #38BDF8; font-size: {f11}px; background: transparent; border: none;")
            return
        if self._last_error:
            cached_note = (
                _t(lang, "（当前显示本地缓存排期）", " (showing local cached schedule)")
                if self._schedule is not None
                else ""
            )
            self._lbl_status.setText(f"⚠ {self._last_error}{cached_note}")
            self._lbl_status.setStyleSheet(f"color: #F59E0B; font-size: {f11}px; background: transparent; border: none;")
            return
        if self._schedule is None or self._window is None:
            self._lbl_status.setText(
                _t(lang, "尚未加载仲裁排期，点击右侧「刷新」从 browse.wf 拉取。", "No Arbitration schedule loaded. Click Refresh to fetch from browse.wf.")
            )
            self._lbl_status.setStyleSheet("")
            return

        w = self._window
        if not w.alignment_ok:
            msg = w.alignment_warning_zh if _is_zh(lang) else w.alignment_warning_en
            self._lbl_status.setText(f"⚠ {msg}")
            self._lbl_status.setStyleSheet(f"color: #FB923C; font-size: {f11}px; font-weight: bold; background: transparent; border: none;")
            return

        if w.server_time_verified and abs(w.clock_offset_sec) >= CLOCK_SKEW_WARN_THRESHOLD_SEC:
            msg = w.alignment_warning_zh if _is_zh(lang) else w.alignment_warning_en
            self._lbl_status.setText(f"⚠ {msg}")
            self._lbl_status.setStyleSheet(f"color: #FDE68A; font-size: {f11}px; background: transparent; border: none;")
            return

        local_ts = self._schedule.fetched_at_utc.astimezone().strftime("%H:%M:%S")
        if self._schedule.from_cache:
            self._lbl_status.setText(
                _t(
                    lang,
                    f"📦 本地缓存排期（更新于 {local_ts}）· 正在等待时间校验",
                    f"📦 Cached schedule ({local_ts}) · Awaiting live clock sync",
                )
            )
            self._lbl_status.setStyleSheet(f"color: #FDE68A; font-size: {f11}px; background: transparent; border: none;")
        else:
            off_txt = f"{abs(w.clock_offset_sec):.1f}s"
            self._lbl_status.setText(
                _t(
                    lang,
                    f"● 已与 browse.wf 实时对齐（偏差 {off_txt} · 更新于 {local_ts} · 共 {len(self._schedule.slots):,} 条排期）",
                    f"● Synced with browse.wf (skew {off_txt} · {local_ts} · {len(self._schedule.slots):,} hourly slots)",
                )
            )
            self._lbl_status.setStyleSheet(f"color: #6EE7B7; font-size: {f11}px; background: transparent; border: none;")

    # ---- Worker & Timer Slots ----

    def _on_fetch_succeeded(self, sched: ArbitrationSchedule) -> None:
        self._is_fetching = False
        self._spinner.stop()
        self._spinner.hide()
        self._schedule = sched
        self._last_error = ""
        self._window = resolve_arbitration_window(sched, upcoming_hours=self._upcoming_hours)
        self._cooldown_remaining_sec = REFRESH_COOLDOWN_SEC
        self._btn_refresh.setEnabled(False)
        self._update_refresh_btn()
        self._cooldown_timer.start()
        self._update_status_bar()
        self._render_body()

    def _on_fetch_failed(self, err_msg: str) -> None:
        self._is_fetching = False
        self._spinner.stop()
        self._spinner.hide()
        self._last_error = err_msg or _t(self._lang, "拉取仲裁排期失败", "Failed to fetch Arbitration schedule")
        self._cooldown_remaining_sec = 0
        self._cooldown_timer.stop()
        self._btn_refresh.setEnabled(True)
        self._update_refresh_btn()
        self._update_status_bar()
        if self._schedule is None:
            self._render_body()

    def _on_cooldown_tick(self) -> None:
        self._cooldown_remaining_sec = max(0, self._cooldown_remaining_sec - 1)
        if self._cooldown_remaining_sec <= 0:
            self._cooldown_timer.stop()
            if not self._is_fetching:
                self._btn_refresh.setEnabled(True)
        self._update_refresh_btn()

    def _cleanup_worker(self, worker: ArbitrationFetchWorker) -> None:
        if worker in self._active_workers:
            self._active_workers.remove(worker)
        worker.deleteLater()

    def _on_second_tick(self) -> None:
        if self._schedule is None or self._window is None:
            return
        now_utc = datetime.now(tz=timezone.utc)
        aligned_now = now_utc + timedelta(seconds=self._window.clock_offset_sec)

        # Auto-rollover right on the exact hourly boundary (0ms latency, uses local 44k-slot table!)
        cur = self._window.current
        if cur is not None and aligned_now >= cur.end_utc:
            self._window = resolve_arbitration_window(
                self._schedule,
                now_utc=now_utc,
                upcoming_hours=self._upcoming_hours,
            )
            self._update_status_bar()
            self._render_body()
            return

        alive: List[Tuple[QLabel, datetime, str, str]] = []
        for lbl, target_utc, zh_pre, en_pre in self._countdown_entries:
            pre = zh_pre if _is_zh(self._lang) else en_pre
            cd = format_countdown(target_utc, now=aligned_now, lang=self._lang)
            try:
                lbl.setText(f"{pre}{cd}")
            except RuntimeError:
                continue
            alive.append((lbl, target_utc, zh_pre, en_pre))
        self._countdown_entries = alive

        if self._current_progress_bar is not None and cur is not None:
            frac = self._window.current_progress(now_utc=now_utc)
            try:
                self._current_progress_bar.setValue(int(round(frac * 1000.0)))
                self._current_progress_bar.setToolTip(
                    _t(self._lang, f"当前仲裁进度：{frac * 100.0:.1f}%", f"Current slot progress: {frac * 100.0:.1f}%")
                )
            except RuntimeError:
                self._current_progress_bar = None

    # ---- Rendering Helpers ----

    def _clear_body(self) -> None:
        self._countdown_entries.clear()
        self._current_progress_bar = None
        while self._body_lay.count():
            item = self._body_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_sublayout(item.layout())

    def _clear_sublayout(self, lay: Any) -> None:
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_sublayout(item.layout())

    def _make_badge(self, text: str, bg_hex: str, fg_hex: str = "#FFFFFF", *, pad: str = "2px 7px") -> QLabel:
        b = QLabel(text)
        b.setStyleSheet(
            f"QLabel {{ background-color: {bg_hex}; color: {fg_hex}; border: none; "
            f"border-radius: 4px; padding: {pad}; font-size: {self._fpx(11)}px; font-weight: bold; }}"
        )
        return b

    def _make_tier_badge(self, tier: str, *, full_label: bool = False) -> QLabel:
        tm = TIER_META.get(tier, TIER_META["B"])
        if full_label:
            txt = tm["label_zh"] if _is_zh(self._lang) else tm["label_en"]
            pad = "3px 9px"
        else:
            txt = f"{tier} 级" if _is_zh(self._lang) else tier
            pad = "2px 7px"
        b = self._make_badge(txt, tm["bg"], tm["fg"], pad=pad)
        b.setToolTip(tm["desc_zh"] if _is_zh(self._lang) else tm["desc_en"])
        return b

    def _make_countdown_label(
        self,
        target_utc: datetime,
        *,
        aligned_now: datetime,
        zh_prefix: str = "⏱ ",
        en_prefix: str = "⏱ ",
    ) -> QLabel:
        lbl = QLabel("")
        lbl.setObjectName("ArbCountdown")
        pre = zh_prefix if _is_zh(self._lang) else en_prefix
        lbl.setText(f"{pre}{format_countdown(target_utc, now=aligned_now, lang=self._lang)}")
        self._countdown_entries.append((lbl, target_utc, zh_prefix, en_prefix))
        return lbl

    def _toggle_legend(self) -> None:
        self._legend_expanded = not self._legend_expanded
        self._render_body()

    def _render_body(self) -> None:
        self._clear_body()
        lang = self._lang

        if self._schedule is None or self._window is None:
            card = QFrame()
            card.setObjectName("ArbCard")
            lay = QVBoxLayout(card)
            lay.setContentsMargins(12, 10, 12, 10)
            lay.setSpacing(6)
            if self._is_fetching:
                msg = _t(lang, "正在后台拉取 browse.wf/arbys.txt 仲裁排期…", "Fetching Arbitration schedule from browse.wf/arbys.txt...")
            elif self._last_error:
                msg = _t(
                    lang,
                    f"拉取失败：{self._last_error}\n请检查网络连接后点击重试。",
                    f"Fetch failed: {self._last_error}\nCheck your network and retry.",
                )
            else:
                msg = _t(lang, "点击右上角「刷新」加载实时仲裁排期与效率评级。", "Click Refresh above to load live Arbitration schedule.")
            lbl = QLabel(msg)
            lbl.setWordWrap(True)
            lbl.setObjectName("ArbCardMeta")
            lay.addWidget(lbl)
            if self._last_error and not self._is_fetching:
                row = QHBoxLayout()
                btn_retry = QPushButton(_t(lang, "🔄 立即重试", "🔄 Retry Now"))
                btn_retry.setObjectName("AccentBtn")
                btn_retry.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_retry.clicked.connect(lambda: self.refresh_now(force=True))
                row.addWidget(btn_retry)
                row.addStretch(1)
                lay.addLayout(row)
            self._body_lay.addWidget(card)
            self._body_lay.addStretch(1)
            return

        w = self._window
        aligned_now = w.aligned_now_utc
        ref_local_date = aligned_now.astimezone().date()

        # 1. Current Active Arbitration Hero Card
        sec_cur = QLabel(_t(lang, "⚖ 当前进行中仲裁", "⚖ Active Arbitration"))
        sec_cur.setObjectName("ArbSectionTitle")
        self._body_lay.addWidget(sec_cur)

        cur = w.current
        if cur is not None:
            tm = TIER_META.get(cur.tier, TIER_META["B"])
            hero_bg = self._blend_hex(self._theme_colors.get("bg", "#120C20"), tm["border"], 0.14)
            hero = QFrame()
            hero.setObjectName("ArbHeroCard")
            hero.setStyleSheet(
                f"QFrame#ArbHeroCard {{ background-color: {hero_bg}; border: 1.5px solid {tm['border']}; border-radius: 8px; }}"
            )
            h_lay = QVBoxLayout(hero)
            h_lay.setContentsMargins(12, 12, 12, 12)
            h_lay.setSpacing(8)

            top_row = QHBoxLayout()
            top_row.setSpacing(8)
            top_row.addWidget(self._make_tier_badge(cur.tier, full_label=True))
            if cur.meta.faction:
                top_row.addWidget(FactionIconWidget(cur.meta.faction, lang=lang, size_px=22))
            top_row.addWidget(self._make_badge(cur.meta.display_mission(lang), "#334155", "#F8FAFC"))
            top_row.addStretch(1)
            slot_lbl = QLabel(_format_local_slot_range(cur))
            slot_lbl.setObjectName("ArbCardMeta")
            top_row.addWidget(slot_lbl)
            h_lay.addLayout(top_row)

            mid_row = QHBoxLayout()
            mid_row.setSpacing(8)
            node_lbl = QLabel(f"{cur.meta.display_node(lang)}  ·  {cur.meta.display_faction(lang)}")
            node_lbl.setObjectName("ArbHeroTitle")
            node_lbl.setWordWrap(True)
            mid_row.addWidget(node_lbl, stretch=1)
            mid_row.addWidget(
                self._make_countdown_label(
                    cur.end_utc,
                    aligned_now=aligned_now,
                    zh_prefix="距离轮换：",
                    en_prefix="Rotates in: ",
                )
            )
            h_lay.addLayout(mid_row)

            reason_txt = cur.meta.reason_zh if _is_zh(lang) else cur.meta.reason_en
            if reason_txt:
                r_lbl = QLabel(reason_txt)
                r_lbl.setObjectName("ArbCardMeta")
                r_lbl.setWordWrap(True)
                h_lay.addWidget(r_lbl)

            pbar = QProgressBar()
            pbar.setRange(0, 1000)
            frac = w.current_progress()
            pbar.setValue(int(round(frac * 1000.0)))
            pbar.setTextVisible(False)
            pbar.setFixedHeight(7)
            pbar.setStyleSheet(
                f"""
                QProgressBar {{
                    background-color: rgba(255, 255, 255, 20);
                    border: none;
                    border-radius: 3px;
                }}
                QProgressBar::chunk {{
                    background-color: {tm['border']};
                    border-radius: 3px;
                }}
                """
            )
            pbar.setToolTip(
                _t(lang, f"当前仲裁进度：{frac * 100.0:.1f}%", f"Current slot progress: {frac * 100.0:.1f}%")
            )
            self._current_progress_bar = pbar
            h_lay.addWidget(pbar)
            self._body_lay.addWidget(hero)
        else:
            empty_c = QFrame()
            empty_c.setObjectName("ArbCard")
            el = QVBoxLayout(empty_c)
            el.setContentsMargins(12, 10, 12, 10)
            el.addWidget(
                QLabel(
                    _t(
                        lang,
                        "当前时刻未匹配到有效仲裁时段，请检查本机系统时间或点击右上角刷新。",
                        "No active Arbitration slot matched the current clock. Check system time or Refresh.",
                    )
                )
            )
            self._body_lay.addWidget(empty_c)

        # 2. Next S-Tier Quick Forecast Card
        if w.next_s_tier is not None:
            ns = w.next_s_tier
            s_card = QFrame()
            s_card.setObjectName("ArbNextSCard")
            s_bg = self._blend_hex(self._theme_colors.get("bg", "#120C20"), "#F59E0B", 0.10)
            s_card.setStyleSheet(
                f"QFrame#ArbNextSCard {{ background-color: {s_bg}; border: 1px solid rgba(245, 158, 11, 140); border-radius: 8px; }}"
            )
            s_lay = QHBoxLayout(s_card)
            s_lay.setContentsMargins(12, 8, 12, 8)
            s_lay.setSpacing(8)
            s_lay.addWidget(self._make_badge(_t(lang, "★ 下个 S 级神图", "★ Next S-Tier"), "#D97706", "#FFFFFF"))
            if ns.meta.faction:
                s_lay.addWidget(FactionIconWidget(ns.meta.faction, lang=lang, size_px=18))
            s_info = QLabel(
                f"{ns.meta.display_node(lang)} · {ns.meta.display_mission(lang)} ({_format_local_start_label(ns, ref_local_date=ref_local_date, lang=lang)})"
            )
            s_info.setObjectName("ArbCardTitle")
            s_info.setWordWrap(True)
            s_info.setToolTip(ns.meta.reason_zh if _is_zh(lang) else ns.meta.reason_en)
            s_lay.addWidget(s_info, stretch=1)
            s_lay.addWidget(
                self._make_countdown_label(
                    ns.start_utc,
                    aligned_now=aligned_now,
                    zh_prefix="还剩 ",
                    en_prefix="in ",
                )
            )
            self._body_lay.addWidget(s_card)

        # 3. Upcoming Schedule Header + S/A/B/C/D Filter Pills + 24h/48h Toggle
        hdr_row = QHBoxLayout()
        hdr_row.setSpacing(8)
        sec_up = QLabel(
            _t(lang, f"📅 未来 {self._upcoming_hours} 小时仲裁排期", f"📅 Upcoming {self._upcoming_hours}h Schedule")
        )
        sec_up.setObjectName("ArbSectionTitle")
        hdr_row.addWidget(sec_up, stretch=1)

        for hrs in (24, 48):
            hb = QPushButton(_t(lang, f"{hrs}小时", f"{hrs}h"))
            hb.setObjectName("ArbFilterPill")
            hb.setCheckable(True)
            hb.setChecked(self._upcoming_hours == hrs)
            hb.setCursor(Qt.CursorShape.PointingHandCursor)
            hb.clicked.connect(lambda _c=False, h=hrs: self.set_upcoming_hours(h))
            hdr_row.addWidget(hb)
        self._body_lay.addLayout(hdr_row)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(6)
        filter_opts = (
            ("all", _t(lang, "全部", "All")),
            ("SA", _t(lang, "仅 S/A 高效", "S / A Only")),
            ("S", "S"),
            ("A", "A"),
            ("B", "B"),
            ("C", "C"),
            ("D", "D"),
        )
        for fkey, flbl in filter_opts:
            pb = QPushButton(flbl)
            pb.setObjectName("ArbFilterPill")
            pb.setCheckable(True)
            pb.setChecked(self._tier_filter == fkey)
            pb.setCursor(Qt.CursorShape.PointingHandCursor)
            pb.clicked.connect(lambda _c=False, k=fkey: self.set_tier_filter(k))
            filter_row.addWidget(pb)
        filter_row.addStretch(1)
        self._body_lay.addLayout(filter_row)

        filtered_up = self._filter_entries(w.upcoming)
        if filtered_up:
            for ent in filtered_up:
                row_card = QFrame()
                if ent.tier == "S":
                    row_card.setObjectName("ArbRowCardS")
                    rc_bg = self._blend_hex(self._theme_colors.get("bg", "#120C20"), "#F59E0B", 0.09)
                    row_card.setStyleSheet(
                        f"QFrame#ArbRowCardS {{ background-color: {rc_bg}; border: 1px solid rgba(217, 119, 6, 125); border-radius: 6px; }}"
                    )
                else:
                    row_card.setObjectName("ArbRowCard")
                rl = QHBoxLayout(row_card)
                rl.setContentsMargins(12, 8, 12, 8)
                rl.setSpacing(8)

                rl.addWidget(self._make_tier_badge(ent.tier, full_label=False))
                if ent.meta.faction:
                    rl.addWidget(FactionIconWidget(ent.meta.faction, lang=lang, size_px=18))
                rl.addWidget(self._make_badge(ent.meta.display_mission(lang), "#334155", "#E2E8F0", pad="1px 6px"))

                title = QLabel(ent.meta.display_node(lang))
                title.setObjectName("ArbCardTitle")
                title.setWordWrap(True)
                tip = ent.meta.reason_zh if _is_zh(lang) else ent.meta.reason_en
                if tip:
                    title.setToolTip(tip)
                    row_card.setToolTip(tip)
                rl.addWidget(title, stretch=1)

                t_lbl = QLabel(_format_local_start_label(ent, ref_local_date=ref_local_date, lang=lang))
                t_lbl.setObjectName("ArbCardMeta")
                rl.addWidget(t_lbl)

                rl.addWidget(
                    self._make_countdown_label(
                        ent.start_utc,
                        aligned_now=aligned_now,
                        zh_prefix="",
                        en_prefix="",
                    )
                )
                self._body_lay.addWidget(row_card)
        else:
            empty_u = QFrame()
            empty_u.setObjectName("ArbCard")
            eu_lay = QVBoxLayout(empty_u)
            eu_lay.setContentsMargins(11, 8, 11, 8)
            elbl = QLabel(
                _t(
                    lang,
                    f"未来 {self._upcoming_hours} 小时内暂无符合当前评级筛选的仲裁任务，可切换「48小时」或放宽评级。",
                    f"No Arbitration missions match this filter in the next {self._upcoming_hours}h.",
                )
            )
            elbl.setObjectName("ArbCardMeta")
            elbl.setWordWrap(True)
            eu_lay.addWidget(elbl)
            self._body_lay.addWidget(empty_u)

        # 4. Collapsible Efficiency Rating Legend (S / A / B / C / D)
        arrow = "▾" if self._legend_expanded else "▸"
        hint = _t(lang, "收起" if self._legend_expanded else "展开", "Collapse" if self._legend_expanded else "Expand")
        btn_leg = QPushButton(
            _t(lang, f"{arrow} 📊 仲裁效率评级说明 (S / A / B / C / D)   [{hint}]", f"{arrow} 📊 Efficiency Tier Legend (S / A / B / C / D)   [{hint}]")
        )
        btn_leg.setObjectName("ArbLegendToggle")
        btn_leg.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_leg.clicked.connect(self._toggle_legend)
        self._body_lay.addWidget(btn_leg)

        if self._legend_expanded:
            leg_card = QFrame()
            leg_card.setObjectName("ArbCard")
            leg_lay = QVBoxLayout(leg_card)
            leg_lay.setContentsMargins(10, 8, 10, 8)
            leg_lay.setSpacing(5)
            for tk in TIER_ORDER:
                tm = TIER_META[tk]
                lrow = QHBoxLayout()
                lrow.setSpacing(8)
                lrow.addWidget(self._make_tier_badge(tk, full_label=False))
                dl = QLabel(tm["desc_zh"] if _is_zh(lang) else tm["desc_en"])
                dl.setObjectName("ArbCardMeta")
                dl.setWordWrap(True)
                lrow.addWidget(dl, stretch=1)
                leg_lay.addLayout(lrow)
            self._body_lay.addWidget(leg_card)

        self._body_lay.addStretch(1)

    def _filter_entries(self, entries: List[ArbitrationEntry]) -> List[ArbitrationEntry]:
        if self._tier_filter == "all":
            return list(entries)
        if self._tier_filter == "SA":
            return [e for e in entries if e.tier in ("S", "A")]
        return [e for e in entries if e.tier == self._tier_filter]
