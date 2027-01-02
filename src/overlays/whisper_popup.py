"""Whisper, trade, squad/dojo, and unified notification floating popup overlays."""

from __future__ import annotations

import ctypes
import sys
from datetime import datetime
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QEvent, QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from src.i18n import SUPPORTED_LANGS
from src.overlays.base import (
    _make_px_font,
    _resolve_target_screen,
    _ui_font_family,
    clamp_window_to_screen,
)
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    clamp_overlay_font_size,
    hex_to_rgba,
    resolve_safe_theme_tokens_from_colors,
    resolve_theme_colors,
)


class WhisperPopupWindow(QWidget):
    """Non-focus-stealing topmost floating popup for Warframe whispers, trade translation,
    public WM anti-tamper price checks, and squad/dojo notifications.

    Anchored cleanly at the bottom-right corner above the taskbar with 1-click copy buttons
    for `/w <Player>` and `/invite <Player>` (hidden for pure-info Squad Join notifications),
    auto-dismissing after 10s (paused on hover).
    """

    dismissed = pyqtSignal(object)

    def __init__(
        self,
        *,
        lang: str = "zh_CN",
        font_size_px: int = DEFAULT_OVERLAY_FONT_PX,
        theme_colors: Optional[Dict[str, str]] = None,
        auto_hide_ms: int = 10000,
        managed: bool = False,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = lang if lang in SUPPORTED_LANGS else "zh_CN"
        self._font_size_px = clamp_overlay_font_size(font_size_px)
        self._theme_colors = resolve_theme_colors(DEFAULT_THEME_PRESET, theme_colors)
        self._tokens = resolve_safe_theme_tokens_from_colors(self._theme_colors)
        self._auto_hide_ms = max(2000, int(auto_hide_ms))
        self._managed: bool = bool(managed)
        self._mode: str = "whisper"  # "whisper" | "invite_received" | "player_joined" | "dojo_joined" | "arbitration_fav" | "worldstate" | "market_alert" | "wishlist" | "info" | "system" | "warning" | "error"
        self._current_player: str = ""
        self._current_time_str: str = ""
        self._custom_badge: str = ""
        self._custom_detail: str = ""
        self._custom_actions: List[Tuple[str, Callable[[], None]]] = []
        self._active_duration_ms: Optional[int] = None
        self._raw_message: str = ""
        self._parsed_trade: Optional[object] = None
        self._price_check: Optional[object] = None
        self._slang_notes: List[Tuple[str, str]] = []
        self._verify_request_id: int = 0
        self._hovered: bool = False

        self.setWindowTitle("RivenLensWhisper")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.timeout.connect(self._on_auto_hide_timeout)

        self._copy_reset_timer = QTimer(self)
        self._copy_reset_timer.setSingleShot(True)
        self._copy_reset_timer.timeout.connect(self._refresh_labels)

        self._build_ui()
        self._apply_theme()

    @property
    def current_player(self) -> str:
        return self._current_player

    @property
    def current_mode(self) -> str:
        return self._mode

    @property
    def current_price_check(self) -> Optional[object]:
        return self._price_check

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        self._card = QFrame()
        self._card.setObjectName("WhisperPopupCard")
        lay = QVBoxLayout(self._card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(6)

        hdr = QHBoxLayout()
        hdr.setSpacing(8)
        self._badge_lbl = QLabel("")
        self._badge_lbl.setObjectName("WhisperBadge")
        hdr.addWidget(self._badge_lbl)

        self._time_lbl = QLabel("")
        self._time_lbl.setObjectName("WhisperTime")
        hdr.addWidget(self._time_lbl)
        hdr.addStretch(1)

        self._btn_close = QPushButton("✕")
        self._btn_close.setObjectName("WhisperCloseBtn")
        self._btn_close.setFixedSize(22, 22)
        self._btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_close.clicked.connect(self.dismiss)
        hdr.addWidget(self._btn_close)
        lay.addLayout(hdr)

        self._player_lbl = QLabel("")
        self._player_lbl.setObjectName("WhisperPlayer")
        self._player_lbl.setWordWrap(True)
        lay.addWidget(self._player_lbl)

        # Structured WM trade box (ZH official name, EN original name, direction & platinum)
        self._trade_box = QFrame()
        self._trade_box.setObjectName("WhisperTradeBox")
        t_lay = QVBoxLayout(self._trade_box)
        t_lay.setContentsMargins(9, 6, 9, 6)
        t_lay.setSpacing(3)

        t_top = QHBoxLayout()
        t_top.setSpacing(8)
        self._trade_item_zh_lbl = QLabel("")
        self._trade_item_zh_lbl.setObjectName("WhisperTradeItemZh")
        self._trade_item_zh_lbl.setWordWrap(True)
        t_top.addWidget(self._trade_item_zh_lbl, stretch=1)

        self._trade_price_lbl = QLabel("")
        self._trade_price_lbl.setObjectName("WhisperTradePrice")
        t_top.addWidget(self._trade_price_lbl)
        t_lay.addLayout(t_top)

        self._trade_item_en_lbl = QLabel("")
        self._trade_item_en_lbl.setObjectName("WhisperTradeItemEn")
        self._trade_item_en_lbl.setWordWrap(True)
        t_lay.addWidget(self._trade_item_en_lbl)

        self._trade_box.hide()
        lay.addWidget(self._trade_box)

        # Public WM anti-tamper price verification banner + optional multi-rank reference
        self._price_check_lbl = QLabel("")
        self._price_check_lbl.setObjectName("WhisperPriceCheck")
        self._price_check_lbl.setWordWrap(True)
        self._price_check_lbl.hide()
        lay.addWidget(self._price_check_lbl)

        self._rank_ref_lbl = QLabel("")
        self._rank_ref_lbl.setObjectName("WhisperRankRef")
        self._rank_ref_lbl.setWordWrap(True)
        self._rank_ref_lbl.hide()
        lay.addWidget(self._rank_ref_lbl)

        # Raw non-template message / local slang translation line
        self._msg_lbl = QLabel("")
        self._msg_lbl.setObjectName("WhisperMessage")
        self._msg_lbl.setWordWrap(True)
        self._msg_lbl.hide()
        lay.addWidget(self._msg_lbl)

        self._slang_lbl = QLabel("")
        self._slang_lbl.setObjectName("WhisperSlang")
        self._slang_lbl.setWordWrap(True)
        self._slang_lbl.hide()
        lay.addWidget(self._slang_lbl)

        self._hint_lbl = QLabel("")
        self._hint_lbl.setObjectName("WhisperHint")
        self._hint_lbl.setWordWrap(True)
        lay.addWidget(self._hint_lbl)

        self._action_row = QWidget()
        self._action_row.setStyleSheet("background: transparent; border: none;")
        btn_row = QHBoxLayout(self._action_row)
        btn_row.setContentsMargins(0, 0, 0, 0)
        btn_row.setSpacing(6)
        self._btn_copy_w = QPushButton("")
        self._btn_copy_w.setObjectName("WhisperActionBtn")
        self._btn_copy_w.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_copy_w.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_copy_w.clicked.connect(self._copy_whisper_cmd)
        btn_row.addWidget(self._btn_copy_w, stretch=1)

        self._btn_copy_inv = QPushButton("")
        self._btn_copy_inv.setObjectName("WhisperActionBtn")
        self._btn_copy_inv.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_copy_inv.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_copy_inv.clicked.connect(self._copy_invite_cmd)
        btn_row.addWidget(self._btn_copy_inv, stretch=1)
        lay.addWidget(self._action_row)

        # Quick English trade reply buttons (clipboard-only, zero simulated input)
        self._quick_reply_row = QWidget()
        self._quick_reply_row.setStyleSheet("background: transparent; border: none;")
        qr_row = QHBoxLayout(self._quick_reply_row)
        qr_row.setContentsMargins(0, 0, 0, 0)
        qr_row.setSpacing(5)

        self._btn_qr_busy = QPushButton("")
        self._btn_qr_busy.setObjectName("WhisperActionBtn")
        self._btn_qr_busy.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_qr_busy.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_qr_busy.clicked.connect(
            lambda: self._copy_quick_reply("in mission, 2 min pls", self._btn_qr_busy)
        )
        qr_row.addWidget(self._btn_qr_busy, stretch=1)

        self._btn_qr_inv = QPushButton("")
        self._btn_qr_inv.setObjectName("WhisperActionBtn")
        self._btn_qr_inv.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_qr_inv.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_qr_inv.clicked.connect(
            lambda: self._copy_quick_reply("invited, dojo", self._btn_qr_inv)
        )
        qr_row.addWidget(self._btn_qr_inv, stretch=1)

        self._btn_qr_ty = QPushButton("")
        self._btn_qr_ty.setObjectName("WhisperActionBtn")
        self._btn_qr_ty.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_qr_ty.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_qr_ty.clicked.connect(
            lambda: self._copy_quick_reply("ty, have a great day!", self._btn_qr_ty)
        )
        qr_row.addWidget(self._btn_qr_ty, stretch=1)
        lay.addWidget(self._quick_reply_row)

        # Optional lightweight action bar for general notifications (auto-hidden when empty)
        self._custom_action_row = QWidget(self._card)
        self._custom_action_row.setStyleSheet("background: transparent; border: none;")
        self._custom_action_lay = QHBoxLayout(self._custom_action_row)
        self._custom_action_lay.setContentsMargins(0, 2, 0, 0)
        self._custom_action_lay.setSpacing(6)
        self._custom_action_btns: List[QPushButton] = []
        self._custom_action_row.hide()
        lay.addWidget(self._custom_action_row)

        outer.addWidget(self._card)

    def _apply_theme(self) -> None:
        t = self._tokens
        is_light = bool(t["is_light"])
        is_brutal = bool(t["is_paper_brutal"])
        bg = hex_to_rgba(t["bg_card"], 246)
        border = t["border"]
        accent = t["accent"]
        text = t["text"]
        fam = _ui_font_family(self._lang)
        base_px = self._font_size_px
        meta_px = max(10, base_px - 1)
        small_px = max(9, base_px - 2)
        scale = base_px / float(DEFAULT_OVERLAY_FONT_PX)
        min_w = max(300, int(round(340 * scale)))
        max_w = max(min_w + 50, int(round(440 * scale)))
        self._card.setMinimumWidth(min_w)
        self._card.setMaximumWidth(max_w)

        is_tamper = bool(
            self._price_check is not None
            and getattr(self._price_check, "status", "") == "mismatch"
        )
        sem_fg = "#FFFFFF" if is_light else "#181818"
        violet = "#6D28D9" if is_light else "#A78BFA"
        if is_tamper or self._mode in ("warning", "error"):
            badge_bg, badge_fg, card_border = t["danger_text"], sem_fg, t["danger_text"]
        elif self._mode in ("invite_received", "player_joined", "dojo_joined", "info", "system"):
            badge_bg, badge_fg, card_border = t["info_text"], sem_fg, t["info_text"]
        elif self._mode == "arbitration_fav":
            badge_bg, badge_fg, card_border = t["success_text"], sem_fg, t["success_text"]
        elif self._mode == "worldstate":
            badge_bg, badge_fg, card_border = violet, sem_fg, violet
        elif self._mode in ("market_alert", "wishlist"):
            badge_bg, badge_fg, card_border = t["warning_text"], sem_fg, t["warning_text"]
        else:
            badge_bg, badge_fg = accent, t["accent_fg"]
            card_border = border if is_brutal else accent

        if is_brutal:
            card_border_css = (
                f"border: 2px solid {card_border}; border-right: 4px solid {border}; "
                f"border-bottom: 4px solid {border}; border-radius: 2px;"
            )
        else:
            card_border_css = f"border: 1.5px solid {card_border}; border-radius: 12px;"
        box_rad = "2px" if is_brutal else "8px"
        small_rad = "2px" if is_brutal else "6px"

        muted_time = t["text_muted"]
        hint_color = t["text_muted"]
        btn_fill = hex_to_rgba(t["bg_elevated"], 235)
        btn_border = t["border_card"]
        btn_pressed = t["border_card"]
        close_hover = text
        slang_fg = t["info_text"]

        self._card.setStyleSheet(
            f"""
            QLabel {{ border: none; }}
            QFrame#WhisperPopupCard {{
                background-color: {bg};
                {card_border_css}
            }}
            QLabel#WhisperBadge {{
                background-color: {badge_bg};
                color: {badge_fg};
                border-radius: 10px;
                padding: 2px 9px;
                font-weight: bold;
            }}
            QLabel#WhisperTime {{
                color: {muted_time};
                background: transparent;
            }}
            QLabel#WhisperPlayer {{
                color: {text};
                background: transparent;
            }}
            QFrame#WhisperTradeBox {{
                background-color: {btn_fill};
                border: 1px solid {btn_border};
                border-radius: {box_rad};
            }}
            QLabel#WhisperTradeItemZh {{
                color: {text};
                background: transparent;
            }}
            QLabel#WhisperTradeItemEn {{
                color: {muted_time};
                background: transparent;
            }}
            QLabel#WhisperTradePrice {{
                color: {t['accent_text']};
                background: transparent;
            }}
            QLabel#WhisperRankRef {{
                color: {hint_color};
                background: transparent;
                padding-left: 2px;
            }}
            QLabel#WhisperMessage {{
                color: {text};
                background-color: {btn_fill};
                border-radius: 6px;
                padding: 4px 8px;
            }}
            QLabel#WhisperSlang {{
                color: {slang_fg};
                background-color: {hex_to_rgba(slang_fg, 24)};
                border: 1px solid {hex_to_rgba(slang_fg, 135)};
                border-radius: {small_rad};
                padding: 3px 8px;
            }}
            QLabel#WhisperHint {{
                color: {hint_color};
                background: transparent;
            }}
            QPushButton#WhisperActionBtn {{
                background-color: {btn_fill};
                color: {text};
                border: 1px solid {btn_border};
                border-radius: {small_rad};
                padding: 4px 10px;
                font-weight: 600;
                outline: none;
            }}
            QPushButton#WhisperActionBtn:hover {{
                background-color: {accent};
                border-color: {border};
                color: {t['accent_fg']};
            }}
            QPushButton#WhisperActionBtn:pressed {{
                background-color: {btn_pressed};
            }}
            QPushButton#WhisperCloseBtn {{
                background: transparent;
                color: {muted_time};
                border: none;
                border-radius: 6px;
                font-weight: bold;
                outline: none;
            }}
            QPushButton#WhisperCloseBtn:hover {{
                color: {close_hover};
                background-color: {btn_fill};
            }}
            """
        )
        self._badge_lbl.setFont(_make_px_font(fam, meta_px, QFont.Weight.Bold))
        self._time_lbl.setFont(_make_px_font("Consolas", meta_px))
        self._player_lbl.setFont(_make_px_font(fam, base_px + 2, QFont.Weight.Bold))
        self._trade_item_zh_lbl.setFont(_make_px_font(fam, base_px + 1, QFont.Weight.Bold))
        self._trade_price_lbl.setFont(_make_px_font("Consolas", base_px + 2, QFont.Weight.Bold))
        self._trade_item_en_lbl.setFont(_make_px_font(fam, small_px))
        self._price_check_lbl.setFont(_make_px_font(fam, meta_px, QFont.Weight.Bold))
        self._rank_ref_lbl.setFont(_make_px_font(fam, small_px))
        self._msg_lbl.setFont(_make_px_font(fam, meta_px))
        self._slang_lbl.setFont(_make_px_font(fam, small_px, QFont.Weight.DemiBold))
        self._hint_lbl.setFont(_make_px_font(fam, meta_px))
        self._btn_copy_w.setFont(_make_px_font(fam, meta_px, QFont.Weight.DemiBold))
        self._btn_copy_inv.setFont(_make_px_font(fam, meta_px, QFont.Weight.DemiBold))
        for qb in (self._btn_qr_busy, self._btn_qr_inv, self._btn_qr_ty):
            qb.setFont(_make_px_font(fam, small_px, QFont.Weight.DemiBold))
        for cb_btn in self._custom_action_btns:
            cb_btn.setFont(_make_px_font(fam, meta_px, QFont.Weight.DemiBold))
        self._apply_price_check_style()

    def _apply_price_check_style(self) -> None:
        if self._price_check is None:
            return
        st = str(getattr(self._price_check, "status", "") or "")
        t = self._tokens
        is_light = bool(t["is_light"])
        rad = "2px" if t["is_paper_brutal"] else "7px"
        if st == "mismatch":
            fg, fill, bd, bw, pad = t["danger_text"], hex_to_rgba(t["danger_text"], 26 if is_light else 48), t["danger_text"], "1.5px", "5px 8px"
        elif st in ("match", "favorable"):
            fg, fill, bd, bw, pad = t["success_text"], hex_to_rgba(t["success_text"], 24 if is_light else 44), t["success_text"], "1.2px", "4px 8px"
        else:
            fg, fill, bd, bw, pad = t["text"], hex_to_rgba(t["bg_elevated"], 235), t["border_card"], "1px", "4px 8px"
        self._price_check_lbl.setStyleSheet(
            f"""
            QLabel#WhisperPriceCheck {{
                color: {fg};
                background-color: {fill};
                border: {bw} solid {bd};
                border-radius: {rad};
                padding: {pad};
            }}
            """
        )

    def _refresh_labels(self) -> None:
        is_zh = self._lang in ("zh_CN", "zh_TW")
        self._time_lbl.setText(self._current_time_str)
        self._player_lbl.setText(self._current_player or "-")
        self._btn_copy_w.setText("📋 复制 /w 玩家" if is_zh else "📋 Copy /w")
        self._btn_copy_inv.setText("📨 复制邀请" if is_zh else "📨 Copy /invite")
        self._btn_qr_busy.setText("⏳ 副本稍等" if is_zh else "⏳ In mission")
        self._btn_qr_busy.setToolTip("/w <player> in mission, 2 min pls")
        self._btn_qr_inv.setText("⛩ 已邀道场" if is_zh else "⛩ Invited")
        self._btn_qr_inv.setToolTip("/w <player> invited, dojo")
        self._btn_qr_ty.setText("🙏 谢谢交易" if is_zh else "🙏 Ty gl")
        self._btn_qr_ty.setToolTip("/w <player> ty, have a great day!")

        # 1. Non-whisper notification modes (Squad / Dojo / Arbitration / Worldstate / Market / Wishlist / Info)
        if self._mode != "whisper":
            self._quick_reply_row.hide()
            self._trade_box.hide()
            self._price_check_lbl.hide()
            self._rank_ref_lbl.hide()
            self._msg_lbl.hide()
            self._slang_lbl.hide()
            if self._mode == "invite_received":
                self._badge_lbl.setText("🤝 收到组队邀请" if is_zh else "🤝 Squad Invite")
                self._hint_lbl.setText(
                    "玩家向你发送了组队邀请，请注意游戏内接受："
                    if is_zh
                    else "This player invited you to a squad."
                )
                self._action_row.show()
                self._btn_copy_w.show()
                self._btn_copy_inv.show()
                self._custom_action_row.hide()
                self._hint_lbl.show()
            elif self._mode == "dojo_joined":
                self._badge_lbl.setText("⛩ 访客进入道场" if is_zh else "⛩ Visitor in Dojo")
                self._hint_lbl.setText(
                    "玩家已进入你的道场，可以发起交易："
                    if is_zh
                    else "Player entered your Dojo and is ready to trade."
                )
                self._action_row.show()
                self._btn_copy_w.show()
                self._btn_copy_inv.show()
                self._custom_action_row.hide()
                self._hint_lbl.show()
            elif self._mode == "player_joined":
                # Pure informational Squad Join toast — no copy buttons or copy interaction
                self._badge_lbl.setText("👥 玩家加入小队" if is_zh else "👥 Joined Squad")
                self._hint_lbl.setText(
                    "玩家已加入你的当前小队。"
                    if is_zh
                    else "Player joined your current squad."
                )
                self._action_row.hide()
                self._btn_copy_w.hide()
                self._btn_copy_inv.hide()
                self._custom_action_row.hide()
                self._hint_lbl.show()
            else:
                default_badges = {
                    "arbitration_fav": ("★ 喜爱仲裁提醒", "★ Favorite Arbitration"),
                    "worldstate": ("🌐 世界状态提醒", "🌐 Worldstate Alert"),
                    "market_alert": ("🔔 盯盘到价提醒", "🔔 Market Price Alert"),
                    "wishlist": ("♡ 愿望单提醒", "♡ Wishlist Alert"),
                    "warning": ("⚠ 提示", "⚠ Notice"),
                    "error": ("⚠ 异常提醒", "⚠ Alert"),
                    "info": ("ℹ 系统提示", "ℹ Notification"),
                    "system": ("ℹ 系统提示", "ℹ Notification"),
                }
                zh_def, en_def = default_badges.get(self._mode, ("ℹ 系统提示", "ℹ Notification"))
                badge_txt = self._custom_badge or (zh_def if is_zh else en_def)
                detail_txt = self._custom_detail or ""
                self._badge_lbl.setText(badge_txt)
                self._hint_lbl.setText(detail_txt)
                self._hint_lbl.setVisible(bool(detail_txt))
                self._action_row.hide()
                self._btn_copy_w.hide()
                self._btn_copy_inv.hide()
                self._custom_action_row.setVisible(bool(self._custom_action_btns))
            return

        # 2. Trade / Whisper mode
        self._custom_action_row.hide()
        self._action_row.show()
        self._btn_copy_w.show()
        self._btn_copy_inv.show()
        self._quick_reply_row.show()
        trade = self._parsed_trade
        if trade is not None:
            direction = str(getattr(trade, "direction", "buy"))
            if direction == "buy":
                self._badge_lbl.setText("💰 买家求购 (WTB)" if is_zh else "💰 Buyer (WTB)")
            else:
                self._badge_lbl.setText("🛒 卖家出售 (WTS)" if is_zh else "🛒 Seller (WTS)")

            zh_name = str(getattr(trade, "item_name_zh", "") or "").strip()
            en_name = str(getattr(trade, "item_name_en", "") or "").strip()
            req_rank = getattr(trade, "requested_rank", None)
            req_sub = str(getattr(trade, "requested_subtype", "") or "").strip()
            qty = int(getattr(trade, "quantity", 1) or 1)
            offer = int(getattr(trade, "offer_platinum", 0) or 0)

            tags: List[str] = []
            if req_rank is not None:
                tags.append(f"R{req_rank}")
            if req_sub:
                tags.append(req_sub.capitalize())
            if qty > 1:
                tags.append(f"×{qty}")
            tag_suffix = f"  [{' · '.join(tags)}]" if tags else ""

            primary_name = (zh_name or en_name) if is_zh else (en_name or zh_name)
            self._trade_item_zh_lbl.setText(f"{primary_name}{tag_suffix}")
            self._trade_price_lbl.setText(f"{offer}p")
            if zh_name and en_name and zh_name.lower() != en_name.lower():
                secondary_name = en_name if is_zh else zh_name
                self._trade_item_en_lbl.setText(secondary_name)
                self._trade_item_en_lbl.show()
            else:
                self._trade_item_en_lbl.hide()
            self._trade_box.show()
            self._msg_lbl.hide()
            self._hint_lbl.hide()
        else:
            self._badge_lbl.setText("💬 收到私聊" if is_zh else "💬 Incoming Whisper")
            self._trade_box.hide()
            if self._raw_message:
                self._msg_lbl.setText(self._raw_message[:220])
                self._msg_lbl.show()
                self._hint_lbl.hide()
            else:
                self._msg_lbl.hide()
                self._hint_lbl.setText(
                    "玩家向你发起了游戏内私聊，点击下方快捷复制指令："
                    if is_zh
                    else "A player opened a private chat with you. Quick-copy commands:"
                )
                self._hint_lbl.show()

        # Price verification banner
        if self._price_check is not None:
            summary = (
                str(getattr(self._price_check, "summary_zh", "") or "")
                if is_zh
                else str(getattr(self._price_check, "summary_en", "") or "")
            )
            if summary:
                self._price_check_lbl.setText(summary)
                self._apply_price_check_style()
                self._price_check_lbl.show()
            else:
                self._price_check_lbl.hide()
            rref = (
                str(getattr(self._price_check, "rank_reference_zh", "") or "")
                if is_zh
                else str(getattr(self._price_check, "rank_reference_en", "") or "")
            )
            if rref:
                self._rank_ref_lbl.setText(rref)
                self._rank_ref_lbl.show()
            else:
                self._rank_ref_lbl.hide()
        else:
            self._price_check_lbl.hide()
            self._rank_ref_lbl.hide()

        # High-frequency trade slang notes
        if self._slang_notes:
            parts = [f"{tok} → {zh}" for tok, zh in self._slang_notes[:5]]
            prefix = "🔤 译注：" if is_zh else "🔤 Notes: "
            self._slang_lbl.setText(prefix + " · ".join(parts))
            self._slang_lbl.show()
        else:
            self._slang_lbl.hide()

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        self._theme_colors = resolve_theme_colors("custom", colors)
        self._tokens = resolve_safe_theme_tokens_from_colors(self._theme_colors)
        self._apply_theme()

    def set_font_size(self, px: int) -> None:
        self._font_size_px = clamp_overlay_font_size(px)
        self._apply_theme()
        if self.isVisible():
            self.adjustSize()
            if not self._managed:
                self._position_bottom_right()

    def set_language(self, lang: str) -> None:
        if lang in SUPPORTED_LANGS:
            self._lang = lang
            self._apply_theme()
            self._refresh_labels()
            if self.isVisible():
                self.adjustSize()
                if not self._managed:
                    self._position_bottom_right()

    def _present_popup(self) -> None:
        self._apply_theme()
        self._refresh_labels()
        self.adjustSize()
        if not self._managed:
            self._position_bottom_right()
        self.show()
        self.raise_()
        if sys.platform == "win32":
            try:
                user32 = ctypes.windll.user32
                hwnd = ctypes.c_void_p(int(self.winId()))
                user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)
            except Exception:
                pass
        elif sys.platform == "darwin":
            try:
                from src.macos_support import apply_macos_overlay_window_style

                apply_macos_overlay_window_style(int(self.winId()), click_through=False)
            except Exception:
                pass
        if not self._hovered:
            # Give slightly longer visibility when a tamper warning is displayed
            is_tamper = bool(
                self._price_check is not None
                and getattr(self._price_check, "status", "") == "mismatch"
            )
            base_dur = self._active_duration_ms if self._active_duration_ms is not None else self._auto_hide_ms
            dur = max(base_dur, 15000) if is_tamper else max(2000, int(base_dur))
            self._hide_timer.start(dur)

    def _rebuild_custom_actions(self, actions: Sequence[Tuple[str, Callable[[], None]]]) -> None:
        self._custom_action_row.setUpdatesEnabled(False)
        try:
            for old_btn in self._custom_action_btns:
                old_btn.hide()
                self._custom_action_lay.removeWidget(old_btn)
                old_btn.setParent(None)
                old_btn.deleteLater()
            self._custom_action_btns.clear()
            self._custom_actions = []
            fam = _ui_font_family(self._lang)
            meta_px = max(10, self._font_size_px - 1)
            for label, cb in list(actions)[:2]:
                clean_lbl = str(label or "").strip()
                if not clean_lbl or not callable(cb):
                    continue
                self._custom_actions.append((clean_lbl, cb))
                btn = QPushButton(clean_lbl, self._custom_action_row)
                btn.setObjectName("WhisperActionBtn")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn.setFont(_make_px_font(fam, meta_px, QFont.Weight.DemiBold))
                btn.clicked.connect(lambda _checked=False, _cb=cb: _cb())
                self._custom_action_lay.addWidget(btn, stretch=1)
                self._custom_action_btns.append(btn)
            self._custom_action_row.setVisible(bool(self._custom_action_btns))
        finally:
            self._custom_action_row.setUpdatesEnabled(True)

    def show_whisper(
        self,
        player_name: str,
        *,
        timestamp_str: Optional[str] = None,
        raw_message: str = "",
        parsed_trade: Optional[object] = None,
        price_check: Optional[object] = None,
        slang_notes: Sequence[Tuple[str, str]] = (),
        verify_request_id: int = 0,
    ) -> None:
        cleaned = (player_name or "").strip()
        if not cleaned:
            return
        self._mode = "whisper"
        self._active_duration_ms = None
        self._rebuild_custom_actions(())
        self._current_player = cleaned
        self._current_time_str = timestamp_str or datetime.now().strftime("%H:%M:%S")
        self._raw_message = (raw_message or "").strip()
        self._parsed_trade = parsed_trade
        self._price_check = price_check
        self._slang_notes = list(slang_notes) if slang_notes else (
            list(getattr(parsed_trade, "slang_notes", ())) if parsed_trade is not None else []
        )
        self._verify_request_id = int(verify_request_id)
        self._present_popup()

    def update_price_check(self, request_id: int, price_check: object) -> bool:
        """Silently refresh price verification status in-place after async WM order sync."""
        if int(request_id) != self._verify_request_id or self._mode != "whisper" or not self.isVisible():
            return False
        self._price_check = price_check
        self._apply_theme()
        self._refresh_labels()
        self.adjustSize()
        if not self._managed:
            self._position_bottom_right()
        return True

    def show_notification(
        self,
        title: str,
        detail: str = "",
        *,
        category: str = "info",
        badge_text: str = "",
        duration_ms: Optional[int] = None,
        actions: Sequence[Tuple[str, Callable[[], None]]] = (),
        timestamp_str: Optional[str] = None,
    ) -> None:
        """Display a unified dark-themed non-focus-stealing bottom-right notification toast."""
        cleaned_title = (title or "").strip()
        if not cleaned_title:
            return
        cat = (category or "info").strip().lower()
        valid_cats = {
            "arbitration_fav",
            "worldstate",
            "market_alert",
            "wishlist",
            "info",
            "system",
            "warning",
            "error",
        }
        self._mode = cat if cat in valid_cats else "info"
        if duration_ms is not None:
            self._active_duration_ms = max(2000, int(duration_ms))
        elif self._mode in ("arbitration_fav", "worldstate", "market_alert", "wishlist"):
            self._active_duration_ms = 8000
        else:
            self._active_duration_ms = 6500
        self._current_player = cleaned_title
        self._custom_badge = (badge_text or "").strip()
        self._custom_detail = (detail or "").strip()
        self._current_time_str = timestamp_str or datetime.now().strftime("%H:%M:%S")
        self._raw_message = ""
        self._parsed_trade = None
        self._price_check = None
        self._slang_notes = []
        self._verify_request_id = 0
        self._rebuild_custom_actions(actions)
        self._present_popup()

    def show_arbitration_alert(
        self,
        title: str,
        detail: str,
        *,
        badge_text: str = "",
        duration_ms: Optional[int] = None,
        actions: Sequence[Tuple[str, Callable[[], None]]] = (),
        timestamp_str: Optional[str] = None,
    ) -> None:
        """Display a non-focus-stealing bottom-right desktop popup for a favorite Arbitration."""
        self.show_notification(
            title,
            detail,
            category="arbitration_fav",
            badge_text=badge_text,
            duration_ms=duration_ms,
            actions=actions,
            timestamp_str=timestamp_str,
        )

    def show_squad_event(
        self,
        kind: str,
        player_name: str,
        *,
        timestamp_str: Optional[str] = None,
    ) -> None:
        """Display a lightweight bottom-right toast for squad invite / squad join / dojo visitor."""
        cleaned = (player_name or "").strip()
        if not cleaned:
            return
        self._mode = kind if kind in ("invite_received", "player_joined", "dojo_joined") else "player_joined"
        self._active_duration_ms = None
        self._rebuild_custom_actions(())
        self._current_player = cleaned
        self._current_time_str = timestamp_str or datetime.now().strftime("%H:%M:%S")
        self._raw_message = ""
        self._parsed_trade = None
        self._price_check = None
        self._slang_notes = []
        self._verify_request_id = 0
        self._present_popup()

    def _position_bottom_right(self) -> None:
        self.adjustSize()
        screen = _resolve_target_screen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        margin = 18
        x, y = clamp_window_to_screen(
            self,
            screen,
            geo.right() - self.width() - margin,
            geo.bottom() - self.height() - margin,
        )
        self.move(x, y)

    def _copy_to_clipboard(self, text: str, btn: QPushButton) -> None:
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(text)
        is_zh = self._lang in ("zh_CN", "zh_TW")
        btn.setText("✓ 已复制" if is_zh else "✓ Copied")
        self._copy_reset_timer.start(1400)

    def _copy_whisper_cmd(self) -> None:
        if self._mode == "player_joined":
            return
        if self._current_player:
            self._copy_to_clipboard(f"/w {self._current_player} ", self._btn_copy_w)

    def _copy_invite_cmd(self) -> None:
        if self._mode == "player_joined":
            return
        if self._current_player:
            self._copy_to_clipboard(f"/invite {self._current_player}", self._btn_copy_inv)

    def _copy_quick_reply(self, phrase: str, btn: QPushButton) -> None:
        if self._mode != "whisper" or not self._current_player:
            return
        self._copy_to_clipboard(f"/w {self._current_player} {phrase}", btn)

    def _on_auto_hide_timeout(self) -> None:
        if not self._hovered:
            was_vis = self.isVisible()
            self.hide()
            if was_vis:
                self.dismissed.emit(self)

    def dismiss(self) -> None:
        self._hide_timer.stop()
        self._copy_reset_timer.stop()
        was_vis = self.isVisible()
        self.hide()
        if was_vis:
            self.dismissed.emit(self)

    def enterEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hovered = True
        self._hide_timer.stop()
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:  # noqa: N802
        self._hovered = False
        if self.isVisible():
            base_dur = self._active_duration_ms if self._active_duration_ms is not None else self._auto_hide_ms
            self._hide_timer.start(min(4000, max(2000, int(base_dur))))
        super().leaveEvent(event)


class WhisperPopupManager:
    """Vertical-stacking manager for simultaneous Whisper / Squad / Dojo floating popups.

    Prevents overlapping notifications by allocating an independent `WhisperPopupWindow`
    per live event and stacking them upward from the bottom-right corner with `8px` spacing.
    When any popup expires or is manually dismissed, remaining active popups reflow smoothly
    to fill the gap without overlap.
    """

    STACK_GAP_PX: int = 8
    SCREEN_MARGIN_PX: int = 18
    MAX_ACTIVE_POPUPS: int = 6

    def __init__(
        self,
        *,
        lang: str = "zh_CN",
        font_size_px: int = DEFAULT_OVERLAY_FONT_PX,
        theme_colors: Optional[Dict[str, str]] = None,
        auto_hide_ms: int = 10000,
        parent: Optional[QWidget] = None,
    ) -> None:
        self._lang = lang if lang in SUPPORTED_LANGS else "zh_CN"
        self._font_size_px = clamp_overlay_font_size(font_size_px)
        self._theme_colors = resolve_theme_colors(DEFAULT_THEME_PRESET, theme_colors)
        self._auto_hide_ms = max(2000, int(auto_hide_ms))
        self._parent = parent
        self._active_popups: List[WhisperPopupWindow] = []

    @property
    def active_popups(self) -> List[WhisperPopupWindow]:
        return [p for p in self._active_popups if p.isVisible()]

    @property
    def current_player(self) -> str:
        alive = self.active_popups
        return alive[-1].current_player if alive else ""

    @property
    def current_mode(self) -> str:
        alive = self.active_popups
        return alive[-1].current_mode if alive else "whisper"

    def isVisible(self) -> bool:  # noqa: N802
        return any(p.isVisible() for p in self._active_popups)

    def _spawn_popup(self) -> WhisperPopupWindow:
        self._prune_hidden()
        while len(self._active_popups) >= self.MAX_ACTIVE_POPUPS:
            oldest = self._active_popups.pop(0)
            try:
                oldest.dismissed.disconnect(self._on_popup_dismissed)
            except Exception:
                pass
            oldest.dismiss()
            oldest.deleteLater()
        pop = WhisperPopupWindow(
            lang=self._lang,
            font_size_px=self._font_size_px,
            theme_colors=self._theme_colors,
            auto_hide_ms=self._auto_hide_ms,
            managed=True,
            parent=self._parent,
        )
        # Pre-position near bottom-right of target screen before first show() to avoid a 1-frame (0, 0) flash
        screen = _resolve_target_screen()
        geo = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        pop.move(
            max(geo.left() + 8, geo.right() - 420 - self.SCREEN_MARGIN_PX),
            max(geo.top() + 8, geo.bottom() - 140 - self.SCREEN_MARGIN_PX),
        )
        pop.dismissed.connect(self._on_popup_dismissed)
        self._active_popups.append(pop)
        return pop

    def _prune_hidden(self) -> None:
        kept: List[WhisperPopupWindow] = []
        for p in self._active_popups:
            if p.isVisible():
                kept.append(p)
            else:
                p.deleteLater()
        self._active_popups = kept

    def _on_popup_dismissed(self, pop: object) -> None:
        if isinstance(pop, WhisperPopupWindow):
            if pop in self._active_popups:
                self._active_popups.remove(pop)
            pop.deleteLater()
        self._relayout_stack()

    def _relayout_stack(self) -> None:
        self._prune_hidden()
        if not self._active_popups:
            return
        screen = _resolve_target_screen()
        geo = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        avail_h = max(120, geo.height() - self.SCREEN_MARGIN_PX - 8)

        # Measure every visible popup and evict oldest (FIFO) if total height would overflow screen top
        while len(self._active_popups) > 1:
            total_h = 0
            for idx, pop in enumerate(self._active_popups):
                pop.adjustSize()
                total_h += max(1, pop.height()) + (self.STACK_GAP_PX if idx > 0 else 0)
            if total_h <= avail_h:
                break
            oldest = self._active_popups.pop(0)
            try:
                oldest.dismissed.disconnect(self._on_popup_dismissed)
            except Exception:
                pass
            oldest.dismiss()
            oldest.deleteLater()

        cur_bottom = geo.bottom() - self.SCREEN_MARGIN_PX
        for pop in self._active_popups:
            pop.adjustSize()
            w = max(1, pop.width())
            h = max(1, pop.height())
            x = max(geo.left() + 8, geo.right() - w - self.SCREEN_MARGIN_PX)
            y = max(geo.top() + 8, cur_bottom - h)
            pop.move(x, y)
            cur_bottom = y - self.STACK_GAP_PX

    def show_whisper(
        self,
        player_name: str,
        *,
        timestamp_str: Optional[str] = None,
        raw_message: str = "",
        parsed_trade: Optional[object] = None,
        price_check: Optional[object] = None,
        slang_notes: Sequence[Tuple[str, str]] = (),
        verify_request_id: int = 0,
    ) -> Optional[WhisperPopupWindow]:
        cleaned = (player_name or "").strip()
        if not cleaned:
            return None
        pop = self._spawn_popup()
        pop.show_whisper(
            cleaned,
            timestamp_str=timestamp_str,
            raw_message=raw_message,
            parsed_trade=parsed_trade,
            price_check=price_check,
            slang_notes=slang_notes,
            verify_request_id=verify_request_id,
        )
        self._relayout_stack()
        return pop

    def show_notification(
        self,
        title: str,
        detail: str = "",
        *,
        category: str = "info",
        badge_text: str = "",
        duration_ms: Optional[int] = None,
        actions: Sequence[Tuple[str, Callable[[], None]]] = (),
        timestamp_str: Optional[str] = None,
    ) -> Optional[WhisperPopupWindow]:
        """Display any unified notification toast stacked in the bottom-right corner."""
        cleaned_title = (title or "").strip()
        if not cleaned_title:
            return None
        pop = self._spawn_popup()
        pop.show_notification(
            cleaned_title,
            detail,
            category=category,
            badge_text=badge_text,
            duration_ms=duration_ms,
            actions=actions,
            timestamp_str=timestamp_str,
        )
        self._relayout_stack()
        return pop

    def show_arbitration_alert(
        self,
        title: str,
        detail: str,
        *,
        badge_text: str = "",
        duration_ms: Optional[int] = None,
        actions: Sequence[Tuple[str, Callable[[], None]]] = (),
        timestamp_str: Optional[str] = None,
    ) -> Optional[WhisperPopupWindow]:
        return self.show_notification(
            title,
            detail,
            category="arbitration_fav",
            badge_text=badge_text,
            duration_ms=duration_ms,
            actions=actions,
            timestamp_str=timestamp_str,
        )

    def show_squad_event(
        self,
        kind: str,
        player_name: str,
        *,
        timestamp_str: Optional[str] = None,
    ) -> Optional[WhisperPopupWindow]:
        cleaned = (player_name or "").strip()
        if not cleaned:
            return None
        target_low = cleaned.lower()
        join_modes = ("player_joined", "dojo_joined")
        for existing in reversed(self._active_popups):
            if not existing.isVisible():
                continue
            ex_player = (existing.current_player or "").strip().lower()
            ex_mode = getattr(existing, "_mode", "")
            if ex_player == target_low and (
                ex_mode == kind or (ex_mode in join_modes and kind in join_modes)
            ):
                existing.show_squad_event(kind, cleaned, timestamp_str=timestamp_str)
                self._relayout_stack()
                return existing
        pop = self._spawn_popup()
        pop.show_squad_event(kind, cleaned, timestamp_str=timestamp_str)
        self._relayout_stack()
        return pop

    def update_price_check(self, request_id: int, price_check: object) -> bool:
        for pop in reversed(self._active_popups):
            if pop.update_price_check(request_id, price_check):
                self._relayout_stack()
                return True
        return False

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        self._theme_colors = resolve_theme_colors(DEFAULT_THEME_PRESET, colors)
        for pop in self._active_popups:
            pop.set_theme_colors(self._theme_colors)
        self._relayout_stack()

    def set_font_size(self, px: int) -> None:
        self._font_size_px = clamp_overlay_font_size(px)
        for pop in self._active_popups:
            pop.set_font_size(self._font_size_px)
        self._relayout_stack()

    def set_language(self, lang: str) -> None:
        if lang in SUPPORTED_LANGS:
            self._lang = lang
            for pop in self._active_popups:
                pop.set_language(lang)
            self._relayout_stack()

    def dismiss(self) -> None:
        popups = list(self._active_popups)
        self._active_popups.clear()
        for pop in popups:
            try:
                pop.dismissed.disconnect(self._on_popup_dismissed)
            except Exception:
                pass
            pop.dismiss()
            pop.setParent(None)
            pop.deleteLater()

    def shutdown(self) -> None:
        """Cleanly dismiss and release all active toast popups on app exit."""
        self.dismiss()
