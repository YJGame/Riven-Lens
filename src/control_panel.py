"""Visual Settings & Control Panel for Warframe Riven Overlay.

A standard interactive desktop window (clickable, NOT click-through). Closing
the window hides it back to the system tray instead of exiting the application,
and automatically re-locks the overlay to click-through mode.

Sections:
  1. Global Hotkey Customization (live key capture + hot-reload + conflict alerts)
  2. Warframe.market Query & Local Database Update (live status & progress bar)
  3. Appearance, Position & Preferences (Drag unlock / Reset position, Font size
     10px~24px live slider, Language switcher, and Launch default monitoring mode)
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Optional

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    QStringListModel,
    Qt,
    QTimer,
    pyqtProperty,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QCloseEvent,
    QColor,
    QFont,
    QGuiApplication,
    QHideEvent,
    QIcon,
    QKeyEvent,
    QKeySequence,
    QMoveEvent,
    QPainter,
    QPaintEvent,
    QPen,
    QPixmap,
    QResizeEvent,
    QShortcut,
    QShowEvent,
    QWheelEvent,
)
from PyQt6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QCompleter,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsOpacityEffect,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLayoutItem,
    QLineEdit,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from src.audio_cue import validate_wav_file
from src.data_updater import get_data_dir
from src.dummy_proof import is_readable_theme_contrast, is_safe_global_hotkey
from src.ee_log_watcher import inspect_ee_log_status
from src.hotkey_manager import (
    DEFAULT_EXPORT_HOTKEY,
    DEFAULT_LOCK_HOTKEY,
    DEFAULT_OPEN_PANEL_HOTKEY,
    DEFAULT_SNIP_PRICE_HOTKEY,
    HotkeyApplyReport,
    _MACOS_VK_TO_CANON,
    parse_hotkey_string,
)
from src.i18n import I18N, LANGUAGE_DISPLAY_NAMES, SUPPORTED_LANGS
from src.macos_support import (
    has_accessibility_permission,
    has_input_monitoring_permission,
    has_screen_recording_permission,
    is_macos,
    open_privacy_pane,
    request_input_monitoring_permission,
    request_screen_recording_permission,
)
from src.roi_manager import (
    MODE_CYCLE_ORDER,
    MODE_PAUSED,
    MODE_SINGLE_RIVEN,
    format_mode_badge,
)
from src.settings_manager import (
    DEFAULT_EE_LOG_DELAY_MS,
    DEFAULT_MAIN_TAB_ORDER,
    DEFAULT_PANEL_HEIGHT,
    DEFAULT_PANEL_WIDTH,
    DEFAULT_THEME_PRESET,
    MAX_OVERLAY_FONT_PX,
    MIN_OVERLAY_FONT_PX,
    MIN_PANEL_HEIGHT,
    MIN_PANEL_WIDTH,
    THEME_COLOR_KEYS,
    THEME_PRESET_ORDER,
    THEME_PRESETS,
    VALID_EE_LOG_DELAYS_MS,
    UserSettings,
    blend_hex,
    build_themed_menu_qss,
    clamp_overlay_font_size,
    is_paper_brutal_theme,
    normalize_ee_log_delay_ms,
    normalize_hex_color,
    normalize_tab_order,
    resolve_safe_theme_tokens_from_colors,
    resolve_theme_colors,
    scale_ui_font_px,
)
from src.tray_manager import load_app_icon
from src.version_info import APP_BUILD_DATE, DEFAULT_RELEASE_URL, is_newer_build_date
from src.wishlist_store import WishlistStore
from src.user_manual_dialog import UserManualDialog, UserManualTabWidget
from src.wm_client import WMMarketReport

# Map Qt.Key values to canonical hotkey names accepted by `parse_hotkey_string`
_QT_KEY_NAMES = {
    **{getattr(Qt.Key, f"Key_F{i}"): f"F{i}" for i in range(1, 13)},
    **{getattr(Qt.Key, f"Key_{chr(c)}"): chr(c) for c in range(ord("A"), ord("Z") + 1)},
    **{getattr(Qt.Key, f"Key_{d}"): str(d) for d in range(10)},
    Qt.Key.Key_Escape: "ESC",
    Qt.Key.Key_Tab: "Tab",
    Qt.Key.Key_Space: "Space",
    Qt.Key.Key_Insert: "Insert",
    Qt.Key.Key_Delete: "Delete",
    Qt.Key.Key_Home: "Home",
    Qt.Key.Key_End: "End",
    Qt.Key.Key_PageUp: "PageUp",
    Qt.Key.Key_PageDown: "PageDown",
    Qt.Key.Key_Pause: "Pause",
    Qt.Key.Key_QuoteLeft: "`",
    Qt.Key.Key_Minus: "-",
    Qt.Key.Key_Equal: "=",
    Qt.Key.Key_BracketLeft: "[",
    Qt.Key.Key_BracketRight: "]",
}

_MODIFIER_ONLY_KEYS = {
    Qt.Key.Key_Control,
    Qt.Key.Key_Shift,
    Qt.Key.Key_Alt,
    Qt.Key.Key_Meta,
    Qt.Key.Key_AltGr,
}


def read_local_db_metadata(data_dir: Optional[Path] = None) -> tuple[Optional[str], int]:
    """Read last-updated local timestamp string and weapon count from `weapons_riven.json`."""
    d = data_dir or get_data_dir()
    weapons_path = d / "weapons_riven.json"
    if not weapons_path.is_file():
        return None, 0
    try:
        payload = json.loads(weapons_path.read_text(encoding="utf-8"))
        count = int(payload.get("weapon_count") or len(payload.get("weapons") or {}))
        ts = payload.get("updated_at")
        if isinstance(ts, (int, float)) and ts > 0:
            dt = datetime.fromtimestamp(float(ts))
            return dt.strftime("%Y-%m-%d %H:%M"), count
        iso = payload.get("updated_at_iso")
        if isinstance(iso, str) and iso:
            return iso.replace("T", " ")[:16], count
        return None, count
    except Exception:
        return None, 0


class _NoWheelSlider(QSlider):
    """QSlider that ignores mouse-wheel events so scrolling never alters font size."""

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        event.ignore()


class _NoWheelSpinBox(QSpinBox):
    """QSpinBox that ignores mouse-wheel events so scrolling never alters font size."""

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        event.ignore()


def _stop_popup_dropdown_animation(owner: QWidget, popup: Optional[QWidget] = None) -> None:
    """Safely stop an in-flight dropdown popup animation and restore full opacity."""
    anim = getattr(owner, "_popup_anim", None)
    end_pos = getattr(owner, "_popup_anim_end_pos", None)
    target = popup or getattr(owner, "_popup_anim_target", None)
    owner._popup_anim = None  # type: ignore[attr-defined]
    owner._popup_anim_target = None  # type: ignore[attr-defined]
    owner._popup_anim_end_pos = None  # type: ignore[attr-defined]
    if anim is not None:
        try:
            anim.stop()
        except RuntimeError:
            pass
        try:
            anim.deleteLater()
        except RuntimeError:
            pass
    if target is not None:
        try:
            target.setWindowOpacity(1.0)
            if isinstance(end_pos, QPoint):
                target.move(end_pos)
        except RuntimeError:
            pass


def _animate_popup_dropdown(
    popup: Optional[QWidget],
    owner: QWidget,
    *,
    duration_ms: int = 190,
    start_opacity: float = 0.15,
    slide_px: int = 10,
) -> Optional[QParallelAnimationGroup]:
    """Animate a top-level dropdown popup with OutCubic fade (0.15->1.0) + vertical drop-in (-10px->0)."""
    _stop_popup_dropdown_animation(owner, popup)
    if popup is None:
        return None
    try:
        end_pos = QPoint(popup.pos())
        start_pos = QPoint(end_pos.x(), end_pos.y() - int(slide_px))
        popup.setWindowOpacity(float(start_opacity))
        popup.move(start_pos)
    except RuntimeError:
        return None

    group = QParallelAnimationGroup(owner)

    anim_op = QPropertyAnimation(popup, b"windowOpacity", group)
    anim_op.setDuration(int(duration_ms))
    anim_op.setStartValue(float(start_opacity))
    anim_op.setEndValue(1.0)
    anim_op.setEasingCurve(QEasingCurve.Type.OutCubic)

    anim_pos = QPropertyAnimation(popup, b"pos", group)
    anim_pos.setDuration(int(duration_ms))
    anim_pos.setStartValue(start_pos)
    anim_pos.setEndValue(end_pos)
    anim_pos.setEasingCurve(QEasingCurve.Type.OutCubic)

    group.addAnimation(anim_op)
    group.addAnimation(anim_pos)

    owner._popup_anim = group  # type: ignore[attr-defined]
    owner._popup_anim_target = popup  # type: ignore[attr-defined]
    owner._popup_anim_end_pos = end_pos  # type: ignore[attr-defined]

    def _on_finished() -> None:
        if getattr(owner, "_popup_anim", None) is group:
            owner._popup_anim = None  # type: ignore[attr-defined]
            owner._popup_anim_target = None  # type: ignore[attr-defined]
            owner._popup_anim_end_pos = None  # type: ignore[attr-defined]
        try:
            popup.setWindowOpacity(1.0)
            popup.move(end_pos)
        except RuntimeError:
            pass
        try:
            group.deleteLater()
        except RuntimeError:
            pass

    group.finished.connect(_on_finished)
    group.start()
    return group


class _NoWheelComboBox(QComboBox):
    """QComboBox that ignores mouse-wheel events and animates its dropdown popup smoothly."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._popup_anim: Optional[QParallelAnimationGroup] = None
        self._popup_anim_target: Optional[QWidget] = None
        self._popup_anim_end_pos: Optional[QPoint] = None

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        event.ignore()

    def showPopup(self) -> None:  # noqa: N802
        super().showPopup()
        view = self.view()
        popup = view.window() if view is not None else None
        if popup is not None and popup is not self.window():
            _animate_popup_dropdown(popup, self, duration_ms=190, start_opacity=0.15, slide_px=10)

    def hidePopup(self) -> None:  # noqa: N802
        view = self.view()
        popup = view.window() if view is not None else None
        _stop_popup_dropdown_animation(self, popup if popup is not self.window() else None)
        super().hidePopup()


class _FlowLayout(QLayout):
    """Pure PyQt6 responsive wrapping layout (equivalent to CSS `flex-wrap: wrap`)."""

    def __init__(
        self,
        parent: Optional[QWidget] = None,
        *,
        h_spacing: int = 8,
        v_spacing: int = 6,
    ) -> None:
        super().__init__(parent)
        self._items: list[QLayoutItem] = []
        self._h_space = max(0, int(h_spacing))
        self._v_space = max(0, int(v_spacing))
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item: QLayoutItem) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> Optional[QLayoutItem]:  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> Optional[QLayoutItem]:  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> Qt.Orientation:  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QRect(0, 0, max(1, width), 0), test_only=True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize(0, 0)
        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            size = size.expandedTo(item.minimumSize())
        m = self.contentsMargins()
        size += QSize(m.left() + m.right(), m.top() + m.bottom())
        return size

    def _do_layout(self, rect: QRect, *, test_only: bool) -> int:
        m = self.contentsMargins()
        eff = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        x = eff.x()
        y = eff.y()
        line_height = 0
        for item in self._items:
            w = item.widget()
            if w is not None and w.isHidden():
                continue
            hint = item.sizeHint()
            next_x = x + hint.width() + self._h_space
            if next_x - self._h_space > eff.right() + 1 and line_height > 0:
                x = eff.x()
                y = y + line_height + self._v_space
                next_x = x + hint.width() + self._h_space
                line_height = 0
            if not test_only:
                avail_w = max(1, eff.right() - x + 1)
                item.setGeometry(QRect(QPoint(x, y), QSize(min(hint.width(), avail_w), hint.height())))
            x = next_x
            line_height = max(line_height, hint.height())
        return y + line_height - rect.y() + m.bottom()


