"""Daily/Weekly tasks, Steel Path Incursions, Sortie, Archon Hunt, Archimedea, Circuit & 1999 Calendar mixin."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
    QWidgetAction,
)

from src.icon_manager import IconManager, infer_item_category_key
from src.weekly_vendors import (
    WeeklyVendorClaimStore,
    WorldstateTaskCompletionStore,
    compute_next_weekly_reset_utc,
    current_weekly_reset_key,
    localize_calendar_season,
    rank_circuit_incarnons,
    rank_circuit_warframes,
)
from src.worldstate.helpers import (
    _is_zh_lang,
    _t,
    load_worldstate_icon_pixmap,
)
from src.worldstate_client import (
    SP_INCURSION_FILTER_TYPES,
    WorldstateSnapshot,
    filter_sp_incursions,
    localize_boss,
    localize_faction,
    localize_mission_type,
    localize_modifier,
    localize_planet_node,
)


class WorldstateDailyWeeklyMixin:
    """Mixin for task completion / weekly claim helpers, SP incursion filters, and Sortie/Archon/Weekly view."""

    @property
    def weekly_claims_store(self) -> WeeklyVendorClaimStore:
        return self._weekly_claims

    @property
    def task_completions_store(self) -> WorldstateTaskCompletionStore:
        return self._task_completions

    @staticmethod
    def _build_task_key(prefix: str, item_id: str, expiry_utc: Optional[datetime] = None) -> str:
        exp_part = expiry_utc.astimezone(timezone.utc).strftime("%Y%m%d%H%M") if expiry_utc is not None else ""
        ident = (item_id or "").strip()
        if ident and exp_part:
            return f"{prefix}:{ident}:{exp_part}"
        return f"{prefix}:{ident or exp_part or current_weekly_reset_key()}"

    def _on_mark_task_completed(
        self,
        task_key: str,
        expiry_utc: Optional[datetime] = None,
        *,
        collapse_section_key: str = "",
    ) -> None:
        self._task_completions.mark_completed(
            task_key,
            expiry_utc=expiry_utc,
            now=self._aligned_now_utc(),
        )
        if collapse_section_key:
            self._expanded_sections.discard(collapse_section_key)
            self._emit_state_changed()
        self._render_current_view()

    def _on_unmark_task_completed(
        self,
        task_key: str,
        *,
        expand_section_key: str = "",
    ) -> None:
        self._task_completions.unmark_completed(task_key)
        if expand_section_key:
            self._expanded_sections.add(expand_section_key)
            self._emit_state_changed()
        self._render_current_view()

    def _on_toggle_show_completed_group(self, group_key: str) -> None:
        if group_key in self._show_completed_groups:
            self._show_completed_groups.discard(group_key)
        else:
            self._show_completed_groups.add(group_key)
        self._render_current_view()

    def _make_task_complete_btn(
        self,
        task_key: str,
        *,
        is_done: bool,
        expiry_utc: Optional[datetime] = None,
        section_key: str = "",
    ) -> QPushButton:
        lang = self._lang
        btn = QPushButton(_t(lang, "↩ 恢复", "↩ Undo") if is_done else _t(lang, "✓ 完成", "✓ Done"))
        btn.setObjectName("SecondaryBtn")
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setProperty("task_complete_key", task_key)
        if is_done:
            btn.clicked.connect(
                lambda _c=False, tk=task_key, sk=section_key: self._on_unmark_task_completed(
                    tk, expand_section_key=sk
                )
            )
        else:
            btn.clicked.connect(
                lambda _c=False, tk=task_key, exp=expiry_utc, sk=section_key: self._on_mark_task_completed(
                    tk, exp, collapse_section_key=sk
                )
            )
        return btn

    def _make_completed_toggle_bar(self, group_key: str, completed_count: int) -> QFrame:
        lang = self._lang
        shown = group_key in self._show_completed_groups
        card, lay = self._make_card()
        row = QHBoxLayout()
        row.setSpacing(6)
        hint = QLabel(
            _t(
                lang,
                f"已标记完成 {completed_count} 项（重置或过期后自动恢复）",
                f"{completed_count} completed (auto-resets on expiry)",
            )
        )
        hint.setObjectName("WsCardMeta")
        row.addWidget(hint, stretch=1)
        btn = QPushButton(
            _t(
                lang,
                f"{'🙈 隐藏已完成' if shown else '👁 显示已完成'} ({completed_count})",
                f"{'🙈 Hide Done' if shown else '👁 Show Done'} ({completed_count})",
            )
        )
        btn.setObjectName("SecondaryBtn")
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setProperty("completed_toggle_group", group_key)
        btn.clicked.connect(lambda _c=False, gk=group_key: self._on_toggle_show_completed_group(gk))
        row.addWidget(btn)
        lay.addLayout(row)
        return card

    def _on_claim_weekly_vendor(self, item_id: str) -> None:
        self._weekly_claims.mark_claimed(item_id, week_key=current_weekly_reset_key(self._aligned_now_utc()))
        self._render_current_view()

    def _on_unclaim_weekly_vendor(self, item_id: str) -> None:
        self._weekly_claims.unmark_claimed(item_id, week_key=current_weekly_reset_key(self._aligned_now_utc()))
        self._render_current_view()

    def _on_toggle_show_claimed_vendors(self) -> None:
        self._show_claimed_vendors = not self._show_claimed_vendors
        self._render_current_view()

    def _on_reset_weekly_claims(self) -> None:
        self._weekly_claims.reset_week(week_key=current_weekly_reset_key(self._aligned_now_utc()))
        self._show_claimed_vendors = False
        self._render_current_view()

    def set_sp_incursion_types(
        self,
        allowed_types: Optional[List[str]],
        *,
        emit_change: bool = True,
    ) -> None:
        """Update Steel Path Daily Incursion mission-type filter (`None` = all selected)."""
        all_keys = [k for k, _, _ in SP_INCURSION_FILTER_TYPES]
        if allowed_types is None:
            new_val: Optional[List[str]] = None
        else:
            valid = set(all_keys)
            cleaned = [k for k in all_keys if k in set(allowed_types) and k in valid]
            new_val = None if len(cleaned) == len(all_keys) else cleaned
        if self._sp_incursion_types == new_val:
            return
        self._sp_incursion_types = new_val
        if emit_change:
            self.sp_incursion_types_changed.emit(None if new_val is None else list(new_val))
        if self._snapshot is not None and self._active_subview == "sortie":
            self._render_current_view()

    def _open_sp_incursion_filter_menu(self, anchor: QPushButton) -> None:
        """Open a compact dark-theme checkbox menu for filtering Steel Path Daily Incursions."""
        lang = self._lang
        all_keys = [k for k, _, _ in SP_INCURSION_FILTER_TYPES]
        selected_set = set(all_keys) if self._sp_incursion_types is None else set(self._sp_incursion_types)

        menu = QMenu(self)
        menu.setObjectName("WsIncursionFilterMenu")
        menu.aboutToHide.connect(menu.deleteLater)

        bg_hex = self._theme_colors.get("bg", "#141824")
        border_hex = self._theme_colors.get("border", "#2D3954")
        accent_hex = self._theme_colors.get("accent", "#FFD54F")
        text_hex = self._theme_colors.get("text", "#F0F4FC")
        menu.setStyleSheet(
            f"""
            QMenu#WsIncursionFilterMenu {{
                background: {bg_hex};
                border: 1px solid {border_hex};
                border-radius: 7px;
                padding: 6px;
            }}
            QCheckBox {{
                color: {text_hex};
                spacing: 5px;
                padding: 2px 4px;
            }}
            QCheckBox::indicator {{
                width: 14px;
                height: 14px;
                border: 1px solid {border_hex};
                border-radius: 3px;
                background: rgba(0, 0, 0, 80);
            }}
            QCheckBox::indicator:checked {{
                background: {accent_hex};
                border: 1px solid {accent_hex};
            }}
            QPushButton#WsIncursionMenuBtn {{
                background: rgba(255, 255, 255, 16);
                color: {text_hex};
                border: 1px solid {border_hex};
                border-radius: 5px;
                padding: 3px 10px;
                font-weight: 600;
            }}
            QPushButton#WsIncursionMenuBtn:hover {{
                border: 1px solid {accent_hex};
                color: {accent_hex};
            }}
            """
        )

        panel = QWidget(menu)
        p_lay = QVBoxLayout(panel)
        p_lay.setContentsMargins(6, 4, 6, 6)
        p_lay.setSpacing(6)

        act_row = QHBoxLayout()
        act_row.setSpacing(6)
        btn_all = QPushButton(_t(lang, "✓ 全选", "✓ Select All"), panel)
        btn_all.setObjectName("WsIncursionMenuBtn")
        btn_all.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_all.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear = QPushButton(_t(lang, "✕ 清空", "✕ Clear"), panel)
        btn_clear.setObjectName("WsIncursionMenuBtn")
        btn_clear.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        act_row.addWidget(btn_all)
        act_row.addWidget(btn_clear)
        act_row.addStretch(1)
        p_lay.addLayout(act_row)

        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(4)
        checkboxes: Dict[str, QCheckBox] = {}
        syncing = {"flag": False}

        def _commit_from_boxes() -> None:
            if syncing["flag"]:
                return
            chosen = [k for k, cb in checkboxes.items() if cb.isChecked()]
            self.set_sp_incursion_types(chosen, emit_change=True)

        for idx, (key, zh_lbl, en_lbl) in enumerate(SP_INCURSION_FILTER_TYPES):
            cb = QCheckBox(_t(lang, zh_lbl, en_lbl), panel)
            cb.setChecked(key in selected_set)
            cb.toggled.connect(lambda _checked=False: _commit_from_boxes())
            checkboxes[key] = cb
            grid.addWidget(cb, idx // 3, idx % 3)
        p_lay.addLayout(grid)

        def _select_all() -> None:
            syncing["flag"] = True
            try:
                for cb in checkboxes.values():
                    cb.setChecked(True)
            finally:
                syncing["flag"] = False
            self.set_sp_incursion_types(None, emit_change=True)

        def _clear_all() -> None:
            syncing["flag"] = True
            try:
                for cb in checkboxes.values():
                    cb.setChecked(False)
            finally:
                syncing["flag"] = False
            self.set_sp_incursion_types([], emit_change=True)

        btn_all.clicked.connect(_select_all)
        btn_clear.clicked.connect(_clear_all)

        wa = QWidgetAction(menu)
        wa.setDefaultWidget(panel)
        menu.addAction(wa)
        menu.popup(anchor.mapToGlobal(QPoint(0, anchor.height() + 4)))

    # 3. Sortie & Archon Hunt (Collapsible + Faction Icon + Full Boss/Modifier Translation)
    def _render_sortie_and_archon(self, snap: WorldstateSnapshot) -> None:
        lang = self._lang
        now_utc = self._aligned_now_utc()
        done_ids = self._task_completions.completed_ids(now=now_utc)
        done_tag = _t(lang, " · ✓ 已完成", " · ✓ Done")

        # Collect (is_done, section_key, title, builder) so completed Daily/Weekly sections sort to the bottom
        sections_to_add: List[Tuple[bool, str, str, Any]] = []

        sortie_key = (
            self._build_task_key("sortie", snap.sortie.boss, snap.sortie.expiry_utc)
            if snap.sortie
            else ""
        )
        sortie_done = bool(sortie_key and sortie_key in done_ids)

        def _build_sortie() -> None:
            if snap.sortie:
                so = snap.sortie
                card, lay = self._make_card()
                hdr = QHBoxLayout()
                hdr.setSpacing(6)
                if sortie_done:
                    hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                ttl = QLabel(f"{localize_boss(so.boss, lang)} · {localize_faction(so.faction, lang)}")
                ttl.setObjectName("WsCardMeta" if sortie_done else "WsCardTitle")
                hdr.addWidget(ttl, stretch=1)
                hdr.addWidget(self._make_countdown_label(so.expiry_utc, zh_prefix="重置：", en_prefix="Resets: "))
                hdr.addWidget(
                    self._make_task_complete_btn(
                        sortie_key,
                        is_done=sortie_done,
                        expiry_utc=so.expiry_utc,
                        section_key="sec_sortie",
                    )
                )
                lay.addLayout(hdr)
                if not sortie_done:
                    for idx, st in enumerate(so.steps, start=1):
                        box = QFrame()
                        box.setObjectName("WsBountyBox")
                        box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
                        b_lay = QVBoxLayout(box)
                        b_lay.setContentsMargins(8, 6, 8, 6)
                        b_lay.setSpacing(4)

                        m_hdr = QHBoxLayout()
                        m_hdr.setSpacing(6)
                        m_hdr.addWidget(self._make_badge(f"#{idx}", "#334155", "#F8FAFC"), 0, Qt.AlignmentFlag.AlignTop)
                        m_hdr.addWidget(self._make_badge(localize_mission_type(st.mission_type, lang), "#7C3AED"), 0, Qt.AlignmentFlag.AlignTop)
                        node_lbl = self._make_wrapped_label(localize_planet_node(st.node, lang), "WsCardTitle")
                        m_hdr.addWidget(node_lbl, stretch=1)
                        b_lay.addLayout(m_hdr)

                        mod_txt = localize_modifier(st.modifier, lang)
                        if mod_txt:
                            b_lay.addLayout(
                                self._make_badge_text_row(
                                    self._make_badge(_t(lang, "突击条件", "Condition"), "#0284C7"),
                                    mod_txt,
                                    "WsCardMeta",
                                )
                            )

                        lay.addWidget(box)
                self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                l.addWidget(QLabel(_t(lang, "暂无突击数据。", "No Sortie data available.")))
                self._body_lay.addWidget(c)

        sections_to_add.append(
            (
                sortie_done,
                "sec_sortie",
                _t(lang, "每日突击", "Daily Sortie") + (done_tag if sortie_done else ""),
                _build_sortie,
            )
        )

        # Steel Path Daily Incursions (browse.wf/sp-incursions.txt, resets 00:00 UTC)
        def _build_sp_incursions() -> None:
            card, lay = self._make_card()
            hdr = QHBoxLayout()
            hdr.setSpacing(6)
            ttl = QLabel(_t(lang, "钢铁之路每日侵袭", "Steel Path Daily Incursions"))
            ttl.setObjectName("WsCardTitle")
            hdr.addWidget(ttl, stretch=1)
            if snap.sp_incursions_reset_utc is not None:
                hdr.addWidget(
                    self._make_countdown_label(
                        snap.sp_incursions_reset_utc,
                        zh_prefix="重置：",
                        en_prefix="Resets: ",
                    )
                )
            btn_filter = QPushButton(_t(lang, "筛选任务类型", "Filter Types"))
            btn_filter.setObjectName("WsTinyBtn")
            btn_filter.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_filter.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_filter.clicked.connect(lambda _=False, b=btn_filter: self._open_sp_incursion_filter_menu(b))
            hdr.addWidget(btn_filter)
            lay.addLayout(hdr)

            all_inc = list(snap.sp_incursions or [])
            if not all_inc:
                empty_lbl = self._make_wrapped_label(
                    _t(lang, "暂未获取到今日钢铁侵袭数据（请点击刷新重试）。", "No Steel Path Incursion data yet. Click Refresh."),
                    "WsCardMeta",
                )
                lay.addWidget(empty_lbl)
            else:
                visible_inc = filter_sp_incursions(all_inc, self._sp_incursion_types)
                hidden_cnt = max(0, len(all_inc) - len(visible_inc))
                if not visible_inc:
                    empty_lbl = self._make_wrapped_label(
                        _t(
                            lang,
                            f"今日无符合筛选条件的侵袭任务（已隐藏 {hidden_cnt} 项）",
                            f"No incursions match your filter ({hidden_cnt} hidden)",
                        ),
                        "WsCardMeta",
                    )
                    lay.addWidget(empty_lbl)
                else:
                    for inc in visible_inc:
                        box = QFrame()
                        box.setObjectName("WsBountyBox")
                        box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
                        b_lay = QHBoxLayout(box)
                        b_lay.setContentsMargins(8, 6, 8, 6)
                        b_lay.setSpacing(6)

                        mtype_disp = (
                            localize_mission_type(inc.mission_type, lang)
                            if inc.mission_type
                            else _t(lang, "任务", "Mission")
                        )
                        b_lay.addWidget(self._make_badge(mtype_disp, "#7C3AED"))
                        node_lbl = self._make_wrapped_label(
                            localize_planet_node(inc.node, lang),
                            "WsCardTitle",
                        )
                        b_lay.addWidget(node_lbl, stretch=1)
                        b_lay.addWidget(
                            self._make_badge(
                                _t(lang, "+5 钢铁精华", "+5 Steel Essence"),
                                "#B45309",
                                "#FEF3C7",
                            )
                        )
                        lay.addWidget(box)

            if all_inc:
                visible_cnt = len(filter_sp_incursions(all_inc, self._sp_incursion_types))
                hidden_cnt = max(0, len(all_inc) - visible_cnt)
                if hidden_cnt > 0 and visible_cnt > 0:
                    foot = QHBoxLayout()
                    foot.setSpacing(6)
                    foot.addStretch(1)
                    hid_lbl = QLabel(_t(lang, f"已隐藏 {hidden_cnt} 项", f"{hidden_cnt} hidden"))
                    hid_lbl.setObjectName("WsCardMeta")
                    foot.addWidget(hid_lbl)
                    lay.addLayout(foot)
            self._body_lay.addWidget(card)

        sections_to_add.append(
            (
                False,
                "sec_sp_incursions",
                _t(lang, "钢铁之路每日侵袭", "Steel Path Daily Incursions"),
                _build_sp_incursions,
            )
        )

        archon_key = (
            self._build_task_key("archon", snap.archon_hunt.boss, snap.archon_hunt.expiry_utc)
            if snap.archon_hunt
            else ""
        )
        archon_done = bool(archon_key and archon_key in done_ids)

        def _build_archon() -> None:
            if snap.archon_hunt:
                ah = snap.archon_hunt
                card, lay = self._make_card(highlight=not archon_done)
                hdr = QHBoxLayout()
                hdr.setSpacing(6)
                if archon_done:
                    hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                if ah.shard_key:
                    pm_sh = load_worldstate_icon_pixmap(f"shard_{ah.shard_key}", 24)
                    if not pm_sh.isNull():
                        sh_icon = QLabel()
                        sh_icon.setObjectName("ArchonShardIcon")
                        sh_icon.setFixedSize(24, 24)
                        sh_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
                        sh_icon.setStyleSheet("background: transparent; border: none;")
                        sh_icon.setPixmap(pm_sh)
                        hdr.addWidget(sh_icon)
                ttl = QLabel(localize_boss(ah.boss, lang))
                ttl.setObjectName("WsCardMeta" if archon_done else "WsCardTitle")
                hdr.addWidget(ttl, stretch=1)
                hdr.addWidget(self._make_countdown_label(ah.expiry_utc, zh_prefix="重置：", en_prefix="Resets: "))
                hdr.addWidget(
                    self._make_task_complete_btn(
                        archon_key,
                        is_done=archon_done,
                        expiry_utc=ah.expiry_utc,
                        section_key="sec_archon",
                    )
                )
                lay.addLayout(hdr)
                if not archon_done:
                    total_steps = len(ah.steps)
                    for idx, st in enumerate(ah.steps, start=1):
                        box = QFrame()
                        box.setObjectName("WsBountyBox")
                        b_lay = QVBoxLayout(box)
                        b_lay.setContentsMargins(8, 6, 8, 6)
                        b_lay.setSpacing(4)

                        is_showdown = (idx == total_steps and total_steps >= 3) or ("assassination" in (st.mission_type or "").lower())
                        m_hdr = QHBoxLayout()
                        m_hdr.setSpacing(6)
                        m_hdr.addWidget(self._make_badge(f"#{idx}", "#334155", "#F8FAFC"))
                        m_hdr.addWidget(
                            self._make_badge(
                                localize_mission_type(st.mission_type, lang),
                                "#991B1B" if is_showdown else "#7C3AED",
                            )
                        )
                        node_lbl = QLabel(localize_planet_node(st.node, lang))
                        node_lbl.setObjectName("WsCardTitle")
                        node_lbl.setWordWrap(True)
                        m_hdr.addWidget(node_lbl, stretch=1)
                        if is_showdown:
                            m_hdr.addWidget(self._make_badge(_t(lang, "执刑官决战", "Showdown"), "#D97706"))
                        b_lay.addLayout(m_hdr)

                        lay.addWidget(box)
                self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                l.addWidget(QLabel(_t(lang, "暂无执刑官猎杀数据。", "No Archon Hunt data available.")))
                self._body_lay.addWidget(c)

        sections_to_add.append(
            (
                archon_done,
                "sec_archon",
                _t(lang, "每周执刑官猎杀", "Weekly Archon Hunt") + (done_tag if archon_done else ""),
                _build_archon,
            )
        )

        # Weekly Archimedea (深层科研 Deep Archimedea + 时光科研 Temporal Archimedea)
        if snap.archimedeas:
            for ar in snap.archimedeas:
                ar_title = ar.title_zh if _is_zh_lang(lang) else ar.title_en
                ar_key = self._build_task_key("archimedea", ar.kind, ar.expiry_utc)
                ar_done = ar_key in done_ids
                ar_sec_key = f"sec_archimedea_{ar.kind}"

                def _build_one_archimedea(arch_item=ar, a_key=ar_key, a_done=ar_done, a_sec=ar_sec_key) -> None:
                    card, lay = self._make_card()
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    if a_done:
                        hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                    sub_ttl = self._make_wrapped_label(
                        _t(
                            lang,
                            "3 阶段连续任务（含普通与精英科研风险变量）",
                            "3-stage weekly gauntlet (Normal & Elite risk variables)",
                        ),
                        "WsCardMeta",
                    )
                    hdr.addWidget(sub_ttl, stretch=1)
                    hdr.addWidget(self._make_countdown_label(arch_item.expiry_utc, zh_prefix="重置：", en_prefix="Resets: "))
                    hdr.addWidget(
                        self._make_task_complete_btn(
                            a_key,
                            is_done=a_done,
                            expiry_utc=arch_item.expiry_utc or compute_next_weekly_reset_utc(now_utc),
                            section_key=a_sec,
                        )
                    )
                    lay.addLayout(hdr)

                    if not a_done:
                        # 3 framed mission boxes
                        for idx, ms in enumerate(arch_item.missions, start=1):
                            box = QFrame()
                            box.setObjectName("WsBountyBox")
                            box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
                            b_lay = QVBoxLayout(box)
                            b_lay.setContentsMargins(8, 6, 8, 6)
                            b_lay.setSpacing(5)

                            m_hdr = QGridLayout()
                            m_hdr.setContentsMargins(0, 0, 0, 0)
                            m_hdr.setHorizontalSpacing(6)
                            m_hdr.setVerticalSpacing(0)
                            m_hdr.addWidget(self._make_badge(f"#{idx}", "#334155", "#F8FAFC"), 0, 0, Qt.AlignmentFlag.AlignTop)
                            m_hdr.addWidget(
                                self._make_badge(localize_mission_type(ms.mission_type, lang), "#7C3AED"),
                                0,
                                1,
                                Qt.AlignmentFlag.AlignTop,
                            )
                            if ms.deviation is not None:
                                dev_lbl = self._make_wrapped_label(
                                    _t(lang, f"偏差：{ms.deviation.name}", f"Deviation: {ms.deviation.name}"),
                                    "WsCardTitle",
                                )
                                m_hdr.addWidget(dev_lbl, 0, 2, Qt.AlignmentFlag.AlignTop)
                            m_hdr.setColumnStretch(2, 1)
                            b_lay.addLayout(m_hdr)

                            if ms.deviation is not None and ms.deviation.description:
                                dd = self._make_wrapped_label(f"  {ms.deviation.description}", "WsCardMeta")
                                b_lay.addWidget(dd)

                            for rk in ms.risks:
                                rk_badge = (
                                    self._make_badge(_t(lang, "精英风险", "Elite Risk"), "#991B1B")
                                    if rk.is_hard
                                    else self._make_badge(_t(lang, "风险变量", "Risk"), "#0284C7")
                                )
                                sep = "：" if _is_zh_lang(lang) else ": "
                                r_txt = f"{rk.name}{sep}{rk.description}" if rk.description else rk.name
                                b_lay.addLayout(self._make_badge_text_row(rk_badge, r_txt, "WsCardMeta"))

                            lay.addWidget(box)

                        # Personal Modifiers framed box
                        if arch_item.personal_modifiers:
                            pm_box = QFrame()
                            pm_box.setObjectName("WsBountyBox")
                            pm_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
                            pm_lay = QVBoxLayout(pm_box)
                            pm_lay.setContentsMargins(8, 6, 8, 6)
                            pm_lay.setSpacing(4)
                            pm_hdr = QLabel(_t(lang, "⚠ 个人限制条件", "⚠ Personal Modifiers"))
                            pm_hdr.setObjectName("WsCardTitle")
                            pm_lay.addWidget(pm_hdr)
                            sep = "：" if _is_zh_lang(lang) else ": "
                            for pm in arch_item.personal_modifiers:
                                p_txt = f"• {pm.name}{sep}{pm.description}" if pm.description else f"• {pm.name}"
                                p_lbl = self._make_wrapped_label(p_txt, "WsCardMeta")
                                pm_lay.addWidget(p_lbl)
                            lay.addWidget(pm_box)

                    self._body_lay.addWidget(card)

                sections_to_add.append(
                    (
                        ar_done,
                        ar_sec_key,
                        ar_title + (done_tag if ar_done else ""),
                        _build_one_archimedea,
                    )
                )

        # Weekly Duviri Circuit (无尽回廊 — Normal Warframes + Steel Path Incarnon Genesis)
        circuit_exp = (snap.circuit.expiry_utc if snap.circuit else None) or compute_next_weekly_reset_utc(now_utc)
        circuit_key = self._build_task_key("circuit", current_weekly_reset_key(now_utc), circuit_exp)
        circuit_done = circuit_key in done_ids

        def _build_circuit() -> None:
            ci = snap.circuit
            if ci is None or (not ci.normal_frames and not ci.steel_path_incarnons):
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "暂无本周无尽回廊轮换数据。", "No Duviri Circuit rotation data available."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)
                return

            card, lay = self._make_card()
            tier = self._layout_tier()
            is_narrow = tier == "narrow"
            hdr = QHBoxLayout()
            hdr.setSpacing(6)
            if circuit_done:
                hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
            sub_ttl = QLabel(
                _t(lang, "双衍王境每周奖励轮换（普通 3 选 1 战甲 · 钢铁 5 选 2 灵化之源）", "Weekly Duviri rewards (Normal: pick 1 Frame · Steel Path: pick 2 Incarnons)")
            )
            sub_ttl.setObjectName("WsCardMeta")
            sub_ttl.setWordWrap(True)
            hdr.addWidget(sub_ttl, stretch=1)
            circ_cd = self._make_countdown_label(circuit_exp, zh_prefix="重置：", en_prefix="Resets: ")
            if not is_narrow:
                hdr.addWidget(circ_cd)
            hdr.addWidget(
                self._make_task_complete_btn(
                    circuit_key,
                    is_done=circuit_done,
                    expiry_utc=circuit_exp,
                    section_key="sec_circuit",
                )
            )
            lay.addLayout(hdr)
            if is_narrow:
                circ_cd.setWordWrap(True)
                lay.addWidget(circ_cd)

            norm_cols = 2 if is_narrow else 3
            sp_cols = 2 if is_narrow else (5 if tier == "wide" else 3)
            if not circuit_done:
                if ci.normal_frames:
                    norm_box = QFrame()
                    norm_box.setObjectName("WsBountyBox")
                    nb_lay = QVBoxLayout(norm_box)
                    nb_lay.setContentsMargins(8, 6, 8, 6)
                    nb_lay.setSpacing(6)
                    norm_badge = self._make_badge(_t(lang, "普通难度 · 战甲 3 选 1", "Normal · Pick 1 Warframe"), "#0284C7")
                    wf_leg = QLabel(_t(lang, "获取难度：高(金) · 中(银) · 低(铜)", "Farm: High(Gold) · Mid(Silver) · Low(Bronze)"))
                    wf_leg.setObjectName("WsCardMeta")
                    if is_narrow:
                        nh_v = QVBoxLayout()
                        nh_v.setSpacing(3)
                        nh_v.addWidget(norm_badge, 0, Qt.AlignmentFlag.AlignLeft)
                        wf_leg.setWordWrap(True)
                        nh_v.addWidget(wf_leg)
                        nb_lay.addLayout(nh_v)
                    else:
                        nh_h = QHBoxLayout()
                        nh_h.setSpacing(6)
                        nh_h.addWidget(norm_badge)
                        nh_h.addStretch(1)
                        nh_h.addWidget(wf_leg)
                        nb_lay.addLayout(nh_h)
                    ng = QGridLayout()
                    ng.setHorizontalSpacing(6)
                    ng.setVerticalSpacing(5)
                    for _c in range(norm_cols):
                        ng.setColumnStretch(_c, 1)
                    wf_tiers = rank_circuit_warframes(ci.normal_frames)
                    try:
                        from src.wishlist_store import WishlistStore as _WLStore
                        _wl_circ = _WLStore.instance()
                    except Exception:
                        _wl_circ = None
                    for idx, wf in enumerate(ci.normal_frames):
                        wf_tier = wf_tiers[idx]
                        wf_en = (
                            ci.normal_frames_en[idx]
                            if idx < len(ci.normal_frames_en) and ci.normal_frames_en[idx]
                            else (self._clean_reward_wiki_name(wf) or wf)
                        )
                        wl_hit = (
                            _wl_circ is not None
                            and _wl_circ.match_circuit_reward(is_steel_path=False, name_en=wf_en, name_zh=wf) is not None
                        )
                        wf_ic = IconManager.instance().create_clickable_icon(
                            "warframe",
                            wf,
                            wiki_name=wf_en,
                            en_name=wf_en,
                            zh_name=wf,
                            size=20,
                            lang=lang,
                            theme_colors=self._theme_colors,
                        )
                        wf_lbl_txt = f"★ {wf} · {_t(lang, '本周可刷', 'This Week')}" if wl_hit else wf
                        ng.addWidget(
                            self._make_reward_box(
                                wf_lbl_txt,
                                object_name="WsCardTitle",
                                centered=True,
                                tier_border="gold" if wl_hit else wf_tier,
                                clickable_icon=wf_ic,
                            ),
                            idx // norm_cols,
                            idx % norm_cols,
                        )
                    nb_lay.addLayout(ng)
                    lay.addWidget(norm_box)

                if ci.steel_path_incarnons:
                    sp_box = QFrame()
                    sp_box.setObjectName("WsBountyBox")
                    sb_lay = QVBoxLayout(sp_box)
                    sb_lay.setContentsMargins(8, 6, 8, 6)
                    sb_lay.setSpacing(6)
                    sp_badge = self._make_badge(_t(lang, "钢铁之路 · 灵化之源 5 选 2", "Steel Path · Pick 2 Incarnon Adapters"), "#991B1B")
                    inc_leg = QLabel(
                        _t(
                            lang,
                            "热门排名：1(彩) · 2(金) · 3(银) · 4(铜) · 5(灰)",
                            "Meta Rank: 1(Rainbow) · 2(Gold) · 3(Silver) · 4(Bronze) · 5(Gray)",
                        )
                    )
                    inc_leg.setObjectName("WsCardMeta")
                    if is_narrow:
                        sh_v = QVBoxLayout()
                        sh_v.setSpacing(3)
                        sh_v.addWidget(sp_badge, 0, Qt.AlignmentFlag.AlignLeft)
                        inc_leg.setWordWrap(True)
                        sh_v.addWidget(inc_leg)
                        sb_lay.addLayout(sh_v)
                    else:
                        sh_h = QHBoxLayout()
                        sh_h.setSpacing(6)
                        sh_h.addWidget(sp_badge)
                        sh_h.addStretch(1)
                        sh_h.addWidget(inc_leg)
                        sb_lay.addLayout(sh_h)
                    sg = QGridLayout()
                    sg.setHorizontalSpacing(6)
                    sg.setVerticalSpacing(5)
                    for _c in range(sp_cols):
                        sg.setColumnStretch(_c, 1)
                    inc_tiers = rank_circuit_incarnons(ci.steel_path_incarnons)
                    try:
                        from src.wishlist_store import WishlistStore as _WLStore
                        _wl_sp = _WLStore.instance()
                    except Exception:
                        _wl_sp = None
                    for idx, inc in enumerate(ci.steel_path_incarnons):
                        inc_tier = inc_tiers[idx]
                        inc_en = (
                            ci.steel_path_incarnons_en[idx]
                            if idx < len(ci.steel_path_incarnons_en) and ci.steel_path_incarnons_en[idx]
                            else (self._clean_reward_wiki_name(inc) or inc)
                        )
                        wl_hit = (
                            _wl_sp is not None
                            and _wl_sp.match_circuit_reward(is_steel_path=True, name_en=inc_en, name_zh=inc) is not None
                        )
                        inc_cat = infer_item_category_key(en_name=inc_en, zh_name=inc)
                        if inc_cat == "default":
                            inc_cat = "rifle"
                        inc_ic = IconManager.instance().create_clickable_icon(
                            inc_cat,
                            inc,
                            wiki_name=inc_en,
                            en_name=inc_en,
                            zh_name=inc,
                            size=20,
                            lang=lang,
                            theme_colors=self._theme_colors,
                        )
                        inc_lbl_txt = f"★ {inc} · {_t(lang, '本周可刷', 'This Week')}" if wl_hit else inc
                        sg.addWidget(
                            self._make_reward_box(
                                inc_lbl_txt,
                                object_name="WsCardTitle",
                                centered=True,
                                tier_border="gold" if wl_hit else inc_tier,
                                clickable_icon=inc_ic,
                            ),
                            idx // sp_cols,
                            idx % sp_cols,
                        )
                    sb_lay.addLayout(sg)
                    lay.addWidget(sp_box)

            self._body_lay.addWidget(card)

        sections_to_add.append(
            (
                circuit_done,
                "sec_circuit",
                _t(lang, "无尽回廊", "Duviri Circuit") + (done_tag if circuit_done else ""),
                _build_circuit,
            )
        )

        # Weekly 1999 POM-2 Calendar (1999 日历 — 季节与本周 2 选 1 奖励)
        cal_season_raw = (
            localize_calendar_season(snap.calendar.season, lang)
            if snap.calendar and snap.calendar.season
            else ""
        )
        cal_base_lbl = _t(lang, "1999 日历", "1999 Calendar")
        cal_title = (
            f"{cal_base_lbl} · {cal_season_raw}"
            if (cal_season_raw and cal_season_raw != cal_base_lbl)
            else cal_base_lbl
        )
        cal_exp = (snap.calendar.expiry_utc if snap.calendar else None) or compute_next_weekly_reset_utc(now_utc)
        cal_ident = (
            f"{snap.calendar.season}_{snap.calendar.year_iteration}"
            if snap.calendar
            else current_weekly_reset_key(now_utc)
        )
        cal_key = self._build_task_key("calendar", cal_ident, cal_exp)
        cal_done = cal_key in done_ids

        def _build_calendar() -> None:
            cal = snap.calendar
            if cal is None or not cal.days:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "暂无 1999 日历数据。", "No 1999 Calendar data available."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)
                return

            card, lay = self._make_card()
            hdr = QHBoxLayout()
            hdr.setSpacing(6)
            if cal_done:
                hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
            hdr.addWidget(self._make_badge(cal_season_raw or cal_base_lbl, "#0D9488"))
            if cal.year_iteration > 0:
                hdr.addWidget(self._make_badge(_t(lang, f"第 {cal.year_iteration} 轮", f"Cycle {cal.year_iteration}"), "#334155", "#F8FAFC"))
            hdr.addStretch(1)
            hdr.addWidget(self._make_countdown_label(cal_exp, zh_prefix="换季重置：", en_prefix="Season resets: "))
            hdr.addWidget(
                self._make_task_complete_btn(
                    cal_key,
                    is_done=cal_done,
                    expiry_utc=cal_exp,
                    section_key="sec_calendar",
                )
            )
            lay.addLayout(hdr)

            if not cal_done:
                prizes_groups: List[List[str]] = []
                for d in cal.days:
                    day_prizes: List[str] = []
                    for ev in d.events:
                        if ev.event_type == "Big Prize!":
                            day_prizes.append(ev.reward or ev.title)
                    if day_prizes:
                        prizes_groups.append(day_prizes)

                if prizes_groups:
                    p_box = QFrame()
                    p_box.setObjectName("WsBountyBox")
                    pl = QVBoxLayout(p_box)
                    pl.setContentsMargins(8, 6, 8, 6)
                    pl.setSpacing(6)
                    ph = QHBoxLayout()
                    ph.addWidget(self._make_badge(_t(lang, "🎁 本周奖励（每组 2 选 1）", "🎁 Big Prizes (Pick 1 of 2)"), "#D97706"))
                    ph.addStretch(1)
                    pl.addLayout(ph)
                    or_txt = _t(lang, "或", "or")
                    for idx, opts in enumerate(prizes_groups, start=1):
                        row_l = QHBoxLayout()
                        row_l.setSpacing(6)
                        num_b = self._make_badge(f"#{idx}", "#334155", "#F8FAFC")
                        row_l.addWidget(num_b)
                        for o_idx, opt in enumerate(opts):
                            if o_idx > 0:
                                or_lbl = QLabel(or_txt)
                                or_lbl.setObjectName("WsCardMeta")
                                row_l.addWidget(or_lbl)
                            row_l.addWidget(self._make_reward_box(opt, object_name="WsCardTitle", centered=True), stretch=1)
                        pl.addLayout(row_l)
                    lay.addWidget(p_box)

            self._body_lay.addWidget(card)

        sections_to_add.append(
            (
                cal_done,
                "sec_calendar",
                cal_title + (done_tag if cal_done else ""),
                _build_calendar,
            )
        )

        # Stable sort: incomplete sections first, completed sections automatically pushed to the bottom
        _dw_icon_map = {
            "sec_sortie": "swords",
            "sec_sp_incursions": "shield",
            "sec_archon": "target",
            "sec_archimedea_CT_LAB": "flask",
            "sec_archimedea_CT_HEX": "hourglass",
            "sec_circuit": "fissure",
            "sec_calendar": "calendar",
        }
        sections_to_add.sort(key=lambda item: 1 if item[0] else 0)
        for _is_done, sec_key, sec_title, sec_builder in sections_to_add:
            ic_name = _dw_icon_map.get(sec_key, "flask" if sec_key.startswith("sec_archimedea_") else "")
            self._add_collapsible_section(sec_key, sec_title, sec_builder, icon_name=ic_name)
