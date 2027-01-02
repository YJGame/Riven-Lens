"""Independent draggable Void Relic (开核桃) horizontal reward pricing overlay window."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel

from src.i18n import I18N, SUPPORTED_LANGS
from src.overlays.base import (
    DraggableOverlayBase,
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
    clamp_overlay_font_size,
    hex_to_rgba,
)


class RelicRewardsOverlayWindow(DraggableOverlayBase):
    """Independent draggable Void Relic (开核桃) horizontal price strip floated ABOVE reward items.

    Displays ONLY compact Platinum & Ducat prices (with icons placed AFTER numbers,
    no 'P'/'D' suffixes and no blocking headers/item lists) directly above the
    1~4 reward selection cards so the player can pick rewards unobstructed.
    """

    def __init__(
        self,
        *,
        click_through: bool = True,
        lang: str = "zh_CN",
        font_size_px: int = DEFAULT_OVERLAY_FONT_PX,
        pos_x_ratio: Optional[float] = None,
        pos_y_ratio: Optional[float] = None,
        width_ratio: Optional[float] = None,
        height_ratio: Optional[float] = None,
        theme_colors: Optional[Dict[str, str]] = None,
    ) -> None:
        super().__init__(
            window_key="relic",
            click_through=click_through,
            lang=lang,
            font_size_px=font_size_px,
            pos_x_ratio=pos_x_ratio,
            pos_y_ratio=pos_y_ratio,
            width_ratio=width_ratio,
            height_ratio=height_ratio,
            default_anchor=(0.24, 0.14),
            drag_banner_key="drag_banner_relic",
            theme_colors=theme_colors,
        )
        self._min_resize_w = 240
        self._max_resize_w = 1860
        self._min_resize_h = 46
        self._max_resize_h = 260
        self._last_items: List[object] = []
        self._last_elapsed_ms: Optional[float] = None
        self._anchor_ratios: Optional[Tuple[float, float, float, float]] = None
        self._row_widgets: List[QFrame] = []
        self._last_full_4card_width: int = 0
        self._loading_spinner: Optional[WorkingSpinnerWidget] = None
        self._is_drag_preview: bool = False
        self._build_relic_ui()

    def _build_relic_ui(self) -> None:
        self._box = QFrame()
        self._box.setObjectName("RelicStrip")
        self._box.setStyleSheet(
            f"""
            QFrame#RelicStrip {{
                background: transparent;
                border: none;
            }}
            QLabel {{ color: {self._tokens['text']}; background: transparent; border: none; }}
            """
        )
        self._rows_container = QHBoxLayout(self._box)
        self._rows_container.setContentsMargins(0, 0, 0, 0)
        self._rows_container.setSpacing(12)
        self._shell_layout.addWidget(self._box)

    def _clear_rows(self) -> None:
        if self._loading_spinner is not None:
            self._loading_spinner.stop()
            self._loading_spinner = None
        self._row_widgets.clear()
        while self._rows_container.count():
            item = self._rows_container.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()

    def _apply_custom_size_px(self, target_w: int, target_h: Optional[int] = None) -> None:
        pad_w = 14 if self._drag_unlocked else 0
        inner_w = max(220, int(target_w) - pad_w)
        self._box.setMinimumWidth(inner_w)
        self._box.setMaximumWidth(inner_w)
        if target_h is not None:
            banner_h = (self._drag_banner.sizeHint().height() + 20) if self._drag_unlocked else 0
            card_h = max(34, int(target_h) - banner_h)
            for cw in self._row_widgets:
                cw.setMinimumHeight(card_h)

    def _on_size_reset(self) -> None:
        self._box.setMinimumWidth(0)
        self._box.setMaximumWidth(16777215)
        for cw in self._row_widgets:
            cw.setMinimumHeight(0)

    def show_relic_loading(
        self,
        anchor_ratios: Optional[Tuple[float, float, float, float]] = None,
        is_auto: bool = False,
    ) -> None:
        """Display animated Warframe working spinner immediately after capture while OCR runs."""
        if anchor_ratios is not None:
            self._anchor_ratios = anchor_ratios
        self._is_drag_preview = False
        self._clear_rows()
        lang = self._lang
        fam = _ui_font_family(lang)
        base_px = self._font_size_px
        t = self._tokens
        is_brutal = bool(t["is_paper_brutal"])
        bg_card = hex_to_rgba(t["bg_card"], 244)
        border = t["border"]

        self._box.setMinimumWidth(0)
        self._box.setMaximumWidth(520)
        card = QFrame()
        card.setObjectName("RelicLoadingCard")
        card.setStyleSheet(
            f"""
            QFrame#RelicLoadingCard {{
                background-color: {bg_card};
                border: {'2px' if is_brutal else '1.5px'} solid {border};
                border-radius: {'2px' if is_brutal else '9px'};
            }}
            """
        )
        lay = QHBoxLayout(card)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(9)
        spinner = WorkingSpinnerWidget(size_px=max(18, base_px + 7), color_hex=t["text"])
        self._loading_spinner = spinner
        lay.addWidget(spinner)
        lbl = QLabel(I18N.t("f9_working_relic_auto" if is_auto else "f9_working_relic", lang))
        lbl.setFont(_make_px_font(fam, base_px, QFont.Weight.DemiBold))
        lbl.setStyleSheet(f"color: {t['text']}; background: transparent; border: none;")
        lay.addWidget(lbl)
        self._rows_container.addWidget(card)
        spinner.start()
        self.apply_position()
        self.force_topmost()

    @property
    def row_count(self) -> int:
        return len(self._row_widgets)

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        super().set_theme_colors(colors)
        self._box.setStyleSheet(
            f"""
            QFrame#RelicStrip {{
                background: transparent;
                border: none;
            }}
            QLabel {{ color: {self._tokens['text']}; background: transparent; border: none; }}
            """
        )
        if self.isVisible():
            if self._is_drag_preview:
                self.show_drag_preview()
            elif self._last_items is not None:
                self.show_relic_rewards(
                    self._last_items,
                    elapsed_ms=self._last_elapsed_ms,
                    anchor_ratios=self._anchor_ratios,
                )

    def set_language(self, lang: str) -> None:
        if lang in SUPPORTED_LANGS:
            self._lang = lang
            self._drag_banner.setText(I18N.t(self._drag_banner_key, lang))
            if self.isVisible() and self._last_items is not None:
                self.show_relic_rewards(
                    self._last_items,
                    elapsed_ms=self._last_elapsed_ms,
                    anchor_ratios=self._anchor_ratios,
                )

    def set_font_size(self, px: int) -> None:
        self._font_size_px = clamp_overlay_font_size(px)
        if self.isVisible():
            self.show_relic_rewards(
                self._last_items,
                elapsed_ms=self._last_elapsed_ms,
                anchor_ratios=self._anchor_ratios,
            )

    def clear_relic(self) -> None:
        self._is_drag_preview = False
        self._clear_rows()
        self.hide()

    def show_drag_preview(self) -> None:
        """Display a realistic 4-item Void Relic price strip during Drag Mode."""
        from src.relic_prices import RelicRewardMatch

        saved_items = list(self._last_items)
        saved_elapsed = self._last_elapsed_ms
        saved_anchor = self._anchor_ratios
        sample_items = [
            RelicRewardMatch(raw_text="Glaive Prime Blueprint", matched_zh="战刃 Prime 蓝图", matched_en="Glaive Prime Blueprint", plat_price=95, ducats=100, is_vaulted=True, recommend_rank=1),
            RelicRewardMatch(raw_text="Wisp Prime Chassis", matched_zh="Wisp Prime 机体", matched_en="Wisp Prime Chassis", plat_price=28, ducats=45, is_vaulted=False, recommend_rank=2),
            RelicRewardMatch(raw_text="Burston Prime Receiver", matched_zh="伯斯顿 Prime 枪机", matched_en="Burston Prime Receiver", plat_price=12, ducats=45, is_vaulted=False),
            RelicRewardMatch(raw_text="Forma Blueprint", matched_zh="Forma 蓝图", matched_en="Forma Blueprint", plat_price=None, ducats=0, is_forma=True),
        ]
        self.show_relic_rewards(sample_items)
        self._last_items = saved_items
        self._last_elapsed_ms = saved_elapsed
        self._anchor_ratios = saved_anchor
        self._is_drag_preview = True

    def clear_drag_preview(self) -> None:
        if self._is_drag_preview:
            self._is_drag_preview = False
            if self._last_items:
                self.show_relic_rewards(
                    self._last_items,
                    elapsed_ms=self._last_elapsed_ms,
                    anchor_ratios=self._anchor_ratios,
                )
            else:
                self._clear_rows()
                self.hide()

    def apply_position(self) -> None:
        """Align horizontally with the Void Relic ROI and float directly ABOVE the reward cards."""
        self._shell_layout.activate()
        self._outer.activate()
        self._shell_frame.adjustSize()
        self.adjustSize()
        hint = self.sizeHint()
        if hint.isValid():
            self.resize(hint)

        screen = _resolve_target_screen() or self.screen()
        if screen is None:
            return

        # If user manually dragged & saved a custom position, respect it.
        # When <= 3 reward cards are detected, automatically center the narrower strip
        # around the saved 4-card horizontal center so it aligns over Warframe's centered cards!
        n_cards = len(self._row_widgets)
        if self._pos_x_ratio is not None and self._pos_y_ratio is not None:
            geo = screen.availableGeometry()
            saved_x = geo.left() + int(round(self._pos_x_ratio * geo.width()))
            y = geo.top() + int(round(self._pos_y_ratio * geo.height()))
            if not self._drag_unlocked and 1 <= n_cards <= 3:
                if self._last_full_4card_width > 0:
                    ref_4_w = self._last_full_4card_width
                else:
                    custom_w, _ = self._resolved_custom_size_px()
                    ref_4_w = custom_w if custom_w is not None else int(round(self.width() * (4.0 / n_cards)))
                saved_center_x = saved_x + ref_4_w // 2
                x = saved_center_x - self.width() // 2
            else:
                x = saved_x
            x, y = self._clamp_to_screen(x, y, screen=screen)
            self.move(x, y)
            return

        # Default: anchor directly ABOVE the calibrated `relic_rewards` ROI without blocking items!
        # Automatically scales width & horizontal centering for 1, 2, 3, or 4 recognized relics!
        if self._anchor_ratios is not None:
            geo = screen.geometry()
            rx, ry, rw, rh = self._anchor_ratios
            roi_x = geo.left() + int(round(rx * geo.width()))
            roi_y = geo.top() + int(round(ry * geo.height()))
            roi_w = max(240, int(round(rw * geo.width())))
            roi_h = max(40, int(round(rh * geo.height())))

            clamped_n = max(1, min(4, n_cards)) if n_cards > 0 else 1
            # Warframe keeps each reward card a fixed ~1/4 of the 4-slot ROI width whether N=1,2,3, or 4
            single_slot_w = roi_w / 4.0
            items_top = roi_y if roi_h >= single_slot_w * 0.65 else (roi_y + roi_h - int(round(single_slot_w * 1.05)))

            desired_w = int(round(single_slot_w * clamped_n)) if self._row_widgets else min(460, roi_w)
            target_w = max(self.sizeHint().width(), min(desired_w, roi_w, geo.width() - 24))
            if target_w != self.width():
                self.setFixedWidth(target_w)
                self.adjustSize()
                self.setMinimumWidth(0)
                self.setMaximumWidth(16777215)
                self.resize(target_w, self.sizeHint().height())

            # Align horizontally over the exact recognized relic columns (1, 2, 3, or 4 centered)
            col_ratios = [
                float(getattr(it, "column_center_x_ratio"))
                for it in self._last_items[:4]
                if getattr(it, "column_center_x_ratio", None) is not None
            ]
            if col_ratios:
                mid_ratio = (min(col_ratios) + max(col_ratios)) / 2.0
                if 1 <= n_cards <= 3 and abs(mid_ratio - 0.5) <= 0.08:
                    center_x = roi_x + roi_w // 2
                else:
                    center_x = roi_x + int(round(mid_ratio * roi_w))
            else:
                center_x = roi_x + roi_w // 2

            x = center_x - self.width() // 2
            y = items_top - self.height() - 10
            x, y = self._clamp_to_screen(x, y, screen=screen)
            self.move(x, y)
            return

        # Fallback without custom pos or ROI anchor: always center horizontally on screen!
        geo = screen.availableGeometry()
        x = geo.left() + (geo.width() - self.width()) // 2
        y = geo.top() + int(round(self._default_anchor[1] * geo.height()))
        x, y = self._clamp_to_screen(x, y, screen=screen)
        self.move(x, y)

    def show_relic_rewards(
        self,
        reward_items: Sequence[object],
        elapsed_ms: Optional[float] = None,
        anchor_ratios: Optional[Tuple[float, float, float, float]] = None,
    ) -> None:
        from src.relic_prices import RelicRewardMatch

        self._last_items = list(reward_items)
        self._last_elapsed_ms = elapsed_ms
        self._is_drag_preview = False
        if anchor_ratios is not None:
            self._anchor_ratios = anchor_ratios
        lang = self._lang
        fam = _ui_font_family(lang)
        base_px = self._font_size_px
        note_px = max(9, base_px - 1)
        icon_sz = max(15, base_px + 4)

        self._drag_banner.setFont(_make_px_font(fam, note_px, QFont.Weight.Bold))
        self._clear_rows()

        matches: List[RelicRewardMatch] = []
        for item in reward_items:
            if isinstance(item, RelicRewardMatch):
                matches.append(item)
            elif isinstance(item, str) and item.strip():
                matches.append(
                    RelicRewardMatch(
                        raw_text=item.strip(),
                        matched_zh=item.strip(),
                        matched_en=item.strip(),
                        plat_price=None,
                        ducats=0,
                    )
                )

        # Compute target strip width: honor user-resized custom width first, else calibrated ROI or screen baseline,
        # scaling proportionally (1/4, 2/4, 3/4, 4/4) so <=3 cards automatically shrink & center cleanly!
        screen = _resolve_target_screen() or self.screen()
        target_strip_w: Optional[int] = None
        custom_w, custom_h = self._resolved_custom_size_px()
        avail_max_w = (screen.availableGeometry().width() - 24) if screen is not None else 1860
        if matches:
            n_cards = max(1, min(4, len(matches)))
            pad_w = 14 if self._drag_unlocked else 0
            if custom_w is not None:
                full_4_w = max(220, custom_w - pad_w)
            elif self._anchor_ratios is not None and screen is not None:
                full_4_w = max(240, int(round(self._anchor_ratios[2] * screen.geometry().width())))
            elif screen is not None:
                full_4_w = max(480, int(round(screen.availableGeometry().width() * 0.60)))
            else:
                full_4_w = 720
            eff_4_w = min(avail_max_w, max(130 * 4, full_4_w))
            self._last_full_4card_width = eff_4_w
            prop_w = int(round(eff_4_w * (n_cards / 4.0)))
            target_strip_w = max(130 * n_cards, min(prop_w, avail_max_w))

        if matches:
            self._box.setMinimumWidth(target_strip_w if target_strip_w else 0)
            self._box.setMaximumWidth(target_strip_w if target_strip_w else 16777215)

            # Determine effective Rank 1 (Gold) & Rank 2 (Silver) if caller did not pre-assign ranks
            top_matches = matches[:4]
            if any(m.recommend_rank > 0 for m in top_matches):
                eff_ranks = [m.recommend_rank for m in top_matches]
            else:
                eff_ranks = [0] * len(top_matches)
                valued_idxs = [
                    idx
                    for idx, m in enumerate(top_matches)
                    if not m.is_forma and ((m.plat_price is not None and m.plat_price > 0) or m.ducats > 0)
                ]
                if valued_idxs:
                    ranked = sorted(
                        valued_idxs,
                        key=lambda i: (
                            float(top_matches[i].plat_price or 0.0),
                            int(top_matches[i].ducats or 0),
                            -i,
                        ),
                        reverse=True,
                    )
                    eff_ranks[ranked[0]] = 1
                    if len(ranked) >= 2:
                        rem = ranked[1:]
                        r2 = rem[0]
                        if not any((top_matches[i].plat_price or 0.0) > 0 for i in rem):
                            r2 = max(rem, key=lambda i: (int(top_matches[i].ducats or 0), -i))
                        eff_ranks[r2] = 2

            try:
                from src.wishlist_store import WishlistStore
                _wl_store: Optional[Any] = WishlistStore.instance()
            except Exception:
                _wl_store = None

            for idx, m in enumerate(top_matches):
                rank = eff_ranks[idx]
                wl_hit = False
                if _wl_store is not None and not m.is_forma:
                    try:
                        wl_hit = (
                            _wl_store.match_missing_prime_part(
                                slug=str(getattr(m, "slug", "") or ""),
                                en_name=str(m.matched_en or ""),
                                zh_name=str(m.matched_zh or ""),
                            )
                            is not None
                        )
                    except Exception:
                        wl_hit = False

                card = QFrame()
                card.setObjectName("RelicRewardCard")
                card.setProperty("wishlist_hit", wl_hit)
                t = self._tokens
                is_light = bool(t["is_light"])
                is_brutal = bool(t["is_paper_brutal"])
                rad = "2px" if is_brutal else "9px"
                bg_card = hex_to_rgba(t["bg_card"], 244)

                def _card_css(bg: str, col: str, w: str = "2px", hard_w: str = "3px") -> str:
                    hard = f"border-right: {hard_w} solid {col}; border-bottom: {hard_w} solid {col};" if is_brutal else ""
                    return (
                        f"QFrame#RelicRewardCard {{ background-color: {bg}; "
                        f"border: {w} solid {col}; {hard} border-radius: {rad}; }}"
                    )

                if wl_hit:
                    if is_light:
                        card.setStyleSheet(_card_css("rgba(254, 243, 199, 248)", "#B45309", "2.5px"))
                    else:
                        card.setStyleSheet(_card_css("rgba(48, 36, 10, 242)", "#FFD700", "2.5px"))
                elif rank == 1:
                    card.setStyleSheet(_card_css(bg_card, "#D97706" if is_light else "#F5C542"))
                elif rank == 2:
                    card.setStyleSheet(_card_css(bg_card, "#64748B" if is_light else "#C0C8D4"))
                else:
                    card.setStyleSheet(
                        _card_css(
                            hex_to_rgba(t["bg_card"], 238),
                            t["border"] if is_brutal else "#334155",
                            "2px" if is_brutal else "1px",
                        )
                    )

                # Strict left-to-right horizontal layout (Wishlist badge takes top visual priority):
                c_lay = QHBoxLayout(card)
                c_lay.setContentsMargins(10, 6, 10, 6)
                c_lay.setSpacing(5)
                c_lay.addStretch(1)

                if wl_hit:
                    wl_badge = QLabel("★ 愿望单缺件" if lang in ("zh_CN", "zh_TW") else "★ WISHLIST")
                    wl_badge.setObjectName("RelicWishlistBadge")
                    wl_badge.setFont(_make_px_font(fam, max(9, base_px - 2), QFont.Weight.Bold))
                    wl_badge.setStyleSheet(
                        (
                            "QLabel#RelicWishlistBadge { background-color: #B45309; color: #FFFFFF; "
                            f"border: none; border-radius: {'2px' if is_brutal else '4px'}; padding: 1px 5px; }}"
                        )
                        if is_light
                        else (
                            "QLabel#RelicWishlistBadge { background-color: #FFD700; color: #1A1200; "
                            f"border: none; border-radius: {'2px' if is_brutal else '4px'}; padding: 1px 5px; }}"
                        )
                    )
                    c_lay.addWidget(wl_badge)
                elif rank in (1, 2):
                    c_lay.addWidget(make_relic_rank_icon_label(rank, icon_sz))

                # Slot 2: Platinum average price number + Platinum icon (no 'p'/'P' letter)
                if not m.is_forma and m.plat_price is not None and m.plat_price > 0:
                    plat_str = f"{m.plat_price:g}"
                    plat_color = t["warning_text"] if rank == 1 else t["text"]
                else:
                    plat_str = "-"
                    plat_color = t["text_muted"]
                plat_lbl = QLabel(plat_str)
                plat_lbl.setObjectName("RelicPlatLabel")
                plat_lbl.setFont(_make_px_font("Consolas", base_px + 1, QFont.Weight.Bold))
                plat_lbl.setStyleSheet(f"color: {plat_color}; background: transparent; border: none;")
                c_lay.addWidget(plat_lbl)
                plat_icon = make_currency_icon_label("platinum", icon_sz)
                plat_icon.setObjectName("RelicPlatIcon")
                c_lay.addWidget(plat_icon)

                # Slot 3: Thin divider | + Ducat value number + Ducat icon (no 'D' letter)
                sep = QLabel("|")
                sep.setObjectName("RelicDivider")
                sep.setFont(_make_px_font("Consolas", base_px, QFont.Weight.Normal))
                sep.setStyleSheet(f"color: {t['text_muted']}; background: transparent; border: none;")
                c_lay.addWidget(sep)

                if not m.is_forma and m.ducats > 0:
                    from src.relic_prices import should_convert_to_ducats

                    duc_str = f"{m.ducats}"
                    is_high_duc_ratio = should_convert_to_ducats(
                        m.ducats,
                        m.plat_price,
                        is_vaulted=bool(m.is_vaulted),
                        is_evergreen=bool(getattr(m, "is_evergreen_junk", False)),
                    )
                    duc_color = (
                        t["warning_text"] if is_high_duc_ratio else (t["accent_text"] if m.is_best_ducats else t["text"])
                    )
                else:
                    duc_str = "-"
                    duc_color = t["text_muted"]
                duc_lbl = QLabel(duc_str)
                duc_lbl.setObjectName("RelicDucatLabel")
                duc_lbl.setFont(_make_px_font("Consolas", base_px, QFont.Weight.Bold))
                duc_lbl.setStyleSheet(f"color: {duc_color}; background: transparent; border: none;")
                c_lay.addWidget(duc_lbl)
                duc_icon = make_currency_icon_label("ducats", icon_sz)
                duc_icon.setObjectName("RelicDucatIcon")
                c_lay.addWidget(duc_icon)

                # Slot 4: Vaulted closed chest icon (18x18 at default font, scales up cleanly with larger fonts)
                if not m.is_forma and m.is_vaulted:
                    c_lay.addWidget(make_vaulted_chest_label(max(18, base_px + 5)))

                c_lay.addStretch(1)
                if custom_h is not None:
                    banner_h = (self._drag_banner.sizeHint().height() + 20) if self._drag_unlocked else 0
                    card.setMinimumHeight(max(34, custom_h - banner_h))
                self._rows_container.addWidget(card, stretch=1)
                self._row_widgets.append(card)
        else:
            self._box.setMinimumWidth(0)
            self._box.setMaximumWidth(520)
            t = self._tokens
            empty_card = QFrame()
            empty_card.setStyleSheet(
                f"""
                QFrame {{
                    background-color: {hex_to_rgba(t['bg_card'], 242)};
                    border: 1.5px solid {t['warning_text']};
                    border-radius: {'2px' if t['is_paper_brutal'] else '9px'};
                }}
                """
            )
            e_lay = QHBoxLayout(empty_card)
            e_lay.setContentsMargins(12, 7, 12, 7)
            empty_lbl = QLabel(I18N.t("relic_empty", lang))
            empty_lbl.setFont(_make_px_font(fam, note_px, QFont.Weight.DemiBold))
            empty_lbl.setStyleSheet(f"color: {t['warning_text']}; background: transparent; border: none;")
            e_lay.addWidget(empty_lbl)
            self._rows_container.addWidget(empty_card)

        self.apply_position()
        self.force_topmost()
