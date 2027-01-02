"""Invasions, Alerts, Timed Events, Nightwave & Syndicates mixin for WorldstateTabWidget."""

from __future__ import annotations

import html as _html
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
)

from src.icon_manager import IconManager
from src.settings_manager import (
    DEFAULT_WORLDSTATE_INVASIONS_SECTION_ORDER,
    DEFAULT_WORLDSTATE_NIGHTWAVE_SECTION_ORDER,
    is_paper_brutal_theme,
    normalize_tab_order,
)
from src.worldstate.helpers import (
    FactionIconWidget,
    _is_zh_lang,
    _t,
)
from src.worldstate_client import (
    WorldstateSnapshot,
    dedupe_reward_tokens,
    is_expired,
    is_high_value_reward,
    is_untranslated_english,
    localize_bounty_job,
    localize_event_desc,
    localize_faction,
    localize_item_name,
    localize_mission_type,
    localize_nightwave_desc,
    localize_nightwave_title,
    localize_planet_node,
    localize_syndicate,
)


class WorldstateInvasionsNightwaveMixin:
    """Mixin for section/syndicate ordering, Invasions/Alerts/Events, and Nightwave/Syndicates views."""

    @staticmethod
    def _normalize_invasions_section_order(order: Optional[List[str]]) -> List[str]:
        if not isinstance(order, (list, tuple)) or not order:
            return []
        allowed = set(DEFAULT_WORLDSTATE_INVASIONS_SECTION_ORDER)
        valid = [str(x).strip() for x in order if str(x).strip() in allowed]
        if not valid:
            return []
        return normalize_tab_order(valid, DEFAULT_WORLDSTATE_INVASIONS_SECTION_ORDER)

    @property
    def invasions_section_order(self) -> List[str]:
        return list(self._invasions_section_order)

    def resolve_invasions_section_order(self, counts: Dict[str, int]) -> List[str]:
        """Return active section order for the Invasions/Alerts/Events sub-view.

        When no custom manual order is saved (`[]`), sections with items (> 0) float to the top
        and empty sections (== 0) sink to the bottom while preserving canonical relative order.
        """
        if self._invasions_section_order:
            return list(self._invasions_section_order)
        return sorted(
            DEFAULT_WORLDSTATE_INVASIONS_SECTION_ORDER,
            key=lambda k: (0 if counts.get(k, 0) > 0 else 1, DEFAULT_WORLDSTATE_INVASIONS_SECTION_ORDER.index(k)),
        )

    def move_invasions_section(self, section_key: str, delta: int, current_order: List[str]) -> bool:
        if section_key not in current_order:
            return False
        idx = current_order.index(section_key)
        target = idx + int(delta)
        if target < 0 or target >= len(current_order) or target == idx:
            return False
        new_order = list(current_order)
        new_order[idx], new_order[target] = new_order[target], new_order[idx]
        self._invasions_section_order = self._normalize_invasions_section_order(new_order)
        self.invasions_section_order_changed.emit(list(self._invasions_section_order))
        self._render_current_view()
        return True

    def reset_invasions_section_order(self) -> None:
        if not self._invasions_section_order:
            return
        self._invasions_section_order = []
        self.invasions_section_order_changed.emit([])
        self._render_current_view()

    @staticmethod
    def _normalize_nightwave_section_order(order: Optional[List[str]]) -> List[str]:
        if not isinstance(order, (list, tuple)) or not order:
            return []
        allowed = set(DEFAULT_WORLDSTATE_NIGHTWAVE_SECTION_ORDER)
        valid = [str(x).strip() for x in order if str(x).strip() in allowed]
        if not valid:
            return []
        return normalize_tab_order(valid, DEFAULT_WORLDSTATE_NIGHTWAVE_SECTION_ORDER)

    @staticmethod
    def _normalize_bounty_syndicate_order(order: Optional[List[str]]) -> List[str]:
        if not isinstance(order, (list, tuple)):
            return []
        return list(dict.fromkeys(str(x).strip() for x in order if str(x).strip()))

    @property
    def nightwave_section_order(self) -> List[str]:
        return list(self._nightwave_section_order)

    @property
    def bounty_syndicate_order(self) -> List[str]:
        return list(self._bounty_syndicate_order)

    def resolve_nightwave_section_order(self) -> List[str]:
        if self._nightwave_section_order:
            return list(self._nightwave_section_order)
        return list(DEFAULT_WORLDSTATE_NIGHTWAVE_SECTION_ORDER)

    def move_nightwave_section(self, section_key: str, delta: int) -> bool:
        current_order = self.resolve_nightwave_section_order()
        if section_key not in current_order:
            return False
        idx = current_order.index(section_key)
        target = idx + int(delta)
        if target < 0 or target >= len(current_order) or target == idx:
            return False
        new_order = list(current_order)
        new_order[idx], new_order[target] = new_order[target], new_order[idx]
        self._nightwave_section_order = self._normalize_nightwave_section_order(new_order)
        self.nightwave_section_order_changed.emit(list(self._nightwave_section_order))
        self._render_current_view()
        return True

    def resolve_bounty_syndicates_order(self, syndicates: List[Any]) -> List[Any]:
        """Order open-world/hub syndicates by user preference; append any new unknown hubs at the end."""
        if not syndicates or not self._bounty_syndicate_order:
            return list(syndicates)
        by_key = {s.syndicate: s for s in syndicates}
        ordered: List[Any] = []
        seen: Set[str] = set()
        for key in self._bounty_syndicate_order:
            if key in by_key and key not in seen:
                ordered.append(by_key[key])
                seen.add(key)
        for s in syndicates:
            if s.syndicate not in seen:
                ordered.append(s)
                seen.add(s.syndicate)
        return ordered

    def move_bounty_syndicate(self, syndicate_key: str, delta: int, current_keys: List[str]) -> bool:
        if syndicate_key not in current_keys:
            return False
        idx = current_keys.index(syndicate_key)
        target = idx + int(delta)
        if target < 0 or target >= len(current_keys) or target == idx:
            return False
        new_keys = list(current_keys)
        new_keys[idx], new_keys[target] = new_keys[target], new_keys[idx]
        # Preserve any previously saved syndicate keys not currently in the live snapshot at the tail
        tail = [k for k in self._bounty_syndicate_order if k not in new_keys]
        self._bounty_syndicate_order = self._normalize_bounty_syndicate_order(new_keys + tail)
        self.bounty_syndicate_order_changed.emit(list(self._bounty_syndicate_order))
        self._render_current_view()
        return True

    # 4. Invasions, Alerts & Timed Events (Smart/Manual Ordering + Full Localization + Check-ins)
    def _render_invasions_alerts_events(self, snap: WorldstateSnapshot) -> None:
        lang = self._lang
        now_utc = self._aligned_now_utc()
        done_ids = self._task_completions.completed_ids(now=now_utc)

        live_events = [ev for ev in snap.events if not is_expired(ev.expiry_utc, now=now_utc)]
        event_pairs = [
            (
                ev,
                self._build_task_key(
                    "event",
                    ev.event_id or f"{ev.description}:{ev.node}:{ev.rewards}",
                    ev.expiry_utc,
                ),
            )
            for ev in live_events
        ]
        events_done_count = sum(1 for _, tk in event_pairs if tk in done_ids)
        events_rem_count = len(event_pairs) - events_done_count
        show_done_events = "events" in self._show_completed_groups

        def _build_events() -> None:
            if event_pairs:
                if events_done_count > 0:
                    self._body_lay.addWidget(self._make_completed_toggle_bar("events", events_done_count))
                shown_events = [
                    (ev, tk, tk in done_ids)
                    for ev, tk in event_pairs
                    if show_done_events or (tk not in done_ids)
                ]
                if not shown_events:
                    c, l = self._make_card()
                    lbl = QLabel(_t(lang, "🎉 当前进行中的限时活动已全部完成！", "🎉 All active timed events completed!"))
                    lbl.setObjectName("WsCardMeta")
                    l.addWidget(lbl)
                    self._body_lay.addWidget(c)
                    return
                for ev, tk, is_done in shown_events:
                    card, lay = self._make_card(highlight=not is_done)
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    if is_done:
                        hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                    desc_loc = localize_event_desc(ev.description, lang)
                    ttl = QLabel(f"<s>{_html.escape(desc_loc)}</s>" if is_done else desc_loc)
                    if is_done:
                        ttl.setTextFormat(Qt.TextFormat.RichText)
                    ttl.setObjectName("WsCardMeta" if is_done else "WsCardTitle")
                    ttl.setWordWrap(True)
                    ttl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    hdr.addWidget(ttl, stretch=1)
                    hdr.addWidget(self._make_countdown_label(ev.expiry_utc))
                    hdr.addWidget(self._make_task_complete_btn(tk, is_done=is_done, expiry_utc=ev.expiry_utc))
                    lay.addLayout(hdr)
                    parts: List[str] = []
                    if ev.node:
                        parts.append(localize_planet_node(ev.node, lang))
                    if ev.rewards:
                        rew_raw = localize_item_name(ev.rewards, lang) if _is_zh_lang(lang) else ev.rewards
                        rew_clean = " + ".join(dedupe_reward_tokens([rew_raw]))
                        if rew_clean:
                            lay.addWidget(
                                self._make_item_icon_widget(
                                    _t(lang, f"奖励：{rew_clean}", f"Rewards: {rew_clean}"),
                                    object_name="WsCardMeta",
                                    centered=False,
                                )
                            )
                    if ev.tooltip and ev.tooltip != ev.description:
                        tip_loc = localize_event_desc(ev.tooltip, lang)
                        if tip_loc and tip_loc != desc_loc:
                            if not (_is_zh_lang(lang) and is_untranslated_english(tip_loc)):
                                parts.append(tip_loc)
                    if parts:
                        m = QLabel(" · ".join(parts))
                        m.setWordWrap(True)
                        m.setObjectName("WsCardMeta")
                        lay.addWidget(m)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "当前暂无进行中的限时活动。", "No active timed events right now."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        events_sec_title = (
            _t(
                lang,
                f"限时活动（待完成 {events_rem_count}/{len(event_pairs)}）",
                f"Timed Events ({events_rem_count}/{len(event_pairs)} left)",
            )
            if events_done_count > 0
            else _t(lang, f"限时活动（{len(live_events)}）", f"Timed Events ({len(live_events)})")
        )

        live_alerts = [al for al in snap.alerts if not is_expired(al.expiry_utc, now=now_utc)]
        alert_pairs = [
            (al, self._build_task_key("alert", f"{al.node}:{al.description}:{al.reward}", al.expiry_utc))
            for al in live_alerts
        ]
        alerts_done_count = sum(1 for _, tk in alert_pairs if tk in done_ids)
        alerts_rem_count = len(alert_pairs) - alerts_done_count
        show_done_alerts = "alerts" in self._show_completed_groups

        def _build_alerts() -> None:
            if alert_pairs:
                if alerts_done_count > 0:
                    self._body_lay.addWidget(self._make_completed_toggle_bar("alerts", alerts_done_count))
                shown_alerts = [
                    (al, tk, tk in done_ids)
                    for al, tk in alert_pairs
                    if show_done_alerts or (tk not in done_ids)
                ]
                if not shown_alerts:
                    c, l = self._make_card()
                    lbl = QLabel(_t(lang, "🎉 当前活跃警报任务已全部完成！", "🎉 All active alerts completed!"))
                    lbl.setObjectName("WsCardMeta")
                    l.addWidget(lbl)
                    self._body_lay.addWidget(c)
                    return
                for al, tk, is_done in shown_alerts:
                    high = is_high_value_reward(al.reward) and not is_done
                    card, lay = self._make_card(highlight=high)
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    if is_done:
                        hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                    elif high:
                        hdr.addWidget(self._make_badge(_t(lang, "★ 稀有", "★ Rare"), "#D97706"))
                    if al.faction:
                        hdr.addWidget(
                            FactionIconWidget(
                                al.faction,
                                lang=lang,
                                size_px=18,
                                tint_override="#181818" if is_paper_brutal_theme(self._theme_colors) else None,
                            )
                        )
                    desc_loc = localize_event_desc(al.description, lang)
                    ttl_txt = f"[{localize_mission_type(al.mission_type, lang)}] {localize_planet_node(al.node, lang)} — {desc_loc}"
                    ttl = QLabel(f"<s>{_html.escape(ttl_txt)}</s>" if is_done else ttl_txt)
                    if is_done:
                        ttl.setTextFormat(Qt.TextFormat.RichText)
                    ttl.setObjectName("WsCardMeta" if is_done else "WsCardTitle")
                    ttl.setWordWrap(True)
                    ttl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    hdr.addWidget(ttl, stretch=1)
                    hdr.addWidget(self._make_countdown_label(al.expiry_utc))
                    hdr.addWidget(self._make_task_complete_btn(tk, is_done=is_done, expiry_utc=al.expiry_utc))
                    lay.addLayout(hdr)
                    if al.reward:
                        rew_disp = localize_item_name(al.reward, lang)
                        al_rew_row = QHBoxLayout()
                        al_rew_row.setContentsMargins(0, 0, 0, 0)
                        al_rew_row.setSpacing(6)
                        al_clean_en = self._clean_reward_wiki_name(al.reward)
                        al_ic = IconManager.instance().create_clickable_icon(
                            self._infer_reward_icon_category(al.reward, rew_disp),
                            rew_disp,
                            wiki_name=al_clean_en or al.reward,
                            en_name=al_clean_en or al.reward,
                            zh_name=rew_disp,
                            size=20,
                            lang=lang,
                            theme_colors=self._theme_colors,
                        )
                        al_rew_row.addWidget(al_ic, 0, Qt.AlignmentFlag.AlignVCenter)
                        al_rew_row.addWidget(
                            self._make_item_icon_widget(
                                _t(lang, f"奖励：{rew_disp}", f"Reward: {rew_disp}"),
                                object_name="WsCardMeta",
                                centered=False,
                            ),
                            stretch=1,
                        )
                        lay.addLayout(al_rew_row)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "当前暂无活跃警报任务。", "No active alerts right now."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        alerts_sec_title = (
            _t(lang, f"警报任务（待完成 {alerts_rem_count}/{len(alert_pairs)}）", f"Alerts ({alerts_rem_count}/{len(alert_pairs)} left)")
            if alerts_done_count > 0
            else _t(lang, f"警报任务（{len(live_alerts)}）", f"Alerts ({len(live_alerts)})")
        )

        inv_pairs = [
            (iv, self._build_task_key("invasion", f"{iv.node}:{iv.desc}:{iv.attacker_reward}:{iv.defender_reward}"))
            for iv in snap.invasions
        ]
        inv_done_count = sum(1 for _, tk in inv_pairs if tk in done_ids)
        inv_rem_count = len(inv_pairs) - inv_done_count
        show_done_invs = "invasions" in self._show_completed_groups

        def _build_invasions() -> None:
            if inv_pairs:
                if inv_done_count > 0:
                    self._body_lay.addWidget(self._make_completed_toggle_bar("invasions", inv_done_count))
                shown_invs = [
                    (iv, tk, tk in done_ids)
                    for iv, tk in inv_pairs
                    if show_done_invs or (tk not in done_ids)
                ]
                if not shown_invs:
                    c, l = self._make_card()
                    lbl = QLabel(_t(lang, "🎉 当前进行中的入侵任务已全部完成！", "🎉 All active invasions completed!"))
                    lbl.setObjectName("WsCardMeta")
                    l.addWidget(lbl)
                    self._body_lay.addWidget(c)
                    return
                for iv, tk, is_done in shown_invs:
                    high = (is_high_value_reward(iv.attacker_reward) or is_high_value_reward(iv.defender_reward)) and not is_done
                    card, lay = self._make_card(highlight=high)
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    if is_done:
                        hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                    elif high:
                        hdr.addWidget(self._make_badge(_t(lang, "★ 高价值奖励", "★ High Value"), "#D97706"))

                    ttl_txt = f"{localize_planet_node(iv.node, lang)} · {localize_event_desc(iv.desc, lang)}"
                    ttl = QLabel(f"<s>{_html.escape(ttl_txt)}</s>" if is_done else ttl_txt)
                    if is_done:
                        ttl.setTextFormat(Qt.TextFormat.RichText)
                    ttl.setObjectName("WsCardMeta" if is_done else "WsCardTitle")
                    ttl.setWordWrap(True)
                    ttl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    hdr.addWidget(ttl, stretch=1)

                    att_faction = iv.attacker_faction or ("Infested" if iv.vs_infested else "")
                    def_faction = iv.defender_faction or ""
                    _inv_tint = "#181818" if is_paper_brutal_theme(self._theme_colors) else None
                    if att_faction:
                        att_ic = FactionIconWidget(att_faction, lang=lang, size_px=18, tint_override=_inv_tint)
                        att_ic.setObjectName("InvasionAttackerIcon")
                        att_ic.setToolTip(localize_faction(att_faction, lang))
                        hdr.addWidget(att_ic)
                    if att_faction or def_faction:
                        clash_ic = FactionIconWidget("crossfire", lang=lang, size_px=16, tint_override=_inv_tint)
                        clash_ic.setObjectName("InvasionClashIcon")
                        clash_ic.setToolTip(_t(lang, "交战", "vs"))
                        hdr.addWidget(clash_ic)
                    if def_faction:
                        def_ic = FactionIconWidget(def_faction, lang=lang, size_px=18, tint_override=_inv_tint)
                        def_ic.setObjectName("InvasionDefenderIcon")
                        def_ic.setToolTip(localize_faction(def_faction, lang))
                        hdr.addWidget(def_ic)

                    pct_lbl = QLabel(f"{iv.completion_pct:.1f}%")
                    pct_lbl.setObjectName("WsCountdown")
                    hdr.addWidget(pct_lbl)
                    hdr.addWidget(self._make_task_complete_btn(tk, is_done=is_done, expiry_utc=None))
                    lay.addLayout(hdr)

                    att_r = (
                        " + ".join(dedupe_reward_tokens([localize_item_name(iv.attacker_reward, lang)]))
                        if iv.attacker_reward
                        else ""
                    )
                    def_r = (
                        " + ".join(dedupe_reward_tokens([localize_item_name(iv.defender_reward, lang)]))
                        if iv.defender_reward
                        else ""
                    )
                    inv_sides: List[Tuple[str, str]] = []
                    if iv.vs_infested:
                        if def_r:
                            inv_sides.append((iv.defender_reward, def_r))
                        elif att_r:
                            inv_sides.append((iv.attacker_reward, att_r))
                    else:
                        if att_r:
                            inv_sides.append((iv.attacker_reward, att_r))
                        if def_r:
                            inv_sides.append((iv.defender_reward, def_r))

                    if inv_sides:
                        inv_rew_row = QHBoxLayout()
                        inv_rew_row.setContentsMargins(0, 0, 0, 0)
                        inv_rew_row.setSpacing(6)
                        for s_idx, (raw_rew, disp_rew) in enumerate(inv_sides):
                            if s_idx > 0:
                                vs_lbl = QLabel("vs")
                                vs_lbl.setObjectName("WsCardMeta")
                                inv_rew_row.addWidget(vs_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
                            clean_en = self._clean_reward_wiki_name(raw_rew)
                            rew_ic = IconManager.instance().create_clickable_icon(
                                self._infer_reward_icon_category(raw_rew, disp_rew),
                                disp_rew,
                                wiki_name=clean_en or raw_rew,
                                en_name=clean_en or raw_rew,
                                zh_name=disp_rew,
                                size=20,
                                lang=lang,
                                theme_colors=self._theme_colors,
                            )
                            inv_rew_row.addWidget(rew_ic, 0, Qt.AlignmentFlag.AlignVCenter)
                            inv_rew_row.addWidget(
                                self._make_item_icon_widget(
                                    disp_rew,
                                    object_name="WsCardMeta",
                                    centered=False,
                                )
                            )
                        inv_rew_row.addStretch(1)
                        lay.addLayout(inv_rew_row)
                    else:
                        lay.addWidget(self._make_item_icon_widget("-", object_name="WsCardMeta", centered=False))

                    bar = QProgressBar()
                    bar.setRange(0, 100)
                    bar.setValue(int(round(iv.completion_pct)))
                    bar.setTextVisible(False)
                    bar.setFixedHeight(7)
                    lay.addWidget(bar)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "当前暂无进行中的入侵任务。", "No active invasions right now."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        inv_sec_title = (
            _t(lang, f"入侵任务（待完成 {inv_rem_count}/{len(inv_pairs)}）", f"Invasions ({inv_rem_count}/{len(inv_pairs)} left)")
            if inv_done_count > 0
            else _t(lang, f"入侵任务（{len(snap.invasions)}）", f"Invasions ({len(snap.invasions)})")
        )

        section_specs: Dict[str, Tuple[str, Callable[[], None], int]] = {
            "sec_events": (events_sec_title, _build_events, len(live_events)),
            "sec_invasions": (inv_sec_title, _build_invasions, len(snap.invasions)),
            "sec_alerts": (alerts_sec_title, _build_alerts, len(live_alerts)),
        }
        section_counts = {k: spec[2] for k, spec in section_specs.items()}
        ordered_keys = self.resolve_invasions_section_order(section_counts)

        if self._invasions_section_order:
            order_bar = QHBoxLayout()
            order_bar.setContentsMargins(0, 0, 0, 0)
            order_bar.setSpacing(6)
            order_bar.addStretch(1)
            lbl_ord = QLabel(_t(lang, "已启用手动区块排序", "Custom section order active"))
            lbl_ord.setObjectName("WsCardMeta")
            order_bar.addWidget(lbl_ord)
            btn_reset_ord = QPushButton(_t(lang, "↺ 恢复默认智能排序", "↺ Reset Smart Order"))
            btn_reset_ord.setObjectName("WsMiniResetBtn")
            btn_reset_ord.setProperty("reset_invasions_order", True)
            btn_reset_ord.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_reset_ord.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_reset_ord.clicked.connect(self.reset_invasions_section_order)
            order_bar.addWidget(btn_reset_ord)
            self._body_lay.addLayout(order_bar)

        total_secs = len(ordered_keys)
        for idx, sec_key in enumerate(ordered_keys):
            sec_title, sec_builder, sec_count = section_specs[sec_key]

            def _make_order_controls(
                hdr_row: QHBoxLayout,
                *,
                _sk: str = sec_key,
                _idx: int = idx,
                _order: List[str] = list(ordered_keys),
            ) -> None:
                hdr_row.addStretch(1)
                btn_up = QPushButton("↑")
                btn_up.setObjectName("WsSectionOrderBtn")
                btn_up.setProperty("section_move_key", _sk)
                btn_up.setProperty("section_move_dir", -1)
                btn_up.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_up.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_up.setMinimumHeight(max(22, self._fpx(12) + 10))
                btn_up.setToolTip(_t(lang, "上移该区块", "Move section up"))
                btn_up.setEnabled(_idx > 0)
                btn_up.clicked.connect(lambda _c=False, sk=_sk, cur=_order: self.move_invasions_section(sk, -1, cur))
                hdr_row.addWidget(btn_up)

                btn_dn = QPushButton("↓")
                btn_dn.setObjectName("WsSectionOrderBtn")
                btn_dn.setProperty("section_move_key", _sk)
                btn_dn.setProperty("section_move_dir", 1)
                btn_dn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_dn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_dn.setMinimumHeight(max(22, self._fpx(12) + 10))
                btn_dn.setToolTip(_t(lang, "下移该区块", "Move section down"))
                btn_dn.setEnabled(_idx < total_secs - 1)
                btn_dn.clicked.connect(lambda _c=False, sk=_sk, cur=_order: self.move_invasions_section(sk, 1, cur))
                hdr_row.addWidget(btn_dn)

            _iae_icons = {"sec_invasions": "alert", "sec_alerts": "bell", "sec_events": "star"}
            self._add_collapsible_section(
                sec_key,
                sec_title,
                sec_builder,
                auto_collapse_empty=(sec_count == 0),
                header_extra_builder=_make_order_controls,
                icon_name=_iae_icons.get(sec_key, ""),
            )

    # 5. Nightwave & Syndicates (Collapsible + Localized Titles/Descriptions/Bounties)
    def _render_nightwave_and_syndicates(self, snap: WorldstateSnapshot) -> None:
        lang = self._lang
        now_utc = self._aligned_now_utc()
        done_ids = self._task_completions.completed_ids(now=now_utc)
        nw = snap.nightwave
        nw_pairs = [
            (ch, self._build_task_key("nightwave", ch.title, ch.expiry_utc))
            for ch in (nw.challenges if nw and nw.challenges else [])
        ]
        nw_done_count = sum(1 for _, tk in nw_pairs if tk in done_ids)
        nw_rem_count = len(nw_pairs) - nw_done_count
        show_done_nw = "nightwave" in self._show_completed_groups

        nw_base_title = (
            _t(lang, f"午夜电波 · 第 {nw.season} 季", f"Nightwave · Season {nw.season}")
            if nw and nw.season > 0
            else _t(lang, "午夜电波 (Nightwave)", "Nightwave")
        )
        nw_title = (
            nw_base_title + _t(lang, f"（待完成 {nw_rem_count}/{len(nw_pairs)}）", f" ({nw_rem_count}/{len(nw_pairs)} left)")
            if nw_done_count > 0
            else nw_base_title
        )

        def _build_nightwave() -> None:
            if nw_pairs:
                if nw_done_count > 0:
                    self._body_lay.addWidget(self._make_completed_toggle_bar("nightwave", nw_done_count))
                shown_nw = [
                    (ch, tk, tk in done_ids)
                    for ch, tk in nw_pairs
                    if show_done_nw or (tk not in done_ids)
                ]
                if not shown_nw:
                    c, l = self._make_card()
                    lbl = QLabel(_t(lang, "🎉 本期午夜电波挑战已全部完成！", "🎉 All Nightwave challenges completed!"))
                    lbl.setObjectName("WsCardMeta")
                    l.addWidget(lbl)
                    self._body_lay.addWidget(c)
                    return
                for ch, tk, is_done in shown_nw:
                    card, lay = self._make_card(highlight=ch.is_elite and not is_done)
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    if is_done:
                        hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                    if ch.is_elite:
                        hdr.addWidget(
                            self._make_badge(
                                f"★ {ch.reputation:,}",
                                "#475569" if is_done else "#D97706",
                                "#CBD5E1" if is_done else "#FFFFFF",
                            )
                        )
                    elif ch.is_daily:
                        hdr.addWidget(
                            self._make_badge(
                                f"{ch.reputation:,}",
                                "#475569" if is_done else "#0284C7",
                                "#CBD5E1" if is_done else "#FFFFFF",
                            )
                        )
                    else:
                        hdr.addWidget(
                            self._make_badge(
                                f"{ch.reputation:,}",
                                "#475569" if is_done else "#7C3AED",
                                "#CBD5E1" if is_done else "#FFFFFF",
                            )
                        )
                    ttl_txt = localize_nightwave_title(ch.title, lang, unique_name=ch.unique_name)
                    ttl = QLabel(f"<s>{_html.escape(ttl_txt)}</s>" if is_done else ttl_txt)
                    if is_done:
                        ttl.setTextFormat(Qt.TextFormat.RichText)
                    ttl.setObjectName("WsCardMeta" if is_done else "WsCardTitle")
                    ttl.setWordWrap(True)
                    if _is_zh_lang(lang) and ttl_txt != ch.title:
                        ttl.setToolTip(ch.title)
                    hdr.addWidget(ttl, stretch=1)
                    hdr.addWidget(self._make_countdown_label(ch.expiry_utc, zh_prefix="", en_prefix=""))
                    hdr.addWidget(self._make_task_complete_btn(tk, is_done=is_done, expiry_utc=ch.expiry_utc))
                    lay.addLayout(hdr)
                    if ch.desc:
                        d = QLabel(localize_nightwave_desc(ch.desc, lang, unique_name=ch.unique_name))
                        d.setWordWrap(True)
                        d.setObjectName("WsCardMeta")
                        if _is_zh_lang(lang) and d.text() != ch.desc:
                            d.setToolTip(ch.desc)
                        lay.addWidget(d)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "当前暂无午夜电波挑战数据。", "No Nightwave challenges available."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        def _build_syndicates() -> None:
            ordered_syns = self.resolve_bounty_syndicates_order(list(snap.syndicates))
            if ordered_syns:
                cur_syn_keys = [s.syndicate for s in ordered_syns]
                total_syns = len(ordered_syns)
                for syn_idx, syn in enumerate(ordered_syns):
                    hub_key = f"bounty_hub_{syn.syndicate}"
                    if hub_key not in self._current_view_section_keys:
                        self._current_view_section_keys.append(hub_key)
                    hub_collapsed = self.is_section_collapsed(hub_key)
                    card, lay = self._make_card()
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    arrow = "▸" if hub_collapsed else "▾"
                    hub_title = localize_syndicate(syn.syndicate, lang)
                    if syn.jobs:
                        hub_title = f"{hub_title}  ({len(syn.jobs)})"
                    btn_hub = QPushButton(f"{arrow} {hub_title}")
                    btn_hub.setObjectName("WsMiniLink")
                    btn_hub.setProperty("bounty_hub_key", syn.syndicate)
                    btn_hub.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_hub.clicked.connect(lambda _c=False, hk=hub_key: self.toggle_section(hk))
                    hdr.addWidget(btn_hub)
                    hdr.addStretch(1)
                    hdr.addWidget(self._make_countdown_label(syn.expiry_utc, zh_prefix="重置：", en_prefix="Resets: "))

                    btn_hub_up = QPushButton("↑")
                    btn_hub_up.setObjectName("WsSectionOrderBtn")
                    btn_hub_up.setProperty("bounty_move_key", syn.syndicate)
                    btn_hub_up.setProperty("bounty_move_dir", -1)
                    btn_hub_up.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_hub_up.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_hub_up.setMinimumHeight(max(22, self._fpx(12) + 10))
                    btn_hub_up.setToolTip(_t(lang, "上移该赏金集团", "Move bounty hub up"))
                    btn_hub_up.setEnabled(syn_idx > 0)
                    btn_hub_up.clicked.connect(
                        lambda _c=False, sk=syn.syndicate, cur=list(cur_syn_keys): self.move_bounty_syndicate(sk, -1, cur)
                    )
                    hdr.addWidget(btn_hub_up)

                    btn_hub_dn = QPushButton("↓")
                    btn_hub_dn.setObjectName("WsSectionOrderBtn")
                    btn_hub_dn.setProperty("bounty_move_key", syn.syndicate)
                    btn_hub_dn.setProperty("bounty_move_dir", 1)
                    btn_hub_dn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_hub_dn.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_hub_dn.setMinimumHeight(max(22, self._fpx(12) + 10))
                    btn_hub_dn.setToolTip(_t(lang, "下移该赏金集团", "Move bounty hub down"))
                    btn_hub_dn.setEnabled(syn_idx < total_syns - 1)
                    btn_hub_dn.clicked.connect(
                        lambda _c=False, sk=syn.syndicate, cur=list(cur_syn_keys): self.move_bounty_syndicate(sk, 1, cur)
                    )
                    hdr.addWidget(btn_hub_dn)
                    lay.addLayout(hdr)

                    if not hub_collapsed:
                        if not syn.jobs:
                            pending_lbl = QLabel(
                                _t(
                                    lang,
                                    "当前集团轮换倒计时已实时同步；具体赏金任务列表待上游开放后自动展示。",
                                    "Rotation timer is synced live; detailed bounty list will appear automatically once available.",
                                )
                            )
                            pending_lbl.setObjectName("WsCardMeta")
                            pending_lbl.setWordWrap(True)
                            lay.addWidget(pending_lbl)
                        for bj in syn.jobs:
                            box = QFrame()
                            box.setObjectName("WsBountyBox")
                            b_lay = QVBoxLayout(box)
                            b_lay.setContentsMargins(8, 6, 8, 6)
                            b_lay.setSpacing(3)

                            top_r = QHBoxLayout()
                            top_r.setSpacing(5)
                            # Difficulty badges: Normal / Steel Path (omitted for Zariman/Cavia/1999 where Normal & SP share the same mission)
                            if bj.difficulty == "sp":
                                top_r.addWidget(self._make_badge(_t(lang, "钢铁", "SP"), "#991B1B"))
                            elif bj.difficulty == "normal":
                                top_r.addWidget(self._make_badge(_t(lang, "普通", "Normal"), "#0284C7"))

                            # Explicit mission-type badge (Zariman / Cavia / 1999)
                            if bj.mission_type:
                                top_r.addWidget(
                                    self._make_badge(localize_mission_type(bj.mission_type, lang), "#7C3AED")
                                )

                            t_lbl = QLabel(localize_bounty_job(bj.title, lang))
                            t_lbl.setObjectName("WsCardTitle")
                            t_lbl.setWordWrap(True)
                            top_r.addWidget(t_lbl, stretch=1)

                            if bj.level_range:
                                lv_lbl = QLabel(bj.level_range)
                                lv_lbl.setObjectName("WsCardMeta")
                                top_r.addWidget(lv_lbl)
                            if bj.standing_reward:
                                top_r.addWidget(self._make_badge(bj.standing_reward, "#334155", "#FDE68A"))
                            b_lay.addLayout(top_r)

                            if bj.challenge_hint or bj.ally:
                                sub_r = QHBoxLayout()
                                sub_r.setSpacing(6)
                                if bj.challenge_hint:
                                    c_lbl = QLabel(bj.challenge_hint)
                                    c_lbl.setWordWrap(True)
                                    c_lbl.setObjectName("WsCardMeta")
                                    sub_r.addWidget(c_lbl, stretch=1)
                                else:
                                    sub_r.addStretch(1)
                                if bj.ally:
                                    sub_r.addWidget(self._make_badge(bj.ally, "#1E3A5F", "#BAE6FD"))
                                b_lay.addLayout(sub_r)

                            lay.addWidget(box)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "暂无赏金任务数据。", "No bounty missions available."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        nw_section_specs: Dict[str, Tuple[str, Callable[[], None]]] = {
            "sec_nightwave": (nw_title, _build_nightwave),
            "sec_syndicates": (
                _t(
                    lang,
                    f"开放世界与枢纽赏金（{len(snap.syndicates)}）",
                    f"🏛 Open-World & Hub Bounties ({len(snap.syndicates)})",
                ),
                _build_syndicates,
            ),
        }
        ordered_nw_secs = self.resolve_nightwave_section_order()
        total_nw_secs = len(ordered_nw_secs)
        for sec_idx, sec_key in enumerate(ordered_nw_secs):
            sec_title, sec_builder = nw_section_specs[sec_key]

            def _make_nw_order_controls(
                hdr_row: QHBoxLayout,
                *,
                _sk: str = sec_key,
                _idx: int = sec_idx,
            ) -> None:
                hdr_row.addStretch(1)
                btn_up = QPushButton("↑")
                btn_up.setObjectName("WsSectionOrderBtn")
                btn_up.setProperty("nw_section_move_key", _sk)
                btn_up.setProperty("nw_section_move_dir", -1)
                btn_up.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_up.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_up.setMinimumHeight(max(22, self._fpx(12) + 10))
                btn_up.setToolTip(_t(lang, "上移该区块", "Move section up"))
                btn_up.setEnabled(_idx > 0)
                btn_up.clicked.connect(lambda _c=False, sk=_sk: self.move_nightwave_section(sk, -1))
                hdr_row.addWidget(btn_up)

                btn_dn = QPushButton("↓")
                btn_dn.setObjectName("WsSectionOrderBtn")
                btn_dn.setProperty("nw_section_move_key", _sk)
                btn_dn.setProperty("nw_section_move_dir", 1)
                btn_dn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_dn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_dn.setMinimumHeight(max(22, self._fpx(12) + 10))
                btn_dn.setToolTip(_t(lang, "下移该区块", "Move section down"))
                btn_dn.setEnabled(_idx < total_nw_secs - 1)
                btn_dn.clicked.connect(lambda _c=False, sk=_sk: self.move_nightwave_section(sk, 1))
                hdr_row.addWidget(btn_dn)

            _nw_icons = {"sec_nightwave": "radio", "sec_syndicates": "landmark", "sec_bounties": "landmark"}
            self._add_collapsible_section(
                sec_key,
                sec_title,
                sec_builder,
                header_extra_builder=_make_nw_order_controls,
                icon_name=_nw_icons.get(sec_key, ""),
            )
