"""Persistent click-through snip-to-price floating HUD overlay."""

from __future__ import annotations

import ctypes
import sys
from typing import Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QRect, Qt
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QWidget,
)

from src.i18n import SUPPORTED_LANGS
from src.overlays.base import (
    WorkingSpinnerWidget,
    _make_px_font,
    _resolve_target_screen,
    _ui_font_family,
    make_currency_icon_label,
    make_relic_rank_icon_label,
    make_vaulted_chest_label,
)
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    clamp_overlay_font_size,
    hex_to_rgba,
    resolve_safe_theme_tokens_from_colors,
    resolve_theme_colors,
)


class SnipPricePopupWindow(QWidget):
    """Persistent click-through floating HUD displaying Platinum & Ducat prices directly below each item's text.

    Stays visible indefinitely until dismissed via `ESC` (no auto-hide timer).
    When OCR bounding boxes (`box_norm_rect`) are available, each item's compact price badge
    is anchored directly underneath that item's text on screen; otherwise falls back to a
    compact card directly below the snipped rectangle.
    """

    def __init__(
        self,
        *,
        lang: str = "zh_CN",
        font_size_px: int = DEFAULT_OVERLAY_FONT_PX,
        theme_colors: Optional[Dict[str, str]] = None,
        hide_hotkey: str = "ESC",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = lang if lang in SUPPORTED_LANGS else "zh_CN"
        self._font_size_px = clamp_overlay_font_size(font_size_px)
        self._theme_colors = resolve_theme_colors(DEFAULT_THEME_PRESET, theme_colors)
        self._tokens = resolve_safe_theme_tokens_from_colors(self._theme_colors)
        self._hide_hotkey: str = self._format_hide_hotkey(hide_hotkey)
        self._last_matches: List[object] = []
        self._last_anchor_rect: Optional[QRect] = None
        self._last_elapsed_ms: float = 0.0
        self._last_error: Optional[str] = None
        self._is_loading: bool = False
        self._badge_widgets: List[QWidget] = []
        self._loading_spinner: Optional[WorkingSpinnerWidget] = None
        self._footer_lbl = QLabel("")
        self._footer_lbl.hide()

        self.setWindowTitle("RivenLensSnip")
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    @property
    def item_count(self) -> int:
        return len(self._last_matches)

    @property
    def badge_widgets(self) -> List[QWidget]:
        return list(self._badge_widgets)

    def _clear_children(self) -> None:
        if self._loading_spinner is not None:
            self._loading_spinner.stop()
            self._loading_spinner = None
        for w in self._badge_widgets:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        self._badge_widgets.clear()

    def _make_price_badge(
        self,
        m: object,
        *,
        multi: bool,
        include_name: bool = False,
    ) -> QFrame:
        t = self._tokens
        is_light = bool(t["is_light"])
        is_brutal = bool(t["is_paper_brutal"])
        bg = hex_to_rgba(t["bg_card"], 244)
        border = t["border"]
        text = t["text"]
        fam = _ui_font_family(self._lang)
        base_px = self._font_size_px
        icon_sz = max(13, base_px + 1)
        rank = int(getattr(m, "recommend_rank", 0) or 0)
        is_forma = bool(getattr(m, "is_forma", False))
        is_vaulted = bool(getattr(m, "is_vaulted", False))
        plat = getattr(m, "plat_price", None)
        duc = int(getattr(m, "ducats", 0) or 0)
        item_cat = str(getattr(m, "item_category", "prime") or "prime").lower()
        wm_status = str(getattr(m, "wm_price_status", "") or "").lower()
        wm_live = getattr(m, "wm_live_price", None)
        wm_rmax = getattr(m, "wm_max_rank_price", None)
        max_rank = getattr(m, "max_rank", None)
        relic_sub = str(getattr(m, "relic_subtype", "") or "").lower()
        is_zh = self._lang in ("zh_CN", "zh_TW")

        bd_col = (
            ("#D97706" if is_light else "#F5C542")
            if (multi and rank == 1)
            else (("#64748B" if is_light else "#CBD5E1") if (multi and rank == 2) else border)
        )
        if is_brutal:
            badge_border_css = (
                f"border: 2px solid {bd_col}; border-right: 3px solid {bd_col}; "
                f"border-bottom: 3px solid {bd_col}; border-radius: 2px;"
            )
        else:
            bd_w = "1.8px" if (multi and rank in (1, 2)) else "1.2px"
            badge_border_css = f"border: {bd_w} solid {bd_col}; border-radius: 7px;"

        badge = QFrame(self)
        badge.setObjectName("SnipPriceBadge")
        badge.setStyleSheet(
            f"""
            QFrame#SnipPriceBadge {{
                background-color: {bg};
                {badge_border_css}
            }}
            QLabel {{
                color: {text};
                background: transparent;
                border: none;
            }}
            """
        )
        rl = QHBoxLayout(badge)
        rl.setContentsMargins(7, 3, 7, 3)
        rl.setSpacing(5)

        if multi and rank in (1, 2):
            rl.addWidget(make_relic_rank_icon_label(rank, max(14, base_px + 2)))

        if include_name:
            disp = m.display_name(self._lang) if hasattr(m, "display_name") else str(m)
            nm_lbl = QLabel(disp)
            nm_lbl.setObjectName("SnipItemName")
            nm_lbl.setFont(_make_px_font(fam, max(10, base_px - 1), QFont.Weight.DemiBold))
            rl.addWidget(nm_lbl)

        # Non-Prime categories: Relic / Mod / Arcane (live Warframe.market pricing, no Ducats column)
        if item_cat in ("relic", "mod", "arcane"):
            if item_cat == "relic":
                sub_zh = {"radiant": "光辉", "flawless": "无暇", "exceptional": "优良"}.get(relic_sub, "遗物")
                sub_en = {"radiant": "Rad", "flawless": "Flaw", "exceptional": "Exc"}.get(relic_sub, "Relic")
                tag_txt, tag_col = (sub_zh if is_zh else sub_en), ("#6D28D9" if is_light else "#A78BFA")
            elif item_cat == "arcane":
                tag_txt, tag_col = ("赋能" if is_zh else "Arc"), t["success_text"]
            else:
                tag_txt, tag_col = "MOD", t["warning_text"]

            tag_lbl = QLabel(tag_txt)
            tag_lbl.setObjectName("SnipCatTag")
            tag_lbl.setFont(_make_px_font(fam, max(9, base_px - 2), QFont.Weight.Bold))
            tag_lbl.setStyleSheet(f"color: {tag_col}; background: transparent; border: none;")
            rl.addWidget(tag_lbl)

            if wm_status == "loading":
                st_lbl = QLabel("WM...")
                st_lbl.setObjectName("SnipPlatLabel")
                st_lbl.setFont(_make_px_font("Consolas", max(10, base_px - 1), QFont.Weight.DemiBold))
                st_lbl.setStyleSheet(f"color: {t['text_muted']}; background: transparent; border: none;")
                rl.addWidget(st_lbl)
            elif wm_status == "rate_limited":
                st_lbl = QLabel("限流" if is_zh else "429")
                st_lbl.setObjectName("SnipPlatLabel")
                st_lbl.setFont(_make_px_font(fam, max(10, base_px - 1)))
                st_lbl.setStyleSheet(f"color: {t['warning_text']}; background: transparent; border: none;")
                rl.addWidget(st_lbl)
            elif wm_status in ("no_orders", "error"):
                st_lbl = QLabel("无挂单" if (is_zh and wm_status == "no_orders") else "-")
                st_lbl.setObjectName("SnipPlatLabel")
                st_lbl.setFont(_make_px_font(fam, max(10, base_px - 1)))
                st_lbl.setStyleSheet(f"color: {t['text_muted']}; background: transparent; border: none;")
                rl.addWidget(st_lbl)
            else:
                p_col = t["warning_text"] if (multi and rank == 1) else t["info_text"]
                has_both_ranks = (
                    item_cat in ("mod", "arcane")
                    and isinstance(max_rank, int)
                    and max_rank > 0
                    and wm_live is not None
                    and wm_rmax is not None
                )
                if has_both_ranks:
                    rl.setContentsMargins(5, 2, 5, 2)
                    rl.setSpacing(3)
                    dual_px = max(9, base_px - 2) if multi else max(10, base_px - 1)
                    dual_icon = max(12, icon_sz - 1) if multi else icon_sz
                    r0_lbl = QLabel(f"{'0级' if is_zh else 'R0'}{'' if multi else ' '}{int(round(wm_live))}")
                    r0_lbl.setObjectName("SnipPlatLabel")
                    r0_lbl.setFont(_make_px_font("Consolas", dual_px, QFont.Weight.Bold))
                    r0_lbl.setStyleSheet(f"color: {p_col}; background: transparent; border: none;")
                    rl.addWidget(r0_lbl)
                    rl.addWidget(make_currency_icon_label("platinum", dual_icon))

                    sep = QLabel("|")
                    sep.setFont(_make_px_font("Consolas", dual_px))
                    sep.setStyleSheet(f"color: {t['text_muted']}; background: transparent; border: none;")
                    rl.addWidget(sep)

                    rm_lbl = QLabel(f"{'满' if is_zh else 'Max'}{'' if multi else ' '}{int(round(wm_rmax))}")
                    rm_lbl.setObjectName("SnipMaxRankPlatLabel")
                    rm_lbl.setFont(_make_px_font("Consolas", dual_px, QFont.Weight.Bold))
                    rm_lbl.setStyleSheet(f"color: {t['warning_text']}; background: transparent; border: none;")
                    rl.addWidget(rm_lbl)
                    rl.addWidget(make_currency_icon_label("platinum", dual_icon))
                elif item_cat in ("mod", "arcane") and wm_live is None and wm_rmax is not None:
                    rm_lbl = QLabel(f"{'满' if is_zh else 'Max'} {int(round(wm_rmax))}")
                    rm_lbl.setObjectName("SnipPlatLabel")
                    rm_lbl.setFont(_make_px_font("Consolas", base_px, QFont.Weight.Bold))
                    rm_lbl.setStyleSheet(f"color: {t['warning_text']}; background: transparent; border: none;")
                    rl.addWidget(rm_lbl)
                    rl.addWidget(make_currency_icon_label("platinum", icon_sz))
                else:
                    eff_p = wm_live if wm_live is not None else plat
                    p_str = f"{int(round(eff_p))}" if eff_p is not None else "-"
                    p_lbl = QLabel(p_str)
                    p_lbl.setObjectName("SnipPlatLabel")
                    p_lbl.setFont(_make_px_font("Consolas", base_px, QFont.Weight.Bold))
                    p_lbl.setStyleSheet(
                        f"color: {p_col if eff_p is not None else t['text_muted']}; background: transparent; border: none;"
                    )
                    rl.addWidget(p_lbl)
                    rl.addWidget(make_currency_icon_label("platinum", icon_sz))

            badge.adjustSize()
            return badge

        eff_prime_plat = wm_live if (wm_status == "live" and wm_live is not None) else plat
        if not is_forma and eff_prime_plat is not None:
            p_str = f"{int(round(eff_prime_plat))}"
            p_col = t["warning_text"] if (multi and rank == 1) else t["info_text"]
        else:
            p_str = "-"
            p_col = t["text_muted"]
        p_lbl = QLabel(p_str)
        p_lbl.setObjectName("SnipPlatLabel")
        p_lbl.setFont(_make_px_font("Consolas", base_px, QFont.Weight.Bold))
        p_lbl.setStyleSheet(f"color: {p_col}; background: transparent; border: none;")
        rl.addWidget(p_lbl)
        rl.addWidget(make_currency_icon_label("platinum", icon_sz))

        sep = QLabel("|")
        sep.setFont(_make_px_font("Consolas", max(10, base_px - 1)))
        sep.setStyleSheet(f"color: {t['text_muted']}; background: transparent; border: none;")
        rl.addWidget(sep)

        if not is_forma and duc > 0:
            d_str = f"{duc}"
            d_col = t["warning_text"] if getattr(m, "is_best_ducats", False) else t["text"]
        else:
            d_str = "-"
            d_col = t["text_muted"]
        d_lbl = QLabel(d_str)
        d_lbl.setObjectName("SnipDucatLabel")
        d_lbl.setFont(_make_px_font("Consolas", max(10, base_px - 1), QFont.Weight.Bold))
        d_lbl.setStyleSheet(f"color: {d_col}; background: transparent; border: none;")
        rl.addWidget(d_lbl)
        rl.addWidget(make_currency_icon_label("ducats", icon_sz))

        if not is_forma and is_vaulted:
            rl.addWidget(make_vaulted_chest_label(max(14, base_px + 2)))

        from src.relic_prices import should_convert_to_ducats

        is_evergreen = bool(getattr(m, "is_evergreen_junk", False))
        is_high_dp = not is_forma and should_convert_to_ducats(
            duc,
            eff_prime_plat,
            is_vaulted=is_vaulted,
            is_evergreen=is_evergreen,
        )
        if not is_forma and is_high_dp:
            if is_evergreen:
                tag_txt = "垃圾" if is_zh else "Junk"
                tag_fg, tag_bg, tag_bd = t["text_muted"], hex_to_rgba(t["bg_elevated"], 235), t["border_card"]
            else:
                tag_txt = "换杜卡" if is_zh else "Ducats"
                tag_fg, tag_bg, tag_bd = (
                    t["warning_text"],
                    hex_to_rgba(t["warning_text"], 26 if is_light else 44),
                    t["warning_text"],
                )
            dp_lbl = QLabel(tag_txt)
            dp_lbl.setObjectName("SnipDucanatorPill")
            dp_lbl.setFont(_make_px_font(fam, max(8, base_px - 3), QFont.Weight.Bold))
            dp_lbl.setStyleSheet(
                f"color: {tag_fg}; background-color: {tag_bg};"
                f"border: 1px solid {tag_bd}; border-radius: {'2px' if is_brutal else '4px'}; padding: 0px 3px;"
            )
            rl.addWidget(dp_lbl)

        badge.adjustSize()
        return badge

    def _make_hint_pill(self, text_str: str, *, is_error: bool = False) -> QFrame:
        t = self._tokens
        is_brutal = bool(t["is_paper_brutal"])
        bg = hex_to_rgba(t["bg_card"], 244)
        fg = t["danger_text"] if is_error else t["accent_text"]
        bd = t["danger_text"] if is_error else t["border"]
        fam = _ui_font_family(self._lang)
        meta_px = max(10, self._font_size_px - 1)
        pill = QFrame(self)
        pill.setObjectName("SnipHintPill")
        pill.setStyleSheet(
            f"""
            QFrame#SnipHintPill {{
                background-color: {bg};
                border: {'2px' if is_brutal else '1.4px'} solid {bd};
                border-radius: {'2px' if is_brutal else '7px'};
            }}
            QLabel {{
                color: {fg};
                background: transparent;
                border: none;
            }}
            """
        )
        pl = QHBoxLayout(pill)
        pl.setContentsMargins(10, 4, 10, 4)
        pl.setSpacing(6)
        lbl = QLabel(text_str)
        lbl.setFont(_make_px_font(fam, meta_px, QFont.Weight.Bold))
        pl.addWidget(lbl)
        pill.adjustSize()
        return pill

    def _setup_canvas_for_anchor(self, anchor_rect: Optional[QRect]) -> Tuple[QRect, int, int]:
        screen = None
        if anchor_rect is not None and anchor_rect.isValid():
            screen = QApplication.screenAt(anchor_rect.center())
        if screen is None:
            screen = _resolve_target_screen()
        geo = screen.availableGeometry() if screen is not None else QRect(0, 0, 1920, 1080)
        if anchor_rect is not None and anchor_rect.isValid():
            ar = QRect(anchor_rect)
        else:
            ar = QRect(geo.left() + 200, geo.top() + 140, 480, 260)

        pad_l, pad_r, pad_t, pad_b = 64, 64, 42, 96
        canvas = QRect(
            max(geo.left(), ar.left() - pad_l),
            max(geo.top(), ar.top() - pad_t),
            min(geo.right(), ar.right() + pad_r) - max(geo.left(), ar.left() - pad_l) + 1,
            min(geo.bottom(), ar.bottom() + pad_b) - max(geo.top(), ar.top() - pad_t) + 1,
        )
        canvas = canvas.intersected(geo)
        if not canvas.isValid():
            canvas = geo
        self.setGeometry(canvas)
        return ar, ar.left() - canvas.left(), ar.top() - canvas.top()

    @staticmethod
    def _format_hide_hotkey(hide_hotkey: Optional[str]) -> str:
        raw = str(hide_hotkey or "").strip()
        return raw.upper() if raw else "ESC"

    @property
    def hide_hotkey(self) -> str:
        return self._hide_hotkey

    def set_hide_hotkey(self, hide_hotkey: Optional[str]) -> None:
        formatted = self._format_hide_hotkey(hide_hotkey)
        if formatted == self._hide_hotkey:
            return
        self._hide_hotkey = formatted
        self._rerender_visible()

    def _rerender_visible(self) -> None:
        if not self.isVisible():
            return
        if self._is_loading:
            self.show_loading(self._last_anchor_rect)
        elif self._last_error is not None:
            self.show_error(self._last_error, anchor_rect=self._last_anchor_rect)
        else:
            self.show_results(self._last_matches, anchor_rect=self._last_anchor_rect, elapsed_ms=self._last_elapsed_ms)

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        self._theme_colors = resolve_theme_colors("custom", colors)
        self._tokens = resolve_safe_theme_tokens_from_colors(self._theme_colors)
        self._rerender_visible()

    def set_font_size(self, px: int) -> None:
        self._font_size_px = clamp_overlay_font_size(px)
        self._rerender_visible()

    def set_language(self, lang: str) -> None:
        if lang in SUPPORTED_LANGS:
            self._lang = lang
            self._rerender_visible()

    def show_loading(self, anchor_rect: Optional[QRect] = None) -> None:
        self._last_anchor_rect = QRect(anchor_rect) if isinstance(anchor_rect, QRect) else None
        self._last_matches = []
        self._last_error = None
        self._is_loading = True
        self._clear_children()
        is_zh = self._lang in ("zh_CN", "zh_TW")
        ar, ox, oy = self._setup_canvas_for_anchor(self._last_anchor_rect)

        t = self._tokens
        is_brutal = bool(t["is_paper_brutal"])
        bg = hex_to_rgba(t["bg_card"], 244)
        border = t["border"]
        fam = _ui_font_family(self._lang)
        pill = QFrame(self)
        pill.setObjectName("SnipLoadingPill")
        pill.setStyleSheet(
            f"QFrame#SnipLoadingPill {{ background-color: {bg}; "
            f"border: {'2px' if is_brutal else '1.5px'} solid {border}; "
            f"border-radius: {'2px' if is_brutal else '8px'}; }}"
        )
        rl = QHBoxLayout(pill)
        rl.setContentsMargins(10, 6, 10, 6)
        rl.setSpacing(8)
        spinner = WorkingSpinnerWidget(size_px=max(16, self._font_size_px + 5), color_hex=t["text"])
        self._loading_spinner = spinner
        rl.addWidget(spinner)
        lbl = QLabel(
            "正在识别物品并连接 WM 实时价格..." if is_zh else "Recognizing items & querying WM live prices..."
        )
        lbl.setFont(_make_px_font(fam, self._font_size_px, QFont.Weight.DemiBold))
        lbl.setStyleSheet(f"color: {t['text']}; background: transparent; border: none;")
        rl.addWidget(lbl)
        pill.adjustSize()
        px = max(4, min(self.width() - pill.width() - 4, ox + (ar.width() - pill.width()) // 2))
        py = max(4, min(self.height() - pill.height() - 4, oy + (ar.height() - pill.height()) // 2))
        pill.move(px, py)
        pill.show()
        self._badge_widgets.append(pill)
        spinner.start()
        self._present_topmost()

    def show_results(
        self,
        matches: Sequence[object],
        *,
        anchor_rect: Optional[QRect] = None,
        elapsed_ms: float = 0.0,
    ) -> None:
        self._is_loading = False
        self._last_error = None
        self._last_matches = list(matches)
        if isinstance(anchor_rect, QRect):
            self._last_anchor_rect = QRect(anchor_rect)
        self._last_elapsed_ms = float(elapsed_ms or 0.0)
        self._clear_children()

        is_zh = self._lang in ("zh_CN", "zh_TW")
        ar, ox, oy = self._setup_canvas_for_anchor(self._last_anchor_rect)

        total_plat = 0.0
        total_ducats = 0
        any_loading_wm = False
        any_live_wm = False
        for m in self._last_matches:
            st = str(getattr(m, "wm_price_status", "") or "").lower()
            if st == "loading":
                any_loading_wm = True
            elif st == "live":
                any_live_wm = True
            if not getattr(m, "is_forma", False):
                p = getattr(m, "wm_live_price", None)
                if p is None:
                    p = getattr(m, "plat_price", None)
                if p is not None and p > 0:
                    total_plat += float(p)
                d = int(getattr(m, "ducats", 0) or 0)
                if d > 0:
                    total_ducats += d

        if len(self._last_matches) >= 2 and (total_plat > 0 or total_ducats > 0):
            if total_ducats > 0:
                self._footer_lbl.setText(
                    f"合计：{int(round(total_plat))} 白金 · {total_ducats} 杜卡"
                    if is_zh
                    else f"Total: {int(round(total_plat))} Plat · {total_ducats} Ducats"
                )
            else:
                self._footer_lbl.setText(
                    f"合计：{int(round(total_plat))} 白金"
                    if is_zh
                    else f"Total: {int(round(total_plat))} Plat"
                )
        else:
            self._footer_lbl.setText("")

        hk = self._hide_hotkey
        if not self._last_matches:
            pill = self._make_hint_pill(
                f"🔍 未匹配到 Prime / 遗物 / MOD / 赋能 · 按 {hk} 关闭"
                if is_zh
                else f"🔍 No Prime / Relic / Mod / Arcane matched · Press {hk} to close",
                is_error=False,
            )
            px = max(4, min(self.width() - pill.width() - 4, ox + (ar.width() - pill.width()) // 2))
            py = max(4, min(self.height() - pill.height() - 4, oy + ar.height() + 4))
            pill.move(px, py)
            pill.show()
            self._badge_widgets.append(pill)
            self._present_topmost()
            return

        # Compact top hint pill reminding user the configured hide hotkey closes this persistent HUD
        sum_part = f" · {self._footer_lbl.text()}" if self._footer_lbl.text() else ""
        wm_part = (
            (" · WM实时查询中..." if is_zh else " · WM live...")
            if any_loading_wm
            else ((" · WM前5均价" if is_zh else " · WM Top5 Avg") if any_live_wm else "")
        )
        hdr_txt = (
            f"🔍 截图查价 ({len(self._last_matches)} 项{sum_part}{wm_part}) · 按 {hk} 关闭"
            if is_zh
            else f"🔍 Snip Prices ({len(self._last_matches)}{sum_part}{wm_part}) · Press {hk} to close"
        )
        hdr_pill = self._make_hint_pill(hdr_txt)
        hx = max(4, min(self.width() - hdr_pill.width() - 4, ox + (ar.width() - hdr_pill.width()) // 2))
        hy = max(2, oy - hdr_pill.height() - 6)
        hdr_pill.move(hx, hy)
        hdr_pill.show()
        self._badge_widgets.append(hdr_pill)

        multi = len(self._last_matches) >= 2
        placed_rects: List[QRect] = [hdr_pill.geometry()]
        fallback_items: List[object] = []

        for m in self._last_matches:
            bnr = getattr(m, "box_norm_rect", None)
            if isinstance(bnr, (tuple, list)) and len(bnr) == 4:
                rx0, ry0, rx1, ry1 = (float(v) for v in bnr)
                badge = self._make_price_badge(m, multi=multi, include_name=False)
                bw, bh = badge.width(), badge.height()
                cx = ox + int(round(((rx0 + rx1) * 0.5) * ar.width()))
                text_bottom = oy + int(round(ry1 * ar.height()))
                bx = max(4, min(self.width() - bw - 4, cx - bw // 2))
                by = max(4, min(self.height() - bh - 4, text_bottom + 3))
                # Nudge vertically if overlapping an already-placed badge
                cand = QRect(bx, by, bw, bh)
                for _ in range(4):
                    if not any(cand.intersects(pr) for pr in placed_rects):
                        break
                    by = min(self.height() - bh - 4, by + bh + 3)
                    cand = QRect(bx, by, bw, bh)
                badge.move(bx, by)
                badge.show()
                self._badge_widgets.append(badge)
                placed_rects.append(badge.geometry())
            else:
                fallback_items.append(m)

        # Fallback: items without OCR bboxes stack neatly right below the snipped rectangle
        cur_y = min(self.height() - 32, oy + ar.height() + 4)
        for m in fallback_items:
            badge = self._make_price_badge(m, multi=multi, include_name=True)
            bw, bh = badge.width(), badge.height()
            bx = max(4, min(self.width() - bw - 4, ox + (ar.width() - bw) // 2))
            if cur_y + bh > self.height() - 4:
                self.resize(self.width(), cur_y + bh + 8)
            badge.move(bx, cur_y)
            badge.show()
            self._badge_widgets.append(badge)
            cur_y += bh + 4

        self._present_topmost()

    def show_error(self, message: str, *, anchor_rect: Optional[QRect] = None) -> None:
        self._is_loading = False
        self._last_matches = []
        self._last_error = str(message)
        if isinstance(anchor_rect, QRect):
            self._last_anchor_rect = QRect(anchor_rect)
        self._clear_children()
        ar, ox, oy = self._setup_canvas_for_anchor(self._last_anchor_rect)
        pill = self._make_hint_pill(f"⚠ {message} · {self._hide_hotkey}", is_error=True)
        px = max(4, min(self.width() - pill.width() - 4, ox + (ar.width() - pill.width()) // 2))
        py = max(4, min(self.height() - pill.height() - 4, oy + ar.height() + 4))
        pill.move(px, py)
        pill.show()
        self._badge_widgets.append(pill)
        self._present_topmost()

    def _present_topmost(self) -> None:
        self.show()
        self.raise_()
        if sys.platform == "win32":
            try:
                user32 = ctypes.windll.user32
                hwnd = ctypes.c_void_p(int(self.winId()))
                GWL_EXSTYLE = -20
                WS_EX_LAYERED = 0x00080000
                WS_EX_TRANSPARENT = 0x00000020
                WS_EX_NOACTIVATE = 0x08000000
                cur = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                user32.SetWindowLongW(
                    hwnd, GWL_EXSTYLE, cur | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE
                )
                user32.SetWindowPos(hwnd, ctypes.c_void_p(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010 | 0x0040)
            except Exception:
                pass
        elif sys.platform == "darwin":
            try:
                from src.macos_support import apply_macos_overlay_window_style

                apply_macos_overlay_window_style(int(self.winId()), click_through=True)
            except Exception:
                pass

    def dismiss(self) -> None:
        self._is_loading = False
        self._clear_children()
        self.hide()