class _WrappingCheckBox(QCheckBox):
    """QCheckBox subclass whose label wraps cleanly at narrow widths (`min-width: 0` equivalent)."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__("", parent)
        self._full_text: str = ""
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(24, 2, 2, 2)
        lay.setSpacing(0)
        self._wrap_lbl = QLabel("", self)
        self._wrap_lbl.setObjectName("WrapChkLabel")
        self._wrap_lbl.setWordWrap(True)
        self._wrap_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._wrap_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        lay.addWidget(self._wrap_lbl, stretch=1)
        if text:
            self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802
        self._full_text = str(text or "")
        super().setText("")
        self._wrap_lbl.setText(self._full_text)
        self.updateGeometry()

    def text(self) -> str:
        return self._full_text

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        text_w = max(48, width - 26)
        lbl_h = self._wrap_lbl.heightForWidth(text_w)
        if lbl_h < 0:
            lbl_h = self._wrap_lbl.sizeHint().height()
        return max(24, lbl_h + 6)

    def sizeHint(self) -> QSize:  # noqa: N802
        w = max(120, self.width() if self.width() > 40 else 280)
        return QSize(w, self.heightForWidth(w))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(60, self.heightForWidth(max(120, self.width() if self.width() > 40 else 240)))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.updateGeometry()


class RetroToggleSwitch(QCheckBox):
    """Self-painted Neo-Brutalist / retro sliding toggle switch inheriting QCheckBox.

    Preserves full `QCheckBox` API compatibility (`isChecked`, `setChecked`, `toggled`,
    `stateChanged`, `text`, `setText`), enforces `NoFocus` + `PointingHandCursor`, renders
    wrapping primary-color label on the left and a right-aligned 40x20px sliding track on
    the right, and smoothly animates the knob over 120ms (`OutCubic`).
    """

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__("", parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

        self._full_text: str = ""
        self._knob_pos: float = 0.0
        self._track_w: int = 40
        self._track_h: int = 20

        # Theme-derived colors (updated dynamically via `set_theme_tokens`)
        self._border_hex: str = "#181818"
        self._accent_hex: str = "#D62828"
        self._accent_fg_hex: str = "#FFFFFF"
        self._track_off_hex: str = "#E5DFD5"
        self._knob_off_hex: str = "#FFFFFF"

        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 2, self._track_w + 10, 2)
        self._lay.setSpacing(0)
        self._wrap_lbl = QLabel("", self)
        self._wrap_lbl.setObjectName("WrapChkLabel")
        self._wrap_lbl.setWordWrap(True)
        self._wrap_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._wrap_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        self._lay.addWidget(self._wrap_lbl, stretch=1)

        self._slide_anim = QPropertyAnimation(self, b"knob_pos", self)
        self._slide_anim.setDuration(120)
        self._slide_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._on_toggled_animate)

        if text:
            self.setText(text)

    def _get_knob_pos(self) -> float:
        return self._knob_pos

    def _set_knob_pos(self, val: float) -> None:
        clamped = max(0.0, min(1.0, float(val)))
        if clamped != self._knob_pos:
            self._knob_pos = clamped
            self.update()

    knob_pos = pyqtProperty(float, fget=_get_knob_pos, fset=_set_knob_pos)

    def _on_toggled_animate(self, checked: bool) -> None:
        target = 1.0 if checked else 0.0
        try:
            self._slide_anim.stop()
            self._slide_anim.setStartValue(self._knob_pos)
            self._slide_anim.setEndValue(target)
            self._slide_anim.start()
        except RuntimeError:
            self._knob_pos = target
            self.update()

    def checkStateSet(self) -> None:  # noqa: N802
        super().checkStateSet()
        if self.signalsBlocked() or not self.isVisible():
            try:
                self._slide_anim.stop()
            except RuntimeError:
                pass
            self._knob_pos = 1.0 if self.isChecked() else 0.0
            self.update()

    def set_theme_tokens(self, tokens: dict, font_px: int = 13) -> None:
        is_light = bool(tokens.get("is_light", True))
        bg_card = str(tokens.get("bg_card") or "#FFFFFF")
        bg_elev = str(tokens.get("bg_elevated") or "#FBF8F3")
        border = str(tokens.get("border") or "#181818")
        accent = str(tokens.get("accent") or "#D62828")
        accent_fg = str(tokens.get("accent_fg") or "#FFFFFF")
        text = str(tokens.get("text") or "#181818")

        self._border_hex = border
        self._accent_hex = accent
        self._accent_fg_hex = accent_fg
        # Ensure off-track has crisp separation from card background on both light & dark themes
        self._track_off_hex = (
            blend_hex(bg_elev, border, 0.14) if is_light else blend_hex(bg_card, text, 0.16)
        )
        self._knob_off_hex = "#FFFFFF" if is_light else blend_hex(text, "#FFFFFF", 0.35)

        h = max(18, min(26, int(round(max(10, int(font_px)) * 1.54))))
        w = h * 2
        if w != self._track_w or h != self._track_h:
            self._track_w = w
            self._track_h = h
            self._lay.setContentsMargins(0, 2, self._track_w + 10, 2)
            self.updateGeometry()
        self.update()

    def setText(self, text: str) -> None:  # noqa: N802
        self._full_text = str(text or "")
        super().setText("")
        self._wrap_lbl.setText(self._full_text)
        self.updateGeometry()

    def text(self) -> str:
        return self._full_text

    def hitButton(self, pos: QPoint) -> bool:  # noqa: N802
        return self.rect().contains(pos)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        text_w = max(48, width - (self._track_w + 12))
        lbl_h = self._wrap_lbl.heightForWidth(text_w)
        if lbl_h < 0:
            lbl_h = self._wrap_lbl.sizeHint().height()
        return max(self._track_h + 6, lbl_h + 6)

    def sizeHint(self) -> QSize:  # noqa: N802
        w = max(140, self.width() if self.width() > 40 else 280)
        return QSize(w, self.heightForWidth(w))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(self._track_w + 60, self.heightForWidth(max(140, self.width() if self.width() > 40 else 240)))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.updateGeometry()

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        if not self.isEnabled():
            painter.setOpacity(0.45)

        tw = float(self._track_w)
        th = float(self._track_h)
        tx = float(self.width()) - tw - 2.0
        ty = (float(self.height()) - th) / 2.0

        # Track fill interpolates smoothly between off-track and theme accent
        track_hex = blend_hex(self._track_off_hex, self._accent_hex, self._knob_pos)
        track_rect = QRectF(tx + 1.0, ty + 1.0, tw - 2.0, th - 2.0)
        painter.setPen(QPen(QColor(self._border_hex), 2.0))
        painter.setBrush(QColor(track_hex))
        painter.drawRoundedRect(track_rect, 3.0, 3.0)

        # Crisp square sliding knob with 1.5px border
        inset = 3.5
        knob_size = max(10.0, th - inset * 2.0)
        min_kx = tx + inset
        max_kx = tx + tw - inset - knob_size
        kx = min_kx + (max_kx - min_kx) * self._knob_pos
        ky = ty + (th - knob_size) / 2.0
        knob_hex = blend_hex(self._knob_off_hex, self._accent_fg_hex, self._knob_pos)
        painter.setPen(QPen(QColor(self._border_hex), 1.5))
        painter.setBrush(QColor(knob_hex))
        painter.drawRoundedRect(QRectF(kx, ky, knob_size, knob_size), 2.0, 2.0)
        painter.end()


class _WrappingSectionButton(QPushButton):
    """Collapsible section header QPushButton whose text wraps cleanly at narrow widths."""

    def __init__(self, text: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__("", parent)
        self._full_text: str = ""
        self._icon_obj: QIcon = QIcon()
        self._icon_px: int = 15
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(6)
        self._icon_lbl = QLabel("", self)
        self._icon_lbl.setFixedSize(self._icon_px, self._icon_px)
        self._icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._icon_lbl.setStyleSheet("background: transparent; border: none;")
        self._icon_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._icon_lbl.hide()
        lay.addWidget(self._icon_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        self._wrap_lbl = QLabel("", self)
        self._wrap_lbl.setObjectName("WrapSectionLabel")
        self._wrap_lbl.setWordWrap(True)
        self._wrap_lbl.setStyleSheet("background: transparent; border: none; font-weight: bold;")
        self._wrap_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._wrap_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        lay.addWidget(self._wrap_lbl, stretch=1)
        if text:
            self.setText(text)

    def setIcon(self, icon: QIcon) -> None:  # noqa: N802
        self._icon_obj = icon if icon is not None else QIcon()
        super().setIcon(QIcon())
        self._sync_icon_label()

    def setIconSize(self, size: QSize) -> None:  # noqa: N802
        self._icon_px = max(12, min(28, int(size.width())))
        super().setIconSize(QSize(self._icon_px, self._icon_px))
        self._sync_icon_label()

    def _sync_icon_label(self) -> None:
        if self._icon_obj.isNull():
            self._icon_lbl.clear()
            self._icon_lbl.hide()
        else:
            self._icon_lbl.setFixedSize(self._icon_px, self._icon_px)
            self._icon_lbl.setPixmap(self._icon_obj.pixmap(self._icon_px, self._icon_px))
            self._icon_lbl.show()
        self.updateGeometry()

    def setText(self, text: str) -> None:  # noqa: N802
        self._full_text = str(text or "")
        super().setText("")
        self._wrap_lbl.setText(self._full_text)
        self.updateGeometry()

    def text(self) -> str:
        return self._full_text

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        icon_extra = (self._icon_px + 6) if not self._icon_obj.isNull() else 0
        text_w = max(60, width - 24 - icon_extra)
        lbl_h = self._wrap_lbl.heightForWidth(text_w)
        if lbl_h < 0:
            lbl_h = self._wrap_lbl.sizeHint().height()
        return max(34, lbl_h + 16)

    def sizeHint(self) -> QSize:  # noqa: N802
        w = max(140, self.width() if self.width() > 40 else 320)
        return QSize(w, self.heightForWidth(w))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(80, self.heightForWidth(max(140, self.width() if self.width() > 40 else 280)))

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.updateGeometry()


class HotkeyInput(QLineEdit):
    """Interactive hotkey recorder input with gameplay-key safety guard.

    Click the field and press any supported key or modifier combo (e.g. `F8`,
    `Alt+R`, `Ctrl+Shift+R`, `ESC`) to capture it immediately. Bare letters/digits/Space
    without Ctrl/Alt/Shift are rejected to prevent hijacking Warframe gameplay keys.
    """

    hotkey_changed = pyqtSignal(str)
    unsafe_hotkey_rejected = pyqtSignal(str)

    def __init__(self, initial_value: str = "", parent: Optional[QWidget] = None) -> None:
        super().__init__(initial_value, parent)
        self.setReadOnly(True)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumWidth(160)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        if key in _MODIFIER_ONLY_KEYS:
            event.accept()
            return

        if key == Qt.Key.Key_Backspace:
            event.accept()
            return

        key_name = _QT_KEY_NAMES.get(key)
        if key_name is None and sys.platform == "darwin":
            # On macOS, Option+letter produces accented/symbol Qt keys (e.g. Option+X -> '≈');
            # recover the physical key from the Quartz virtual keycode.
            nvk = int(event.nativeVirtualKey())
            key_name = _MACOS_VK_TO_CANON.get(nvk)
        if key_name is None:
            event.accept()
            return

        mods = event.modifiers()
        parts = []
        if sys.platform == "darwin":
            # Qt on macOS swaps ControlModifier (Command ⌘) and MetaModifier (Control ⌃).
            if mods & Qt.KeyboardModifier.MetaModifier:
                parts.append("Ctrl")
            if mods & Qt.KeyboardModifier.ControlModifier:
                parts.append("Cmd")
            if mods & Qt.KeyboardModifier.AltModifier:
                parts.append("Alt")
            if mods & Qt.KeyboardModifier.ShiftModifier:
                parts.append("Shift")
        else:
            if mods & Qt.KeyboardModifier.ControlModifier:
                parts.append("Ctrl")
            if mods & Qt.KeyboardModifier.AltModifier:
                parts.append("Alt")
            if mods & Qt.KeyboardModifier.ShiftModifier:
                parts.append("Shift")
        parts.append(key_name)

        candidate = "+".join(parts)
        try:
            parsed = parse_hotkey_string(candidate)
            safe, msg = is_safe_global_hotkey(parsed)
            if not safe:
                self.unsafe_hotkey_rejected.emit(msg)
                event.accept()
                return
            if self.text() != parsed.display:
                self.setText(parsed.display)
                self.hotkey_changed.emit(parsed.display)
        except ValueError:
            pass
        event.accept()


class RivenControlPanel(QWidget):
    """Normal interactive Settings & Control Panel window (hides to tray on close)."""

    hotkeys_apply_requested = pyqtSignal(str, str, str)  # toggle, wm, hide (legacy)
    hotkeys_all_apply_requested = pyqtSignal(str, str, str, str)  # toggle, wm, hide, open_panel (legacy)
    hotkeys_five_apply_requested = pyqtSignal(str, str, str, str, str)  # toggle, wm, hide, open_panel, snip_price
    wm_fetch_requested = pyqtSignal(str)                 # weapon_query (empty = current/last)
    open_wm_browser_requested = pyqtSignal(str)          # weapon_query (empty = use last search URL)
    open_listing_copy_requested = pyqtSignal()           # open manual WM listing copy assistant
    db_update_requested = pyqtSignal()
    language_mode_changed = pyqtSignal(str)              # "auto" | any of 15 SUPPORTED_LANGS
    language_changed = pyqtSignal(str)                   # global language change signal
    start_monitoring_changed = pyqtSignal(bool)
    toggle_monitor_requested = pyqtSignal()
    mode_selected = pyqtSignal(str)
    calibrate_regions_requested = pyqtSignal()
    drag_unlock_changed = pyqtSignal(bool)
    reset_position_requested = pyqtSignal()
    font_size_changed = pyqtSignal(int)
    auto_hide_focus_changed = pyqtSignal(bool)
    relic_auto_ee_log_changed = pyqtSignal(bool)
    relic_auto_delay_changed = pyqtSignal(int)
    ee_log_path_changed = pyqtSignal(str)
    whisper_popup_changed = pyqtSignal(bool)
    squad_popup_changed = pyqtSignal(bool)
    arbitration_fav_popup_changed = pyqtSignal(bool)
    webhook_settings_changed = pyqtSignal(dict)
    arbitration_favorite_nodes_changed = pyqtSignal(list)
    arbitration_fav_alert_triggered = pyqtSignal(str, str, str)
    wm_ign_changed = pyqtSignal(str)
    whisper_test_requested = pyqtSignal()
    audio_cue_changed = pyqtSignal(bool)
    audio_test_requested = pyqtSignal()
    custom_rare_sound_changed = pyqtSignal(str)
    rare_sound_volume_changed = pyqtSignal(int)
    whisper_sound_changed = pyqtSignal(bool)
    whisper_audio_test_requested = pyqtSignal()
    custom_whisper_sound_changed = pyqtSignal(str)
    whisper_sound_volume_changed = pyqtSignal(int)
    hotkey_lock_toggled = pyqtSignal()
    export_card_requested = pyqtSignal()
    user_manual_requested = pyqtSignal()
    favorite_stats_requested = pyqtSignal()
    open_build_optimizer_requested = pyqtSignal()
    open_weapon_build_requested = pyqtSignal(str, str)  # (name_en, name_zh)
    open_warframe_build_requested = pyqtSignal(str, str)  # (name_en, name_zh)
    open_companion_build_requested = pyqtSignal(str, str)  # (name_en, name_zh)
    relaunch_admin_requested = pyqtSignal()
    preview_overlay_requested = pyqtSignal()
    factory_reset_requested = pyqtSignal()
    first_minimize_to_tray = pyqtSignal()
    open_release_page_requested = pyqtSignal(str)        # release_url
    worldstate_prefs_changed = pyqtSignal(str, dict)     # (mirror_url, fissure_filters)
    worldstate_state_changed = pyqtSignal(list, dict)    # (collapsed_sections, alerts_dict)
    worldstate_subview_order_changed = pyqtSignal(list)  # ordered worldstate sub-tab keys
    worldstate_invasions_section_order_changed = pyqtSignal(list)  # [] = smart order, else custom section keys
    worldstate_nightwave_section_order_changed = pyqtSignal(list)  # custom order for Nightwave/Bounties sections
    worldstate_bounty_syndicate_order_changed = pyqtSignal(list)   # custom order for Bounty hub syndicates
    worldstate_fissure_node_prefs_changed = pyqtSignal(list, list)  # (favorite_nodes, disliked_nodes)
    worldstate_sp_incursion_types_changed = pyqtSignal(object)  # Optional[List[str]] (None = all)
    worldstate_baro_owned_prefs_changed = pyqtSignal(list, bool)  # (baro_owned_items, baro_hide_owned)
    main_tab_order_changed = pyqtSignal(list)            # ordered top-level tab keys
    worldstate_tray_alert_requested = pyqtSignal(str, str)  # (title, body)
    market_target_alert_triggered = pyqtSignal(str, str, str)  # (title, detail, badge_text)
    theme_changed = pyqtSignal(str, dict)                # (preset_key, colors_dict)
    panel_geometry_changed = pyqtSignal(int, int, int, int)  # x, y, width, height
    panel_closed = pyqtSignal()

    def __init__(
        self,
        settings: UserSettings,
        initial_ui_lang: str = "zh_CN",
        is_admin: bool = True,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._ui_lang = initial_ui_lang
        self._settings = settings
        self._is_admin = bool(is_admin)
        self._hotkeys_dirty = False
        self._hotkeys_expanded = False
        self._advanced_expanded = False
        self._audio_expanded = False
        self._latest_update_date: Optional[str] = None
        self._latest_update_checked = False
        self._latest_release_url: str = DEFAULT_RELEASE_URL
        self._monitoring = False
        self._current_mode = MODE_PAUSED
        self._wm_busy = False
        self._db_busy = False
        self._hotkeys_locked = False
        self._theme_preset = settings.theme_preset
        self._theme_colors = resolve_theme_colors(settings.theme_preset, settings.theme_colors)
        self._font_px: int = clamp_overlay_font_size(settings.overlay_font_size)
        self._color_btns: dict[str, QPushButton] = {}
        self._geometry_tracking_ready = False
        self._last_saved_geometry: Optional[tuple[int, int, int, int]] = None
        self._tab_fade_anim: Optional[QParallelAnimationGroup] = None
        self._tab_fade_target: Optional[QWidget] = None
        self._last_main_tab_idx: int = 0
        self._suppress_tab_fade: bool = False
        self._dropdown_anims: dict[int, tuple[QParallelAnimationGroup, QWidget, QPoint]] = {}

        self._geo_save_timer = QTimer(self)
        self._geo_save_timer.setSingleShot(True)
        self._geo_save_timer.setInterval(350)
        self._geo_save_timer.timeout.connect(self._emit_current_geometry)

        import time as _time
        _cp_t0 = _time.perf_counter()
        self.setWindowIcon(load_app_icon())
        self.setMinimumSize(MIN_PANEL_WIDTH, MIN_PANEL_HEIGHT)
        self._build_ui()
        _cp_t1 = _time.perf_counter()
        self._apply_stylesheet()
        _cp_t2 = _time.perf_counter()
        self.sync_from_settings(settings)
        self.refresh_db_timestamp()
        self.refresh_weapon_completer()
        _cp_t3 = _time.perf_counter()
        self.retranslate_ui(initial_ui_lang)
        self._apply_initial_geometry(settings.panel_geometry)
        self._init_done = True
        saved_tab = str(getattr(settings, "last_main_tab_key", "") or "").strip()
        if saved_tab and saved_tab in self._main_tab_widgets:
            self._suppress_tab_fade = True
            try:
                self.select_main_tab(saved_tab)
            finally:
                self._suppress_tab_fade = False
        if hasattr(self, "_main_tabs"):
            self._last_main_tab_idx = self._main_tabs.currentIndex()
        _cp_t4 = _time.perf_counter()
        print(
            f"[StartupTiming] control_panel.__init__       | "
            f"total={(_cp_t4 - _cp_t0) * 1000.0:6.1f}ms | "
            f"build_ui={(_cp_t1 - _cp_t0) * 1000.0:5.1f}ms | "
            f"qss={(_cp_t2 - _cp_t1) * 1000.0:5.1f}ms | "
            f"sync_db={(_cp_t3 - _cp_t2) * 1000.0:5.1f}ms | "
            f"retranslate={(_cp_t4 - _cp_t3) * 1000.0:5.1f}ms",
            flush=True,
        )

    def _fpx(self, base_px: int = 13) -> int:
        return scale_ui_font_px(base_px, getattr(self, "_font_px", 13))

    def set_font_size(self, px: int) -> None:
        """Apply global UI font size across Control Panel and any loaded top-level tabs."""
        self._font_px = clamp_overlay_font_size(px)
        self._apply_stylesheet()
        for tab_w in self._iter_loaded_tabs():
            if hasattr(tab_w, "set_font_size"):
                tab_w.set_font_size(self._font_px)
        if hasattr(self, "_manual_tab"):
            self._manual_tab.set_font_size(self._font_px)

    @staticmethod
    def _blend_hex(c1_hex: str, c2_hex: str, ratio: float) -> str:
        """Linearly blend two QColor hex strings (`ratio=0` -> c1, `ratio=1` -> c2)."""
        a = QColor(c1_hex)
        b = QColor(c2_hex)
        r = max(0, min(255, int(round(a.red() * (1.0 - ratio) + b.red() * ratio))))
        g = max(0, min(255, int(round(a.green() * (1.0 - ratio) + b.green() * ratio))))
        bl = max(0, min(255, int(round(a.blue() * (1.0 - ratio) + b.blue() * ratio))))
        return f"#{r:02X}{g:02X}{bl:02X}"

    @staticmethod
    def _rgba_str(c_hex: str, alpha: float) -> str:
        """Return a Qt QSS `rgba(r, g, b, a)` color string derived from a theme hex color."""
        c = QColor(c_hex)
        a = max(0, min(255, int(round(alpha * 255))))
        return f"rgba({c.red()}, {c.green()}, {c.blue()}, {a})"

    @staticmethod
    def _contrast_text_hex(bg_hex: str) -> str:
        c = QColor(bg_hex)
        lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
        return "#0B0F19" if lum >= 150 else "#FFFFFF"

    def _apply_stylesheet(self) -> None:
        colors = getattr(self, "_theme_colors", None) or resolve_theme_colors(DEFAULT_THEME_PRESET)
        tokens = resolve_safe_theme_tokens_from_colors(colors, preset=getattr(self, "_theme_preset", None))
        bg = tokens["bg"]
        border = tokens["border"]
        accent = tokens["accent"]
        accent_text = tokens["accent_text"]
        text = tokens["text"]

        # 3-tier luminance ladder (canvas -> elevated card -> hover/active) via WCAG auto-healed tokens
        _is_light = tokens["is_light"]
        _is_brutal = tokens["is_paper_brutal"]
        _elev_target = "#000000" if _is_light else "#FFFFFF"
        surface = tokens["bg_card"]
        surface_hover = tokens["bg_elevated"]
        surface_hdr = "#FFFFFF" if _is_brutal else self._blend_hex(bg, _elev_target, 0.06 if _is_light else 0.10)
        surface_inner = "#F7F3EC" if _is_brutal else self._blend_hex(bg, _elev_target, 0.035 if _is_light else 0.055)
        input_bg = "#FFFFFF" if _is_brutal else self._blend_hex(bg, "#FFFFFF" if _is_light else "#000000", 0.35 if _is_light else 0.22)
        focus_bg = "#FFFFFF" if _is_brutal else self._blend_hex(bg, accent, 0.08)
        card_border = tokens["border_card"]
        control_border = tokens["border_elevated"]
        card_border_subtle = "rgba(24, 24, 24, 0.28)" if _is_brutal else ("rgba(0, 0, 0, 0.10)" if _is_light else "rgba(255, 255, 255, 0.10)")
        sep_line = "rgba(24, 24, 24, 0.20)" if _is_brutal else ("rgba(0, 0, 0, 0.08)" if _is_light else "rgba(255, 255, 255, 0.08)")
        hover_border = accent_text if _is_brutal else self._rgba_str(accent_text, 0.65)
        border_soft = "#181818" if _is_brutal else self._blend_hex(bg, border, 0.36)
        border_dim = card_border
        # 3-tier text contrast hierarchy derived dynamically from WCAG-healed tokens
        text_tier2 = "#181818" if _is_brutal else text
        text_tier3 = tokens["text_muted"]
        muted_text = text_tier3
        title_text = "#181818" if _is_brutal else self._blend_hex(text, accent_text, 0.22)

        btn_bg = accent if _is_brutal else self._blend_hex(bg, border, 0.62)
        btn_hover = "#B91C1C" if _is_brutal else self._blend_hex(bg, border, 0.78)
        btn_pressed = "#991B1B" if _is_brutal else self._blend_hex(bg, border, 0.46)
        btn_fg = tokens["accent_fg"] if _is_brutal else self._contrast_text_hex(btn_bg)

        sec_bg = "#FFFFFF" if _is_brutal else surface_hover
        sec_hover = "#F7F3EC" if _is_brutal else self._blend_hex(bg, _elev_target, 0.10 if _is_light else 0.13)
        sec_pressed = "#EDE6DA" if _is_brutal else surface
        accent_btn_bg = accent if _is_brutal else self._blend_hex(bg, accent, 0.20)
        accent_btn_fg = tokens["accent_fg"] if _is_brutal else text
        accent_btn_hover = "#B91C1C" if _is_brutal else self._blend_hex(bg, accent, 0.32)
        accent_btn_pressed = "#991B1B" if _is_brutal else self._blend_hex(bg, accent, 0.14)
        # Neo-Brutalist border tokens (pure Qt QSS hard shadow, zero box-shadow)
        brutal_card_css = (
            "border: 2px solid #181818; border-right: 4px solid #181818; "
            "border-bottom: 4px solid #181818; border-radius: 2px;"
            if _is_brutal
            else f"border: 1px solid {card_border}; border-radius: 8px;"
        )
        brutal_btn_css = (
            "border: 2px solid #181818; border-right: 4px solid #181818; "
            "border-bottom: 4px solid #181818; border-radius: 2px;"
            if _is_brutal
            else f"border: 1px solid {border}; border-radius: 6px;"
        )
        brutal_sec_btn_css = (
            "border: 2px solid #181818; border-right: 4px solid #181818; "
            "border-bottom: 4px solid #181818; border-radius: 2px;"
            if _is_brutal
            else f"border: 1px solid {control_border}; border-radius: 6px;"
        )
        brutal_accent_btn_css = (
            "border: 2px solid #181818; border-right: 4px solid #181818; "
            "border-bottom: 4px solid #181818; border-radius: 2px;"
            if _is_brutal
            else f"border: 1px solid {accent};"
        )
        brutal_input_css = (
            "border: 2px solid #181818; border-radius: 2px;"
            if _is_brutal
            else f"border: 1px solid {control_border}; border-radius: 6px;"
        )
        input_fg = text if _is_brutal else accent_text
        tab_rad = "2px" if _is_brutal else "6px"
        tab_pane_css = (
            "border: 2px solid #181818; border-right: 4px solid #181818; "
            "border-bottom: 4px solid #181818; border-radius: 2px;"
            if _is_brutal
            else f"border: 1px solid {card_border}; border-radius: 8px;"
        )
        tab_unsel_border = "2px solid #181818" if _is_brutal else f"1px solid {card_border}"
        tab_sel_bg = accent if _is_brutal else surface_hdr
        tab_sel_fg = tokens["accent_fg"] if _is_brutal else accent_text
        tab_sel_border = "2px solid #181818" if _is_brutal else f"1px solid {hover_border}"
        tab_sel_bottom = "none" if _is_brutal else f"2px solid {accent}"
        from src.dummy_proof import compute_contrast_ratio

        drag_checked_bg = accent
        drag_checked_fg = (
            "#0B0F19"
            if compute_contrast_ratio(drag_checked_bg, "#0B0F19") >= compute_contrast_ratio(drag_checked_bg, "#FFFFFF")
            else "#FFFFFF"
        )
        drag_checked_hover = self._blend_hex(drag_checked_bg, "#FFFFFF" if drag_checked_fg == "#0B0F19" else "#000000", 0.12)
        drag_checked_pressed = self._blend_hex(drag_checked_bg, "#000000" if drag_checked_fg == "#0B0F19" else "#FFFFFF", 0.10)
        disabled_bg = self._blend_hex(bg, "#FFFFFF", 0.06)
        disabled_fg = self._rgba_str(text, 0.40)
        f13 = self._fpx(13)
        f12 = self._fpx(12)
        f11 = self._fpx(11)

        from src.settings_manager import build_themed_tooltip_qss, resolve_inverted_tooltip_colors

        tt_bg, tt_fg, _tt_bd, _tt_rad = resolve_inverted_tooltip_colors(colors)
        tooltip_qss = build_themed_tooltip_qss(colors, f11)
        # Apply QToolTip theme globally so top-level tooltip popups in every tab/dialog/overlay follow the active theme
        try:
            from PyQt6.QtGui import QPalette
            from PyQt6.QtWidgets import QApplication, QToolTip

            _tt_base = QColor(tt_bg)
            _tt_text = QColor(tt_fg)
            _tt_pal = QToolTip.palette()
            for _grp in (
                QPalette.ColorGroup.Active,
                QPalette.ColorGroup.Inactive,
                QPalette.ColorGroup.Disabled,
            ):
                _tt_pal.setColor(_grp, QPalette.ColorRole.ToolTipBase, _tt_base)
                _tt_pal.setColor(_grp, QPalette.ColorRole.ToolTipText, _tt_text)
            QToolTip.setPalette(_tt_pal)

            _qapp = QApplication.instance()
            if _qapp is not None and isinstance(_qapp, QApplication):
                _app_pal = _qapp.palette()
                for _grp in (
                    QPalette.ColorGroup.Active,
                    QPalette.ColorGroup.Inactive,
                    QPalette.ColorGroup.Disabled,
                ):
                    _app_pal.setColor(_grp, QPalette.ColorRole.ToolTipBase, _tt_base)
                    _app_pal.setColor(_grp, QPalette.ColorRole.ToolTipText, _tt_text)
                _qapp.setPalette(_app_pal)
                _qapp.setStyleSheet(tooltip_qss)
        except Exception:
            pass

        self.setStyleSheet(
            f"""
            QWidget {{
                background-color: {bg};
                color: {text};
                font-family: "Microsoft YaHei UI", "Segoe UI";
                font-size: {f13}px;
            }}
            QLabel {{
                background-color: transparent;
            }}
            {tooltip_qss}
            QLabel#PanelMeta12 {{
                color: {text_tier2};
                font-size: {f12}px;
                font-weight: normal;
            }}
            QLabel#PanelHint11 {{
                color: {text_tier3};
                font-size: {f11}px;
                font-weight: normal;
            }}
            QGroupBox {{
                background-color: {surface};
                {brutal_card_css}
                margin-top: 12px;
                padding: 10px 12px;
                font-size: {f13}px;
                font-weight: bold;
                color: {title_text};
            }}
            QFrame#CollapseBodyCard {{
                background-color: {surface};
                {brutal_card_css}
            }}
            QFrame#SubCollapseBodyCard {{
                background-color: {surface_inner};
                border: 1px solid {control_border};
                border-radius: {"2px" if _is_brutal else "8px"};
            }}
            QPushButton#SubCollapseSectionBtn {{
                background-color: {surface_inner};
                color: {title_text};
                border: {"2px solid #181818" if _is_brutal else f"1px solid {control_border}"};
                border-radius: {"2px" if _is_brutal else "6px"};
                padding: 7px 12px;
                font-size: {f12}px;
                font-weight: 600;
                text-align: left;
                outline: none;
            }}
            QPushButton#SubCollapseSectionBtn:hover {{
                background-color: {surface_hover};
                border-color: {hover_border};
                color: {accent};
            }}
            QPushButton#SubCollapseSectionBtn:pressed {{
                background-color: {sec_pressed};
                border-color: {accent};
            }}
            QFrame#IgnStatusStrip, QFrame#EnvBar {{
                background-color: {surface_inner};
                border: none;
                border-radius: 6px;
            }}
            QPushButton#CollapseSectionBtn {{
                background-color: {surface};
                color: {title_text};
                {brutal_card_css}
                padding: 9px 12px;
                font-size: {f12}px;
                font-weight: 600;
                text-align: left;
                outline: none;
            }}
            QPushButton#CollapseSectionBtn:hover {{
                background-color: {surface_hover};
                border-color: {hover_border};
                color: {accent};
            }}
            QPushButton#CollapseSectionBtn:pressed {{
                background-color: {sec_pressed};
                border-color: {accent};
            }}
            QPushButton#CollapseSectionBtn:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {card_border_subtle};
            }}
            QPushButton#DropdownIconBtn {{
                background-color: {sec_bg};
                color: {text};
                border: {"2px solid #181818" if _is_brutal else f"1px solid {control_border}"};
                border-radius: {"2px" if _is_brutal else "6px"};
                padding: 4px 0px;
                font-size: {f13}px;
                font-weight: bold;
                text-align: center;
                outline: none;
            }}
            QPushButton#DropdownIconBtn:hover {{
                background-color: {sec_hover};
                border-color: {"#181818" if _is_brutal else hover_border};
                color: {accent if _is_brutal else text};
            }}
            QPushButton#DropdownIconBtn:pressed {{
                background-color: {sec_pressed};
                border-color: {border};
            }}
            QPushButton#DropdownIconBtn:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QScrollArea {{
                background-color: transparent;
                border: none;
            }}
            QScrollBar:vertical {{
                background: {bg};
                width: 8px;
                margin: 2px 0 2px 0;
                border-radius: 4px;
            }}
            QScrollBar::handle:vertical {{
                background: {border_soft};
                min-height: 28px;
                border-radius: 4px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: {border};
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
                background: none;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: none;
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                subcontrol-position: top left;
                left: 12px;
                padding: 0 6px;
                color: {text_tier3};
            }}
            QLineEdit, QSpinBox {{
                background-color: {input_bg};
                color: {input_fg};
                {brutal_input_css}
                padding: 5px 10px;
                font-size: {f13}px;
                font-weight: 600;
            }}
            QLineEdit:focus, QSpinBox:focus {{
                border: {"2px solid " + accent if _is_brutal else "1px solid " + hover_border};
                background-color: {focus_bg};
            }}
            QLineEdit:disabled, QSpinBox:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {card_border_subtle};
            }}
            QComboBox {{
                background-color: {input_bg};
                color: {text};
                {brutal_input_css}
                padding: 5px 10px;
                min-width: 150px;
                font-size: {f13}px;
                outline: none;
            }}
            QComboBox:hover {{
                border-color: {hover_border};
                background-color: {surface_hover};
            }}
            QComboBox:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QComboBox#HeaderModeCombo {{
                min-width: 165px;
                padding: 4px 10px;
                font-size: {f12}px;
            }}
            QComboBox#CompactCombo {{
                min-width: 0px;
                padding: 2px 6px;
                min-height: 22px;
                font-size: {f11}px;
                border: {"1.5px solid #181818" if _is_brutal else f"1px solid {control_border}"};
                border-radius: {"2px" if _is_brutal else "5px"};
            }}
            QComboBox QAbstractItemView {{
                background-color: {surface};
                color: {text};
                font-size: {f13}px;
                selection-background-color: {btn_bg};
                selection-color: {btn_fg};
                outline: none;
            }}
            QPushButton {{
                background-color: {btn_bg};
                color: {btn_fg};
                {brutal_btn_css}
                padding: 6px 14px;
                font-size: {f13}px;
                font-weight: bold;
                outline: none;
            }}
            QPushButton:hover {{
                background-color: {btn_hover};
                border-color: {"#181818" if _is_brutal else accent};
            }}
            QPushButton:pressed {{
                background-color: {btn_pressed};
            }}
            QPushButton:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QPushButton#SecondaryBtn {{
                background-color: {sec_bg};
                color: {text};
                {brutal_sec_btn_css}
                outline: none;
            }}
            QPushButton#SecondaryBtn:hover {{
                background-color: {sec_hover};
                border-color: {"#181818" if _is_brutal else hover_border};
                color: {accent if _is_brutal else text};
            }}
            QPushButton#SecondaryBtn:pressed {{
                background-color: {sec_pressed};
                border-color: {"#181818" if _is_brutal else border};
            }}
            QPushButton#SecondaryBtn:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QPushButton#CompactSecondaryBtn {{
                background-color: {sec_bg};
                color: {text};
                border: {"1.5px solid #181818" if _is_brutal else f"1px solid {control_border}"};
                border-radius: {"2px" if _is_brutal else "5px"};
                padding: 3px 10px;
                font-size: {f11}px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#CompactSecondaryBtn:hover {{
                background-color: {sec_hover};
                border-color: {"#181818" if _is_brutal else hover_border};
                color: {accent_text if _is_brutal else text};
            }}
            QPushButton#CompactSecondaryBtn:pressed {{
                background-color: {sec_pressed};
                border-color: {"#181818" if _is_brutal else border};
            }}
            QPushButton#CompactSecondaryBtn:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QPushButton#AccentBtn {{
                background-color: {accent_btn_bg};
                color: {accent_btn_fg};
                {brutal_accent_btn_css}
                outline: none;
            }}
            QPushButton#AccentBtn:hover {{
                background-color: {accent_btn_hover};
                border-color: {"#181818" if _is_brutal else accent};
            }}
            QPushButton#AccentBtn:pressed {{
                background-color: {accent_btn_pressed};
                border-color: {"#181818" if _is_brutal else accent};
            }}
            QPushButton#AccentBtn:disabled {{
                background-color: {disabled_bg};
                color: {disabled_fg};
                border-color: {border_dim};
            }}
            QPushButton#DragToggleBtn {{
                background-color: {sec_bg};
                color: {accent};
                border: 1.5px solid {border};
                outline: none;
            }}
            QPushButton#DragToggleBtn:hover {{
                background-color: {sec_hover};
                color: {accent};
                border: 1.5px solid {accent};
            }}
            QPushButton#DragToggleBtn:pressed {{
                background-color: {drag_checked_pressed};
                color: {drag_checked_fg};
                border: 1.5px solid {drag_checked_bg};
            }}
            QPushButton#DragToggleBtn:checked {{
                background-color: {drag_checked_bg};
                color: {drag_checked_fg};
                border: 1.5px solid {drag_checked_bg};
            }}
            QPushButton#DragToggleBtn:checked:hover {{
                background-color: {drag_checked_hover};
                color: {drag_checked_fg};
                border: 1.5px solid {text};
            }}
            QPushButton#DragToggleBtn:checked:pressed {{
                background-color: {drag_checked_pressed};
                color: {drag_checked_fg};
                border: 1.5px solid {drag_checked_bg};
            }}
            QSlider::groove:horizontal {{
                background: {input_bg};
                border: 1px solid {border_soft};
                height: 6px;
                border-radius: 3px;
            }}
            QSlider::sub-page:horizontal {{
                background: {border};
                border-radius: 3px;
            }}
            QSlider::handle:horizontal {{
                background: {accent};
                border: 1.5px solid {bg};
                width: 16px;
                margin: -5px 0;
                border-radius: 8px;
            }}
            QCheckBox, QRadioButton {{
                spacing: 8px;
                background-color: transparent;
                color: {text};
                font-size: {f13}px;
                outline: none;
            }}
            QCheckBox:hover, QRadioButton:hover {{
                color: {text if _is_brutal else accent};
            }}
            QCheckBox:disabled, QRadioButton:disabled {{
                color: {disabled_fg};
            }}
            QLabel#WrapChkLabel {{
                background-color: transparent;
                border: none;
                color: {text};
                font-size: {f13}px;
            }}
            QCheckBox:hover QLabel#WrapChkLabel {{
                color: {text if _is_brutal else accent};
            }}
            QLabel#WrapChkLabel:disabled {{
                color: {disabled_fg};
            }}
            QLabel#WrapSectionLabel {{
                color: {text};
                font-size: {f13}px;
                font-weight: bold;
            }}
            QPushButton#SectionToggleBtn:hover QLabel#WrapSectionLabel {{
                color: {accent};
            }}
            QCheckBox::indicator {{
                width: 16px;
                height: 16px;
                border-radius: {"2px" if _is_brutal else "4px"};
                border: 1.5px solid {border};
                background-color: {input_bg};
            }}
            QCheckBox::indicator:hover {{
                border-color: {accent};
            }}
            QCheckBox::indicator:checked {{
                background-color: {accent if _is_brutal else border};
                border-color: {"#181818" if _is_brutal else accent};
            }}
            QCheckBox::indicator:disabled {{
                background-color: {disabled_bg};
                border-color: {border_dim};
            }}
            QProgressBar {{
                background-color: {input_bg};
                border: 1px solid {border_soft};
                border-radius: 4px;
                height: 10px;
                text-align: center;
            }}
            QProgressBar::chunk {{
                background-color: {accent};
                border-radius: 4px;
            }}
            QTabWidget#MainTabs::pane {{
                {tab_pane_css}
                background-color: {bg};
                top: -1px;
                padding: 6px;
            }}
            QTabWidget#MainTabs > QTabBar::tab {{
                background-color: {surface};
                color: {text if _is_brutal else text_tier3};
                border: {tab_unsel_border};
                border-bottom: none;
                border-top-left-radius: {tab_rad};
                border-top-right-radius: {tab_rad};
                padding: 6px 8px;
                margin-right: 1px;
                font-size: {f12}px;
                font-weight: 600;
                outline: none;
            }}
            QTabWidget#MainTabs[shortTabs="true"] > QTabBar::tab {{
                padding: 6px 7px;
            }}
            QTabWidget#MainTabs[compactTabs="true"] > QTabBar::tab {{
                padding: 5px 7px;
                min-width: 24px;
            }}
            QTabWidget#MainTabs > QTabBar::tab:hover {{
                background-color: {surface_hover};
                color: {accent if _is_brutal else text};
                border-color: {"#181818" if _is_brutal else hover_border};
            }}
            QTabWidget#MainTabs > QTabBar::tab:pressed {{
                background-color: {sec_pressed};
            }}
            QTabWidget#MainTabs > QTabBar::tab:selected {{
                background-color: {tab_sel_bg};
                color: {tab_sel_fg};
                border: {tab_sel_border};
                border-bottom: {tab_sel_bottom};
            }}
            """
            + build_themed_menu_qss(colors, f12)
        )

        runtime_colors = {
            "bg": bg,
            "border": border,
            "accent": accent,
            "text": text,
        }
        for tab_w in self._iter_loaded_tabs():
            if hasattr(tab_w, "set_theme_colors"):
                tab_w.set_theme_colors(runtime_colors)
        if hasattr(self, "_manual_tab"):
            self._manual_tab.set_theme_colors(runtime_colors)
        self._refresh_main_tab_titles()

        for sw in self.findChildren(RetroToggleSwitch):
            sw.set_theme_tokens(tokens, self._font_px)

        if hasattr(self, "_lbl_theme_heal_hint"):
            if tokens["healed"]:
                is_zh = str(getattr(self, "_ui_lang", "zh_CN")).startswith("zh")
                hint_txt = (
                    "已自动微调对比度以保证可读"
                    if is_zh
                    else "Contrast auto-adjusted for readability"
                )
                fields_str = ", ".join(tokens["healed_fields"])
                self._lbl_theme_heal_hint.setText(f"ℹ {hint_txt}")
                self._lbl_theme_heal_hint.setToolTip(
                    f"已自动微调配色项：{fields_str}"
                    if is_zh
                    else f"Auto-healed tokens: {fields_str}"
                )
                self._lbl_theme_heal_hint.setStyleSheet(
                    f"color: {tokens['info_text']}; font-size: {f11}px; background: transparent; border: none;"
                )
                self._lbl_theme_heal_hint.show()
            else:
                self._lbl_theme_heal_hint.hide()

        if hasattr(self, "_header_box"):
            self._header_box.setStyleSheet(
                f"QFrame#PanelHeaderBar {{ background-color: {surface_hdr}; {brutal_card_css} }}"
            )
        if hasattr(self, "_header_title"):
            title_px = self._fpx(16)
            hdr_font = QFont("Microsoft YaHei UI")
            hdr_font.setPixelSize(title_px)
            hdr_font.setBold(True)
            self._header_title.setFont(hdr_font)
            self._header_title.setStyleSheet(
                f"color: {accent_text}; font-size: {title_px}px; font-weight: bold; background: transparent; border: none;"
            )
        if hasattr(self, "_btn_header_manual"):
            self._btn_header_manual.setStyleSheet(
                f"QPushButton {{ padding: 0px; font-weight: bold; font-size: 14px; "
                f"color: {text}; background-color: {sec_bg}; border: 1px solid {control_border}; "
                f"border-radius: 6px; text-align: center; }} "
                f"QPushButton:hover {{ background-color: {sec_hover}; color: {accent}; border-color: {hover_border}; }}"
            )
        if hasattr(self, "_btn_weapon_dropdown"):
            dd_w = max(38, f13 * 2 + 12)
            self._btn_weapon_dropdown.setFixedWidth(dd_w)
        if hasattr(self, "_cmb_relic_delay"):
            self._cmb_relic_delay.setMaximumWidth(max(120, min(140, f11 * 11 + 10)))
        if hasattr(self, "_scroll_content"):
            self._scroll_content.setStyleSheet(
                f"QWidget#SettingsScrollContent {{ background-color: {bg}; }}"
            )
        readonly_css = (
            f"QLineEdit {{ background-color: {input_bg}; color: {muted_text}; "
            f"border: 1px solid {border_dim}; border-radius: 6px; padding: 5px 10px; "
            f"font-size: {f13}px; font-weight: 600; }}"
        )
        if hasattr(self, "_inp_hk_export"):
            self._inp_hk_export.setStyleSheet(readonly_css)
        if hasattr(self, "_inp_hk_lock"):
            self._inp_hk_lock.setStyleSheet(readonly_css)
        if hasattr(self, "_sep_data"):
            self._sep_data.setStyleSheet(f"border: none; background-color: {sep_line}; max-height: 1px; min-height: 1px; margin: 2px 0;")
        if hasattr(self, "_sep_pref_1"):
            self._sep_pref_1.setStyleSheet(f"border: none; background-color: {sep_line}; max-height: 1px; min-height: 1px; margin: 4px 0;")
        if hasattr(self, "_sep_audio_inner"):
            self._sep_audio_inner.setStyleSheet(f"border: none; background-color: {sep_line}; max-height: 1px; min-height: 1px; margin: 2px 0;")
        if hasattr(self, "_lbl_db_info"):
            self._lbl_db_info.setStyleSheet(f"color: {muted_text};")
        amber_fg = tokens["warning_text"]
        from src.icon_manager import IconManager

        _im = IconManager.instance()
        _ipx = max(14, f12 + 2)
        if hasattr(self, "_lbl_admin_warn_icon"):
            self._lbl_admin_warn_icon.setPixmap(
                _im.get_mono_glyph_icon("warning", size=_ipx, color_hex=amber_fg).pixmap(_ipx, _ipx)
            )
        if hasattr(self, "_btn_relaunch_admin"):
            self._btn_relaunch_admin.setIcon(_im.get_mono_glyph_icon("shield", size=14, color_hex=tokens["accent_fg"]))
            self._btn_relaunch_admin.setIconSize(QSize(14, 14))
        if hasattr(self, "_btn_build_optimizer"):
            self._btn_build_optimizer.setIcon(_im.get_mono_glyph_icon("sliders", size=14, color_hex=text))
            self._btn_build_optimizer.setIconSize(QSize(14, 14))
        if hasattr(self, "_btn_listing_copy"):
            self._btn_listing_copy.setIcon(_im.get_mono_glyph_icon("upload", size=14, color_hex=text))
            self._btn_listing_copy.setIconSize(QSize(14, 14))
        if hasattr(self, "_btn_toggle_hotkeys"):
            self._btn_toggle_hotkeys.setIcon(_im.get_mono_glyph_icon("keyboard", size=15, color_hex=text))
            self._btn_toggle_hotkeys.setIconSize(QSize(15, 15))
        if hasattr(self, "_btn_toggle_advanced"):
            self._btn_toggle_advanced.setIcon(_im.get_mono_glyph_icon("palette", size=15, color_hex=text))
            self._btn_toggle_advanced.setIconSize(QSize(15, 15))
        if hasattr(self, "_lbl_no_detect_hint"):
            self._lbl_no_detect_hint.setStyleSheet(
                f"QLabel {{ color: {amber_fg}; background-color: rgba(245, 158, 11, 0.14); "
                "border: 1px solid rgba(245, 158, 11, 0.55); border-radius: 7px; padding: 6px 10px; }"
            )
        if hasattr(self, "_admin_banner"):
            self._admin_banner.setStyleSheet(
                "QFrame#AdminWarnBanner { background-color: rgba(245, 158, 11, 0.14); "
                "border: 1px solid rgba(245, 158, 11, 0.55); border-radius: 8px; }"
            )
        if hasattr(self, "_lbl_admin_warn"):
            self._lbl_admin_warn.setStyleSheet(f"color: {amber_fg}; background: transparent; border: none;")
        if hasattr(self, "_weapon_completer"):
            popup = self._weapon_completer.popup()
            if popup is not None:
                popup.setStyleSheet(
                    f"""
                    QAbstractItemView {{
                        background-color: {surface};
                        color: {text};
                        border: 1.5px solid {border};
                        border-radius: 6px;
                        padding: 4px;
                        font-family: "Microsoft YaHei UI", "Segoe UI";
                        font-size: {f13}px;
                        outline: none;
                    }}
                    QAbstractItemView::item {{
                        padding: 5px 10px;
                        border-radius: 4px;
                    }}
                    QAbstractItemView::item:hover {{
                        background-color: {sec_hover};
                        color: {text};
                    }}
                    QAbstractItemView::item:selected {{
                        background-color: {btn_bg};
                        color: {btn_fg};
                        font-weight: bold;
                    }}
                    """
                )

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(8)

        # Compact single-row top bar: status dot + title on left, instant mode switcher + quick preview on right
        self._header_box = QFrame()
        self._header_box.setObjectName("PanelHeaderBar")
        hdr_lay = QHBoxLayout(self._header_box)
        hdr_lay.setContentsMargins(12, 8, 12, 8)
        hdr_lay.setSpacing(8)

        self._header_status_dot = QLabel("○")
        self._header_status_dot.setStyleSheet("color: #94A3B8; background: transparent; border: none;")
        self._header_status_dot.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        hdr_lay.addWidget(self._header_status_dot)

        self._header_title = QLabel("")
        self._header_title.setFont(QFont("Microsoft YaHei UI", 12, QFont.Weight.Bold))
        self._header_title.setMinimumWidth(60)
        self._header_title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        hdr_lay.addWidget(self._header_title, stretch=1)

        # Legacy hidden status label & quick toggle button retained for API/test compatibility
        self._header_status = QLabel("")
        self._header_status.setObjectName("PanelMeta12")
        self._header_status.setStyleSheet("color: #C4B5FD; background: transparent; border: none;")
        self._header_status.hide()

        self._btn_quick_toggle = QPushButton("")
        self._btn_quick_toggle.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_quick_toggle.clicked.connect(self.toggle_monitor_requested.emit)
        self._btn_quick_toggle.hide()

        self._cmb_mode = _NoWheelComboBox()
        self._cmb_mode.setObjectName("HeaderModeCombo")
        self._cmb_mode.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._cmb_mode.setMinimumContentsLength(5)
        self._cmb_mode.setMinimumWidth(96)
        self._cmb_mode.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self._cmb_mode.setMaximumWidth(260)
        for m in MODE_CYCLE_ORDER:
            self._cmb_mode.addItem("", m)
        self._cmb_mode.currentIndexChanged.connect(self._on_mode_combo_changed)
        hdr_lay.addWidget(self._cmb_mode, stretch=1)

        self._btn_preview_overlay = QPushButton("")
        self._btn_preview_overlay.setObjectName("SecondaryBtn")
        self._btn_preview_overlay.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_preview_overlay.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_preview_overlay.clicked.connect(self.preview_overlay_requested.emit)
        hdr_lay.addWidget(self._btn_preview_overlay)

        self._btn_header_manual = QPushButton("?")
        self._btn_header_manual.setObjectName("SecondaryBtn")
        self._btn_header_manual.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_header_manual.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_header_manual.setText("?")
        self._btn_header_manual.setFixedSize(30, 28)
        self._btn_header_manual.clicked.connect(self.open_user_manual_dialog)
        hdr_lay.addWidget(self._btn_header_manual)
        self._manual_dialog: Optional[UserManualDialog] = None
        root.addWidget(self._header_box)

        # Dynamic Update Notification Strip (hidden by default; shown ONLY when a newer version is available)
        self._version_bar = QFrame()
        self._version_bar.setObjectName("VersionBar")
        self._version_bar.setStyleSheet(
            "QFrame#VersionBar { background-color: rgba(245, 158, 11, 24); border: 1px solid rgba(251, 191, 36, 130); border-radius: 7px; }"
        )
        ver_lay = QHBoxLayout(self._version_bar)
        ver_lay.setContentsMargins(10, 4, 10, 4)
        ver_lay.setSpacing(8)
        self._lbl_latest_update = QLabel("")
        self._lbl_latest_update.setObjectName("PanelHint11")
        self._lbl_latest_update.setWordWrap(True)
        self._lbl_latest_update.setStyleSheet("color: #C4B5FD; background: transparent; border: none;")
        ver_lay.addWidget(self._lbl_latest_update, stretch=1)
        self._btn_open_release = QPushButton("")
        self._btn_open_release.setObjectName("AccentBtn")
        self._btn_open_release.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_open_release.clicked.connect(lambda: self.open_release_page_requested.emit(self._latest_release_url))
        self._btn_open_release.hide()
        ver_lay.addWidget(self._btn_open_release)
        self._version_bar.hide()
        root.addWidget(self._version_bar)

        # Gentle 20s zero-detection guidance banner (hidden by default; never interrupts gameplay)
        self._lbl_no_detect_hint = QLabel("")
        self._lbl_no_detect_hint.setObjectName("PanelHint11")
        self._lbl_no_detect_hint.setWordWrap(True)
        self._lbl_no_detect_hint.setStyleSheet(
            "QLabel { color: #FDE68A; background-color: rgba(245, 158, 11, 0.14); border: 1px solid rgba(245, 158, 11, 0.55); "
            "border-radius: 7px; padding: 6px 10px; }"
        )
        self._lbl_no_detect_hint.hide()
        root.addWidget(self._lbl_no_detect_hint)

        # Scrollable container holding Settings & Control tab sections
        self._scroll_area = QScrollArea()
        self._scroll_area.setWidgetResizable(True)
        self._scroll_area.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll_area.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self._scroll_content = QWidget()
        self._scroll_content.setObjectName("SettingsScrollContent")
        content_lay = QVBoxLayout(self._scroll_content)
        content_lay.setContentsMargins(2, 4, 8, 12)
        content_lay.setSpacing(20)
        self._scroll_area.setWidget(self._scroll_content)

        # Compact Admin Elevation Warning Banner (shown inside Settings tab ONLY on Windows when non-admin)
        self._admin_banner = QFrame()
        self._admin_banner.setObjectName("AdminWarnBanner")
        self._admin_banner.setStyleSheet(
            "QFrame#AdminWarnBanner { background-color: rgba(245, 158, 11, 0.14); border: 1px solid rgba(245, 158, 11, 0.55); border-radius: 8px; }"
        )
        adm_lay = QHBoxLayout(self._admin_banner)
        adm_lay.setContentsMargins(10, 6, 10, 6)
        adm_lay.setSpacing(6)
        self._lbl_admin_warn_icon = QLabel("")
        self._lbl_admin_warn_icon.setFixedSize(16, 16)
        self._lbl_admin_warn_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._lbl_admin_warn_icon.setStyleSheet("background: transparent; border: none;")
        adm_lay.addWidget(self._lbl_admin_warn_icon, 0, Qt.AlignmentFlag.AlignVCenter)
        self._lbl_admin_warn = QLabel("")
        self._lbl_admin_warn.setObjectName("PanelMeta12")
        self._lbl_admin_warn.setWordWrap(True)
        self._lbl_admin_warn.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._lbl_admin_warn.setStyleSheet("color: #FDE68A; background: transparent; border: none;")
        adm_lay.addWidget(self._lbl_admin_warn, stretch=1)
        self._btn_relaunch_admin = QPushButton("")
        self._btn_relaunch_admin.setObjectName("AccentBtn")
        self._btn_relaunch_admin.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_relaunch_admin.clicked.connect(self.relaunch_admin_requested.emit)
        adm_lay.addWidget(self._btn_relaunch_admin)
        import sys as _sys
        if _sys.platform != "win32" or self._is_admin:
            self._admin_banner.hide()
        content_lay.addWidget(self._admin_banner)

        # Top-level Tab Container (drag-and-drop movable tabs; order persisted in user_settings.json)
        self._reordering_main_tabs = False
        from PyQt6.QtWidgets import QStyle, QStyleOptionTab, QStylePainter, QTabBar

        class _CenteredIconTabBar(QTabBar):
            """TabBar that centers icon-only tabs geometrically inside each tab rect (immune to QSS padding offset)."""

            def paintEvent(self, event) -> None:  # noqa: N802
                # Fast path: if any tab has text, fall back to native QTabBar painting
                has_icon_only = any(
                    (not self.tabText(i)) and (not self.tabIcon(i).isNull())
                    for i in range(self.count())
                )
                if not has_icon_only:
                    super().paintEvent(event)
                    return

                painter = QStylePainter(self)
                cur = self.currentIndex()
                # Draw non-selected tabs first, then selected tab on top (standard Qt z-order)
                order = [i for i in range(self.count()) if i != cur]
                if 0 <= cur < self.count():
                    order.append(cur)

                for i in order:
                    opt = QStyleOptionTab()
                    self.initStyleOption(opt, i)
                    if (not opt.text) and (not opt.icon.isNull()):
                        painter.drawControl(QStyle.ControlElement.CE_TabBarTabShape, opt)
                        sz = self.iconSize()
                        if not sz.isValid() or sz.width() <= 0:
                            sz = QSize(17, 17)
                        mode = QIcon.Mode.Normal if (opt.state & QStyle.StateFlag.State_Enabled) else QIcon.Mode.Disabled
                        state = QIcon.State.On if (opt.state & QStyle.StateFlag.State_Selected) else QIcon.State.Off
                        pm = opt.icon.pixmap(sz, mode, state)
                        if not pm.isNull():
                            # Center strictly inside the visible tab shape rect (accounting for QSS margin-right)
                            r = opt.rect
                            x = r.x() + (r.width() - pm.width()) // 2
                            y = r.y() + (r.height() - pm.height()) // 2
                            painter.drawPixmap(x, y, pm)
                    else:
                        painter.drawControl(QStyle.ControlElement.CE_TabBarTab, opt)
                painter.end()

        class _MainTabsWidget(QTabWidget):
            def __init__(self, parent=None):
                super().__init__(parent)
                self.setTabBar(_CenteredIconTabBar(self))

        self._main_tabs = _MainTabsWidget()
        self._main_tabs.setObjectName("MainTabs")
        self._main_tabs.setDocumentMode(False)
        self._main_tabs.setMovable(True)
        self._main_tabs.tabBar().setCursor(Qt.CursorShape.PointingHandCursor)
        self._main_tabs.tabBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)

        # Lazy top-level tab registry: only `settings` (inline) + the user's first visible tab
        # are instantiated during startup; all other tabs use lightweight placeholders until visited.
        self._lazy_tab_keys: tuple[str, ...] = (
            "worldstate",
            "arbitration",
            "my_orders",
            "market_price",
            "wishlist",
            "relic",
            "resource_wiki",
        )
        self._tab_instances: dict[str, QWidget] = {}
        self._latest_worldstate_snapshot: object = None
        WishlistStore.instance().baro_owned_sync_requested.connect(self._on_wishlist_baro_owned_sync)

        self._manual_tab = UserManualTabWidget(
            settings=self._settings,
            lang=self._ui_lang,
            parent=self,
        )
        self._manual_tab.hide()

        self._main_tab_widgets: dict[str, QWidget] = {"settings": self._scroll_area}
        for _tk in self._lazy_tab_keys:
            _ph = QWidget(self._main_tabs)
            _ph.setObjectName(f"LazyTabPlaceholder_{_tk}")
            self._main_tab_widgets[_tk] = _ph

        self._main_tab_i18n_keys: dict[str, str] = {
            "settings": "panel.tab_settings",
            "worldstate": "panel.tab_worldstate",
            "arbitration": "panel.tab_arbitration",
            "my_orders": "panel.tab_my_orders",
            "market_price": "panel.tab_market_price",
            "wishlist": "panel.tab_wishlist",
            "relic": "panel.tab_relic",
            "resource_wiki": "panel.tab_resource_wiki",
        }
        ordered_keys = normalize_tab_order(self._settings.main_tab_order, DEFAULT_MAIN_TAB_ORDER)
        for tab_key in ordered_keys:
            w = self._main_tab_widgets.get(tab_key)
            if w is not None:
                self._main_tabs.addTab(w, "")
        # Eagerly load only the user's first visible tab if it is not `settings`
        if ordered_keys and ordered_keys[0] != "settings":
            self._ensure_tab_loaded(ordered_keys[0])

        self._main_tabs.tabBar().tabMoved.connect(self._on_main_tab_moved)
        self._main_tabs.currentChanged.connect(self._on_main_tab_changed)
        root.addWidget(self._main_tabs, stretch=1)

        # Panel-local UX shortcuts: Ctrl+F focuses active tab search, Esc progressively closes/clears
        self._sc_focus_search = QShortcut(QKeySequence("Ctrl+F"), self)
        self._sc_focus_search.setContext(Qt.ShortcutContext.WindowShortcut)
        self._sc_focus_search.activated.connect(self.focus_active_search)

        self._sc_escape = QShortcut(QKeySequence(Qt.Key.Key_Escape), self)
        self._sc_escape.setContext(Qt.ShortcutContext.WindowShortcut)
        self._sc_escape.activated.connect(self.handle_escape_shortcut)

        # Low-priority background warmup for enabled alert monitors when their tabs are not first
        self._bg_alert_warmup_timer = QTimer(self)
        self._bg_alert_warmup_timer.setSingleShot(True)
        self._bg_alert_warmup_timer.timeout.connect(self._warmup_background_alert_tabs)
        if self._needs_background_alert_warmup():
            self._bg_alert_warmup_timer.start(3000)

        # =====================================================================
        # Section 1 (Promoted to Top): Quick Toolbox (WM Lookup, Fav Stats, Optimizer, DB)
        # =====================================================================
        self._grp_data = QGroupBox("")
        data_lay = QVBoxLayout(self._grp_data)
        data_lay.setSpacing(9)

        wm_row = QHBoxLayout()
        wm_row.setSpacing(6)
        self._inp_weapon = QLineEdit()
        self._inp_weapon.setMinimumWidth(80)
        self._inp_weapon.setClearButtonEnabled(True)
        self._weapon_candidates_raw: list[tuple[str, str, str]] = []
        self._weapon_display_to_clean: dict[str, str] = {}
        self._weapon_completer_model = QStringListModel(self)
        self._weapon_completer = QCompleter(self._weapon_completer_model, self)
        self._weapon_completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        self._weapon_completer.setFilterMode(Qt.MatchFlag.MatchContains)
        self._weapon_completer.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self._weapon_completer.setMaxVisibleItems(12)
        self._weapon_completer.activated[str].connect(self._on_weapon_completer_activated)
        self._inp_weapon.setCompleter(self._weapon_completer)
        self._inp_weapon.textEdited.connect(self._on_weapon_input_edited)
        self._inp_weapon.returnPressed.connect(self._on_fetch_wm_clicked)
        wm_row.addWidget(self._inp_weapon, stretch=1)

        self._btn_weapon_dropdown = QPushButton("▾")
        self._btn_weapon_dropdown.setObjectName("DropdownIconBtn")
        self._btn_weapon_dropdown.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_weapon_dropdown.setFixedWidth(38)
        self._btn_weapon_dropdown.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_weapon_dropdown.clicked.connect(self._on_weapon_dropdown_clicked)
        wm_row.addWidget(self._btn_weapon_dropdown)

        self._btn_fetch_wm = QPushButton("")
        self._btn_fetch_wm.setObjectName("AccentBtn")
        self._btn_fetch_wm.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_fetch_wm.clicked.connect(self._on_fetch_wm_clicked)
        wm_row.addWidget(self._btn_fetch_wm)
        data_lay.addLayout(wm_row)

        self._lbl_wm_status = QLabel("")
        self._lbl_wm_status.setObjectName("PanelMeta12")
        self._lbl_wm_status.setWordWrap(True)
        self._lbl_wm_status.setStyleSheet(
            """
            QLabel {
                background-color: #110B1D;
                border: 1px solid #352950;
                border-radius: 6px;
                padding: 7px 10px;
                color: #BAE6FD;
            }
            """
        )
        self._lbl_wm_status.hide()
        data_lay.addWidget(self._lbl_wm_status)

        wm_link_row = _FlowLayout(h_spacing=8, v_spacing=6)
        self._btn_favorite_stats = QPushButton("")
        self._btn_favorite_stats.setObjectName("SecondaryBtn")
        self._btn_favorite_stats.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_favorite_stats.clicked.connect(self.favorite_stats_requested.emit)
        wm_link_row.addWidget(self._btn_favorite_stats)

        self._btn_open_wm_browser = QPushButton("")
        self._btn_open_wm_browser.setObjectName("SecondaryBtn")
        self._btn_open_wm_browser.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_open_wm_browser.clicked.connect(self._on_open_wm_browser_clicked)
        wm_link_row.addWidget(self._btn_open_wm_browser)

        self._btn_listing_copy = QPushButton("")
        self._btn_listing_copy.setObjectName("SecondaryBtn")
        self._btn_listing_copy.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_listing_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_listing_copy.clicked.connect(self.open_listing_copy_requested.emit)
        wm_link_row.addWidget(self._btn_listing_copy)
        data_lay.addLayout(wm_link_row)

        wfsim_row = _FlowLayout(h_spacing=8, v_spacing=6)
        self._btn_build_optimizer = QPushButton("")
        self._btn_build_optimizer.setObjectName("SecondaryBtn")
        self._btn_build_optimizer.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_build_optimizer.clicked.connect(self.open_build_optimizer_requested.emit)
        wfsim_row.addWidget(self._btn_build_optimizer)
        data_lay.addLayout(wfsim_row)

        self._lbl_wfsim_status = QLabel("")
        self._lbl_wfsim_status.setObjectName("PanelMeta12")
        self._lbl_wfsim_status.setWordWrap(True)
        self._lbl_wfsim_status.setStyleSheet("color: #6EE7B7;")
        self._lbl_wfsim_status.hide()
        data_lay.addWidget(self._lbl_wfsim_status)

        self._sep_data = QFrame()
        self._sep_data.setFrameShape(QFrame.Shape.HLine)
        data_lay.addWidget(self._sep_data)

        db_row = QHBoxLayout()
        db_row.setSpacing(10)
        self._lbl_db_info = QLabel("")
        self._lbl_db_info.setObjectName("PanelMeta12")
        self._lbl_db_info.setWordWrap(True)
        self._lbl_db_info.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self._lbl_db_info.setStyleSheet("color: #C4B5FD;")
        db_row.addWidget(self._lbl_db_info, stretch=1)

        self._btn_update_db = QPushButton("")
        self._btn_update_db.setObjectName("SecondaryBtn")
        self._btn_update_db.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_update_db.clicked.connect(self.db_update_requested.emit)
        db_row.addWidget(self._btn_update_db)
        data_lay.addLayout(db_row)

        self._db_progress = QProgressBar()
        self._db_progress.setRange(0, 100)
        self._db_progress.setValue(0)
        self._db_progress.setTextVisible(False)
        self._db_progress.hide()
        data_lay.addWidget(self._db_progress)

        self._lbl_db_status = QLabel("")
        self._lbl_db_status.setObjectName("PanelMeta12")
        self._lbl_db_status.setWordWrap(True)
        self._lbl_db_status.setStyleSheet("color: #A7F3D0;")
        self._lbl_db_status.hide()
        data_lay.addWidget(self._lbl_db_status)

        content_lay.addWidget(self._grp_data)

        # =====================================================================
        # Section 2: Core High-Frequency Switches (First-screen essentials only)
        # =====================================================================
        self._grp_prefs = QGroupBox("")
        pref_lay = QVBoxLayout(self._grp_prefs)
        pref_lay.setSpacing(8)

        self._chk_start_monitor = RetroToggleSwitch("")
        self._chk_start_monitor.toggled.connect(self._on_start_monitor_toggled)
        pref_lay.addWidget(self._chk_start_monitor)

        self._chk_auto_hide_focus = RetroToggleSwitch("")
        self._chk_auto_hide_focus.toggled.connect(self._on_auto_hide_focus_toggled)
        pref_lay.addWidget(self._chk_auto_hide_focus)

        # Optional read-only EE.log Void Relic auto-recognition toggle + indented delay sub-row
        relic_auto_group = QVBoxLayout()
        relic_auto_group.setContentsMargins(0, 0, 0, 0)
        relic_auto_group.setSpacing(3)
        self._chk_relic_auto_ee_log = RetroToggleSwitch("")
        self._chk_relic_auto_ee_log.toggled.connect(self._on_relic_auto_ee_log_toggled)
        relic_auto_group.addWidget(self._chk_relic_auto_ee_log)

        relic_delay_sub = QHBoxLayout()
        relic_delay_sub.setContentsMargins(18, 0, 0, 0)
        relic_delay_sub.setSpacing(8)
        self._lbl_relic_delay = QLabel("")
        self._lbl_relic_delay.setObjectName("PanelMeta12")
        relic_delay_sub.addWidget(self._lbl_relic_delay)

        self._cmb_relic_delay = _NoWheelComboBox()
        self._cmb_relic_delay.setObjectName("CompactCombo")
        self._cmb_relic_delay.setMinimumWidth(0)
        self._cmb_relic_delay.setMaximumWidth(135)
        self._cmb_relic_delay.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        for ms in VALID_EE_LOG_DELAYS_MS:
            self._cmb_relic_delay.addItem("", ms)
        self._cmb_relic_delay.currentIndexChanged.connect(self._on_relic_delay_combo_changed)
        relic_delay_sub.addWidget(self._cmb_relic_delay)
        relic_delay_sub.addStretch(1)
        relic_auto_group.addLayout(relic_delay_sub)
        pref_lay.addLayout(relic_auto_group)

        # Read-only EE.log Whisper Popup Notification toggle + indented compact test sub-row
        whisper_group = QVBoxLayout()
        whisper_group.setContentsMargins(0, 0, 0, 0)
        whisper_group.setSpacing(3)
        self._chk_whisper_popup = RetroToggleSwitch("")
        self._chk_whisper_popup.toggled.connect(self._on_whisper_popup_toggled)
        whisper_group.addWidget(self._chk_whisper_popup)

        whisper_test_sub = QHBoxLayout()
        whisper_test_sub.setContentsMargins(18, 0, 0, 0)
        whisper_test_sub.setSpacing(8)
        self._btn_whisper_test = QPushButton("")
        self._btn_whisper_test.setObjectName("CompactSecondaryBtn")
        self._btn_whisper_test.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_whisper_test.clicked.connect(self.whisper_test_requested.emit)
        whisper_test_sub.addWidget(self._btn_whisper_test)
        whisper_test_sub.addStretch(1)
        whisper_group.addLayout(whisper_test_sub)
        pref_lay.addLayout(whisper_group)

        # Read-only EE.log Squad Invite & Join / Dojo alert toggle
        self._chk_squad_popup = RetroToggleSwitch("")
        self._chk_squad_popup.toggled.connect(self._on_squad_popup_toggled)
        pref_lay.addWidget(self._chk_squad_popup)

        # Favorite Arbitration arrival desktop popup alert toggle
        self._chk_arb_fav_popup = RetroToggleSwitch("")
        self._chk_arb_fav_popup.toggled.connect(self._on_arb_fav_popup_toggled)
        pref_lay.addWidget(self._chk_arb_fav_popup)

        # Editable WM IGN binding strip (single source of truth in Settings; My Orders is read-only)
        ign_strip = QFrame()
        ign_strip.setObjectName("IgnStatusStrip")
        ign_lay = QHBoxLayout(ign_strip)
        ign_lay.setContentsMargins(10, 6, 10, 6)
        ign_lay.setSpacing(8)
        self._lbl_wm_ign = QLabel("")
        self._lbl_wm_ign.setObjectName("PanelMeta12")
        self._lbl_wm_ign.setStyleSheet("background: transparent; border: none;")
        ign_lay.addWidget(self._lbl_wm_ign)

        self._inp_wm_ign = QLineEdit("")
        self._inp_wm_ign.setClearButtonEnabled(True)
        self._inp_wm_ign.setMinimumWidth(100)
        self._inp_wm_ign.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self._inp_wm_ign.editingFinished.connect(self._on_wm_ign_editing_finished)
        self._inp_wm_ign.returnPressed.connect(self._on_wm_ign_editing_finished)
        ign_lay.addWidget(self._inp_wm_ign, stretch=1)

        self._btn_goto_my_orders_ign = QPushButton("")
        self._btn_goto_my_orders_ign.setObjectName("SecondaryBtn")
        self._btn_goto_my_orders_ign.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_goto_my_orders_ign.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_goto_my_orders_ign.clicked.connect(self._on_wm_ign_editing_finished)
        ign_lay.addWidget(self._btn_goto_my_orders_ign)
        pref_lay.addWidget(ign_strip)

        # macOS Privacy & Security 1-click permission shortcuts (shown only on macOS)
        self._macos_perms_strip = QFrame()
        self._macos_perms_strip.setObjectName("IgnStatusStrip")
        macos_perm_lay = QVBoxLayout(self._macos_perms_strip)
        macos_perm_lay.setContentsMargins(10, 8, 10, 8)
        macos_perm_lay.setSpacing(6)

        self._lbl_macos_perms_title = QLabel("")
        self._lbl_macos_perms_title.setObjectName("PanelMeta12")
        self._lbl_macos_perms_title.setStyleSheet("background: transparent; border: none; font-weight: 600;")
        macos_perm_lay.addWidget(self._lbl_macos_perms_title)

        macos_perm_btn_row = _FlowLayout(h_spacing=8, v_spacing=6)
        self._btn_macos_perm_screen = QPushButton("")
        self._btn_macos_perm_screen.setObjectName("SecondaryBtn")
        self._btn_macos_perm_screen.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_macos_perm_screen.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_macos_perm_screen.clicked.connect(
            lambda: self._on_macos_perm_shortcut_clicked("screen_recording")
        )
        macos_perm_btn_row.addWidget(self._btn_macos_perm_screen)

        self._btn_macos_perm_accessibility = QPushButton("")
        self._btn_macos_perm_accessibility.setObjectName("SecondaryBtn")
        self._btn_macos_perm_accessibility.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_macos_perm_accessibility.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_macos_perm_accessibility.clicked.connect(
            lambda: self._on_macos_perm_shortcut_clicked("accessibility")
        )
        macos_perm_btn_row.addWidget(self._btn_macos_perm_accessibility)

        self._btn_macos_perm_input = QPushButton("")
        self._btn_macos_perm_input.setObjectName("SecondaryBtn")
        self._btn_macos_perm_input.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_macos_perm_input.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_macos_perm_input.clicked.connect(
            lambda: self._on_macos_perm_shortcut_clicked("input_monitoring")
        )
        macos_perm_btn_row.addWidget(self._btn_macos_perm_input)
        macos_perm_lay.addLayout(macos_perm_btn_row)

        self._lbl_macos_perms_hint = QLabel("")
        self._lbl_macos_perms_hint.setObjectName("PanelHint11")
        self._lbl_macos_perms_hint.setWordWrap(True)
        self._lbl_macos_perms_hint.setStyleSheet("background: transparent; border: none;")
        macos_perm_lay.addWidget(self._lbl_macos_perms_hint)

        if not is_macos():
            self._macos_perms_strip.hide()
        pref_lay.addWidget(self._macos_perms_strip)

        # Legacy duplicate buttons retained strictly for API/test compatibility
        self._btn_lock_hotkeys = QPushButton("")
        self._btn_lock_hotkeys.setObjectName("SecondaryBtn")
        self._btn_lock_hotkeys.setCheckable(True)
        self._btn_lock_hotkeys.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_lock_hotkeys.clicked.connect(self.hotkey_lock_toggled.emit)
        self._btn_lock_hotkeys.hide()

        self._btn_export_card = QPushButton("")
        self._btn_export_card.setObjectName("AccentBtn")
        self._btn_export_card.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_export_card.clicked.connect(self.export_card_requested.emit)
        self._btn_export_card.hide()

        self._btn_user_manual = QPushButton("")
        self._btn_user_manual.setObjectName("SecondaryBtn")
        self._btn_user_manual.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_user_manual.clicked.connect(self._on_legacy_user_manual_clicked)
        self._btn_user_manual.hide()

        self._lbl_pos_info = QLabel("")
        self._lbl_pos_info.hide()

        self._lbl_tray_tip = QLabel("")
        self._lbl_tray_tip.hide()

        self._hk_hint = QLabel("")
        self._hk_hint.hide()

        content_lay.addWidget(self._grp_prefs)

        # =====================================================================
        # Section 3 (Collapsed by Default): Global Hotkey Customization
        # =====================================================================
        self._btn_toggle_hotkeys = _WrappingSectionButton("")
        self._btn_toggle_hotkeys.setObjectName("CollapseSectionBtn")
        self._btn_toggle_hotkeys.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_hotkeys.clicked.connect(self._toggle_hotkeys_section)
        content_lay.addWidget(self._btn_toggle_hotkeys)

        self._hotkeys_body = QFrame()
        self._hotkeys_body.setObjectName("CollapseBodyCard")
        self._grp_hotkeys = self._hotkeys_body  # compatibility alias
        hk_outer = QVBoxLayout(self._hotkeys_body)
        hk_outer.setContentsMargins(12, 10, 12, 10)
        hk_outer.setSpacing(8)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setSpacing(7)

        self._lbl_hk_toggle = QLabel("")
        self._inp_hk_toggle = HotkeyInput(self._settings.hotkey_toggle_monitor)
        form.addRow(self._lbl_hk_toggle, self._inp_hk_toggle)

        self._lbl_hk_wm = QLabel("")
        self._inp_hk_wm = HotkeyInput(self._settings.hotkey_fetch_wm)
        form.addRow(self._lbl_hk_wm, self._inp_hk_wm)

        self._lbl_hk_hide = QLabel("")
        self._inp_hk_hide = HotkeyInput(self._settings.hotkey_hide_overlay)
        form.addRow(self._lbl_hk_hide, self._inp_hk_hide)

        self._lbl_hk_open_panel = QLabel("")
        self._inp_hk_open_panel = HotkeyInput(self._settings.hotkey_open_panel)
        form.addRow(self._lbl_hk_open_panel, self._inp_hk_open_panel)

        self._lbl_hk_snip_price = QLabel("")
        self._inp_hk_snip_price = HotkeyInput(self._settings.hotkey_snip_price)
        form.addRow(self._lbl_hk_snip_price, self._inp_hk_snip_price)

        for _hk_inp in (
            self._inp_hk_toggle,
            self._inp_hk_wm,
            self._inp_hk_hide,
            self._inp_hk_open_panel,
            self._inp_hk_snip_price,
        ):
            _hk_inp.setMinimumWidth(110)
            _hk_inp.hotkey_changed.connect(self._mark_hotkeys_dirty)
            _hk_inp.unsafe_hotkey_rejected.connect(self._on_unsafe_hotkey_rejected)

        self._lbl_hk_export = QLabel("")
        self._inp_hk_export = QLineEdit(DEFAULT_EXPORT_HOTKEY)
        self._inp_hk_export.setReadOnly(True)
        self._inp_hk_export.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._inp_hk_export.setMinimumWidth(110)
        form.addRow(self._lbl_hk_export, self._inp_hk_export)

        self._lbl_hk_lock = QLabel("")
        self._inp_hk_lock = QLineEdit(DEFAULT_LOCK_HOTKEY)
        self._inp_hk_lock.setReadOnly(True)
        self._inp_hk_lock.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._inp_hk_lock.setMinimumWidth(110)
        form.addRow(self._lbl_hk_lock, self._inp_hk_lock)

        for _hk_lbl in (
            self._lbl_hk_toggle,
            self._lbl_hk_wm,
            self._lbl_hk_hide,
            self._lbl_hk_open_panel,
            self._lbl_hk_snip_price,
            self._lbl_hk_export,
            self._lbl_hk_lock,
        ):
            _hk_lbl.setWordWrap(True)

        hk_outer.addLayout(form)

        hk_btn_row = _FlowLayout(h_spacing=8, v_spacing=6)
        self._btn_apply_hk = QPushButton("")
        self._btn_apply_hk.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_apply_hk.clicked.connect(self._on_apply_hotkeys_clicked)
        hk_btn_row.addWidget(self._btn_apply_hk)

        self._btn_reset_hk = QPushButton("")
        self._btn_reset_hk.setObjectName("SecondaryBtn")
        self._btn_reset_hk.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_reset_hk.clicked.connect(self._on_reset_hotkeys_clicked)
        hk_btn_row.addWidget(self._btn_reset_hk)
        hk_outer.addLayout(hk_btn_row)

        self._lbl_hk_feedback = QLabel("")
        self._lbl_hk_feedback.setObjectName("PanelMeta12")
        self._lbl_hk_feedback.setWordWrap(True)
        self._lbl_hk_feedback.hide()
        hk_outer.addWidget(self._lbl_hk_feedback)

        self._hotkeys_body.hide()
        content_lay.addWidget(self._hotkeys_body)

        # =====================================================================
        # Section 4 (Collapsed by Default): Advanced Settings & Appearance
        # =====================================================================
        self._btn_toggle_advanced = _WrappingSectionButton("")
        self._btn_toggle_advanced.setObjectName("CollapseSectionBtn")
        self._btn_toggle_advanced.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_advanced.clicked.connect(self._toggle_advanced_section)
        content_lay.addWidget(self._btn_toggle_advanced)

        self._advanced_body = QFrame()
        self._advanced_body.setObjectName("CollapseBodyCard")
        adv_lay = QVBoxLayout(self._advanced_body)
        adv_lay.setContentsMargins(12, 10, 12, 10)
        adv_lay.setSpacing(10)

        # Overlay position / calibration controls
        pos_row = _FlowLayout(h_spacing=8, v_spacing=6)
        self._btn_calibrate_roi = QPushButton("")
        self._btn_calibrate_roi.setObjectName("AccentBtn")
        self._btn_calibrate_roi.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_calibrate_roi.clicked.connect(self.calibrate_regions_requested.emit)
        pos_row.addWidget(self._btn_calibrate_roi)

        self._btn_drag_unlock = QPushButton("")
        self._btn_drag_unlock.setObjectName("DragToggleBtn")
        self._btn_drag_unlock.setCheckable(True)
        self._btn_drag_unlock.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_drag_unlock.toggled.connect(self._on_drag_unlock_toggled)
        pos_row.addWidget(self._btn_drag_unlock)

        self._btn_reset_pos = QPushButton("")
        self._btn_reset_pos.setObjectName("SecondaryBtn")
        self._btn_reset_pos.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_reset_pos.clicked.connect(self._on_reset_pos_clicked)
        pos_row.addWidget(self._btn_reset_pos)
        adv_lay.addLayout(pos_row)

        # Inline guidance banner shown ONLY while Drag Mode is unlocked
        self._lbl_drag_active_hint = QLabel("")
        self._lbl_drag_active_hint.setObjectName("PanelHint11")
        self._lbl_drag_active_hint.setWordWrap(True)
        self._lbl_drag_active_hint.setStyleSheet(
            "QLabel { color: #FDE68A; background-color: rgba(245, 158, 11, 28); "
            "border: 1px solid rgba(251, 191, 36, 150); border-radius: 6px; "
            "padding: 5px 9px; }"
        )
        self._lbl_drag_active_hint.hide()
        adv_lay.addWidget(self._lbl_drag_active_hint)

        self._lbl_export_status = QLabel("")
        self._lbl_export_status.setObjectName("PanelHint11")
        self._lbl_export_status.setWordWrap(True)
        self._lbl_export_status.setStyleSheet("color: #6EE7B7;")
        self._lbl_export_status.hide()
        adv_lay.addWidget(self._lbl_export_status)

        self._sep_pref_1 = QFrame()
        self._sep_pref_1.setFrameShape(QFrame.Shape.HLine)
        adv_lay.addWidget(self._sep_pref_1)

        # Sub Dropdown (Collapsed by Default): Audio Cues (Rare Stat + Whisper + Volume)
        self._btn_toggle_audio = _WrappingSectionButton("")
        self._btn_toggle_audio.setObjectName("SubCollapseSectionBtn")
        self._btn_toggle_audio.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_toggle_audio.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_audio.clicked.connect(self._toggle_audio_section)
        adv_lay.addWidget(self._btn_toggle_audio)

        self._audio_body = QFrame()
        self._audio_body.setObjectName("SubCollapseBodyCard")
        audio_sub_lay = QVBoxLayout(self._audio_body)
        audio_sub_lay.setContentsMargins(10, 8, 10, 8)
        audio_sub_lay.setSpacing(8)

        # --- Group 1: Rare Stat Chime ---
        audio_row = QHBoxLayout()
        audio_row.setSpacing(8)
        self._chk_audio_cue = _WrappingCheckBox("")
        self._chk_audio_cue.toggled.connect(self._on_audio_cue_toggled)
        audio_row.addWidget(self._chk_audio_cue, stretch=1)
        audio_sub_lay.addLayout(audio_row)

        audio_btn_row = _FlowLayout(h_spacing=8, v_spacing=6)
        self._btn_audio_test = QPushButton("")
        self._btn_audio_test.setObjectName("SecondaryBtn")
        self._btn_audio_test.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_audio_test.clicked.connect(self.audio_test_requested.emit)
        audio_btn_row.addWidget(self._btn_audio_test)

        self._btn_replace_sound = QPushButton("")
        self._btn_replace_sound.setObjectName("SecondaryBtn")
        self._btn_replace_sound.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_replace_sound.clicked.connect(self._on_replace_sound_clicked)
        audio_btn_row.addWidget(self._btn_replace_sound)

        self._btn_reset_sound = QPushButton("")
        self._btn_reset_sound.setObjectName("SecondaryBtn")
        self._btn_reset_sound.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_reset_sound.clicked.connect(self._on_reset_sound_clicked)
        audio_btn_row.addWidget(self._btn_reset_sound)
        audio_sub_lay.addLayout(audio_btn_row)

        rare_vol_row = QHBoxLayout()
        rare_vol_row.setSpacing(8)
        self._lbl_rare_vol = QLabel("")
        self._lbl_rare_vol.setObjectName("PanelHint11")
        rare_vol_row.addWidget(self._lbl_rare_vol)

        self._slider_rare_vol = _NoWheelSlider(Qt.Orientation.Horizontal)
        self._slider_rare_vol.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._slider_rare_vol.setRange(0, 100)
        self._slider_rare_vol.setSingleStep(5)
        self._slider_rare_vol.setPageStep(10)
        self._slider_rare_vol.valueChanged.connect(self._on_rare_vol_changed)
        rare_vol_row.addWidget(self._slider_rare_vol, stretch=1)

        self._lbl_rare_vol_val = QLabel("100%")
        self._lbl_rare_vol_val.setObjectName("PanelHint11")
        self._lbl_rare_vol_val.setMinimumWidth(36)
        self._lbl_rare_vol_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        rare_vol_row.addWidget(self._lbl_rare_vol_val)
        audio_sub_lay.addLayout(rare_vol_row)

        self._lbl_sound_file = QLabel("")
        self._lbl_sound_file.setObjectName("PanelHint11")
        self._lbl_sound_file.setWordWrap(True)
        self._lbl_sound_file.setStyleSheet("color: #A78BFA;")
        audio_sub_lay.addWidget(self._lbl_sound_file)

        self._sep_audio_inner = QFrame()
        self._sep_audio_inner.setFrameShape(QFrame.Shape.HLine)
        audio_sub_lay.addWidget(self._sep_audio_inner)

        # --- Group 2: Whisper Alert Sound ---
        whisper_snd_row = QHBoxLayout()
        whisper_snd_row.setSpacing(8)
        self._chk_whisper_sound = _WrappingCheckBox("")
        self._chk_whisper_sound.toggled.connect(self._on_whisper_sound_toggled)
        whisper_snd_row.addWidget(self._chk_whisper_sound, stretch=1)
        audio_sub_lay.addLayout(whisper_snd_row)

        whisper_btn_row = _FlowLayout(h_spacing=8, v_spacing=6)
        self._btn_whisper_audio_test = QPushButton("")
        self._btn_whisper_audio_test.setObjectName("SecondaryBtn")
        self._btn_whisper_audio_test.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_whisper_audio_test.clicked.connect(self.whisper_audio_test_requested.emit)
        whisper_btn_row.addWidget(self._btn_whisper_audio_test)

        self._btn_replace_whisper_sound = QPushButton("")
        self._btn_replace_whisper_sound.setObjectName("SecondaryBtn")
        self._btn_replace_whisper_sound.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_replace_whisper_sound.clicked.connect(self._on_replace_whisper_sound_clicked)
        whisper_btn_row.addWidget(self._btn_replace_whisper_sound)

        self._btn_reset_whisper_sound = QPushButton("")
        self._btn_reset_whisper_sound.setObjectName("SecondaryBtn")
        self._btn_reset_whisper_sound.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_reset_whisper_sound.clicked.connect(self._on_reset_whisper_sound_clicked)
        whisper_btn_row.addWidget(self._btn_reset_whisper_sound)
        audio_sub_lay.addLayout(whisper_btn_row)

        whisper_vol_row = QHBoxLayout()
        whisper_vol_row.setSpacing(8)
        self._lbl_whisper_vol = QLabel("")
        self._lbl_whisper_vol.setObjectName("PanelHint11")
        whisper_vol_row.addWidget(self._lbl_whisper_vol)

        self._slider_whisper_vol = _NoWheelSlider(Qt.Orientation.Horizontal)
        self._slider_whisper_vol.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._slider_whisper_vol.setRange(0, 100)
        self._slider_whisper_vol.setSingleStep(5)
        self._slider_whisper_vol.setPageStep(10)
        self._slider_whisper_vol.valueChanged.connect(self._on_whisper_vol_changed)
        whisper_vol_row.addWidget(self._slider_whisper_vol, stretch=1)

        self._lbl_whisper_vol_val = QLabel("100%")
        self._lbl_whisper_vol_val.setObjectName("PanelHint11")
        self._lbl_whisper_vol_val.setMinimumWidth(36)
        self._lbl_whisper_vol_val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        whisper_vol_row.addWidget(self._lbl_whisper_vol_val)
        audio_sub_lay.addLayout(whisper_vol_row)

        self._lbl_whisper_sound_file = QLabel("")
        self._lbl_whisper_sound_file.setObjectName("PanelHint11")
        self._lbl_whisper_sound_file.setWordWrap(True)
        self._lbl_whisper_sound_file.setStyleSheet("color: #A78BFA;")
        audio_sub_lay.addWidget(self._lbl_whisper_sound_file)

        self._audio_body.hide()
        adv_lay.addWidget(self._audio_body)

        # Sub Dropdown (Collapsed by Default): Mobile Push Notifications (Webhook)
        self._webhook_expanded = False
        self._btn_toggle_webhook = _WrappingSectionButton("")
        self._btn_toggle_webhook.setObjectName("SubCollapseSectionBtn")
        self._btn_toggle_webhook.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_toggle_webhook.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_webhook.clicked.connect(self._toggle_webhook_section)
        adv_lay.addWidget(self._btn_toggle_webhook)

        from src.webhook_notifier import create_webhook_settings_panel

        self._webhook_panel = create_webhook_settings_panel(self._settings, parent=self._advanced_body)
        self._webhook_panel.setObjectName("SubCollapseBodyCard")
        self._webhook_panel.settings_updated.connect(self._on_webhook_settings_updated)
        self._webhook_panel.hide()
        adv_lay.addWidget(self._webhook_panel)

        # Font size slider + spinbox row (10px ~ 24px, default 13px)
        font_row = QHBoxLayout()
        font_row.setSpacing(10)
        self._lbl_font_size = QLabel("")
        self._lbl_font_size.setStyleSheet("font-weight: normal;")
        font_row.addWidget(self._lbl_font_size)

        self._slider_font = _NoWheelSlider(Qt.Orientation.Horizontal)
        self._slider_font.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._slider_font.setRange(MIN_OVERLAY_FONT_PX, MAX_OVERLAY_FONT_PX)
        self._slider_font.setTickPosition(QSlider.TickPosition.TicksBelow)
        self._slider_font.setTickInterval(2)
        self._slider_font.valueChanged.connect(self._on_font_slider_changed)
        font_row.addWidget(self._slider_font, stretch=1)

        self._spin_font = _NoWheelSpinBox()
        self._spin_font.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._spin_font.setRange(MIN_OVERLAY_FONT_PX, MAX_OVERLAY_FONT_PX)
        self._spin_font.setSuffix(" px")
        self._spin_font.setFixedWidth(82)
        self._spin_font.valueChanged.connect(self._on_font_spin_changed)
        font_row.addWidget(self._spin_font)
        adv_lay.addLayout(font_row)

        # Color Theme Presets + Free 4-Slot Custom Color Picker
        theme_row = QHBoxLayout()
        theme_row.setSpacing(8)
        self._lbl_theme = QLabel("")
        self._lbl_theme.setStyleSheet("font-weight: normal;")
        theme_row.addWidget(self._lbl_theme)

        self._cmb_theme_preset = _NoWheelComboBox()
        self._cmb_theme_preset.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._cmb_theme_preset.setMinimumContentsLength(8)
        for pkey in THEME_PRESET_ORDER:
            self._cmb_theme_preset.addItem(self._make_preset_icon(THEME_PRESETS[pkey]), "", pkey)
        self._cmb_theme_preset.addItem("", "custom")
        self._cmb_theme_preset.currentIndexChanged.connect(self._on_theme_preset_changed)
        theme_row.addWidget(self._cmb_theme_preset, stretch=1)

        self._btn_reset_theme = QPushButton("")
        self._btn_reset_theme.setObjectName("SecondaryBtn")
        self._btn_reset_theme.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_reset_theme.clicked.connect(self._on_reset_theme_clicked)
        theme_row.addWidget(self._btn_reset_theme)
        adv_lay.addLayout(theme_row)

        color_btn_row = _FlowLayout(h_spacing=6, v_spacing=6)
        for ckey in THEME_COLOR_KEYS:
            btn = QPushButton("")
            btn.setObjectName("SecondaryBtn")
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _chk=False, k=ckey: self._on_pick_color_clicked(k))
            self._color_btns[ckey] = btn
            color_btn_row.addWidget(btn)
        adv_lay.addLayout(color_btn_row)

        self._lbl_theme_heal_hint = QLabel("")
        self._lbl_theme_heal_hint.setObjectName("PanelHint11")
        self._lbl_theme_heal_hint.setWordWrap(True)
        self._lbl_theme_heal_hint.hide()
        adv_lay.addWidget(self._lbl_theme_heal_hint)

        # Language row (all 15 official Warframe languages + Auto)
        lang_row = QHBoxLayout()
        lang_row.setSpacing(10)
        self._lbl_lang = QLabel("")
        self._lbl_lang.setStyleSheet("font-weight: normal;")
        lang_row.addWidget(self._lbl_lang)

        self._cmb_lang = _NoWheelComboBox()
        self._cmb_lang.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._cmb_lang.setMinimumContentsLength(10)
        self._cmb_lang.addItem("", "auto")
        for code in SUPPORTED_LANGS:
            self._cmb_lang.addItem(LANGUAGE_DISPLAY_NAMES.get(code, code), code)
        self._cmb_lang.currentIndexChanged.connect(self._on_lang_combo_changed)
        lang_row.addWidget(self._cmb_lang)
        lang_row.addStretch(1)
        adv_lay.addLayout(lang_row)

        self._lbl_ocr_model_status = QLabel("")
        self._lbl_ocr_model_status.setObjectName("PanelHint11")
        self._lbl_ocr_model_status.setWordWrap(True)
        self._lbl_ocr_model_status.setStyleSheet("color: #38BDF8;")
        self._lbl_ocr_model_status.hide()
        adv_lay.addWidget(self._lbl_ocr_model_status)

        # Factory Reset fallback button
        reset_all_row = QHBoxLayout()
        reset_all_row.setSpacing(8)
        self._btn_factory_reset = QPushButton("")
        self._btn_factory_reset.setObjectName("SecondaryBtn")
        self._btn_factory_reset.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_factory_reset.clicked.connect(self._on_factory_reset_clicked)
        reset_all_row.addWidget(self._btn_factory_reset)
        reset_all_row.addStretch(1)
        adv_lay.addLayout(reset_all_row)

        self._advanced_body.hide()
        content_lay.addWidget(self._advanced_body)

        # Subtle borderless environment status footer inside Settings tab
        self._env_bar = QFrame()
        self._env_bar.setObjectName("EnvBar")
        env_lay = QHBoxLayout(self._env_bar)
        env_lay.setContentsMargins(12, 6, 12, 6)
        env_lay.setSpacing(8)
        self._lbl_env_status = QLabel("")
        self._lbl_env_status.setObjectName("PanelHint11")
        self._lbl_env_status.setWordWrap(True)
        self._lbl_env_status.setStyleSheet("background: transparent; border: none;")
        env_lay.addWidget(self._lbl_env_status, stretch=1)
        content_lay.addWidget(self._env_bar)

        content_lay.addStretch(1)
        self._apply_interactive_cursors()

    def _apply_interactive_cursors(self) -> None:
        """Apply PointingHandCursor to clickable controls inside Control Panel (Qt resets disabled widgets to arrow)."""
        for container in (self._header_box, self._version_bar, self._scroll_content):
            for widget in container.findChildren(QPushButton):
                widget.setCursor(Qt.CursorShape.PointingHandCursor)
            for widget in container.findChildren(QCheckBox):
                widget.setCursor(Qt.CursorShape.PointingHandCursor)

    # ---- Public sync helpers ----

    def sync_from_settings(self, settings: UserSettings) -> None:
        self._settings = settings
        self._inp_hk_toggle.setText(settings.hotkey_toggle_monitor)
        self._inp_hk_wm.setText(settings.hotkey_fetch_wm)
        self._inp_hk_hide.setText(settings.hotkey_hide_overlay)
        self._inp_hk_open_panel.setText(settings.hotkey_open_panel)
        self._inp_hk_snip_price.setText(settings.hotkey_snip_price)
        self._set_hotkeys_dirty(False)

        font_px = clamp_overlay_font_size(settings.overlay_font_size)
        self._font_px = font_px
        self._slider_font.blockSignals(True)
        self._spin_font.blockSignals(True)
        self._slider_font.setValue(font_px)
        self._spin_font.setValue(font_px)
        self._slider_font.blockSignals(False)
        self._spin_font.blockSignals(False)

        self._cmb_lang.blockSignals(True)
        idx = self._cmb_lang.findData(settings.language_mode)
        self._cmb_lang.setCurrentIndex(idx if idx >= 0 else 0)
        self._cmb_lang.blockSignals(False)

        self._chk_start_monitor.blockSignals(True)
        self._chk_start_monitor.setChecked(settings.start_monitoring_on_launch)
        self._chk_start_monitor.blockSignals(False)

        self._chk_auto_hide_focus.blockSignals(True)
        self._chk_auto_hide_focus.setChecked(settings.auto_hide_on_focus_loss)
        self._chk_auto_hide_focus.blockSignals(False)

        self._chk_relic_auto_ee_log.blockSignals(True)
        self._chk_relic_auto_ee_log.setChecked(settings.ee_log_relic_auto_enabled)
        self._chk_relic_auto_ee_log.blockSignals(False)

        self._cmb_relic_delay.blockSignals(True)
        d_ms = normalize_ee_log_delay_ms(settings.ee_log_capture_delay_ms)
        d_idx = self._cmb_relic_delay.findData(d_ms)
        self._cmb_relic_delay.setCurrentIndex(d_idx if d_idx >= 0 else 1)
        self._cmb_relic_delay.setEnabled(bool(settings.ee_log_relic_auto_enabled))
        self._cmb_relic_delay.blockSignals(False)

        self._chk_whisper_popup.blockSignals(True)
        self._chk_whisper_popup.setChecked(bool(settings.whisper_popup_enabled))
        self._chk_whisper_popup.blockSignals(False)

        self._chk_squad_popup.blockSignals(True)
        self._chk_squad_popup.setChecked(bool(settings.squad_popup_enabled))
        self._chk_squad_popup.blockSignals(False)

        self._chk_arb_fav_popup.blockSignals(True)
        self._chk_arb_fav_popup.setChecked(bool(settings.arbitration_fav_popup_enabled))
        self._chk_arb_fav_popup.blockSignals(False)

        self._inp_wm_ign.blockSignals(True)
        self._inp_wm_ign.setText(str(settings.wm_ign or "").strip())
        self._inp_wm_ign.blockSignals(False)
        self._refresh_wm_ign_display()
        self._refresh_macos_perm_buttons()
        self._refresh_admin_warn_text()
        self._refresh_relic_auto_text()
        self._refresh_collapsible_headers()

        self._chk_audio_cue.blockSignals(True)
        self._chk_audio_cue.setChecked(settings.audio_cue_enabled)
        self._chk_audio_cue.blockSignals(False)

        rare_vol = max(0, min(100, int(getattr(settings, "rare_sound_volume", 100))))
        self._slider_rare_vol.blockSignals(True)
        self._slider_rare_vol.setValue(rare_vol)
        self._slider_rare_vol.blockSignals(False)
        self._lbl_rare_vol_val.setText(f"{rare_vol}%")

        self._chk_whisper_sound.blockSignals(True)
        self._chk_whisper_sound.setChecked(bool(getattr(settings, "whisper_sound_enabled", True)))
        self._chk_whisper_sound.blockSignals(False)

        whisper_vol = max(0, min(100, int(getattr(settings, "whisper_sound_volume", 100))))
        self._slider_whisper_vol.blockSignals(True)
        self._slider_whisper_vol.setValue(whisper_vol)
        self._slider_whisper_vol.blockSignals(False)
        self._lbl_whisper_vol_val.setText(f"{whisper_vol}%")

        self._theme_preset = settings.theme_preset
        self._theme_colors = resolve_theme_colors(settings.theme_preset, settings.theme_colors)
        self._cmb_theme_preset.blockSignals(True)
        t_idx = self._cmb_theme_preset.findData(self._theme_preset)
        self._cmb_theme_preset.setCurrentIndex(t_idx if t_idx >= 0 else 0)
        self._cmb_theme_preset.blockSignals(False)
        self._apply_stylesheet()
        self._refresh_color_buttons()

        self.set_custom_sound_display(settings.custom_rare_sound_path)
        self.set_custom_whisper_sound_display(getattr(settings, "custom_whisper_sound_path", ""))
        self.set_position_status(settings.overlay_pos_x_ratio, settings.overlay_pos_y_ratio)
        self.refresh_favorite_stats_count()
        ws_tab = self._get_loaded_tab("worldstate")
        if ws_tab is not None:
            ws_tab.set_font_size(self._font_px)
            ws_tab.apply_saved_preferences(
                mirror_url=settings.worldstate_mirror_url,
                fissure_filters=settings.worldstate_fissure_filters,
                collapsed_sections=settings.worldstate_collapsed_sections,
                alerts=settings.worldstate_alerts,
                subview_order=settings.worldstate_subview_order,
                invasions_section_order=settings.worldstate_invasions_section_order,
                nightwave_section_order=settings.worldstate_nightwave_section_order,
                bounty_syndicate_order=settings.worldstate_bounty_syndicate_order,
                fissure_favorite_nodes=settings.fissure_favorite_nodes,
                fissure_disliked_nodes=settings.fissure_disliked_nodes,
            )
            ws_tab.set_sp_incursion_types(
                settings.sp_incursion_mission_types,
                emit_change=False,
            )
            ws_tab.set_baro_owned_prefs(
                settings.baro_owned_items,
                settings.baro_hide_owned,
                emit_change=False,
            )
        arb_tab = self._get_loaded_tab("arbitration")
        if arb_tab is not None:
            arb_tab.set_font_size(self._font_px)
            arb_tab.set_favorite_nodes(settings.arbitration_favorite_nodes, emit_change=False)
            arb_tab.set_fav_popup_enabled(bool(settings.arbitration_fav_popup_enabled))
        orders_tab = self._get_loaded_tab("my_orders")
        if orders_tab is not None:
            orders_tab.set_font_size(self._font_px)
            orders_tab.set_ign(settings.wm_ign)
        for _tk in ("market_price", "wishlist", "relic", "resource_wiki"):
            _tw = self._get_loaded_tab(_tk)
            if _tw is not None and hasattr(_tw, "set_font_size"):
                _tw.set_font_size(self._font_px)
        if hasattr(self, "_manual_tab"):
            self._manual_tab.set_font_size(self._font_px)
            self._manual_tab.refresh_hotkeys(
                settings.hotkey_toggle_monitor,
                settings.hotkey_fetch_wm,
                settings.hotkey_hide_overlay,
                settings.hotkey_open_panel,
                settings.hotkey_snip_price,
            )
        self.apply_main_tab_order(settings.main_tab_order)

    def refresh_manual_hotkeys(
        self,
        toggle_hotkey: str,
        wm_hotkey: str,
        hide_hotkey: str,
        open_panel_hotkey: str,
        snip_price_hotkey: Optional[str] = None,
    ) -> None:
        if toggle_hotkey:
            self._settings.hotkey_toggle_monitor = toggle_hotkey
        if wm_hotkey:
            self._settings.hotkey_fetch_wm = wm_hotkey
        if hide_hotkey:
            self._settings.hotkey_hide_overlay = hide_hotkey
        if open_panel_hotkey:
            self._settings.hotkey_open_panel = open_panel_hotkey
        if snip_price_hotkey:
            self._settings.hotkey_snip_price = snip_price_hotkey
        self._refresh_admin_warn_text()
        self._refresh_relic_auto_text()
        self._refresh_collapsible_headers()
        self._update_drag_button_text()
        if hasattr(self, "_manual_tab"):
            self._manual_tab.refresh_hotkeys(
                toggle_hotkey,
                wm_hotkey,
                hide_hotkey,
                open_panel_hotkey,
                snip_price_hotkey,
            )

    def open_user_manual_dialog(self) -> None:
        if self.receivers(self.user_manual_requested) > 0:
            self.user_manual_requested.emit()
            return
        if self._manual_dialog is not None:
            try:
                if self._manual_dialog.isVisible():
                    self._manual_dialog.raise_()
                    self._manual_dialog.activateWindow()
                    return
            except RuntimeError:
                self._manual_dialog = None
        dlg = UserManualDialog(settings=self._settings, lang=self._ui_lang, parent=self)
        dlg.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        if hasattr(dlg, "set_theme_colors") and self._theme_colors:
            dlg.set_theme_colors(self._theme_colors)
        if hasattr(dlg, "set_font_size"):
            dlg.set_font_size(self._font_px)
        self._manual_dialog = dlg
        dlg.show()
        dlg.raise_()
        dlg.activateWindow()

    def show_manual_tab(self) -> None:
        if hasattr(self, "_main_tabs") and hasattr(self, "_manual_tab"):
            idx = self._main_tabs.indexOf(self._manual_tab)
            if idx >= 0:
                self._main_tabs.setCurrentIndex(idx)
                return
        self.open_user_manual_dialog()

    def _on_legacy_user_manual_clicked(self) -> None:
        self.open_user_manual_dialog()

    def refresh_favorite_stats_count(self, count: Optional[int] = None) -> None:
        n = len(self._settings.favorite_weapon_stats) if count is None else max(0, int(count))
        if n > 0:
            self._btn_favorite_stats.setText(I18N.t("panel.fav_stats_btn_count", self._ui_lang, count=n))
        else:
            self._btn_favorite_stats.setText(I18N.t("panel.fav_stats_btn", self._ui_lang))

    def set_custom_sound_display(self, path: str, error: str = "") -> None:
        self._settings.custom_rare_sound_path = str(path or "").strip()
        if error:
            self._lbl_sound_file.setStyleSheet("color: #FCA5A5;")
            self._lbl_sound_file.setText(I18N.t("panel.audio_invalid_wav", self._ui_lang, err=error))
            return
        self._lbl_sound_file.setStyleSheet("color: #A78BFA;")
        if self._settings.custom_rare_sound_path:
            name = Path(self._settings.custom_rare_sound_path).name
            self._lbl_sound_file.setText(I18N.t("panel.audio_current_custom", self._ui_lang, name=name))
        else:
            self._lbl_sound_file.setText(I18N.t("panel.audio_current_default", self._ui_lang))

    def set_custom_whisper_sound_display(self, path: str, error: str = "") -> None:
        self._settings.custom_whisper_sound_path = str(path or "").strip()
        if error:
            self._lbl_whisper_sound_file.setStyleSheet("color: #FCA5A5;")
            self._lbl_whisper_sound_file.setText(I18N.t("panel.audio_invalid_wav", self._ui_lang, err=error))
            return
        self._lbl_whisper_sound_file.setStyleSheet("color: #A78BFA;")
        if self._settings.custom_whisper_sound_path:
            name = Path(self._settings.custom_whisper_sound_path).name
            self._lbl_whisper_sound_file.setText(I18N.t("panel.audio_current_custom", self._ui_lang, name=name))
        else:
            self._lbl_whisper_sound_file.setText(I18N.t("panel.whisper_audio_current_default", self._ui_lang))

    def set_hotkeys_locked_ui(self, locked: bool) -> None:
        self._hotkeys_locked = bool(locked)
        self._btn_lock_hotkeys.blockSignals(True)
        self._btn_lock_hotkeys.setChecked(self._hotkeys_locked)
        self._btn_lock_hotkeys.blockSignals(False)
        key = "panel.unlock_hotkeys_btn" if self._hotkeys_locked else "panel.lock_hotkeys_btn"
        self._btn_lock_hotkeys.setText(I18N.t(key, self._ui_lang))

    def set_export_feedback(self, message: str, is_error: bool = False) -> None:
        color = "#FCD34D" if is_error else "#6EE7B7"
        self._lbl_export_status.setStyleSheet(f"color: {color};")
        self._lbl_export_status.setText(message)
        self._lbl_export_status.show()

    def set_wfsim_feedback(self, message: str, is_error: bool = False) -> None:
        if self._lbl_wfsim_status is None:
            return
        color = "#FCD34D" if is_error else "#6EE7B7"
        self._lbl_wfsim_status.setStyleSheet(f"color: {color};")
        self._lbl_wfsim_status.setText(message)
        self._lbl_wfsim_status.show()

    def set_monitoring_state(self, monitoring: bool) -> None:
        self._monitoring = monitoring
        if not monitoring:
            self._current_mode = MODE_PAUSED
        elif self._current_mode == MODE_PAUSED:
            self._current_mode = MODE_SINGLE_RIVEN
        self._update_header_status()

    def set_work_mode(self, mode: str) -> None:
        if mode in MODE_CYCLE_ORDER:
            self._current_mode = mode
            self._monitoring = mode != MODE_PAUSED
            self._cmb_mode.blockSignals(True)
            idx = self._cmb_mode.findData(mode)
            if idx >= 0:
                self._cmb_mode.setCurrentIndex(idx)
            self._cmb_mode.blockSignals(False)
            self._update_header_status()

    def set_current_weapon(self, weapon_display: str) -> None:
        if weapon_display and not self._inp_weapon.hasFocus():
            self._inp_weapon.setText(weapon_display)

    def set_ocr_model_status(self, message: str, is_error: bool = False) -> None:
        """Display live RapidOCR language pack download / reload status."""
        txt = (message or "").strip()
        if not txt:
            self._lbl_ocr_model_status.clear()
            self._lbl_ocr_model_status.hide()
            return
        color = "#FCA5A5" if is_error else "#38BDF8"
        self._lbl_ocr_model_status.setStyleSheet(f"color: {color};")
        self._lbl_ocr_model_status.setText(txt)
        self._lbl_ocr_model_status.show()

    def set_position_status(
        self,
        x_ratio: Optional[float],
        y_ratio: Optional[float],
    ) -> None:
        self._settings.overlay_pos_x_ratio = x_ratio
        self._settings.overlay_pos_y_ratio = y_ratio

    def set_drag_unlocked_ui(self, unlocked: bool) -> None:
        self._btn_drag_unlock.blockSignals(True)
        self._btn_drag_unlock.setChecked(bool(unlocked))
        self._btn_drag_unlock.blockSignals(False)
        self._update_drag_button_text()

    def show_hotkey_report(self, report: HotkeyApplyReport, show_dialog_on_issue: bool = True) -> None:
        lang = self._ui_lang
        if not report.ok:
            msg = "\n".join(report.errors)
            self._lbl_hk_feedback.setStyleSheet("color: #FCA5A5;")
            self._lbl_hk_feedback.setText(f"⚠ {msg}")
            self._lbl_hk_feedback.show()
            if show_dialog_on_issue:
                QMessageBox.warning(self, I18N.t("panel.hk_conflict_title", lang), msg)
            return

        self._settings.hotkey_toggle_monitor = report.toggle_hotkey
        self._settings.hotkey_fetch_wm = report.wm_hotkey
        self._settings.hotkey_hide_overlay = report.hide_hotkey
        self._settings.hotkey_open_panel = report.open_panel_hotkey
        self._settings.hotkey_snip_price = report.snip_price_hotkey

        self._inp_hk_toggle.setText(report.toggle_hotkey)
        self._inp_hk_wm.setText(report.wm_hotkey)
        self._inp_hk_hide.setText(report.hide_hotkey)
        self._inp_hk_open_panel.setText(report.open_panel_hotkey)
        self._inp_hk_snip_price.setText(report.snip_price_hotkey)
        self._set_hotkeys_dirty(False)
        self._refresh_admin_warn_text()
        self._refresh_relic_auto_text()
        self._refresh_collapsible_headers()
        self._update_drag_button_text()
        self._update_header_status()

        if report.conflicts:
            msg = "\n".join(report.conflicts)
            self._lbl_hk_feedback.setStyleSheet("color: #FCD34D;")
            self._lbl_hk_feedback.setText(f"⚠ {msg}")
            self._lbl_hk_feedback.show()
            if show_dialog_on_issue:
                QMessageBox.warning(self, I18N.t("panel.hk_conflict_title", lang), msg)
        else:
            self._lbl_hk_feedback.setStyleSheet("color: #6EE7B7;")
            self._lbl_hk_feedback.setText(
                I18N.t(
                    "panel.hk_saved_ok",
                    lang,
                    toggle=report.toggle_hotkey,
                    wm=report.wm_hotkey,
                    hide=report.hide_hotkey,
                )
            )
            self._lbl_hk_feedback.show()

    def set_wm_loading(self, weapon_display: str) -> None:
        self._wm_busy = True
        self._btn_fetch_wm.setEnabled(False)
        self._lbl_wm_status.setStyleSheet(
            """
            QLabel {
                background-color: #110B1D;
                border: 1px solid #0284C7;
                border-radius: 6px;
                padding: 7px 10px;
                color: #38BDF8;
            }
            """
        )
        self._lbl_wm_status.setText(I18N.t("wm_loading_title", self._ui_lang, weapon=weapon_display))
        self._lbl_wm_status.show()

    def set_wm_report(self, report: WMMarketReport, weapon_display: Optional[str] = None) -> None:
        self._wm_busy = False
        self._btn_fetch_wm.setEnabled(True)
        lang = self._ui_lang
        w_label = weapon_display or report.weapon_name
        pos_txt = (
            " · ".join(f"{I18N.stat_name(x.stat_name, lang)} {x.ratio_pct:.0f}%" for x in report.top_positives[:4])
            if report.top_positives
            else I18N.t("wm_no_data", lang)
        )
        neg_txt = (
            " · ".join(f"{I18N.stat_name(x.stat_name, lang)} {x.ratio_pct:.0f}%" for x in report.top_negatives[:2])
            if report.top_negatives
            else I18N.t("wm_no_data", lang)
        )
        price_parts = []
        if report.min_price is not None:
            price_parts.append(I18N.t("wm_price_min", lang, p=report.min_price))
        if report.median_price is not None:
            price_parts.append(I18N.t("wm_price_median", lang, p=report.median_price))
        if report.high_tier_median is not None:
            price_parts.append(I18N.t("wm_price_high", lang, p=report.high_tier_median))
        price_str = " · ".join(price_parts) if price_parts else I18N.t("wm_price_none", lang)
        synced = I18N.t("wm_synced_tag", lang) if report.saved_to_local else ""

        lines = [
            I18N.t(
                "wm_title",
                lang,
                match=report.match_label(lang),
                weapon=w_label,
                samples=report.sample_count,
                online=report.online_count,
                synced=synced,
            ),
            f"{I18N.t('wm_price_prefix', lang)}: {price_str}",
        ]
        if report.ignored_unknown_stats:
            skipped_str = "、".join(I18N.stat_name(s, lang) for s in report.ignored_unknown_stats)
            lines.append(I18N.t("wm_ignored_unknown_stats", lang, stats=skipped_str))
        if report.top_listings:
            lines.append(I18N.t("wm_listings_header", lang, n=len(report.top_listings)))
            for lst in report.top_listings[:5]:
                lines.append(f"  • {lst.format_line(lang)}")
        lines.append(f"{I18N.t('wm_hot_pos', lang)}: {pos_txt} | {I18N.t('wm_hot_neg', lang)}: {neg_txt}")
        if report.search_url:
            self._btn_open_wm_browser.setToolTip(report.search_url)
        self._lbl_wm_status.setStyleSheet(
            """
            QLabel {
                background-color: #0E1729;
                border: 1px solid #38BDF8;
                border-radius: 6px;
                padding: 7px 10px;
                color: #E0F2FE;
            }
            """
        )
        self._lbl_wm_status.setText("\n".join(lines))
        self._lbl_wm_status.show()

    def set_wm_error(self, message: str) -> None:
        self._wm_busy = False
        self._btn_fetch_wm.setEnabled(True)
        self._lbl_wm_status.setStyleSheet(
            """
            QLabel {
                background-color: #241812;
                border: 1px solid #F59E0B;
                border-radius: 6px;
                padding: 7px 10px;
                color: #FCD34D;
            }
            """
        )
        self._lbl_wm_status.setText(f"{I18N.t('wm_notice_prefix', self._ui_lang)}{message}")
        self._lbl_wm_status.show()

    def set_db_updating(self, updating: bool, status_text: Optional[str] = None, is_error: bool = False) -> None:
        self._db_busy = updating
        self._btn_update_db.setEnabled(not updating)
        if updating:
            self._db_progress.setRange(0, 0)
            self._db_progress.show()
            self._lbl_db_status.setStyleSheet("color: #38BDF8;")
            self._lbl_db_status.setText(status_text or I18N.t("panel.db_syncing", self._ui_lang))
            self._lbl_db_status.show()
        else:
            self._db_progress.setRange(0, 100)
            self._db_progress.setValue(100)
            self._db_progress.hide()
            if status_text:
                color = "#FCA5A5" if is_error else "#6EE7B7"
                self._lbl_db_status.setStyleSheet(f"color: {color};")
                self._lbl_db_status.setText(status_text)
                self._lbl_db_status.show()
            self.refresh_db_timestamp()

    def refresh_db_timestamp(self, data_dir: Optional[Path] = None) -> None:
        ts, count = read_local_db_metadata(data_dir)
        lang = self._ui_lang
        if ts:
            self._lbl_db_info.setText(I18N.t("panel.db_last_updated", lang, time=ts, count=count))
        else:
            self._lbl_db_info.setText(I18N.t("panel.db_never_updated", lang))

    def retranslate_ui(self, lang: str) -> None:
        if lang not in SUPPORTED_LANGS:
            lang = "en_US"
        self._ui_lang = lang
        titled_name = f"{I18N.t('panel.window_title', lang)} ({APP_BUILD_DATE})"
        hdr_name = f"{I18N.t('panel.header_title', lang)} ({APP_BUILD_DATE})"
        self.setWindowTitle(titled_name)
        self._header_title.setToolTip(hdr_name)
        self._refresh_header_title_text()
        self._update_header_status()
        self._refresh_latest_update_ui()
        self._refresh_main_tab_titles()
        for tab_w in self._iter_loaded_tabs():
            if hasattr(tab_w, "set_language"):
                tab_w.set_language(lang)
        if hasattr(self, "_manual_tab"):
            self._manual_tab.set_language(lang)

        self._refresh_collapsible_headers()
        self._lbl_hk_toggle.setText(I18N.t("panel.hk_toggle_label", lang))
        self._lbl_hk_wm.setText(I18N.t("panel.hk_wm_label", lang))
        self._lbl_hk_hide.setText(I18N.t("panel.hk_hide_label", lang))
        self._lbl_hk_open_panel.setText(I18N.t("panel.hk_open_panel_label", lang))
        self._lbl_hk_snip_price.setText(I18N.t("panel.hk_snip_price_label", lang))
        self._lbl_hk_export.setText(I18N.t("panel.hk_export_label", lang))
        self._lbl_hk_lock.setText(I18N.t("panel.hk_lock_label", lang))
        self._refresh_apply_hotkey_btn()
        self._btn_reset_hk.setText(I18N.t("panel.hk_reset_btn", lang))
        self._refresh_admin_warn_text()
        self._btn_relaunch_admin.setText(I18N.t("panel.admin_relaunch_btn", lang))
        adm_txt = I18N.t("panel.env_status_admin_ok" if self._is_admin else "panel.env_status_admin_no", lang)
        self._lbl_env_status.setText(f"{adm_txt}  ·  {I18N.t('panel.env_status_borderless', lang)}")
        self._btn_preview_overlay.setText(I18N.t("panel.preview_overlay_btn", lang))
        self._btn_preview_overlay.setToolTip(I18N.t("panel.preview_overlay_tip", lang))
        if hasattr(self, "_btn_header_manual"):
            self._btn_header_manual.setToolTip(I18N.t("panel.user_manual_btn", lang))
        self._btn_factory_reset.setText(I18N.t("panel.factory_reset_btn", lang))
        if hasattr(self, "_lbl_no_detect_hint") and self._lbl_no_detect_hint.isVisible():
            self._lbl_no_detect_hint.setText(I18N.t("panel.no_detect_hint", lang))

        self._grp_data.setTitle(I18N.t("panel.sec_data", lang))
        self._inp_weapon.setPlaceholderText(I18N.t("panel.wm_input_placeholder", lang))
        self._btn_weapon_dropdown.setToolTip(I18N.t("panel.wm_dropdown_tooltip", lang))
        self._rebuild_weapon_completer_strings()
        self._btn_fetch_wm.setText(I18N.t("panel.wm_fetch_btn", lang))
        self._btn_open_wm_browser.setText(I18N.t("panel.wm_open_browser_btn", lang))
        self._btn_listing_copy.setText(
            "上架复制" if lang in ("zh_CN", "zh_TW") else "List Copy"
        )
        self._btn_listing_copy.setToolTip(
            "打开最近识别紫卡的「手动上架复制助手」，逐项复制字段到 warframe.market"
            if lang in ("zh_CN", "zh_TW")
            else "Open Manual Listing Copy Assistant for the last recognized Riven"
        )
        self.refresh_favorite_stats_count()
        self._btn_build_optimizer.setText(I18N.t("panel.opt_open_btn", lang))
        self._btn_build_optimizer.setToolTip(I18N.t("panel.opt_open_tooltip", lang))
        self._btn_update_db.setText(I18N.t("panel.db_update_btn", lang))
        self.refresh_db_timestamp()

        self._grp_prefs.setTitle(I18N.t("panel.sec_prefs", lang))
        self._btn_calibrate_roi.setText(I18N.t("panel.calibrate_roi_btn", lang))
        self._update_drag_button_text()
        self._btn_reset_pos.setText(I18N.t("panel.reset_pos_btn", lang))
        self._lbl_font_size.setText(I18N.t("panel.font_size_label", lang))

        self._lbl_lang.setText(I18N.t("panel.lang_label", lang))
        self._cmb_lang.blockSignals(True)
        self._cmb_lang.setItemText(0, I18N.t("tray.lang_auto", lang))
        for i in range(1, self._cmb_lang.count()):
            code = self._cmb_lang.itemData(i)
            if isinstance(code, str):
                self._cmb_lang.setItemText(i, LANGUAGE_DISPLAY_NAMES.get(code, code))
        self._cmb_lang.blockSignals(False)

        self._chk_start_monitor.setText(I18N.t("panel.start_monitor_chk", lang))
        self._lbl_theme.setText(I18N.t("panel.theme_label", lang))
        self._btn_reset_theme.setText(I18N.t("panel.theme_reset_btn", lang))
        self._cmb_theme_preset.blockSignals(True)
        for i in range(self._cmb_theme_preset.count()):
            pkey = self._cmb_theme_preset.itemData(i)
            if isinstance(pkey, str):
                self._cmb_theme_preset.setItemText(i, I18N.t(f"panel.theme_preset_{pkey}", lang))
        self._cmb_theme_preset.blockSignals(False)
        self._refresh_color_buttons()
        self._btn_export_card.setText(I18N.t("panel.export_card_btn", lang))
        self._btn_user_manual.setText(I18N.t("panel.user_manual_btn", lang))
        self.set_hotkeys_locked_ui(self._hotkeys_locked)
        self._chk_auto_hide_focus.setText(I18N.t("panel.auto_hide_focus_chk", lang))
        self._refresh_relic_auto_text()
        self._chk_relic_auto_ee_log.setToolTip(I18N.t("panel.relic_auto_ee_log_tip", lang))
        self._lbl_relic_delay.setText(I18N.t("panel.relic_auto_delay_label", lang))
        self._cmb_relic_delay.blockSignals(True)
        for i in range(self._cmb_relic_delay.count()):
            ms = self._cmb_relic_delay.itemData(i)
            if isinstance(ms, int):
                self._cmb_relic_delay.setItemText(i, I18N.t(f"panel.relic_auto_delay_{ms}", lang))
        self._cmb_relic_delay.blockSignals(False)
        self._chk_whisper_popup.setText(I18N.t("panel.whisper_popup_chk", lang))
        self._chk_whisper_popup.setToolTip(I18N.t("panel.whisper_popup_tip", lang))
        self._btn_whisper_test.setText(I18N.t("panel.whisper_test_btn", lang))
        self._chk_squad_popup.setText(I18N.t("panel.squad_popup_chk", lang))
        self._chk_squad_popup.setToolTip(I18N.t("panel.squad_popup_tip", lang))
        self._chk_arb_fav_popup.setText(I18N.t("panel.arb_fav_popup_chk", lang))
        self._chk_arb_fav_popup.setToolTip(I18N.t("panel.arb_fav_popup_tip", lang))
        self._refresh_wm_ign_display()
        self._refresh_macos_perm_buttons(lang)
        self._lbl_wm_ign.setToolTip(I18N.t("panel.wm_ign_tip", lang))
        self._inp_wm_ign.setPlaceholderText(I18N.t("panel.wm_ign_placeholder", lang))
        self._inp_wm_ign.setToolTip(I18N.t("panel.wm_ign_tip", lang))
        self._chk_audio_cue.setText(I18N.t("panel.audio_cue_chk", lang))
        self._btn_audio_test.setText(I18N.t("panel.audio_test_btn", lang))
        self._btn_replace_sound.setText(I18N.t("panel.audio_replace_btn", lang))
        self._btn_reset_sound.setText(I18N.t("panel.audio_reset_btn", lang))
        self._lbl_rare_vol.setText(I18N.t("panel.audio_volume_lbl", lang))
        self.set_custom_sound_display(self._settings.custom_rare_sound_path)

        self._chk_whisper_sound.setText(I18N.t("panel.whisper_sound_chk", lang))
        self._btn_whisper_audio_test.setText(I18N.t("panel.audio_test_btn", lang))
        self._btn_replace_whisper_sound.setText(I18N.t("panel.audio_replace_btn", lang))
        self._btn_reset_whisper_sound.setText(I18N.t("panel.audio_reset_btn", lang))
        self._lbl_whisper_vol.setText(I18N.t("panel.audio_volume_lbl", lang))
        self.set_custom_whisper_sound_display(getattr(self._settings, "custom_whisper_sound_path", ""))
        if hasattr(self, "_webhook_panel"):
            self._webhook_panel.retranslate(lang)

        # Clear transient feedback banners when switching languages so stale old-language text never lingers
        if not self._db_busy:
            self._lbl_db_status.clear()
            self._lbl_db_status.hide()
        self._lbl_hk_feedback.clear()
        self._lbl_hk_feedback.hide()
        self._lbl_export_status.clear()
        self._lbl_export_status.hide()

    def _update_drag_button_text(self) -> None:
        unlocked = self._btn_drag_unlock.isChecked()
        key = "panel.drag_lock_btn" if unlocked else "panel.drag_unlock_btn"
        self._btn_drag_unlock.setText(I18N.t(key, self._ui_lang))
        if hasattr(self, "_lbl_drag_active_hint"):
            if unlocked:
                toggle_hk = self._settings.hotkey_toggle_monitor or "F8"
                self._lbl_drag_active_hint.setText(
                    I18N.t("panel.drag_active_hint", self._ui_lang, toggle=toggle_hk)
                )
                self._lbl_drag_active_hint.show()
            else:
                self._lbl_drag_active_hint.hide()

    def set_no_detect_hint(self, visible: bool) -> None:
        """Show or hide the gentle 20s zero-detection troubleshooting tip in Control Panel."""
        if not hasattr(self, "_lbl_no_detect_hint"):
            return
        if visible:
            self._lbl_no_detect_hint.setText(I18N.t("panel.no_detect_hint", self._ui_lang))
            self._lbl_no_detect_hint.show()
        else:
            self._lbl_no_detect_hint.hide()

    def set_latest_update_info(
        self,
        latest_date: Optional[str],
        release_url: str = DEFAULT_RELEASE_URL,
    ) -> None:
        """Update the displayed remote latest-update date in Control Panel."""
        self._latest_update_checked = True
        self._latest_update_date = (latest_date or "").strip() or None
        if release_url and release_url.startswith("http"):
            self._latest_release_url = release_url
        self._refresh_latest_update_ui()

    _DROPDOWN_ANIM_DURATION_MS: int = 190
    _DROPDOWN_START_OPACITY: float = 0.15

    def _iter_collapsible_bodies(self) -> list[QWidget]:
        out: list[QWidget] = []
        for attr in ("_hotkeys_body", "_advanced_body", "_audio_body", "_webhook_panel"):
            w = getattr(self, attr, None)
            if isinstance(w, QWidget):
                out.append(w)
        return out

    def _stop_dropdown_animation(self, target: Optional[QWidget] = None) -> None:
        """Stop in-flight collapsible section animation(s) and strip any opacity effect."""
        from src.ui_animations import stop_collapsible_animation

        targets = [target] if target is not None else self._iter_collapsible_bodies()
        for w in targets:
            stop_collapsible_animation(w, restore_max_height=True)
            self._dropdown_anims.pop(id(w), None)

    def _animate_dropdown_reveal(self, target: Optional[QWidget], *, expanded: bool = True) -> None:
        """Smoothly expand or collapse a settings section via unified height + opacity animation."""
        from src.ui_animations import QWIDGETSIZE_MAX, animate_collapsible, stop_collapsible_animation

        if target is None:
            return
        if not getattr(self, "_init_done", False):
            stop_collapsible_animation(target, restore_max_height=False)
            target.setVisible(expanded)
            target.setMaximumHeight(QWIDGETSIZE_MAX if expanded else 0)
            return

        group = animate_collapsible(
            target,
            expanded,
            duration_ms=self._DROPDOWN_ANIM_DURATION_MS,
            start_opacity=self._DROPDOWN_START_OPACITY,
        )
        key = id(target)
        if group is None:
            self._dropdown_anims.pop(key, None)
            return
        self._dropdown_anims[key] = (group, target, QPoint(0, 0))

        def _clear_entry() -> None:
            cur = self._dropdown_anims.get(key)
            if cur is not None and cur[0] is group:
                self._dropdown_anims.pop(key, None)

        group.finished.connect(_clear_entry)

    def _toggle_hotkeys_section(self) -> None:
        self._hotkeys_expanded = not self._hotkeys_expanded
        self._animate_dropdown_reveal(self._hotkeys_body, expanded=self._hotkeys_expanded)
        self._refresh_collapsible_headers()

    def _toggle_advanced_section(self) -> None:
        self._advanced_expanded = not self._advanced_expanded
        self._animate_dropdown_reveal(self._advanced_body, expanded=self._advanced_expanded)
        self._refresh_collapsible_headers()

    def _toggle_audio_section(self) -> None:
        self._audio_expanded = not self._audio_expanded
        self._animate_dropdown_reveal(self._audio_body, expanded=self._audio_expanded)
        self._refresh_collapsible_headers()

    def _toggle_webhook_section(self) -> None:
        self._webhook_expanded = not self._webhook_expanded
        self._animate_dropdown_reveal(self._webhook_panel, expanded=self._webhook_expanded)
        self._refresh_collapsible_headers()

    def _on_webhook_settings_updated(self, vals: dict) -> None:
        for k, v in vals.items():
            if hasattr(self._settings, k):
                setattr(self._settings, k, v)
        self.webhook_settings_changed.emit(dict(vals))

    def _on_my_orders_whisper_push_toggled(self, enabled: bool) -> None:
        self._settings.webhook_notify_whisper = bool(enabled)
        if hasattr(self, "_webhook_panel") and self._webhook_panel is not None:
            self._webhook_panel.load_from_settings(self._settings)
            vals = self._webhook_panel.current_values()
        else:
            vals = {
                "webhook_enabled": bool(self._settings.webhook_enabled),
                "webhook_provider": str(self._settings.webhook_provider or "none"),
                "webhook_url": str(self._settings.webhook_url or ""),
                "webhook_notify_worldstate": bool(self._settings.webhook_notify_worldstate),
                "webhook_notify_arbitration": bool(self._settings.webhook_notify_arbitration),
                "webhook_notify_wishlist": bool(self._settings.webhook_notify_wishlist),
                "webhook_notify_market": bool(self._settings.webhook_notify_market),
                "webhook_notify_whisper": bool(self._settings.webhook_notify_whisper),
            }
        self.webhook_settings_changed.emit(dict(vals))

    def _refresh_collapsible_headers(self) -> None:
        lang = self._ui_lang
        if hasattr(self, "_btn_toggle_hotkeys"):
            if self._hotkeys_expanded:
                self._btn_toggle_hotkeys.setText(I18N.t("panel.hk_summary_expanded", lang))
            else:
                toggle_hk = (self._settings.hotkey_toggle_monitor or "F8").strip() or "F8"
                wm_hk = (self._settings.hotkey_fetch_wm or "F9").strip() or "F9"
                snip_hk = (self._settings.hotkey_snip_price or DEFAULT_SNIP_PRICE_HOTKEY).strip() or DEFAULT_SNIP_PRICE_HOTKEY
                self._btn_toggle_hotkeys.setText(
                    I18N.t("panel.hk_summary_collapsed", lang, toggle=toggle_hk, wm=wm_hk, snip=snip_hk)
                )
        if hasattr(self, "_btn_toggle_advanced"):
            key = "panel.adv_summary_expanded" if self._advanced_expanded else "panel.adv_summary_collapsed"
            self._btn_toggle_advanced.setText(I18N.t(key, lang))
        if hasattr(self, "_btn_toggle_audio"):
            key = "panel.audio_sub_expanded" if self._audio_expanded else "panel.audio_sub_collapsed"
            self._btn_toggle_audio.setText(I18N.t(key, lang))
        if hasattr(self, "_btn_toggle_webhook"):
            is_zh = lang in ("zh_CN", "zh_TW")
            arrow = "▾" if self._webhook_expanded else "▸"
            self._btn_toggle_webhook.setText(
                f"{arrow} 📱 手机通知推送（Webhook）" if is_zh else f"{arrow} 📱 Mobile Push (Webhook)"
            )

    def _refresh_admin_warn_text(self) -> None:
        if not hasattr(self, "_lbl_admin_warn"):
            return
        toggle_hk = (self._settings.hotkey_toggle_monitor or "F8").strip() or "F8"
        self._lbl_admin_warn.setText(I18N.t("panel.admin_warn_text", self._ui_lang, toggle=toggle_hk))

    def _refresh_relic_auto_text(self) -> None:
        if not hasattr(self, "_chk_relic_auto_ee_log"):
            return
        wm_hk = (self._settings.hotkey_fetch_wm or "F9").strip() or "F9"
        self._chk_relic_auto_ee_log.setText(I18N.t("panel.relic_auto_ee_log_chk", self._ui_lang, wm=wm_hk))

    def _refresh_wm_ign_display(self) -> None:
        if not hasattr(self, "_lbl_wm_ign"):
            return
        lang = self._ui_lang
        self._lbl_wm_ign.setText("游戏 ID:" if lang in ("zh_CN", "zh_TW") else "WM IGN:")
        if hasattr(self, "_btn_goto_my_orders_ign"):
            self._btn_goto_my_orders_ign.setText("保存" if lang in ("zh_CN", "zh_TW") else "Save")

    def _refresh_latest_update_ui(self) -> None:
        if not hasattr(self, "_lbl_latest_update"):
            return
        lang = self._ui_lang
        self._btn_open_release.setText(I18N.t("panel.latest_update_download_btn", lang))
        if not self._latest_update_checked:
            self._lbl_latest_update.setStyleSheet("color: #C4B5FD; background: transparent; border: none;")
            self._lbl_latest_update.setText(I18N.t("panel.latest_update_checking", lang))
            self._btn_open_release.hide()
            self._version_bar.hide()
            return
        if not self._latest_update_date:
            self._lbl_latest_update.setStyleSheet("color: #94A3B8; background: transparent; border: none;")
            self._lbl_latest_update.setText(I18N.t("panel.latest_update_offline", lang))
            self._btn_open_release.hide()
            self._version_bar.hide()
            return
        if is_newer_build_date(self._latest_update_date, APP_BUILD_DATE):
            self._lbl_latest_update.setStyleSheet("color: #FFD166; font-weight: bold; background: transparent; border: none;")
            self._lbl_latest_update.setText(I18N.t("panel.latest_update_available", lang, date=self._latest_update_date))
            self._btn_open_release.show()
            self._version_bar.show()
        else:
            self._lbl_latest_update.setStyleSheet("color: #6EE7B7; background: transparent; border: none;")
            self._lbl_latest_update.setText(I18N.t("panel.latest_update_up_to_date", lang, date=self._latest_update_date))
            self._btn_open_release.hide()
            self._version_bar.hide()

    def _update_header_status(self) -> None:
        lang = self._ui_lang
        f9_key = self._settings.hotkey_fetch_wm or "F9"
        relic_auto = bool(getattr(self._settings, "ee_log_relic_auto_enabled", False))
        self._cmb_mode.blockSignals(True)
        for i, m in enumerate(MODE_CYCLE_ORDER):
            self._cmb_mode.setItemText(i, format_mode_badge(m, lang, f9_key=f9_key, relic_auto=relic_auto))
        idx = self._cmb_mode.findData(self._current_mode)
        if idx >= 0:
            self._cmb_mode.setCurrentIndex(idx)
        self._cmb_mode.blockSignals(False)

        mode_txt = format_mode_badge(self._current_mode, lang, f9_key=f9_key, relic_auto=relic_auto)
        if self._current_mode != MODE_PAUSED:
            self._header_status.setText(I18N.t("panel.status_on", lang, mode=mode_txt))
            self._header_status.setStyleSheet("color: #6EE7B7; background: transparent; border: none;")
            self._btn_quick_toggle.setText(I18N.t("panel.btn_pause_monitor", lang))
            if hasattr(self, "_header_status_dot"):
                self._header_status_dot.setText("●")
                self._header_status_dot.setStyleSheet(
                    f"color: #34D399; font-size: {self._fpx(12)}px; background: transparent; border: none;"
                )
                self._header_status_dot.setToolTip(mode_txt)
        else:
            self._header_status.setText(I18N.t("panel.status_off", lang, mode=mode_txt))
            self._header_status.setStyleSheet("color: #C4B5FD; background: transparent; border: none;")
            self._btn_quick_toggle.setText(I18N.t("panel.btn_start_monitor", lang))
            if hasattr(self, "_header_status_dot"):
                self._header_status_dot.setText("○")
                self._header_status_dot.setStyleSheet(
                    f"color: #94A3B8; font-size: {self._fpx(12)}px; background: transparent; border: none;"
                )
                self._header_status_dot.setToolTip(mode_txt)

    def _apply_initial_geometry(self, saved_geom: Optional[list[int]]) -> None:
        """Restore saved `(x, y, w, h)` safely on an available screen, or default to 600x800."""
        w = DEFAULT_PANEL_WIDTH
        h = DEFAULT_PANEL_HEIGHT
        target_pos: Optional[tuple[int, int]] = None

        if isinstance(saved_geom, (list, tuple)) and len(saved_geom) == 4:
            sx, sy, sw, sh = (int(v) for v in saved_geom)
            w = max(MIN_PANEL_WIDTH, sw)
            h = max(MIN_PANEL_HEIGHT, sh)
            screens = QGuiApplication.screens()
            if screens:
                # Ensure window top-left sits inside at least one connected screen's available area
                matched_geo = None
                for sc in screens:
                    ag = sc.availableGeometry()
                    if ag.contains(sx + 40, sy + 20):
                        matched_geo = ag
                        break
                if matched_geo is None:
                    matched_geo = screens[0].availableGeometry()
                w = min(w, max(MIN_PANEL_WIDTH, matched_geo.width()))
                h = min(h, max(MIN_PANEL_HEIGHT, matched_geo.height()))
                cx = max(matched_geo.left(), min(sx, matched_geo.right() - w + 1))
                cy = max(matched_geo.top(), min(sy, matched_geo.bottom() - h + 1))
                target_pos = (cx, cy)
            else:
                target_pos = (sx, sy)

        self.resize(w, h)
        if target_pos is not None:
            self.move(target_pos[0], target_pos[1])
            self._last_saved_geometry = (target_pos[0], target_pos[1], w, h)

    def _emit_current_geometry(self) -> None:
        if not self._geometry_tracking_ready:
            return
        g = (int(self.x()), int(self.y()), max(MIN_PANEL_WIDTH, int(self.width())), max(MIN_PANEL_HEIGHT, int(self.height())))
        if g == self._last_saved_geometry:
            return
        self._last_saved_geometry = g
        self._settings.panel_geometry = list(g)
        self.panel_geometry_changed.emit(g[0], g[1], g[2], g[3])

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802
        super().showEvent(event)
        self._geometry_tracking_ready = True
        self._refresh_macos_perm_buttons()

    def _refresh_macos_perm_buttons(self, lang: Optional[str] = None) -> None:
        if not hasattr(self, "_macos_perms_strip"):
            return
        cur_lang = lang or self._ui_lang
        self._lbl_macos_perms_title.setText(I18N.t("panel.macos_perms_title", cur_lang))
        self._lbl_macos_perms_hint.setText(I18N.t("panel.macos_perm_hint", cur_lang))
        if not is_macos():
            return
        screen_ok = has_screen_recording_permission()
        access_ok = has_accessibility_permission()
        input_ok = has_input_monitoring_permission()
        self._btn_macos_perm_screen.setText(
            f"{'✓' if screen_ok else '⚠'} {I18N.t('panel.macos_perm_screen', cur_lang)}"
        )
        self._btn_macos_perm_accessibility.setText(
            f"{'✓' if access_ok else '⚠'} {I18N.t('panel.macos_perm_accessibility', cur_lang)}"
        )
        self._btn_macos_perm_input.setText(
            f"{'✓' if input_ok else '⚠'} {I18N.t('panel.macos_perm_input', cur_lang)}"
        )

    def _on_macos_perm_shortcut_clicked(self, pane: str) -> None:
        if not is_macos():
            return
        if pane == "screen_recording" and not has_screen_recording_permission():
            request_screen_recording_permission()
        elif pane == "input_monitoring" and not has_input_monitoring_permission():
            request_input_monitoring_permission()
        open_privacy_pane(pane)
        self._refresh_macos_perm_buttons()

    def moveEvent(self, event: QMoveEvent) -> None:  # noqa: N802
        super().moveEvent(event)
        if self._geometry_tracking_ready and self.isVisible():
            self._geo_save_timer.start()

    def _refresh_main_tab_titles(self) -> None:
        if not hasattr(self, "_main_tabs") or not hasattr(self, "_main_tab_widgets"):
            return
        lang = self._ui_lang
        tab_mode = str(getattr(self, "_main_tab_mode", "") or "")
        if tab_mode not in ("full", "short", "icon"):
            tab_mode = "icon" if bool(getattr(self, "_compact_main_tabs", False)) else "full"
        compact = tab_mode == "icon"
        short_mode = tab_mode == "short"
        drag_tip = (
            "按住鼠标左键拖动可调整标签位置"
            if lang in ("zh_CN", "zh_TW")
            else "Hold and drag to reorder tabs"
        )
        short_labels_zh = {
            "settings": "设置",
            "worldstate": "世界",
            "arbitration": "仲裁",
            "my_orders": "挂单",
            "market_price": "查价",
            "resource_wiki": "图鉴",
            "wishlist": "愿望",
            "relic": "遗物",
        }
        short_labels_en = {
            "settings": "Set",
            "worldstate": "World",
            "arbitration": "Arbi",
            "my_orders": "Orders",
            "market_price": "Market",
            "resource_wiki": "Codex",
            "wishlist": "Wish",
            "relic": "Relic",
        }
        icon_fallbacks = {
            "settings": "⚙",
            "worldstate": "⏳",
            "arbitration": "⚖",
            "my_orders": "📦",
            "market_price": "🔍",
            "resource_wiki": "📖",
            "wishlist": "♡",
            "relic": "◈",
        }
        static_tab_icons = {
            "settings": "nav_settings",
            "worldstate": "nav_worldstate",
            "arbitration": "hexisSigil",
            "my_orders": "bundle",
            "market_price": "spectate",
            "resource_wiki": "warsalvag",
            "wishlist": "nav_wishlist",
            "relic": "nav_relic",
        }
        try:
            from src.icon_manager import IconManager
            icon_mgr = IconManager.instance()
        except Exception:
            icon_mgr = None
        theme_colors = getattr(self, "_theme_colors", None) or {}
        theme_preset = str(getattr(self, "_theme_preset", "") or "")
        bg_col = QColor(str(theme_colors.get("bg") or "#101614"))
        bg_lum = (0.299 * bg_col.red() + 0.587 * bg_col.green() + 0.114 * bg_col.blue()) if bg_col.isValid() else 20.0
        tab_text_col = str(theme_colors.get("text") or "#E6EDF3")
        tab_accent_col = str(theme_colors.get("accent") or tab_text_col)
        # All 8 top-level tabs share one unified tint pipeline: monochrome unselected -> theme accent (or crisp white on red for paper_brutal) when selected
        is_brutal = is_paper_brutal_theme(theme_colors, theme_preset)
        unselected_col = "#181818" if is_brutal else ("#FFFFFF" if bg_lum < 140.0 else tab_text_col)
        active_col = "#FFFFFF" if is_brutal else tab_accent_col
        cur_idx = self._main_tabs.currentIndex()
        # Unified crisp icon size across all 8 top-level monochrome tabs
        icon_px = max(16, min(22, self._fpx(17) if hasattr(self, "_fpx") else 17))
        self._main_tabs.setIconSize(QSize(icon_px, icon_px))
        if self._main_tabs.property("compactTabs") != compact or self._main_tabs.property("shortTabs") != short_mode:
            self._main_tabs.setProperty("compactTabs", compact)
            self._main_tabs.setProperty("shortTabs", short_mode)
            self._main_tabs.style().unpolish(self._main_tabs)
            self._main_tabs.style().polish(self._main_tabs)

        for tab_key, tab_widget in self._main_tab_widgets.items():
            idx = self._main_tabs.indexOf(tab_widget)
            if idx < 0:
                continue
            full_title = I18N.t(self._main_tab_i18n_keys[tab_key], lang)
            icon_key = static_tab_icons.get(tab_key)
            has_qicon = False
            if not short_mode and icon_key and icon_mgr is not None and icon_mgr.get_static_icon_path(icon_key) is not None:
                is_active = idx == cur_idx
                tint_col = active_col if is_active else unselected_col
                qicon = icon_mgr.get_tinted_qicon(
                    icon_key,
                    size=icon_px,
                    color_hex=tint_col,
                    theme_key=theme_preset,
                    active=is_active,
                )
                if not qicon.isNull():
                    self._main_tabs.setTabIcon(idx, qicon)
                    has_qicon = True
            if not has_qicon:
                self._main_tabs.setTabIcon(idx, QIcon())

            parts = full_title.strip().split(" ", 1)
            stripped_title = parts[1].strip() if (len(parts) == 2 and len(parts[0]) <= 3) else full_title
            if compact:
                if has_qicon:
                    self._main_tabs.setTabText(idx, "")
                else:
                    icon_only = parts[0] if (parts and len(parts[0]) <= 3) else icon_fallbacks.get(tab_key, full_title[:2])
                    self._main_tabs.setTabText(idx, icon_only)
                self._main_tabs.setTabToolTip(idx, f"{stripped_title} · {drag_tip}")
            elif short_mode:
                smap = short_labels_zh if lang in ("zh_CN", "zh_TW") else short_labels_en
                self._main_tabs.setTabText(idx, smap.get(tab_key, stripped_title[:2]))
                self._main_tabs.setTabToolTip(idx, f"{stripped_title} · {drag_tip}")
            else:
                self._main_tabs.setTabText(idx, stripped_title)
                self._main_tabs.setTabToolTip(idx, drag_tip)

    def _refresh_header_title_text(self) -> None:
        if not hasattr(self, "_header_title"):
            return
        lang = self._ui_lang
        base = I18N.t("panel.header_title", lang)
        full = f"{base} ({APP_BUILD_DATE})"
        self._header_title.setToolTip(full)
        self._header_title.setText(base if (self.width() > 0 and self.width() < 600) else full)

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802
        super().resizeEvent(event)
        w = self.width()
        if w > 0:
            self._refresh_header_title_text()
            if w < 440:
                want_mode = "icon"
            elif w < 760:
                want_mode = "short"
            else:
                want_mode = "full"
            if want_mode != getattr(self, "_main_tab_mode", ""):
                self._main_tab_mode = want_mode
                self._compact_main_tabs = want_mode == "icon"
                self._refresh_main_tab_titles()
        if self._geometry_tracking_ready and self.isVisible():
            self._geo_save_timer.start()

    def main_tab_order(self) -> list[str]:
        """Return the current visual order of top-level tabs as canonical keys."""
        if not hasattr(self, "_main_tabs") or not hasattr(self, "_main_tab_widgets"):
            return list(DEFAULT_MAIN_TAB_ORDER)
        widget_to_key = {w: k for k, w in self._main_tab_widgets.items()}
        order: list[str] = []
        for idx in range(self._main_tabs.count()):
            k = widget_to_key.get(self._main_tabs.widget(idx))
            if k:
                order.append(k)
        return normalize_tab_order(order, DEFAULT_MAIN_TAB_ORDER)

    def apply_main_tab_order(self, order: list[str]) -> None:
        """Apply a persisted top-level tab order without emitting duplicate change signals."""
        if not hasattr(self, "_main_tabs") or not hasattr(self, "_main_tab_widgets"):
            return
        target_order = normalize_tab_order(order, DEFAULT_MAIN_TAB_ORDER)
        if target_order == self.main_tab_order():
            return
        cur_widget = self._main_tabs.currentWidget()
        self._reordering_main_tabs = True
        try:
            tab_bar = self._main_tabs.tabBar()
            visible_order = [k for k in target_order if k in self._main_tab_widgets]
            for target_idx, key in enumerate(visible_order):
                w = self._main_tab_widgets.get(key)
                if w is None:
                    continue
                cur_idx = self._main_tabs.indexOf(w)
                if cur_idx >= 0 and cur_idx != target_idx:
                    tab_bar.moveTab(cur_idx, target_idx)
            if cur_widget is not None:
                self._main_tabs.setCurrentWidget(cur_widget)
        finally:
            self._reordering_main_tabs = False
        self._refresh_main_tab_titles()

    def _on_main_tab_moved(self, _from_idx: int, _to_idx: int) -> None:
        if self._reordering_main_tabs:
            return
        order = self.main_tab_order()
        self._settings.main_tab_order = list(order)
        self._refresh_main_tab_titles()
        self.main_tab_order_changed.emit(list(order))

    def _on_worldstate_subview_order_changed(self, order: list) -> None:
        self._settings.worldstate_subview_order = list(order)
        self.worldstate_subview_order_changed.emit(list(order))

    def _on_worldstate_invasions_section_order_changed(self, order: list) -> None:
        self._settings.worldstate_invasions_section_order = list(order)
        self.worldstate_invasions_section_order_changed.emit(list(order))

    def _on_worldstate_nightwave_section_order_changed(self, order: list) -> None:
        self._settings.worldstate_nightwave_section_order = list(order)
        self.worldstate_nightwave_section_order_changed.emit(list(order))

    def _on_worldstate_bounty_syndicate_order_changed(self, order: list) -> None:
        self._settings.worldstate_bounty_syndicate_order = list(order)
        self.worldstate_bounty_syndicate_order_changed.emit(list(order))

    def _on_worldstate_fissure_node_prefs_changed(self, favorites: list, disliked: list) -> None:
        self._settings.fissure_favorite_nodes = list(favorites)
        self._settings.fissure_disliked_nodes = list(disliked)
        self.worldstate_fissure_node_prefs_changed.emit(list(favorites), list(disliked))

    def _on_worldstate_sp_incursion_types_changed(self, allowed_types: object) -> None:
        if allowed_types is None:
            self._settings.sp_incursion_mission_types = None
            self.worldstate_sp_incursion_types_changed.emit(None)
        else:
            cleaned = [str(x).strip() for x in (allowed_types or []) if str(x).strip()]
            self._settings.sp_incursion_mission_types = cleaned
            self.worldstate_sp_incursion_types_changed.emit(list(cleaned))

    def _on_worldstate_baro_owned_prefs_changed(self, owned_items: list, hide_owned: bool) -> None:
        cleaned = [str(x).strip() for x in (owned_items or []) if str(x).strip()]
        self._settings.baro_owned_items = cleaned
        self._settings.baro_hide_owned = bool(hide_owned)
        self.worldstate_baro_owned_prefs_changed.emit(list(cleaned), bool(hide_owned))

    # ------------------------------------------------------------------
    # Lazy Top-Level Tab Management
    # ------------------------------------------------------------------
    def is_tab_loaded(self, tab_key: str) -> bool:
        if tab_key == "settings":
            return True
        return tab_key in getattr(self, "_tab_instances", {})

    def _get_loaded_tab(self, tab_key: str) -> Optional[QWidget]:
        if tab_key == "settings":
            return getattr(self, "_scroll_area", None)
        return getattr(self, "_tab_instances", {}).get(tab_key)

    def _iter_loaded_tabs(self) -> list[QWidget]:
        return list(getattr(self, "_tab_instances", {}).values())

    def _tab_key_for_widget(self, widget: Optional[QWidget]) -> Optional[str]:
        if widget is None or not hasattr(self, "_main_tab_widgets"):
            return None
        for k, w in self._main_tab_widgets.items():
            if w is widget:
                return k
        return None

    def _needs_background_alert_warmup(self) -> bool:
        ws_alerts = self._settings.worldstate_alerts or {}
        need_ws = any(bool(v) for v in ws_alerts.values()) and not self.is_tab_loaded("worldstate")
        need_arb = (
            bool(self._settings.arbitration_fav_popup_enabled)
            and bool(self._settings.arbitration_favorite_nodes)
            and not self.is_tab_loaded("arbitration")
        )
        return need_ws or need_arb

    def _warmup_background_alert_tabs(self) -> None:
        ws_alerts = self._settings.worldstate_alerts or {}
        if any(bool(v) for v in ws_alerts.values()) and not self.is_tab_loaded("worldstate"):
            self._ensure_tab_loaded("worldstate")
        if (
            bool(self._settings.arbitration_fav_popup_enabled)
            and bool(self._settings.arbitration_favorite_nodes)
            and not self.is_tab_loaded("arbitration")
        ):
            self._ensure_tab_loaded("arbitration")

    def _on_worldstate_snapshot_updated(self, snapshot: object) -> None:
        self._latest_worldstate_snapshot = snapshot
        for tk in ("wishlist", "relic", "resource_wiki"):
            tab = self._get_loaded_tab(tk)
            if tab is not None and hasattr(tab, "set_worldstate_snapshot"):
                tab.set_worldstate_snapshot(snapshot)

    def _on_relic_catalog_updated(self) -> None:
        wl = self._get_loaded_tab("wishlist")
        if wl is not None and hasattr(wl, "refresh_view"):
            wl.refresh_view()

    def _ensure_tab_loaded(self, tab_key: str) -> Optional[QWidget]:
        if tab_key == "settings":
            return getattr(self, "_scroll_area", None)
        existing = self._tab_instances.get(tab_key)
        if existing is not None:
            return existing

        real_w: Optional[QWidget] = None
        if tab_key == "worldstate":
            from src.worldstate_tab import WorldstateTabWidget

            ws = WorldstateTabWidget(
                initial_lang=self._ui_lang,
                theme_colors=self._theme_colors,
                mirror_url=self._settings.worldstate_mirror_url,
                initial_fissure_filters=self._settings.worldstate_fissure_filters,
                initial_collapsed_sections=self._settings.worldstate_collapsed_sections,
                initial_alerts=self._settings.worldstate_alerts,
                initial_subview_order=self._settings.worldstate_subview_order,
                initial_invasions_section_order=self._settings.worldstate_invasions_section_order,
                initial_nightwave_section_order=self._settings.worldstate_nightwave_section_order,
                initial_bounty_syndicate_order=self._settings.worldstate_bounty_syndicate_order,
                initial_fissure_favorite_nodes=self._settings.fissure_favorite_nodes,
                initial_fissure_disliked_nodes=self._settings.fissure_disliked_nodes,
                initial_sp_incursion_types=self._settings.sp_incursion_mission_types,
                initial_baro_owned_items=self._settings.baro_owned_items,
                initial_baro_hide_owned=self._settings.baro_hide_owned,
                font_px=self._font_px,
                parent=self,
            )
            ws.open_url_requested.connect(self.open_release_page_requested.emit)
            ws.preferences_changed.connect(self._on_worldstate_prefs_changed)
            ws.state_changed.connect(self._on_worldstate_state_changed)
            ws.subview_order_changed.connect(self._on_worldstate_subview_order_changed)
            ws.invasions_section_order_changed.connect(self._on_worldstate_invasions_section_order_changed)
            ws.nightwave_section_order_changed.connect(self._on_worldstate_nightwave_section_order_changed)
            ws.bounty_syndicate_order_changed.connect(self._on_worldstate_bounty_syndicate_order_changed)
            ws.fissure_node_prefs_changed.connect(self._on_worldstate_fissure_node_prefs_changed)
            ws.sp_incursion_types_changed.connect(self._on_worldstate_sp_incursion_types_changed)
            ws.baro_owned_prefs_changed.connect(self._on_worldstate_baro_owned_prefs_changed)
            ws.tray_alert_requested.connect(self.worldstate_tray_alert_requested.emit)
            if hasattr(ws, "snapshot_updated"):
                ws.snapshot_updated.connect(self._on_worldstate_snapshot_updated)
            real_w = ws
        elif tab_key == "arbitration":
            from src.arbitration_tab import ArbitrationTabWidget

            arb = ArbitrationTabWidget(
                initial_lang=self._ui_lang,
                theme_colors=self._theme_colors,
                font_px=self._font_px,
                initial_favorite_nodes=self._settings.arbitration_favorite_nodes,
                fav_popup_enabled=self._settings.arbitration_fav_popup_enabled,
                parent=self,
            )
            arb.favorite_nodes_changed.connect(self._on_arbitration_favorite_nodes_changed)
            arb.favorite_arbitration_alert.connect(self.arbitration_fav_alert_triggered.emit)
            real_w = arb
        elif tab_key == "my_orders":
            from src.my_orders_tab import MyOrdersTabWidget

            orders = MyOrdersTabWidget(
                initial_lang=self._ui_lang,
                theme_colors=self._theme_colors,
                initial_ign=self._settings.wm_ign,
                font_px=self._font_px,
                parent=self,
            )
            orders.open_url_requested.connect(self.open_release_page_requested.emit)
            orders.wm_ign_changed.connect(self._on_my_orders_ign_changed)
            orders.jump_to_settings_requested.connect(self._focus_wm_ign_in_settings)
            orders.sync_webhook_state(self._settings)
            orders.whisper_push_toggled.connect(self._on_my_orders_whisper_push_toggled)
            self.webhook_settings_changed.connect(orders.sync_webhook_state)
            real_w = orders
        elif tab_key == "market_price":
            from src.market_price_tab import MarketPriceTabWidget

            mp = MarketPriceTabWidget(
                initial_lang=self._ui_lang,
                theme_colors=self._theme_colors,
                font_px=self._font_px,
                parent=self,
            )
            mp.open_url_requested.connect(self.open_release_page_requested.emit)
            mp.target_price_alert_triggered.connect(self.market_target_alert_triggered.emit)
            real_w = mp
        elif tab_key == "wishlist":
            from src.wishlist_tab import WishlistTabWidget

            wl = WishlistTabWidget(
                initial_lang=self._ui_lang,
                theme_colors=self._theme_colors,
                font_px=self._font_px,
                parent=self,
            )
            wl.open_url_requested.connect(self.open_release_page_requested.emit)
            wl.open_market_item_requested.connect(self._jump_to_market_item)
            if hasattr(wl, "open_relic_requested"):
                wl.open_relic_requested.connect(self._jump_to_relic)
            if self._latest_worldstate_snapshot is not None and hasattr(wl, "set_worldstate_snapshot"):
                wl.set_worldstate_snapshot(self._latest_worldstate_snapshot)
            real_w = wl
        elif tab_key == "relic":
            from src.relic_tab import RelicTabWidget

            rel = RelicTabWidget(
                initial_lang=self._ui_lang,
                theme_colors=self._theme_colors,
                font_px=self._font_px,
                parent=self,
            )
            rel.open_market_item_requested.connect(self._jump_to_market_item)
            rel.catalog_updated.connect(self._on_relic_catalog_updated)
            if self._latest_worldstate_snapshot is not None and hasattr(rel, "set_worldstate_snapshot"):
                rel.set_worldstate_snapshot(self._latest_worldstate_snapshot)
            real_w = rel
        elif tab_key == "resource_wiki":
            from src.resource_wiki_tab import ResourceWikiTabWidget

            rw = ResourceWikiTabWidget(
                initial_lang=self._ui_lang,
                theme_colors=self._theme_colors,
                font_px=self._font_px,
                parent=self,
            )
            rw.open_url_requested.connect(self.open_release_page_requested.emit)
            rw.open_market_item_requested.connect(self._jump_to_market_item)
            if hasattr(rw, "open_build_requested"):
                rw.open_build_requested.connect(self.open_weapon_build_requested.emit)
            if hasattr(rw, "open_warframe_build_requested"):
                rw.open_warframe_build_requested.connect(self.open_warframe_build_requested.emit)
            if hasattr(rw, "open_companion_build_requested"):
                rw.open_companion_build_requested.connect(self.open_companion_build_requested.emit)
            if self._latest_worldstate_snapshot is not None and hasattr(rw, "set_worldstate_snapshot"):
                rw.set_worldstate_snapshot(self._latest_worldstate_snapshot)
            real_w = rw
        else:
            return None

        self._tab_instances[tab_key] = real_w
        if hasattr(real_w, "apply_saved_habits"):
            try:
                real_w.apply_saved_habits(self._settings)
            except Exception:
                pass
        old_w = self._main_tab_widgets.get(tab_key)
        self._main_tab_widgets[tab_key] = real_w

        if hasattr(self, "_main_tabs") and old_w is not None and old_w is not real_w:
            idx = self._main_tabs.indexOf(old_w)
            if idx >= 0:
                was_current = self._main_tabs.currentIndex() == idx
                tab_text = self._main_tabs.tabText(idx)
                tab_icon = self._main_tabs.tabIcon(idx)
                tab_tip = self._main_tabs.tabToolTip(idx)
                self._reordering_main_tabs = True
                prev_block = self._main_tabs.blockSignals(True)
                try:
                    self._main_tabs.removeTab(idx)
                    old_w.hide()
                    old_w.deleteLater()
                    self._main_tabs.insertTab(idx, real_w, tab_text)
                    if not tab_icon.isNull():
                        self._main_tabs.setTabIcon(idx, tab_icon)
                    if tab_tip:
                        self._main_tabs.setTabToolTip(idx, tab_tip)
                    if was_current:
                        self._main_tabs.setCurrentIndex(idx)
                finally:
                    self._main_tabs.blockSignals(prev_block)
                    self._reordering_main_tabs = False
                self._refresh_main_tab_titles()
        return real_w

    @property
    def _worldstate_tab(self):
        return self._ensure_tab_loaded("worldstate")

    @property
    def _arbitration_tab(self):
        return self._ensure_tab_loaded("arbitration")

    @property
    def _my_orders_tab(self):
        return self._ensure_tab_loaded("my_orders")

    @property
    def _market_price_tab(self):
        return self._ensure_tab_loaded("market_price")

    @property
    def _wishlist_tab(self):
        return self._ensure_tab_loaded("wishlist")

    @property
    def _relic_tab(self):
        return self._ensure_tab_loaded("relic")

    @property
    def _resource_wiki_tab(self):
        return self._ensure_tab_loaded("resource_wiki")

    def select_main_tab(self, tab_key: str) -> bool:
        """Switch the main QTabWidget to `tab_key` (loading lazy tabs if needed)."""
        if not hasattr(self, "_main_tabs") or not hasattr(self, "_main_tab_widgets"):
            return False
        key = str(tab_key or "").strip()
        if key not in self._main_tab_widgets:
            return False
        if key != "settings":
            self._ensure_tab_loaded(key)
        w = self._main_tab_widgets.get(key)
        if w is None:
            return False
        idx = self._main_tabs.indexOf(w)
        if idx < 0:
            return False
        self._main_tabs.setCurrentIndex(idx)
        return True

    def _on_wishlist_baro_owned_sync(self, baro_key: str, owned: bool) -> None:
        key = str(baro_key or "").strip()
        if not key:
            return
        cur = {str(x).strip() for x in (self._settings.baro_owned_items or []) if str(x).strip()}
        if owned:
            cur.add(key)
        else:
            cur.discard(key)
        updated = sorted(cur)
        self._settings.baro_owned_items = updated
        ws_tab = self._get_loaded_tab("worldstate")
        if ws_tab is not None:
            ws_tab.set_baro_owned_prefs(
                updated,
                self._settings.baro_hide_owned,
                emit_change=False,
            )
        self.worldstate_baro_owned_prefs_changed.emit(updated, bool(self._settings.baro_hide_owned))

    def _jump_to_market_item(self, slug: str) -> None:
        if hasattr(self, "_main_tabs"):
            mp = self._ensure_tab_loaded("market_price")
            if mp is not None:
                idx = self._main_tabs.indexOf(mp)
                if idx >= 0:
                    self._main_tabs.setCurrentIndex(idx)
                if hasattr(mp, "query_slug"):
                    mp.query_slug(slug)

    def _jump_to_relic(self, relic_name: str) -> None:
        if hasattr(self, "_main_tabs"):
            rel = self._ensure_tab_loaded("relic")
            if rel is not None:
                idx = self._main_tabs.indexOf(rel)
                if idx >= 0:
                    self._main_tabs.setCurrentIndex(idx)
                if hasattr(rel, "focus_relic"):
                    rel.focus_relic(relic_name)

    def _resolve_active_search_input(self) -> Optional[QLineEdit]:
        """Return the primary visible search QLineEdit for the currently active main tab."""
        if not hasattr(self, "_main_tabs"):
            return None
        cur_w = self._main_tabs.currentWidget()
        if cur_w is None:
            return None
        if hasattr(cur_w, "get_active_search_input"):
            try:
                inp = cur_w.get_active_search_input()
                if isinstance(inp, QLineEdit) and not inp.isReadOnly():
                    return inp
            except Exception:
                pass
        for child in cur_w.findChildren(QLineEdit):
            if isinstance(child, HotkeyInput) or child.isReadOnly():
                continue
            if child.isVisible():
                return child
        return None

    def focus_active_search(self) -> bool:
        """Ctrl+F handler: focus and selectAll() on the current visible tab's search QLineEdit."""
        from PyQt6.QtWidgets import QApplication

        fw = QApplication.focusWidget()
        if isinstance(fw, HotkeyInput):
            return False
        inp = self._resolve_active_search_input()
        if inp is None:
            return False
        inp.setFocus(Qt.FocusReason.ShortcutFocusReason)
        inp.selectAll()
        return True

    def handle_escape_shortcut(self) -> bool:
        """Esc handler: close popups/completers first -> clear focused non-empty search -> default."""
        from PyQt6.QtWidgets import QApplication

        fw = QApplication.focusWidget()
        if isinstance(fw, HotkeyInput):
            return False

        # 1. Close active popup widget (QMenu, ModDetailPopup, QCompleter popup, etc.)
        active_popup = QApplication.activePopupWidget()
        if active_popup is not None:
            active_popup.close()
            return True

        # 1b. Close tab-specific custom popup (e.g. Wishlist omnibox popup)
        cur_w = self._main_tabs.currentWidget() if hasattr(self, "_main_tabs") else None
        if cur_w is not None and hasattr(cur_w, "close_active_popup"):
            try:
                if cur_w.close_active_popup():
                    return True
            except Exception:
                pass

        # 1c. Hide visible QCompleter popup on focused or active search input
        active_inp = self._resolve_active_search_input()
        for candidate in (fw, active_inp):
            if isinstance(candidate, QLineEdit):
                comp = candidate.completer()
                if comp is not None:
                    pop = comp.popup()
                    if pop is not None and pop.isVisible():
                        pop.hide()
                        return True

        # 2. If search input has focus (or active search input is focused) and non-empty, clear & restore list
        target_inp: Optional[QLineEdit] = None
        if isinstance(fw, QLineEdit) and not fw.isReadOnly():
            target_inp = fw
        elif active_inp is not None and active_inp.hasFocus():
            target_inp = active_inp

        if target_inp is not None and target_inp.text().strip():
            if cur_w is not None and hasattr(cur_w, "clear_active_search"):
                try:
                    if cur_w.clear_active_search():
                        return True
                except Exception:
                    pass
            target_inp.clear()
            try:
                target_inp.textEdited.emit("")
            except Exception:
                pass
            return True

        return False

    _TAB_FADE_DURATION_MS: int = 200
    _TAB_FADE_START_OPACITY: float = 0.15
    _TAB_SLIDE_OFFSET_PX: int = 14

    def _stop_tab_fade_animation(self) -> None:
        """Safely stop any in-flight tab transition, reset pos to (0, 0), and strip opacity effect."""
        anim = getattr(self, "_tab_fade_anim", None)
        target = getattr(self, "_tab_fade_target", None)
        self._tab_fade_anim = None
        self._tab_fade_target = None
        if anim is not None:
            try:
                anim.stop()
            except RuntimeError:
                pass
            try:
                anim.deleteLater()
            except RuntimeError:
                pass
        if target is not None:
            try:
                target.move(0, 0)
            except RuntimeError:
                pass
            try:
                if target.graphicsEffect() is not None:
                    target.setGraphicsEffect(None)
            except RuntimeError:
                pass

    def _animate_tab_fade_in(self, target: Optional[QWidget], *, direction: int = 0) -> None:
        """Play a 200ms OutCubic parallel fade (0.15->1.0) + directional micro-slide (±14px->0) and clean up on finish."""
        self._stop_tab_fade_animation()
        if (
            target is None
            or not getattr(self, "_init_done", False)
            or getattr(self, "_suppress_tab_fade", False)
            or getattr(self, "_reordering_main_tabs", False)
        ):
            return

        effect = QGraphicsOpacityEffect(target)
        effect.setOpacity(self._TAB_FADE_START_OPACITY)
        target.setGraphicsEffect(effect)

        offset_x = self._TAB_SLIDE_OFFSET_PX if direction > 0 else (-self._TAB_SLIDE_OFFSET_PX if direction < 0 else 0)
        start_pos = QPoint(offset_x, 0)
        end_pos = QPoint(0, 0)
        target.move(start_pos)

        group = QParallelAnimationGroup(self)

        anim_opacity = QPropertyAnimation(effect, b"opacity", group)
        anim_opacity.setDuration(self._TAB_FADE_DURATION_MS)
        anim_opacity.setStartValue(self._TAB_FADE_START_OPACITY)
        anim_opacity.setEndValue(1.0)
        anim_opacity.setEasingCurve(QEasingCurve.Type.OutCubic)

        anim_pos = QPropertyAnimation(target, b"pos", group)
        anim_pos.setDuration(self._TAB_FADE_DURATION_MS)
        anim_pos.setStartValue(start_pos)
        anim_pos.setEndValue(end_pos)
        anim_pos.setEasingCurve(QEasingCurve.Type.OutCubic)

        group.addAnimation(anim_opacity)
        group.addAnimation(anim_pos)

        self._tab_fade_anim = group
        self._tab_fade_target = target

        def _on_finished() -> None:
            if self._tab_fade_anim is group:
                self._tab_fade_anim = None
            if self._tab_fade_target is target:
                self._tab_fade_target = None
            try:
                target.move(0, 0)
            except RuntimeError:
                pass
            try:
                if target.graphicsEffect() is effect:
                    target.setGraphicsEffect(None)
            except RuntimeError:
                pass
            try:
                group.deleteLater()
            except RuntimeError:
                pass

        group.finished.connect(_on_finished)
        group.start()

    def _on_main_tab_changed(self, index: int) -> None:
        new_idx = int(index)
        prev_idx = int(getattr(self, "_last_main_tab_idx", 0))
        self._last_main_tab_idx = new_idx
        slide_dir = 1 if new_idx > prev_idx else (-1 if new_idx < prev_idx else 0)
        try:
            from src.icon_manager import IconManager
            IconManager.instance().hide_preview()
        except Exception:
            pass
        cur_w = self._main_tabs.widget(new_idx) if hasattr(self, "_main_tabs") else None
        cur_key = self._tab_key_for_widget(cur_w)
        if cur_key and cur_key != "settings" and not self.is_tab_loaded(cur_key):
            cur_w = self._ensure_tab_loaded(cur_key)
        for tk, tab_w in list(self._tab_instances.items()):
            if tab_w is cur_w:
                if hasattr(tab_w, "activate_tab"):
                    tab_w.activate_tab()
            else:
                if hasattr(tab_w, "deactivate_tab"):
                    tab_w.deactivate_tab()
        self._refresh_main_tab_titles()
        if getattr(self, "_init_done", False) and cur_key:
            self._settings.last_main_tab_key = cur_key
            try:
                from src.settings_manager import update_ui_habit_fields

                update_ui_habit_fields(last_main_tab_key=cur_key)
            except Exception:
                pass
        self._animate_tab_fade_in(cur_w, direction=slide_dir)

    def _on_worldstate_prefs_changed(self, mirror_url: str, fissure_filters: dict) -> None:
        self._settings.worldstate_mirror_url = str(mirror_url or "").strip()
        self._settings.worldstate_fissure_filters = dict(fissure_filters or {})
        self.worldstate_prefs_changed.emit(
            self._settings.worldstate_mirror_url,
            dict(self._settings.worldstate_fissure_filters),
        )

    def _on_worldstate_state_changed(self, collapsed_sections: list, alerts_dict: dict) -> None:
        self._settings.worldstate_collapsed_sections = list(collapsed_sections or [])
        self._settings.worldstate_alerts = dict(alerts_dict or {})
        self.worldstate_state_changed.emit(
            list(self._settings.worldstate_collapsed_sections),
            dict(self._settings.worldstate_alerts),
        )

    def show_and_activate(self) -> None:
        self.refresh_db_timestamp()
        # If user left unapplied hotkey edits before hiding, sync back to real active hotkeys so UI never lies
        if self._hotkeys_dirty:
            self._inp_hk_toggle.setText(self._settings.hotkey_toggle_monitor)
            self._inp_hk_wm.setText(self._settings.hotkey_fetch_wm)
            self._inp_hk_hide.setText(self._settings.hotkey_hide_overlay)
            self._inp_hk_open_panel.setText(self._settings.hotkey_open_panel)
            self._inp_hk_snip_price.setText(self._settings.hotkey_snip_price)
            self._set_hotkeys_dirty(False)
            self._lbl_hk_feedback.hide()
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if hasattr(self, "_main_tabs"):
            cur_w = self._main_tabs.currentWidget()
            cur_key = self._tab_key_for_widget(cur_w)
            if cur_key and cur_key != "settings":
                cur_w = self._ensure_tab_loaded(cur_key)
            if cur_w is not None and hasattr(cur_w, "activate_tab"):
                cur_w.activate_tab()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        """Pause background tab polling/queues when the panel is minimized; resume on restore."""
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            if self.isMinimized():
                for tab_w in self._iter_loaded_tabs():
                    if hasattr(tab_w, "deactivate_tab"):
                        tab_w.deactivate_tab()
            elif self.isVisible() and hasattr(self, "_main_tabs"):
                cur_w = self._main_tabs.currentWidget()
                if cur_w is not None and cur_w in self._tab_instances.values() and hasattr(cur_w, "activate_tab"):
                    cur_w.activate_tab()

    def hideEvent(self, event: QHideEvent) -> None:  # noqa: N802
        super().hideEvent(event)
        self._stop_tab_fade_animation()
        self._stop_dropdown_animation()
        for tab_w in self._iter_loaded_tabs():
            if hasattr(tab_w, "deactivate_tab"):
                tab_w.deactivate_tab()

    def shutdown(self) -> None:
        """Stop all background timers and detach/wait child workers cleanly before app exit."""
        self._stop_tab_fade_animation()
        self._stop_dropdown_animation()
        if hasattr(self, "_bg_alert_warmup_timer") and self._bg_alert_warmup_timer.isActive():
            self._bg_alert_warmup_timer.stop()
        if self._geo_save_timer.isActive():
            self._geo_save_timer.stop()
        for tab_w in self._iter_loaded_tabs():
            if hasattr(tab_w, "shutdown"):
                tab_w.shutdown()
        if self._manual_dialog is not None:
            try:
                self._manual_dialog.close()
            except RuntimeError:
                pass
            self._manual_dialog = None

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802
        """Hide to system tray, save current window size/position, and re-lock overlay click-through."""
        for tab_w in self._iter_loaded_tabs():
            if hasattr(tab_w, "deactivate_tab"):
                tab_w.deactivate_tab()
        if self._geo_save_timer.isActive():
            self._geo_save_timer.stop()
        if self._geometry_tracking_ready:
            self._emit_current_geometry()
        if self._btn_drag_unlock.isChecked():
            self._btn_drag_unlock.setChecked(False)
        if not getattr(self._settings, "tray_minimize_tip_shown", False):
            self._settings.tray_minimize_tip_shown = True
            self.first_minimize_to_tray.emit()
        self.panel_closed.emit()
        event.ignore()
        self.hide()

    def _set_hotkeys_dirty(self, dirty: bool) -> None:
        self._hotkeys_dirty = bool(dirty)
        self._refresh_apply_hotkey_btn()

    def _refresh_apply_hotkey_btn(self) -> None:
        key = "panel.hk_save_dirty_btn" if self._hotkeys_dirty else "panel.hk_save_btn"
        self._btn_apply_hk.setText(I18N.t(key, self._ui_lang))
        self._btn_apply_hk.setObjectName("AccentBtn" if self._hotkeys_dirty else "")
        self._btn_apply_hk.style().unpolish(self._btn_apply_hk)
        self._btn_apply_hk.style().polish(self._btn_apply_hk)

    def _mark_hotkeys_dirty(self, _val: str = "") -> None:
        self._set_hotkeys_dirty(True)
        self._lbl_hk_feedback.setStyleSheet("color: #FCD34D;")
        self._lbl_hk_feedback.setText(I18N.t("panel.hk_unsaved_hint", self._ui_lang))
        self._lbl_hk_feedback.show()

    def _on_unsafe_hotkey_rejected(self, reason: str) -> None:
        self._lbl_hk_feedback.setStyleSheet("color: #FCA5A5;")
        self._lbl_hk_feedback.setText(f"⚠ {reason}")
        self._lbl_hk_feedback.show()

    def _on_factory_reset_clicked(self) -> None:
        lang = self._ui_lang
        ans = QMessageBox.question(
            self,
            I18N.t("panel.factory_reset_title", lang),
            I18N.t("panel.factory_reset_confirm", lang),
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self.factory_reset_requested.emit()

    # ---- Internal button & control slots ----

    def _on_apply_hotkeys_clicked(self) -> None:
        t = self._inp_hk_toggle.text().strip()
        w = self._inp_hk_wm.text().strip()
        h = self._inp_hk_hide.text().strip()
        op = self._inp_hk_open_panel.text().strip() or DEFAULT_OPEN_PANEL_HOTKEY
        sp = self._inp_hk_snip_price.text().strip() or DEFAULT_SNIP_PRICE_HOTKEY
        self.hotkeys_apply_requested.emit(t, w, h)
        self.hotkeys_all_apply_requested.emit(t, w, h, op)
        self.hotkeys_five_apply_requested.emit(t, w, h, op, sp)

    def _on_reset_hotkeys_clicked(self) -> None:
        self._inp_hk_toggle.setText("F8")
        self._inp_hk_wm.setText("F9")
        self._inp_hk_hide.setText("ESC")
        self._inp_hk_open_panel.setText(DEFAULT_OPEN_PANEL_HOTKEY)
        self._inp_hk_snip_price.setText(DEFAULT_SNIP_PRICE_HOTKEY)
        self.hotkeys_apply_requested.emit("F8", "F9", "ESC")
        self.hotkeys_all_apply_requested.emit("F8", "F9", "ESC", DEFAULT_OPEN_PANEL_HOTKEY)
        self.hotkeys_five_apply_requested.emit("F8", "F9", "ESC", DEFAULT_OPEN_PANEL_HOTKEY, DEFAULT_SNIP_PRICE_HOTKEY)

    def refresh_weapon_completer(self, weapons: Optional[list[dict]] = None) -> None:
        """Load or refresh canonical weapon candidates for live matching & categorized dropdown in Market Lookup."""
        raw_list: list[tuple[str, str, str]] = []
        meta_by_slug: dict[str, tuple[str, bool]] = {}
        seen_en: set[str] = set()
        if isinstance(weapons, list) and weapons:
            for item in weapons:
                zh = str(item.get("zh_name") or item.get("weapon_key") or "").strip()
                en = str(item.get("en_name") or "").strip()
                slug = str(item.get("slug") or "").strip()
                if not zh and not en:
                    continue
                if en:
                    en_low = en.lower()
                    if en_low in seen_en:
                        continue
                    seen_en.add(en_low)
                raw_list.append((zh or en, en, slug))
                r_cls = str(item.get("riven_class") or item.get("weapon_class") or "rifle").strip().lower()
                is_comp = bool(item.get("is_companion") or item.get("weapon_class") == "companion")
                meta_by_slug[slug or en.lower() or zh] = (r_cls, is_comp)
        else:
            db_path = get_data_dir() / "weapons_riven.json"
            if db_path.is_file():
                try:
                    payload = json.loads(db_path.read_text(encoding="utf-8"))
                    w_map = payload.get("weapons") or {}
                    if isinstance(w_map, dict):
                        for zh_k, meta in w_map.items():
                            if not isinstance(meta, dict):
                                continue
                            is_canon = meta.get("is_canonical_riven")
                            en = str(meta.get("en_name") or "").strip()
                            if is_canon is False:
                                continue
                            if is_canon is None:
                                if not en or meta.get("wfm_disposition") is None:
                                    continue
                            zh = str(zh_k or "").strip()
                            if not zh:
                                continue
                            if en:
                                en_low = en.lower()
                                if en_low in seen_en:
                                    continue
                                seen_en.add(en_low)
                            slug = str(meta.get("slug") or "").strip()
                            raw_list.append((zh, en, slug))
                            r_cls = str(meta.get("riven_class") or meta.get("class") or "rifle").strip().lower()
                            is_comp = bool(meta.get("is_companion"))
                            meta_by_slug[slug or en.lower() or zh] = (r_cls, is_comp)
                except Exception:
                    pass
        raw_list.sort(key=lambda t: (t[1].lower() or t[0].lower(), t[0]))
        self._weapon_candidates_raw = raw_list
        self._weapon_meta_by_key = meta_by_slug
        self._rebuild_weapon_completer_strings()

    def _rebuild_weapon_completer_strings(self) -> None:
        if not hasattr(self, "_weapon_completer_model"):
            return
        use_zh = self._ui_lang in ("zh_CN", "zh_TW")
        entries: list[str] = []
        mapping: dict[str, str] = {}
        for zh, en, _slug in self._weapon_candidates_raw:
            if use_zh:
                disp = f"{zh}  ({en})" if en and en.lower() != zh.lower() else zh
                clean = zh
            else:
                disp = f"{en}  ({zh})" if en and en.lower() != zh.lower() else (en or zh)
                clean = en or zh
            entries.append(disp)
            mapping[disp] = clean
        self._weapon_display_to_clean = mapping
        self._weapon_completer_model.setStringList(entries)

    def _resolve_clean_weapon_text(self, text: str) -> str:
        raw = (text or "").strip()
        if not raw:
            return ""
        if raw in self._weapon_display_to_clean:
            return self._weapon_display_to_clean[raw]
        if "  (" in raw and raw.endswith(")"):
            return raw.split("  (", 1)[0].strip()
        return raw

    def _resolve_submit_weapon_text(self) -> str:
        raw = self._resolve_clean_weapon_text(self._inp_weapon.text())
        if not raw:
            return ""
        low = raw.lower()
        # Keep exact match (zh or en) untouched
        for zh, en, _slug in self._weapon_candidates_raw:
            if low in (zh.lower(), en.lower()):
                return raw
        # Check if partial input matches a canonical weapon cleanly (prefer prefix match first)
        use_zh = self._ui_lang in ("zh_CN", "zh_TW")
        prefix_matches: list[str] = []
        substr_matches: list[str] = []
        for zh, en, _slug in self._weapon_candidates_raw:
            zl = zh.lower()
            el = en.lower()
            target = zh if use_zh else (en or zh)
            if zl.startswith(low) or (el and el.startswith(low)):
                prefix_matches.append(target)
            elif low in zl or (el and low in el):
                substr_matches.append(target)
        if len(prefix_matches) == 1:
            return prefix_matches[0]
        if not prefix_matches and len(substr_matches) == 1:
            return substr_matches[0]
        return raw

    def _on_weapon_input_edited(self, text: str) -> None:
        q = (text or "").strip()
        self._weapon_completer.setCompletionPrefix(q)
        popup = self._weapon_completer.popup()
        if not q:
            if popup is not None:
                popup.hide()
            return
        if self._weapon_completer.completionCount() > 0:
            self._weapon_completer.complete()
        elif popup is not None:
            popup.hide()

    def build_weapon_lookup_menu(self) -> QMenu:
        """Build a categorized cascade QMenu matching the Build Optimizer's weapon hierarchy."""
        from src.build_optimizer import WEAPON_MENU_GROUPS, classify_weapon_menu_bucket, is_companion_or_sentinel_weapon

        use_zh = self._ui_lang in ("zh_CN", "zh_TW")
        menu = QMenu(self)
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        accent = colors.get("accent", "#FFD166")
        text = colors.get("text", "#EFE4FF")
        menu_bg = self._blend_hex(bg, "#000000", 0.18)
        fpx = max(11, int(getattr(self, "_ui_font_px", 12) or 12))
        menu.setStyleSheet(
            f"QMenu {{ background-color: {menu_bg}; color: {text}; border: 1px solid {border}; "
            f"border-radius: 6px; padding: 4px; font-size: {fpx}px; }}"
            f"QMenu::item {{ padding: 5px 18px 5px 10px; border-radius: 4px; }}"
            f"QMenu::item:selected {{ background-color: {border}; color: #FFFFFF; }}"
            f"QMenu::separator {{ height: 1px; background: {border}; margin: 4px 8px; }}"
        )

        # Bucket weapons into (top_key, sub_key) -> list[(zh, en, slug)]
        grouped: dict[tuple[str, str], list[tuple[str, str, str]]] = {}
        companions: list[tuple[str, str, str]] = []
        archguns: list[tuple[str, str, str]] = []
        meta_map = getattr(self, "_weapon_meta_by_key", {}) or {}
        for zh, en, slug in getattr(self, "_weapon_candidates_raw", []) or []:
            r_cls, is_comp = meta_map.get(slug or en.lower() or zh, ("rifle", False))
            if is_comp or is_companion_or_sentinel_weapon(slug, en, r_cls):
                companions.append((zh, en, slug))
                continue
            if r_cls == "archgun":
                archguns.append((zh, en, slug))
                continue
            top_k, sub_k = classify_weapon_menu_bucket(slug, en, r_cls)
            grouped.setdefault((top_k, sub_k), []).append((zh, en, slug))

        def _pick_weapon(clean_name: str) -> None:
            self._inp_weapon.setText(clean_name)
            self._inp_weapon.setFocus()

        def _add_weapon_actions(target_menu: QMenu, items: list[tuple[str, str, str]]) -> None:
            items_sorted = sorted(items, key=lambda t: (t[0] if use_zh else (t[1] or t[0])).lower())
            for zh, en, _sl in items_sorted:
                disp = f"{zh} ({en})" if (use_zh and en and en.lower() != zh.lower()) else (zh if use_zh else (en or zh))
                clean = zh if use_zh else (en or zh)
                act = target_menu.addAction(disp)
                act.triggered.connect(lambda _chk=False, nm=clean: _pick_weapon(nm))

        for top_k, top_zh, top_en, sub_specs in WEAPON_MENU_GROUPS:
            if top_k not in ("primary", "secondary", "melee"):
                continue
            top_cnt = sum(len(grouped.get((top_k, sk), [])) for sk, _, _ in sub_specs)
            if top_cnt == 0:
                continue
            top_lbl = f"{top_zh if use_zh else top_en} ({top_cnt})"
            sub_top = menu.addMenu(top_lbl)
            sub_top.setStyleSheet(menu.styleSheet())
            for sk, szh, sen in sub_specs:
                s_items = grouped.get((top_k, sk), [])
                if not s_items:
                    continue
                sub_cat = sub_top.addMenu(f"{szh if use_zh else sen} ({len(s_items)})")
                sub_cat.setStyleSheet(menu.styleSheet())
                _add_weapon_actions(sub_cat, s_items)

        if archguns:
            sub_ag = menu.addMenu(f"{'空战枪械' if use_zh else 'Archgun'} ({len(archguns)})")
            sub_ag.setStyleSheet(menu.styleSheet())
            _add_weapon_actions(sub_ag, archguns)
        if companions:
            sub_cp = menu.addMenu(f"{'同伴武器' if use_zh else 'Companion'} ({len(companions)})")
            sub_cp.setStyleSheet(menu.styleSheet())
            _add_weapon_actions(sub_cp, companions)
        return menu

    def _on_weapon_dropdown_clicked(self) -> None:
        popup = self._weapon_completer.popup()
        if popup is not None and popup.isVisible():
            popup.hide()
        menu = self.build_weapon_lookup_menu()
        self._active_weapon_lookup_menu = menu
        btn_br = self._btn_weapon_dropdown.mapToGlobal(
            QPoint(self._btn_weapon_dropdown.width(), self._btn_weapon_dropdown.height() + 2)
        )
        menu_sz = menu.sizeHint()
        x = btn_br.x() - menu_sz.width()
        y = btn_br.y()
        screen = QGuiApplication.screenAt(btn_br) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            x = max(avail.left() + 4, min(x, avail.right() - menu_sz.width() - 4))
            if y + menu_sz.height() > avail.bottom() - 4:
                btn_top = self._btn_weapon_dropdown.mapToGlobal(QPoint(0, 0))
                y = max(avail.top() + 4, btn_top.y() - menu_sz.height() - 2)
        menu.aboutToShow.connect(
            lambda m=menu: QTimer.singleShot(
                0,
                lambda: _animate_popup_dropdown(m, m, duration_ms=190, start_opacity=0.15, slide_px=10)
                if m.isVisible()
                else None,
            )
        )
        menu.aboutToHide.connect(lambda m=menu: _stop_popup_dropdown_animation(m, m))
        menu.exec(QPoint(x, y))
        self._active_weapon_lookup_menu = None
        if self._weapon_completer.completionCount() == 0 and prefix:
            self._weapon_completer.setCompletionPrefix("")
        self._weapon_completer.complete()

    def _on_weapon_completer_activated(self, display_text: str) -> None:
        clean = self._resolve_clean_weapon_text(display_text)
        if clean:
            self._pending_completer_weapon = clean
            timer = getattr(self, "_completer_text_timer", None)
            if timer is None:
                timer = QTimer(self._inp_weapon)
                timer.setSingleShot(True)
                timer.setInterval(0)
                timer.timeout.connect(self._apply_pending_completer_weapon)
                self._completer_text_timer = timer
            timer.start()

    def _apply_pending_completer_weapon(self) -> None:
        clean = getattr(self, "_pending_completer_weapon", "")
        if clean:
            try:
                self._inp_weapon.setText(clean)
            except RuntimeError:
                pass

    def _on_fetch_wm_clicked(self) -> None:
        if self._wm_busy:
            return
        popup = self._weapon_completer.popup()
        if popup is not None and popup.isVisible():
            popup.hide()
        weapon_q = self._resolve_submit_weapon_text()
        if weapon_q and weapon_q != self._inp_weapon.text().strip():
            self._inp_weapon.setText(weapon_q)
        self.wm_fetch_requested.emit(weapon_q)

    def _on_open_wm_browser_clicked(self) -> None:
        popup = self._weapon_completer.popup()
        if popup is not None and popup.isVisible():
            popup.hide()
        weapon_q = self._resolve_submit_weapon_text()
        self.open_wm_browser_requested.emit(weapon_q)

    def _on_drag_unlock_toggled(self, checked: bool) -> None:
        self._update_drag_button_text()
        self.drag_unlock_changed.emit(bool(checked))

    def _on_reset_pos_clicked(self) -> None:
        self.reset_position_requested.emit()

    def _on_font_slider_changed(self, value: int) -> None:
        if self._spin_font.value() != value:
            self._spin_font.blockSignals(True)
            self._spin_font.setValue(value)
            self._spin_font.blockSignals(False)
        self.font_size_changed.emit(int(value))

    def _on_font_spin_changed(self, value: int) -> None:
        if self._slider_font.value() != value:
            self._slider_font.blockSignals(True)
            self._slider_font.setValue(value)
            self._slider_font.blockSignals(False)
        self.font_size_changed.emit(int(value))

    def _on_mode_combo_changed(self, idx: int) -> None:
        mode = self._cmb_mode.itemData(idx)
        if isinstance(mode, str) and mode != self._current_mode:
            self.mode_selected.emit(mode)

    def _on_lang_combo_changed(self, idx: int) -> None:
        mode = self._cmb_lang.itemData(idx)
        if isinstance(mode, str):
            if mode in SUPPORTED_LANGS and mode != self._ui_lang:
                self.retranslate_ui(mode)
            self.language_mode_changed.emit(mode)
            self.language_changed.emit(mode)

    def _on_start_monitor_toggled(self, checked: bool) -> None:
        self.start_monitoring_changed.emit(bool(checked))

    def _on_auto_hide_focus_toggled(self, checked: bool) -> None:
        self.auto_hide_focus_changed.emit(bool(checked))

    def _on_relic_auto_ee_log_toggled(self, checked: bool) -> None:
        enabled = bool(checked)
        self._settings.ee_log_relic_auto_enabled = enabled
        self._cmb_relic_delay.setEnabled(enabled)
        self._update_header_status()
        self.relic_auto_ee_log_changed.emit(enabled)
        if enabled and self.isVisible():
            self._show_ee_log_status_dialog()

    def _on_relic_delay_combo_changed(self, idx: int) -> None:
        ms = self._cmb_relic_delay.itemData(idx)
        if isinstance(ms, int):
            self._settings.ee_log_capture_delay_ms = normalize_ee_log_delay_ms(ms)
            self.relic_auto_delay_changed.emit(self._settings.ee_log_capture_delay_ms)

    def _on_whisper_popup_toggled(self, checked: bool) -> None:
        enabled = bool(checked)
        self._settings.whisper_popup_enabled = enabled
        self.whisper_popup_changed.emit(enabled)

    def _on_squad_popup_toggled(self, checked: bool) -> None:
        enabled = bool(checked)
        self._settings.squad_popup_enabled = enabled
        self.squad_popup_changed.emit(enabled)

    def _on_arb_fav_popup_toggled(self, checked: bool) -> None:
        enabled = bool(checked)
        self._settings.arbitration_fav_popup_enabled = enabled
        arb_tab = self._get_loaded_tab("arbitration")
        if arb_tab is not None:
            arb_tab.set_fav_popup_enabled(enabled)
        elif enabled and self._settings.arbitration_favorite_nodes and hasattr(self, "_bg_alert_warmup_timer"):
            if not self._bg_alert_warmup_timer.isActive():
                self._bg_alert_warmup_timer.start(3000)
        self.arbitration_fav_popup_changed.emit(enabled)

    def _on_arbitration_favorite_nodes_changed(self, nodes: list) -> None:
        cleaned = [str(x).strip() for x in (nodes or []) if str(x).strip()]
        self._settings.arbitration_favorite_nodes = cleaned
        self.arbitration_favorite_nodes_changed.emit(list(cleaned))

    def _on_wm_ign_editing_finished(self) -> None:
        cleaned = self._inp_wm_ign.text().strip()
        if cleaned == str(self._settings.wm_ign or "").strip():
            return
        self._settings.wm_ign = cleaned
        self._refresh_wm_ign_display()
        orders_tab = self._get_loaded_tab("my_orders")
        if orders_tab is not None:
            orders_tab.set_ign(cleaned, auto_refresh_if_active=True)
        self.wm_ign_changed.emit(cleaned)

    def _on_my_orders_ign_changed(self, ign: str) -> None:
        cleaned = str(ign or "").strip()
        if cleaned == str(self._settings.wm_ign or "").strip():
            return
        self._settings.wm_ign = cleaned
        self._inp_wm_ign.blockSignals(True)
        self._inp_wm_ign.setText(cleaned)
        self._inp_wm_ign.blockSignals(False)
        self._refresh_wm_ign_display()
        self.wm_ign_changed.emit(cleaned)

    def _focus_wm_ign_in_my_orders(self) -> None:
        orders_tab = self._ensure_tab_loaded("my_orders")
        if hasattr(self, "_main_tabs") and orders_tab is not None:
            idx = self._main_tabs.indexOf(orders_tab)
            if idx >= 0:
                self._main_tabs.setCurrentIndex(idx)
        if orders_tab is not None and hasattr(orders_tab, "_inp_ign"):
            orders_tab._inp_ign.setFocus()
            orders_tab._inp_ign.selectAll()

    def _focus_wm_ign_in_settings(self) -> None:
        settings_w = self._main_tab_widgets.get("settings") if hasattr(self, "_main_tab_widgets") else None
        if hasattr(self, "_main_tabs") and settings_w is not None:
            idx = self._main_tabs.indexOf(settings_w)
            if idx >= 0:
                self._main_tabs.setCurrentIndex(idx)
        if hasattr(self, "_inp_wm_ign"):
            self._inp_wm_ign.setFocus()
            self._inp_wm_ign.selectAll()

    def set_wm_ign(self, ign: str) -> None:
        """Update the WM IGN field programmatically (e.g. auto-discovered from EE.log)."""
        cleaned = str(ign or "").strip()
        self._settings.wm_ign = cleaned
        self._inp_wm_ign.blockSignals(True)
        self._inp_wm_ign.setText(cleaned)
        self._inp_wm_ign.blockSignals(False)
        self._refresh_wm_ign_display()
        orders_tab = self._get_loaded_tab("my_orders")
        if orders_tab is not None:
            orders_tab.set_ign(cleaned, auto_refresh_if_active=True)

    def refresh_my_orders_dictionary(self) -> None:
        """Re-render My Orders tab after local ZH/EN dictionary updates."""
        orders_tab = self._get_loaded_tab("my_orders")
        if orders_tab is not None:
            orders_tab.refresh_local_dictionary()

    def _show_ee_log_status_dialog(self) -> None:
        """Popup a clean dialog checking EE.log availability when user enables Auto Relic Scan."""
        lang = self._ui_lang
        status = inspect_ee_log_status(self._settings.ee_log_custom_path)
        box = QMessageBox(self)
        box.setWindowTitle(I18N.t("panel.ee_log_dialog_title", lang))
        if status.exists:
            box.setIcon(QMessageBox.Icon.Information)
            age_str = f"{status.age_minutes:.0f}" if status.age_minutes is not None else "0"
            box.setText(
                I18N.t(
                    "panel.ee_log_found_msg",
                    lang,
                    path=str(status.path),
                    modified=status.modified_str,
                    age=age_str,
                )
            )
        else:
            box.setIcon(QMessageBox.Icon.Warning)
            box.setText(I18N.t("panel.ee_log_missing_msg", lang, path=str(status.path)))
        btn_pick = box.addButton(I18N.t("panel.ee_log_pick_btn", lang), QMessageBox.ButtonRole.ActionRole)
        btn_ok = box.addButton(I18N.t("panel.ee_log_ok_btn", lang), QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(btn_ok)
        box.exec()
        if box.clickedButton() == btn_pick:
            start_dir = str(status.path.parent) if status.path.parent.is_dir() else ""
            picked, _ = QFileDialog.getOpenFileName(
                self,
                I18N.t("panel.ee_log_browse_title", lang),
                start_dir,
                "Warframe Log (EE.log);;Log Files (*.log);;All Files (*.*)",
            )
            if picked:
                self._settings.ee_log_custom_path = picked.strip()
                self.ee_log_path_changed.emit(self._settings.ee_log_custom_path)

    def _on_audio_cue_toggled(self, checked: bool) -> None:
        self.audio_cue_changed.emit(bool(checked))

    def _on_replace_sound_clicked(self) -> None:
        start_dir = ""
        if self._settings.custom_rare_sound_path:
            p = Path(self._settings.custom_rare_sound_path)
            if p.parent.is_dir():
                start_dir = str(p.parent)
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            I18N.t("panel.audio_dialog_title", self._ui_lang),
            start_dir,
            "WAV Audio (*.wav);;All Files (*.*)",
        )
        if not file_path:
            return
        ok, info = validate_wav_file(file_path)
        if not ok:
            self.set_custom_sound_display(self._settings.custom_rare_sound_path, error=info)
            return
        self.set_custom_sound_display(file_path)
        self.custom_rare_sound_changed.emit(file_path)

    def _on_reset_sound_clicked(self) -> None:
        self.set_custom_sound_display("")
        self.custom_rare_sound_changed.emit("")

    def _on_rare_vol_changed(self, value: int) -> None:
        vol = max(0, min(100, int(value)))
        self._settings.rare_sound_volume = vol
        self._lbl_rare_vol_val.setText(f"{vol}%")
        self.rare_sound_volume_changed.emit(vol)

    def _on_whisper_sound_toggled(self, checked: bool) -> None:
        self._settings.whisper_sound_enabled = bool(checked)
        self.whisper_sound_changed.emit(bool(checked))

    def _on_replace_whisper_sound_clicked(self) -> None:
        start_dir = ""
        cur_path = getattr(self._settings, "custom_whisper_sound_path", "")
        if cur_path:
            p = Path(cur_path)
            if p.parent.is_dir():
                start_dir = str(p.parent)
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            I18N.t("panel.audio_dialog_title", self._ui_lang),
            start_dir,
            "WAV Audio (*.wav);;All Files (*.*)",
        )
        if not file_path:
            return
        ok, info = validate_wav_file(file_path)
        if not ok:
            self.set_custom_whisper_sound_display(cur_path, error=info)
            return
        self.set_custom_whisper_sound_display(file_path)
        self.custom_whisper_sound_changed.emit(file_path)

    def _on_reset_whisper_sound_clicked(self) -> None:
        self.set_custom_whisper_sound_display("")
        self.custom_whisper_sound_changed.emit("")

    def _on_whisper_vol_changed(self, value: int) -> None:
        vol = max(0, min(100, int(value)))
        self._settings.whisper_sound_volume = vol
        self._lbl_whisper_vol_val.setText(f"{vol}%")
        self.whisper_sound_volume_changed.emit(vol)

    @staticmethod
    def _make_swatch_icon(hex_color: str, size: int = 12) -> QIcon:
        pm = QPixmap(size, size)
        pm.fill(QColor(hex_color))
        return QIcon(pm)

    @staticmethod
    def _make_preset_icon(colors: dict[str, str]) -> QIcon:
        pm = QPixmap(16, 12)
        pm.fill(QColor(colors.get("bg", "#120C20")))
        from PyQt6.QtGui import QPainter
        painter = QPainter(pm)
        painter.fillRect(0, 0, 8, 12, QColor(colors.get("border", "#A876FF")))
        painter.fillRect(8, 0, 8, 12, QColor(colors.get("accent", "#FFD166")))
        painter.end()
        return QIcon(pm)

    def _refresh_color_buttons(self) -> None:
        lang = self._ui_lang
        for ckey, btn in self._color_btns.items():
            hx = self._theme_colors.get(ckey, "#FFFFFF")
            lbl = I18N.t(f"panel.theme_color_{ckey}", lang)
            btn.setText(lbl)
            btn.setIcon(self._make_swatch_icon(hx, 12))
            btn.setToolTip(f"{lbl}: {hx}")

    def _on_theme_preset_changed(self, idx: int) -> None:
        pkey = self._cmb_theme_preset.itemData(idx)
        if not isinstance(pkey, str):
            return
        self._theme_preset = pkey
        if pkey in THEME_PRESETS:
            self._theme_colors = dict(THEME_PRESETS[pkey])
        self._settings.theme_preset = self._theme_preset
        self._settings.theme_colors = dict(self._theme_colors)
        self._apply_stylesheet()
        self._refresh_color_buttons()
        self.theme_changed.emit(self._theme_preset, dict(self._theme_colors))

    def set_custom_color(self, color_key: str, hex_color: str) -> None:
        """Apply a custom hex color for `bg`/`border`/`accent`/`text`, guarding against unreadable contrast."""
        if color_key not in THEME_COLOR_KEYS:
            return
        norm = normalize_hex_color(hex_color, self._theme_colors[color_key])
        self._theme_colors[color_key] = norm
        # Guard against invisible black-on-black / white-on-white custom color choices!
        if color_key in ("bg", "text") and not is_readable_theme_contrast(
            self._theme_colors["bg"], self._theme_colors["text"]
        ):
            self._theme_colors["text"] = self._contrast_text_hex(self._theme_colors["bg"])
            self.set_export_feedback(I18N.t("panel.theme_low_contrast_warn", self._ui_lang), is_error=True)
        self._theme_preset = "custom"
        self._settings.theme_preset = "custom"
        self._settings.theme_colors = dict(self._theme_colors)
        self._cmb_theme_preset.blockSignals(True)
        c_idx = self._cmb_theme_preset.findData("custom")
        if c_idx >= 0:
            self._cmb_theme_preset.setCurrentIndex(c_idx)
        self._cmb_theme_preset.blockSignals(False)
        self._apply_stylesheet()
        self._refresh_color_buttons()
        self.theme_changed.emit("custom", dict(self._theme_colors))

    def _on_pick_color_clicked(self, color_key: str) -> None:
        current = QColor(self._theme_colors.get(color_key, "#A876FF"))
        picked = QColorDialog.getColor(
            current,
            self,
            I18N.t("panel.theme_pick_title", self._ui_lang),
        )
        if picked.isValid():
            self.set_custom_color(color_key, picked.name())

    def _on_reset_theme_clicked(self) -> None:
        idx = self._cmb_theme_preset.findData(DEFAULT_THEME_PRESET)
        if idx >= 0:
            if self._cmb_theme_preset.currentIndex() == idx:
                self._on_theme_preset_changed(idx)
            else:
                self._cmb_theme_preset.setCurrentIndex(idx)
