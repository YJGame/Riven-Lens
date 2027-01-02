"""Overview sub-view Mixin for WorldstateTabWidget."""

from __future__ import annotations

from typing import List, Tuple

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QWidget,
)

from src.icon_manager import IconManager
from src.weekly_vendors import (
    compute_next_weekly_reset_utc,
    current_weekly_reset_key,
)
from src.worldstate.helpers import CycleStateIconWidget, _is_zh_lang, _t
from src.worldstate_client import (
    WorldstateSnapshot,
    advance_cycle_to_now,
    is_expired,
    is_high_value_reward,
    localize_boss,
    localize_cycle_state,
    localize_item_name,
    localize_planet_node,
)


class WorldstateOverviewMixin:
    """Overview sub-view rendering methods mixed into WorldstateTabWidget."""

    # 1. Overview (All sections collapsible/expandable)
    def _render_overview(self, snap: WorldstateSnapshot) -> None:
        lang = self._lang
        now_utc = self._aligned_now_utc()
        if snap.cycles:
            snap.cycles = [advance_cycle_to_now(c, now=now_utc) for c in snap.cycles]

        # Collapsible Open-World Cycles
        def _build_cycles() -> None:
            if not snap.cycles:
                return
            grid = QGridLayout()
            grid.setSpacing(8)
            for idx, cyc in enumerate(snap.cycles):
                card, lay = self._make_card(highlight=cyc.highlight_alert)
                top = QHBoxLayout()
                top.setSpacing(6)
                title = QLabel(cyc.name_zh if _is_zh_lang(lang) else cyc.name_en)
                title.setObjectName("WsCardTitle")
                top.addWidget(title, stretch=1)

                state_tip = localize_cycle_state(cyc.state_raw, lang)
                icon_w = CycleStateIconWidget(cyc.state_raw, tooltip_text=state_tip, size_px=28)
                top.addWidget(icon_w)
                lay.addLayout(top)

                lay.addWidget(
                    self._make_countdown_label(
                        cyc.expiry_utc,
                        zh_prefix="距离切换：",
                        en_prefix="Next switch: ",
                    )
                )
                lay.addWidget(self._make_cycle_progress_bar(cyc))

                if cyc.highlight_alert:
                    eid_tip = QLabel(_t(lang, "⚡ 夜灵平野夜晚：可狩猎三傻", "⚡ Cetus Night: Eidolon Hunt active"))
                    eid_tip.setWordWrap(True)
                    eid_color = "#B45309" if self._is_light_theme() else "#FDE68A"
                    eid_tip.setStyleSheet(
                        f"color: {eid_color}; font-size: {self._fpx(11)}px; font-weight: 600; background: transparent; border: none;"
                    )
                    lay.addWidget(eid_tip)
                if cyc.extra_note:
                    note = QLabel(cyc.extra_note)
                    note.setWordWrap(True)
                    note.setObjectName("WsCardMeta")
                    lay.addWidget(note)

                grid.addWidget(card, idx // 2, idx % 2)
            self._body_lay.addLayout(grid)

        self._add_collapsible_section(
            "ov_cycles",
            _t(lang, "⏱ 开放世界与星球时间循环", "⏱ Open-World & Planet Cycles"),
            _build_cycles,
        )

        # Collapsible Pinned High-Value Rare Invasions / Alerts (hide completed)
        done_ids = self._task_completions.completed_ids(now=now_utc)
        claimed_ids = self._weekly_claims.claimed_ids(week_key=current_weekly_reset_key(now_utc))

        active_invs = [
            iv for iv in snap.invasions
            if self._build_task_key("invasion", f"{iv.node}:{iv.desc}:{iv.attacker_reward}:{iv.defender_reward}") not in done_ids
        ]
        active_alerts = [
            al for al in snap.alerts
            if not is_expired(al.expiry_utc, now=now_utc)
            and self._build_task_key("alert", f"{al.node}:{al.description}:{al.reward}", al.expiry_utc) not in done_ids
        ]
        rare_invs = [
            iv for iv in active_invs
            if is_high_value_reward(iv.attacker_reward) or is_high_value_reward(iv.defender_reward)
        ]
        rare_alerts = [
            al for al in active_alerts
            if is_high_value_reward(al.reward)
        ]
        if rare_invs or rare_alerts:
            def _build_pinned() -> None:
                pin_card, pin_lay = self._make_card(highlight=True)
                for al in rare_alerts:
                    r_lbl = QLabel(
                        _t(
                            lang,
                            f"🔔 警报：{localize_item_name(al.reward, lang)} · {localize_planet_node(al.node, lang)}",
                            f"🔔 Alert: {al.reward} · {al.node}",
                        )
                    )
                    r_lbl.setWordWrap(True)
                    r_lbl.setObjectName("WsCardTitle")
                    pin_lay.addWidget(r_lbl)
                for iv in rare_invs:
                    att_r = localize_item_name(iv.attacker_reward, lang) or "-"
                    def_r = localize_item_name(iv.defender_reward, lang) or "-"
                    desc = def_r if iv.vs_infested else f"{att_r} vs {def_r}"
                    r_lbl = QLabel(
                        _t(
                            lang,
                            f"🚨 入侵 ({iv.completion_pct:.0f}%)：{desc} · {localize_planet_node(iv.node, lang)}",
                            f"🚨 Invasion ({iv.completion_pct:.0f}%): {desc} · {iv.node}",
                        )
                    )
                    r_lbl.setWordWrap(True)
                    r_lbl.setObjectName("WsCardTitle")
                    pin_lay.addWidget(r_lbl)
                jump_row = QHBoxLayout()
                jump_row.addStretch(1)
                btn_go_inv = QPushButton(_t(lang, "前往入侵与警报 →", "Open Invasions & Alerts →"))
                btn_go_inv.setObjectName("SecondaryBtn")
                btn_go_inv.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_go_inv.clicked.connect(lambda: self.set_subview("invasions"))
                jump_row.addWidget(btn_go_inv)
                pin_lay.addLayout(jump_row)
                self._body_lay.addWidget(pin_card)

            self._add_collapsible_section(
                "ov_pinned",
                _t(lang, "★ 高价值稀有奖励提醒（置顶）", "★ High-Value Rewards (Pinned)"),
                _build_pinned,
            )

        # Collapsible Void Trader Quick Status
        if snap.void_trader is not None:
            vt = snap.void_trader

            def _build_baro_quick() -> None:
                card, lay = self._make_card(highlight=vt.is_active)
                row = QHBoxLayout()
                loc_str = localize_planet_node(vt.location, lang) or "-"
                baro_name = _t(lang, "虚空商人 Baro Ki'Teer", vt.character)
                if vt.is_active:
                    ttl = QLabel(
                        _t(
                            lang,
                            f"✨ {baro_name} 已抵达 · {loc_str}（共 {len(vt.inventory)} 件商品）",
                            f"✨ {baro_name} is HERE · {loc_str} ({len(vt.inventory)} items)",
                        )
                    )
                else:
                    ttl = QLabel(
                        _t(
                            lang,
                            f"🛸 {baro_name} 尚未抵达 · 预定地点：{loc_str}",
                            f"🛸 {baro_name} is away · Next relay: {loc_str}",
                        )
                    )
                ttl.setObjectName("WsCardTitle")
                ttl.setWordWrap(True)
                row.addWidget(ttl, stretch=1)
                btn_baro = QPushButton(_t(lang, "查看详情 →", "Details →"))
                btn_baro.setObjectName("SecondaryBtn")
                btn_baro.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_baro.clicked.connect(lambda: self.set_subview("baro_news"))
                row.addWidget(btn_baro)
                lay.addLayout(row)

                if vt.is_active:
                    lay.addWidget(self._make_countdown_label(vt.expiry_utc, zh_prefix="距离离开：", en_prefix="Departs in: "))
                else:
                    lay.addWidget(self._make_countdown_label(vt.activation_utc, zh_prefix="距离抵达：", en_prefix="Arrives in: "))
                self._body_lay.addWidget(card)

            self._add_collapsible_section(
                "ov_baro",
                _t(lang, "虚空商人（奸商）", "Void Trader (Baro Ki'Teer)"),
                _build_baro_quick,
                icon_name="gem",
            )

        # Collapsible Steel Path Weekly & Darvo Daily Deal (hide if claimed/completed)
        show_sp = bool(snap.steel_path) and ("teshin_featured" not in claimed_ids)
        active_deals = [
            dd for dd in snap.daily_deals
            if self._build_task_key("darvo", dd.item, dd.expiry_utc) not in done_ids
        ]
        show_darvo = bool(active_deals)
        if show_sp or show_darvo:
            def _build_sp_deal() -> None:
                narrow = self._is_deals_narrow()
                self._deals_narrow_layout = narrow
                dual_grid = QGridLayout()
                dual_grid.setSpacing(8)
                deal_cards: List[QWidget] = []
                if show_sp and snap.steel_path:
                    sp = snap.steel_path
                    c_sp, l_sp = self._make_card()
                    sp_hdr = QHBoxLayout()
                    sp_hdr.setSpacing(6)
                    t_sp = QLabel(_t(lang, "泰辛钢铁精华周常", "Teshin Steel Path Weekly"))
                    t_sp.setObjectName("WsCardTitle")
                    t_sp.setWordWrap(True)
                    t_sp.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    sp_hdr.addWidget(t_sp, stretch=1)
                    btn_sp_claim = QPushButton(_t(lang, "✓ 已兑换", "✓ Claimed"))
                    btn_sp_claim.setObjectName("SecondaryBtn")
                    btn_sp_claim.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    btn_sp_claim.setCursor(Qt.CursorShape.PointingHandCursor)
                    btn_sp_claim.setProperty("weekly_item_id", "teshin_featured")
                    btn_sp_claim.clicked.connect(lambda _c=False: self._on_claim_weekly_vendor("teshin_featured"))
                    sp_hdr.addWidget(btn_sp_claim)
                    l_sp.addLayout(sp_hdr)
                    sp_name = localize_item_name(sp.reward_name, lang)
                    sp_row = QHBoxLayout()
                    sp_row.setContentsMargins(0, 0, 0, 0)
                    sp_row.setSpacing(6)
                    sp_clean_en = self._clean_reward_wiki_name(sp.reward_name)
                    sp_ic = IconManager.instance().create_clickable_icon(
                        self._infer_reward_icon_category(sp.reward_name, sp_name),
                        sp_name,
                        wiki_name=sp_clean_en or sp.reward_name,
                        en_name=sp_clean_en or sp.reward_name,
                        zh_name=sp_name,
                        size=20,
                        lang=lang,
                        theme_colors=self._theme_colors,
                    )
                    sp_row.addWidget(sp_ic, 0, Qt.AlignmentFlag.AlignVCenter)
                    v_sp = self._make_item_icon_widget(
                        _t(lang, f"{sp_name}（{sp.cost} 钢铁精华）", f"{sp_name} ({sp.cost} Steel Essence)"),
                        object_name="WsCardMeta",
                        centered=False,
                    )
                    sp_row.addWidget(v_sp, stretch=1)
                    l_sp.addLayout(sp_row)
                    l_sp.addWidget(self._make_countdown_label(sp.expiry_utc, zh_prefix="剩余：", en_prefix="Left: "))
                    deal_cards.append(c_sp)
                if show_darvo and active_deals:
                    dd = active_deals[0]
                    dd_key = self._build_task_key("darvo", dd.item, dd.expiry_utc)
                    rem = max(0, dd.total - dd.sold)
                    c_dd, l_dd = self._make_card()
                    dd_hdr = QHBoxLayout()
                    dd_hdr.setSpacing(6)
                    t_dd = QLabel(_t(lang, f"Darvo 特惠 (-{dd.discount}%)", f"Darvo Deal (-{dd.discount}%)"))
                    t_dd.setObjectName("WsCardTitle")
                    t_dd.setWordWrap(True)
                    t_dd.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
                    dd_hdr.addWidget(t_dd, stretch=1)
                    dd_hdr.addWidget(self._make_task_complete_btn(dd_key, is_done=False, expiry_utc=dd.expiry_utc))
                    l_dd.addLayout(dd_hdr)
                    dd_name = localize_item_name(dd.item, lang)
                    v_dd = QLabel(
                        _t(
                            lang,
                            f"{dd_name} · {dd.sale_price} 白金（原价 {dd.original_price}）· 库存 {rem}/{dd.total}",
                            f"{dd_name} · {dd.sale_price}p (was {dd.original_price}p) · Stock {rem}/{dd.total}",
                        )
                    )
                    v_dd.setWordWrap(True)
                    v_dd.setObjectName("WsCardMeta")
                    l_dd.addWidget(v_dd)
                    l_dd.addWidget(self._make_countdown_label(dd.expiry_utc, zh_prefix="剩余：", en_prefix="Left: "))
                    deal_cards.append(c_dd)
                if narrow or len(deal_cards) <= 1:
                    for row_i, card_w in enumerate(deal_cards):
                        dual_grid.addWidget(card_w, row_i, 0)
                    dual_grid.setColumnStretch(0, 1)
                else:
                    for col_i, card_w in enumerate(deal_cards):
                        dual_grid.addWidget(card_w, 0, col_i)
                        dual_grid.setColumnStretch(col_i, 1)
                self._body_lay.addLayout(dual_grid)

            self._add_collapsible_section(
                "ov_deals",
                _t(lang, "本周钢铁奖励 & 今日特惠", "Steel Path Weekly & Daily Deal"),
                _build_sp_deal,
                icon_name="flame",
            )

        # Collapsible Clickable Quick-Jump Overview Rows (hide completed/claimed items)
        live_fissures = [f for f in snap.fissures if not is_expired(f.expiry_utc, now=now_utc)]
        live_events = [ev for ev in snap.events if not is_expired(ev.expiry_utc, now=now_utc)]
        sp_fissures = sum(1 for f in live_fissures if f.is_hard)

        jump_items: List[Tuple[str, str]] = []
        if live_fissures:
            has_fissure_icon = IconManager.instance().get_static_icon_path("void_fissure") is not None
            jump_items.append(
                (
                    "fissures",
                    _t(
                        lang,
                        f"虚空裂缝：{len(live_fissures)} 个活跃（含钢铁之路 {sp_fissures} 个）  →",
                        f"Void Fissures: {len(live_fissures)} active ({sp_fissures} Steel Path)  →",
                    )
                    if has_fissure_icon
                    else _t(
                        lang,
                        f"✦ 虚空裂缝：{len(live_fissures)} 个活跃（含钢铁之路 {sp_fissures} 个）  →",
                        f"✦ Void Fissures: {len(live_fissures)} active ({sp_fissures} Steel Path)  →",
                    ),
                )
            )
        if active_invs or active_alerts or live_events:
            jump_items.append(
                (
                    "invasions",
                    _t(
                        lang,
                        f"入侵 / 警报 / 活动：{len(active_invs)} 入侵（{len(rare_invs)} 稀有）· {len(active_alerts)} 警报 · {len(live_events)} 活动  →",
                        f"Invasions / Alerts / Events: {len(active_invs)} invasions ({len(rare_invs)} rare) · {len(active_alerts)} alerts · {len(live_events)} events  →",
                    ),
                )
            )

        if snap.sortie or snap.archon_hunt or snap.archimedeas or snap.circuit or snap.calendar:
            parts: List[str] = []
            if snap.sortie:
                s_key = self._build_task_key("sortie", snap.sortie.boss, snap.sortie.expiry_utc)
                if s_key not in done_ids:
                    parts.append(_t(lang, f"突击：{localize_boss(snap.sortie.boss, lang)}", f"Sortie: {snap.sortie.boss}"))
            if snap.archon_hunt:
                a_key = self._build_task_key("archon", snap.archon_hunt.boss, snap.archon_hunt.expiry_utc)
                if a_key not in done_ids:
                    parts.append(_t(lang, f"执刑官：{localize_boss(snap.archon_hunt.boss, lang)}", f"Archon: {snap.archon_hunt.boss}"))
            if snap.circuit:
                c_exp = snap.circuit.expiry_utc or compute_next_weekly_reset_utc(now_utc)
                c_key = self._build_task_key("circuit", current_weekly_reset_key(now_utc), c_exp)
                if c_key not in done_ids:
                    parts.append(_t(lang, "无尽回廊", "Circuit"))
            if snap.calendar:
                cal_exp = snap.calendar.expiry_utc or compute_next_weekly_reset_utc(now_utc)
                cal_ident = f"{snap.calendar.season}_{snap.calendar.year_iteration}"
                cal_key = self._build_task_key("calendar", cal_ident, cal_exp)
                if cal_key not in done_ids:
                    parts.append(_t(lang, "1999日历", "1999 Calendar"))
            if snap.archimedeas:
                rem_arch = [
                    ar for ar in snap.archimedeas
                    if self._build_task_key("archimedea", ar.kind, ar.expiry_utc) not in done_ids
                ]
                if rem_arch:
                    parts.append(_t(lang, f"科研：{len(rem_arch)} 项", f"Archimedea: {len(rem_arch)}"))
            if parts:
                jump_items.append(("sortie", "  ·  ".join(parts) + "  →"))

        if snap.nightwave:
            rem_nw = [
                ch for ch in (snap.nightwave.challenges or [])
                if self._build_task_key("nightwave", ch.title, ch.expiry_utc) not in done_ids
            ]
            if rem_nw:
                jump_items.append(
                    (
                        "nightwave",
                        _t(
                            lang,
                            f"午夜电波与赏金：{len(rem_nw)} 项待完成 · {len(snap.syndicates)} 个赏金枢纽  →",
                            f"Nightwave & Bounties: {len(rem_nw)} remaining · {len(snap.syndicates)} hubs  →",
                        ),
                    )
                )

        if jump_items:
            def _build_summary() -> None:
                icon_mgr = IconManager.instance()
                has_fissure_icon = icon_mgr.get_static_icon_path("void_fissure") is not None
                fissure_col = str(self._theme_colors.get("text", "#F3ECFF"))
                for target_view, text_lbl in jump_items:
                    jb = QPushButton(text_lbl)
                    jb.setObjectName("WsJumpRow")
                    jb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    if target_view == "fissures" and has_fissure_icon:
                        px = max(16, self._fpx(16))
                        jb.setIcon(icon_mgr.get_tinted_qicon("void_fissure", size=px, color_hex=fissure_col))
                        jb.setIconSize(QSize(px, px))
                    else:
                        _j_map = {"invasions": "alert", "sortie": "swords", "nightwave": "radio"}
                        _jg = _j_map.get(target_view, "")
                        if _jg:
                            jb.setIcon(icon_mgr.get_mono_glyph_icon(_jg, size=15, color_hex=self._theme_colors.get("text", "#181818")))
                            jb.setIconSize(QSize(15, 15))
                    jb.setCursor(Qt.CursorShape.PointingHandCursor)
                    jb.clicked.connect(lambda _c=False, tv=target_view: self.set_subview(tv))
                    self._body_lay.addWidget(jb)

            self._add_collapsible_section(
                "ov_summary",
                _t(lang, "当前活跃轮换速览（点击直达）", "Active Rotations (Click to Jump)"),
                _build_summary,
                icon_name="pin",
            )
