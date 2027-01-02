"""Baro Ki'Teer, Weekly Vendors, Valence Shops, Daily Deals & News mixin for WorldstateTabWidget."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Tuple

from PyQt6.QtCore import QSize, Qt
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from src.icon_manager import IconManager, infer_item_category_key
from src.settings_manager import is_paper_brutal_theme
from src.weekly_vendors import (
    ValenceShopRotation,
    build_weekly_vendor_items,
    compute_next_weekly_reset_utc,
    current_weekly_reset_key,
)
from src.worldstate.helpers import (
    RainbowBorderFrame,
    _AdaptiveWrapLabel,
    _is_zh_lang,
    _t,
)
from src.worldstate_client import (
    BARO_CATEGORY_LABELS,
    WorldstateSnapshot,
    group_and_sort_baro_inventory,
    localize_item_name,
    localize_planet_node,
)


class WorldstateBaroVendorsMixin:
    """Baro Ki'Teer, Weekly Vendors, Valence Shops (Coda/Tenet), Darvo Deals & News."""

    def _render_baro_deals_news(self, snap: WorldstateSnapshot) -> None:
        lang = self._lang

        def _build_baro_full() -> None:
            vt = snap.void_trader
            if vt is None:
                c, l = self._make_card()
                l.addWidget(QLabel(_t(lang, "暂无虚空商人数据。", "No Void Trader data.")))
                self._body_lay.addWidget(c)
                return
            card, lay = self._make_card(highlight=vt.is_active)
            hdr = QHBoxLayout()
            loc = localize_planet_node(vt.location, lang) or "-"
            baro_name = _t(lang, "虚空商人 Baro Ki'Teer", vt.character)
            ttl = QLabel(f"{baro_name} · {loc}")
            ttl.setObjectName("WsCardTitle")
            hdr.addWidget(ttl, stretch=1)
            if vt.is_active:
                hdr.addWidget(self._make_countdown_label(vt.expiry_utc, zh_prefix="离开倒计时：", en_prefix="Departs: "))
            else:
                hdr.addWidget(self._make_countdown_label(vt.activation_utc, zh_prefix="抵达倒计时：", en_prefix="Arrives: "))
            lay.addLayout(hdr)

            if vt.is_active and vt.inventory:
                inp_baro = QLineEdit(self._baro_search)
                inp_baro.setClearButtonEnabled(True)
                inp_baro.setPlaceholderText(
                    _t(lang, "搜索奸商商品（支持中英文，如 持久力 / Primed / 棱晶）…", "Filter Baro inventory...")
                )
                inp_baro.textEdited.connect(self._on_baro_search_edited)
                self._inp_baro_search = inp_baro
                lay.addWidget(inp_baro)

                ctrl_lay = QHBoxLayout()
                ctrl_lay.setContentsMargins(0, 2, 0, 0)
                ctrl_lay.setSpacing(10)
                chk_hide = QCheckBox(_t(lang, "隐藏已拥有", "Hide owned"))
                chk_hide.setObjectName("WsBaroHideOwnedChk")
                chk_hide.setChecked(self._baro_hide_owned)
                chk_hide.setCursor(Qt.CursorShape.PointingHandCursor)
                chk_hide.toggled.connect(self._on_baro_hide_owned_toggled)
                self._baro_hide_owned_chk = chk_hide
                ctrl_lay.addWidget(chk_hide)

                lbl_hidden = QLabel("")
                lbl_hidden.setObjectName("WsBaroHiddenSummary")
                lbl_hidden.setStyleSheet(
                    f"QLabel {{ font-size: {self._fpx(11)}px; color: rgba(148, 163, 184, 210); background: transparent; }}"
                )
                lbl_hidden.hide()
                self._baro_hidden_summary_lbl = lbl_hidden
                ctrl_lay.addWidget(lbl_hidden)
                ctrl_lay.addStretch(1)
                lay.addLayout(ctrl_lay)

                self._baro_items_container = QWidget()
                self._baro_items_lay = QVBoxLayout(self._baro_items_container)
                self._baro_items_lay.setContentsMargins(0, 4, 0, 0)
                self._baro_items_lay.setSpacing(4)
                lay.addWidget(self._baro_items_container)
                self._populate_baro_inventory(vt.inventory, preserve_scroll=False)
            else:
                away_lbl = QLabel(
                    _t(
                        lang,
                        "虚空商人目前正在虚空中旅途，抵达中继站后将在此展示完整商品清单与杜卡德价格。",
                        "Baro Ki'Teer is currently away. Full inventory & Ducat prices will appear here once he arrives.",
                    )
                )
                away_lbl.setWordWrap(True)
                away_lbl.setObjectName("WsCardMeta")
                lay.addWidget(away_lbl)
            self._body_lay.addWidget(card)

        self._add_collapsible_section(
            "sec_baro",
            _t(lang, "虚空商人（奸商）到访与商品", "Void Trader (Baro Ki'Teer)"),
            _build_baro_full,
            icon_name="gem",
        )

        # Weekly-Limited Vendor Exchanges (auto-resets every Monday 00:00 UTC)
        teshin_rew_en = snap.steel_path.reward_name if snap.steel_path else ""
        teshin_rew_zh = localize_item_name(teshin_rew_en, "zh_CN") if teshin_rew_en else ""
        teshin_cost = snap.steel_path.cost if snap.steel_path else 0
        has_live_acrithis = bool(snap.acrithis_items)
        all_weekly_items = build_weekly_vendor_items(
            teshin_reward_zh=teshin_rew_zh,
            teshin_reward_en=teshin_rew_en,
            teshin_cost=teshin_cost,
            acrithis_items=snap.acrithis_items,
            natahgasa_items=snap.natahgasa_items,
            bird3_shard_key=snap.bird3_shard_key,
        )
        now_aligned = self._aligned_now_utc()
        claimed_ids = self._weekly_claims.claimed_ids(week_key=current_weekly_reset_key(now_aligned))
        claimed_count = sum(1 for it in all_weekly_items if it.item_id in claimed_ids)
        remaining_count = len(all_weekly_items) - claimed_count

        def _build_weekly_vendors() -> None:
            is_narrow_v = self._layout_tier() == "narrow"
            ctrl_card, ctrl_lay = self._make_card()
            cd_weekly = self._make_countdown_label(
                compute_next_weekly_reset_utc(now_aligned),
                zh_prefix="下周一刷新：",
                en_prefix="Next Monday reset: ",
            )

            ctrl_row = QHBoxLayout()
            ctrl_row.setSpacing(6)
            if is_narrow_v:
                cd_weekly.setWordWrap(True)
                ctrl_lay.addWidget(cd_weekly)
                ctrl_row.addStretch(1)
            else:
                ctrl_row.addWidget(cd_weekly)
                ctrl_row.addStretch(1)

            btn_show_claimed = QPushButton(
                _t(
                    lang,
                    f"{'🙈 隐藏已兑换' if self._show_claimed_vendors else '👁 显示已兑换'} ({claimed_count})",
                    f"{'🙈 Hide Claimed' if self._show_claimed_vendors else '👁 Show Claimed'} ({claimed_count})",
                )
            )
            btn_show_claimed.setObjectName("SecondaryBtn")
            btn_show_claimed.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn_show_claimed.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            btn_show_claimed.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_show_claimed.clicked.connect(self._on_toggle_show_claimed_vendors)
            ctrl_row.addWidget(btn_show_claimed)

            if claimed_count > 0:
                btn_reset_claims = QPushButton(_t(lang, "↺ 全部恢复", "↺ Reset All"))
                btn_reset_claims.setObjectName("SecondaryBtn")
                btn_reset_claims.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_reset_claims.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                btn_reset_claims.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_reset_claims.clicked.connect(self._on_reset_weekly_claims)
                ctrl_row.addWidget(btn_reset_claims)

            ctrl_lay.addLayout(ctrl_row)
            tip_lbl = QLabel(
                _t(
                    lang,
                    "点击任意兑换项右侧「✓ 已兑换」即可隐藏直至下周一 00:00 UTC 自动恢复；误点可点上方「👁 显示已兑换」恢复。",
                    "Click '✓ Claimed' to hide an exchange until the next Monday 00:00 UTC reset. Toggle 'Show Claimed' above to restore.",
                )
            )
            tip_lbl.setWordWrap(True)
            tip_lbl.setObjectName("WsCardMeta")
            ctrl_lay.addWidget(tip_lbl)
            self._body_lay.addWidget(ctrl_card)

            # Group by vendor preserving deterministic order (user's 5 named vendors first)
            vendor_groups: List[Tuple[str, List[Any]]] = []
            vendor_idx_map: Dict[str, int] = {}
            for it in all_weekly_items:
                if it.vendor_key not in vendor_idx_map:
                    vendor_idx_map[it.vendor_key] = len(vendor_groups)
                    vendor_groups.append((it.vendor_key, []))
                vendor_groups[vendor_idx_map[it.vendor_key]][1].append(it)

            # If Acrithis has not updated for this week yet, insert an explicit `未更新` slot right after Iron Wake
            if not has_live_acrithis and "acrithis" not in vendor_idx_map:
                insert_pos = 1 if (vendor_groups and vendor_groups[0][0] == "ironwake") else 0
                vendor_groups.insert(insert_pos, ("acrithis_unupdated", []))

            visible_vendor_cards = 0
            for vkey, items in vendor_groups:
                if vkey == "acrithis_unupdated":
                    visible_vendor_cards += 1
                    vcard, vlay = self._make_card()
                    vhdr = QHBoxLayout()
                    vhdr.setSpacing(6)
                    v_name = QLabel(_t(lang, "言录使", "Acrithis"))
                    v_name.setObjectName("WsCardTitle")
                    vhdr.addWidget(v_name)
                    vhdr.addWidget(self._make_badge(_t(lang, "未更新", "Not Updated"), "#475569", "#F8FAFC"))
                    vhdr.addStretch(1)
                    v_loc = QLabel(_t(lang, "双衍王境 / 居住舱", "Duviri / Dormizone"))
                    v_loc.setObjectName("WsCardMeta")
                    vhdr.addWidget(v_loc)
                    vlay.addLayout(vhdr)
                    self._body_lay.addWidget(vcard)
                    continue

                shown_items = [
                    it for it in items
                    if self._show_claimed_vendors or (it.item_id not in claimed_ids)
                ]
                if not shown_items:
                    continue
                visible_vendor_cards += 1
                first = shown_items[0]
                vcard, vlay = self._make_card()
                v_name = QLabel(first.vendor_zh if _is_zh_lang(lang) else first.vendor_en)
                v_name.setObjectName("WsCardTitle")
                v_loc = QLabel(first.location_zh if _is_zh_lang(lang) else first.location_en)
                v_loc.setObjectName("WsCardMeta")
                if is_narrow_v:
                    vhdr_v = QVBoxLayout()
                    vhdr_v.setSpacing(2)
                    v_name.setWordWrap(True)
                    v_loc.setWordWrap(True)
                    vhdr_v.addWidget(v_name)
                    vhdr_v.addWidget(v_loc)
                    vlay.addLayout(vhdr_v)
                else:
                    vhdr_h = QHBoxLayout()
                    vhdr_h.setSpacing(6)
                    vhdr_h.addWidget(v_name, stretch=1)
                    vhdr_h.addWidget(v_loc)
                    vlay.addLayout(vhdr_h)

                for it in shown_items:
                    is_done = it.item_id in claimed_ids
                    box = QFrame()
                    box.setObjectName("WsBountyBox")
                    bl = QHBoxLayout(box)
                    bl.setContentsMargins(8, 5, 8, 5)
                    bl.setSpacing(8)

                    info_col = QVBoxLayout()
                    info_col.setSpacing(2)
                    top_r = QHBoxLayout()
                    top_r.setSpacing(6)
                    lim_txt = it.limit_zh if _is_zh_lang(lang) else it.limit_en
                    top_r.addWidget(
                        self._make_badge(
                            lim_txt,
                            "#475569" if is_done else "#7C3AED",
                            "#CBD5E1" if is_done else "#FFFFFF",
                        )
                    )
                    it_text = it.item_zh if _is_zh_lang(lang) else it.item_en
                    it_widget = self._make_item_icon_widget(
                        it_text,
                        object_name="WsCardMeta" if is_done else "WsCardTitle",
                        strikethrough=is_done,
                        centered=False,
                    )
                    top_r.addWidget(it_widget, stretch=1)
                    info_col.addLayout(top_r)

                    cost_txt = it.cost_zh if _is_zh_lang(lang) else it.cost_en
                    c_widget = self._make_item_icon_widget(
                        _t(lang, f"兑换消耗：{cost_txt}", f"Cost: {cost_txt}"),
                        object_name="WsCardMeta",
                        centered=False,
                    )
                    info_col.addWidget(c_widget)
                    bl.addLayout(info_col, stretch=1)

                    if is_done:
                        btn_act = QPushButton(_t(lang, "↩ 恢复", "↩ Restore"))
                        btn_act.setObjectName("SecondaryBtn")
                        btn_act.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                        btn_act.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                        btn_act.setCursor(Qt.CursorShape.PointingHandCursor)
                        btn_act.setProperty("weekly_item_id", it.item_id)
                        btn_act.clicked.connect(lambda _c=False, iid=it.item_id: self._on_unclaim_weekly_vendor(iid))
                    else:
                        btn_act = QPushButton(_t(lang, "✓ 已兑换", "✓ Claimed"))
                        btn_act.setObjectName("SecondaryBtn")
                        btn_act.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                        btn_act.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                        btn_act.setCursor(Qt.CursorShape.PointingHandCursor)
                        btn_act.setToolTip(
                            _t(lang, "标记已兑换并隐藏，下周一 00:00 UTC 自动刷新恢复", "Hide until next Monday 00:00 UTC reset")
                        )
                        btn_act.setProperty("weekly_item_id", it.item_id)
                        btn_act.clicked.connect(lambda _c=False, iid=it.item_id: self._on_claim_weekly_vendor(iid))
                    bl.addWidget(btn_act, 0, Qt.AlignmentFlag.AlignVCenter)
                    vlay.addWidget(box)

                self._body_lay.addWidget(vcard)

            if visible_vendor_cards == 0:
                done_card, done_lay = self._make_card(highlight=True)
                done_lbl = QLabel(
                    _t(
                        lang,
                        "🎉 本周全部限购兑换均已完成！将于下周一 00:00 UTC 自动刷新并恢复显示。",
                        "🎉 All weekly-limited vendor exchanges claimed! They will reappear next Monday at 00:00 UTC.",
                    )
                )
                done_lbl.setWordWrap(True)
                done_lbl.setObjectName("WsCardTitle")
                done_lay.addWidget(done_lbl)
                self._body_lay.addWidget(done_card)

        self._add_collapsible_section(
            "sec_weekly_vendors",
            _t(
                lang,
                f"每周限购兑换（待换 {remaining_count}/{len(all_weekly_items)}）",
                f"Weekly-Limited Vendors ({remaining_count}/{len(all_weekly_items)} left)",
            ),
            _build_weekly_vendors,
            icon_name="cart",
        )

        # Coda (Eleanor) & Tenet (Ergo Glast) Valence % Weapons
        def _build_coda_tenet() -> None:
            for rot in (snap.coda_rotation, snap.tenet_rotation):
                if rot is not None:
                    self._render_valence_shop_card(rot)

        self._add_collapsible_section(
            "sec_coda_tenet",
            _t(lang, "终幕武器 & 信条武器（当前属性 %）", "Coda / Tenet Weapons (Valence %)"),
            _build_coda_tenet,
            icon_name="swords",
        )

        def _build_deals() -> None:
            now_d = self._aligned_now_utc()
            done_d = self._task_completions.completed_ids(now=now_d)
            if snap.daily_deals:
                for dd in snap.daily_deals:
                    dd_key = self._build_task_key("darvo", dd.item, dd.expiry_utc)
                    dd_done = dd_key in done_d
                    rem = max(0, dd.total - dd.sold)
                    card, lay = self._make_card()
                    hdr = QHBoxLayout()
                    hdr.setSpacing(6)
                    if dd_done:
                        hdr.addWidget(self._make_badge(_t(lang, "✓ 已完成", "✓ Done"), "#059669", "#FFFFFF"))
                    dd_name = localize_item_name(dd.item, lang)
                    ttl = QLabel(f"{dd_name}  (-{dd.discount}%)")
                    ttl.setObjectName("WsCardMeta" if dd_done else "WsCardTitle")
                    hdr.addWidget(ttl, stretch=1)
                    hdr.addWidget(self._make_countdown_label(dd.expiry_utc))
                    hdr.addWidget(self._make_task_complete_btn(dd_key, is_done=dd_done, expiry_utc=dd.expiry_utc))
                    lay.addLayout(hdr)
                    meta = QLabel(
                        _t(
                            lang,
                            f"现价 {dd.sale_price} 白金（原价 {dd.original_price} 白金）· 剩余库存 {rem} / {dd.total}",
                            f"Sale: {dd.sale_price}p (Original: {dd.original_price}p) · Stock: {rem} / {dd.total}",
                        )
                    )
                    meta.setObjectName("WsCardMeta")
                    lay.addWidget(meta)
                    if dd.total > 0:
                        bar = QProgressBar()
                        bar.setRange(0, dd.total)
                        bar.setValue(rem)
                        bar.setTextVisible(False)
                        bar.setFixedHeight(7)
                        lay.addWidget(bar)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "暂无每日特惠数据。", "No Daily Deal data available."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        self._add_collapsible_section(
            "sec_deals",
            _t(lang, "每日特惠 · 达尔沃", "Daily Deals (Darvo)"),
            _build_deals,
            icon_name="tag",
        )

        def _build_news() -> None:
            if snap.news:
                for n in snap.news:
                    card, lay = self._make_card(highlight=n.priority)
                    row = QHBoxLayout()
                    row.setSpacing(8)
                    col = QVBoxLayout()
                    col.setSpacing(2)
                    prefix = "📌 " if n.priority else "• "
                    msg_lbl = QLabel(f"{prefix}{n.message}")
                    msg_lbl.setWordWrap(True)
                    msg_lbl.setObjectName("WsCardTitle" if n.priority else "WsCardMeta")
                    col.addWidget(msg_lbl)
                    if n.date_utc is not None:
                        dt_str = n.date_utc.astimezone().strftime("%Y-%m-%d %H:%M")
                        d_lbl = QLabel(dt_str)
                        d_lbl.setStyleSheet(
                            f"color: #94A3B8; font-size: {self._fpx(10)}px; background: transparent; border: none;"
                        )
                        col.addWidget(d_lbl)
                    row.addLayout(col, stretch=1)

                    if n.link.startswith(("http://", "https://")):
                        btn_open = QPushButton(_t(lang, "🔗 打开", "🔗 Open"))
                        btn_open.setObjectName("SecondaryBtn")
                        btn_open.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                        btn_open.clicked.connect(lambda _c=False, u=n.link: self.open_url_requested.emit(u))
                        row.addWidget(btn_open)
                    lay.addLayout(row)
                    self._body_lay.addWidget(card)
            else:
                c, l = self._make_card()
                lbl = QLabel(_t(lang, "暂无新闻数据。", "No news items available."))
                lbl.setObjectName("WsCardMeta")
                l.addWidget(lbl)
                self._body_lay.addWidget(c)

        self._add_collapsible_section(
            "sec_news",
            _t(lang, f"官方新闻与公告（{len(snap.news)}）", f"Official News ({len(snap.news)})"),
            _build_news,
            icon_name="news",
        )

    def _render_valence_shop_card(self, rot: ValenceShopRotation) -> None:
        lang = self._lang
        is_zh = _is_zh_lang(lang)
        # Highlight individual weapon boxes instead of the entire shop card
        card, lay = self._make_card(highlight=False)

        vendor_txt = str(rot.vendor_zh if is_zh else rot.vendor_en or "").strip()
        m_vendor = re.match(r"^\s*(.+?)\s*[（(](.+?)[）)]\s*$", vendor_txt)
        if m_vendor:
            title_txt, sub_txt = m_vendor.group(1).strip(), m_vendor.group(2).strip()
        else:
            title_txt, sub_txt = vendor_txt, ""

        is_narrow_val = self._layout_tier() == "narrow"
        hdr_box = QVBoxLayout()
        hdr_box.setContentsMargins(0, 0, 0, 0)
        hdr_box.setSpacing(2)

        hdr = QHBoxLayout()
        hdr.setContentsMargins(0, 0, 0, 0)
        hdr.setSpacing(6)
        ttl = QLabel(title_txt)
        ttl.setObjectName("WsCardTitle")
        ttl.setWordWrap(False)
        ttl.setStyleSheet(
            f"font-size: {self._fpx(13)}px; font-weight: bold; background: transparent; border: none;"
        )
        hdr.addWidget(ttl, 0, Qt.AlignmentFlag.AlignVCenter)
        if sub_txt and not is_narrow_val:
            sub_inline = QLabel(f"· {sub_txt}")
            sub_inline.setObjectName("WsCardMeta")
            sub_inline.setWordWrap(False)
            sub_inline.setStyleSheet(f"font-size: {self._fpx(11)}px; background: transparent; border: none;")
            hdr.addWidget(sub_inline, 0, Qt.AlignmentFlag.AlignVCenter)
        hdr.addStretch(1)

        batch_txt = rot.batch_label_zh if is_zh else rot.batch_label_en
        if batch_txt:
            hdr.addWidget(self._make_badge(batch_txt, "#7C3AED"), 0, Qt.AlignmentFlag.AlignVCenter)

        cd_lbl = self._make_countdown_label(
            rot.expiry_utc,
            zh_prefix="重置：",
            en_prefix="Resets: ",
        )
        cd_lbl.setWordWrap(False)
        cd_lbl.setStyleSheet(
            f"font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
            f"font-size: {self._fpx(11)}px; background: transparent; border: none;"
        )
        hdr.addWidget(cd_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        hdr_box.addLayout(hdr)

        if sub_txt and is_narrow_val:
            sub_lbl = QLabel(sub_txt)
            sub_lbl.setObjectName("WsCardMeta")
            sub_lbl.setWordWrap(True)
            sub_lbl.setStyleSheet(f"font-size: {self._fpx(11)}px; background: transparent; border: none;")
            hdr_box.addWidget(sub_lbl)

        lay.addLayout(hdr_box)

        if not rot.has_live_pct:
            note = QLabel(
                _t(
                    lang,
                    "暂未获取到 Wiki 实时属性 %，以下为当前 4 天周期固定轮换武器（刷新后自动补全 %）：",
                    "Live Wiki % currently unavailable; showing deterministic 4-day roster (refresh to sync %):",
                )
            )
            note.setWordWrap(True)
            note.setObjectName("WsCardMeta")
            lay.addWidget(note)

        try:
            from src.wishlist_store import WishlistStore as _WLStore
            _wl_val = _WLStore.instance()
        except Exception:
            _wl_val = None

        # Sort wishlisted weapons to the top while preserving relative order
        def _val_sort_key(w_obj: Any) -> int:
            if _wl_val is None:
                return 1
            m_it, m_ok = _wl_val.match_valence_weapon(
                rot.shop_key,
                weapon_en=w_obj.weapon_en,
                weapon_zh=w_obj.weapon_zh,
                element_en=w_obj.element_en,
                bonus_pct=w_obj.bonus_pct,
            )
            if m_it is not None and m_ok:
                return 0
            if m_it is not None:
                return 1
            return 2

        sorted_weapons = sorted(rot.weapons, key=_val_sort_key)

        for w in sorted_weapons:
            pct_val: Optional[float] = float(w.bonus_pct) if w.bonus_pct is not None else None
            wl_item, wl_meets = (
                _wl_val.match_valence_weapon(
                    rot.shop_key,
                    weapon_en=w.weapon_en,
                    weapon_zh=w.weapon_zh,
                    element_en=w.element_en,
                    bonus_pct=pct_val,
                )
                if _wl_val is not None
                else (None, False)
            )
            if pct_val is not None and pct_val >= 60.0:
                box: QFrame = RainbowBorderFrame(radius=7.0, border_width=2.4)
                box.setObjectName("WsValenceMaxBox")
                box.setProperty("valence_tier", "max")
            elif wl_meets or (pct_val is not None and pct_val >= 55.0):
                box = QFrame()
                box.setObjectName("WsValenceGoldBox")
                box.setProperty("valence_tier", "gold")
                box.setStyleSheet(
                    "QFrame#WsValenceGoldBox { "
                    "background-color: rgba(245, 197, 66, 0.14); "
                    "border: 2px solid #F5C542; border-radius: 7px; }"
                )
            else:
                box = QFrame()
                box.setObjectName("WsBountyBox")
                box.setProperty("valence_tier", "normal")

            row = QHBoxLayout(box)
            row.setContentsMargins(8, 5, 8, 5)
            row.setSpacing(8)

            w_name = w.weapon_zh if is_zh else w.weapon_en
            w_cat = infer_item_category_key(en_name=w.weapon_en, zh_name=w.weapon_zh)
            if w_cat == "default":
                w_cat = "rifle"
            w_ic = IconManager.instance().create_clickable_icon(
                w_cat,
                w_name,
                wiki_name=w.weapon_en,
                en_name=w.weapon_en,
                zh_name=w.weapon_zh,
                size=20,
                lang=lang,
                theme_colors=self._theme_colors,
                parent=box,
            )
            row.addWidget(w_ic, 0, Qt.AlignmentFlag.AlignVCenter)

            nm_lbl = QLabel(w_name)
            nm_lbl.setObjectName("WsCardTitle")
            nm_lbl.setWordWrap(True)
            row.addWidget(nm_lbl, stretch=1)

            if wl_item is not None:
                wl_b_txt = _t(lang, "★ 愿望单达标", "★ Wishlist Hit") if wl_meets else _t(lang, "♥ 愿望单", "♥ Wishlist")
                row.addWidget(self._make_badge(wl_b_txt, "#D97706" if wl_meets else "#7C3AED", "#FFFFFF"))

            if w.element_en:
                el_txt = w.element_zh if is_zh else w.element_en.capitalize()
                row.addWidget(self._make_badge(el_txt, w.element_bg, w.element_fg))

            if pct_val is not None:
                pct_str = f"{pct_val:.0f}%" if abs(pct_val - round(pct_val)) < 0.05 else f"{pct_val:.1f}%"
                if pct_val >= 60.0:
                    badge_txt = _t(lang, f"★ {pct_str} 满值", f"★ {pct_str} MAX")
                    row.addWidget(self._make_badge(badge_txt, "#D97706", "#FFFFFF"))
                elif pct_val >= 55.0:
                    row.addWidget(self._make_badge(f"★ {pct_str}", "#D97706", "#FFFFFF"))
                elif pct_val >= 50.0:
                    row.addWidget(self._make_badge(f"★ {pct_str}", "#059669", "#FFFFFF"))
                else:
                    row.addWidget(self._make_badge(pct_str, "#334155", "#F8FAFC"))
            else:
                row.addWidget(self._make_badge("--%", "#334155", "#94A3B8"))

            wl_btn = QPushButton("♥" if wl_item is not None else "♡", box)
            wl_btn.setFixedSize(22, 22)
            wl_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            wl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            wl_btn.setStyleSheet(
                "QPushButton { background: transparent; border: none; color: #FB7185; font-size: 13px; font-weight: bold; }"
                if wl_item is not None
                else "QPushButton { background: transparent; border: none; color: #94A3B8; font-size: 13px; }"
            )
            wl_btn.setToolTip(_t(lang, "移出愿望单" if wl_item else "加入愿望单", "Remove from Wishlist" if wl_item else "Add to Wishlist"))
            def _toggle_val_wl(_c=False, _sk=rot.shop_key, _wen=w.weapon_en, _wzh=w.weapon_zh) -> None:
                from src.wishlist_store import WishlistStore as _WS
                st = _WS.instance()
                ex, _ok = st.match_valence_weapon(_sk, weapon_en=_wen, weapon_zh=_wzh)
                if ex is not None:
                    st.remove_item(ex.id)
                else:
                    st.add_rotation_item(_sk, _wen, _wzh, min_bonus_pct=50.0)
                self._render_current_view()
            wl_btn.clicked.connect(_toggle_val_wl)
            row.addWidget(wl_btn, 0, Qt.AlignmentFlag.AlignVCenter)

            lay.addWidget(box)

        self._body_lay.addWidget(card)

    def set_baro_owned_prefs(
        self,
        owned_items: Optional[Sequence[str]],
        hide_owned: bool,
        *,
        emit_change: bool = False,
    ) -> None:
        self._baro_owned_items = {str(x).strip() for x in (owned_items or []) if str(x).strip()}
        self._baro_hide_owned = bool(hide_owned)
        if not self._baro_hide_owned:
            self._baro_expanded_hidden_groups.clear()
        if self._baro_hide_owned_chk is not None:
            try:
                self._baro_hide_owned_chk.blockSignals(True)
                self._baro_hide_owned_chk.setChecked(self._baro_hide_owned)
                self._baro_hide_owned_chk.blockSignals(False)
            except RuntimeError:
                self._baro_hide_owned_chk = None
        if emit_change:
            self.baro_owned_prefs_changed.emit(sorted(self._baro_owned_items), self._baro_hide_owned)
        if (
            self._snapshot is not None
            and self._snapshot.void_trader is not None
            and getattr(self, "_baro_items_lay", None) is not None
        ):
            try:
                self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            except RuntimeError:
                self._baro_items_lay = None

    def _is_baro_row_owned(self, row: Dict[str, Any]) -> bool:
        iid = str(row.get("item_id") or "").strip()
        nen = str(row.get("norm_en") or "").strip()
        return (bool(iid) and iid in self._baro_owned_items) or (bool(nen) and nen in self._baro_owned_items)

    def _toggle_baro_item_owned(self, item_id: str, norm_en: str, owned: bool) -> None:
        iid = str(item_id or "").strip()
        nen = str(norm_en or "").strip()
        if owned:
            if iid:
                self._baro_owned_items.add(iid)
            elif nen:
                self._baro_owned_items.add(nen)
        else:
            if iid:
                self._baro_owned_items.discard(iid)
            if nen:
                self._baro_owned_items.discard(nen)
        self.baro_owned_prefs_changed.emit(sorted(self._baro_owned_items), self._baro_hide_owned)
        if (
            self._snapshot is not None
            and self._snapshot.void_trader is not None
            and getattr(self, "_baro_items_lay", None) is not None
        ):
            try:
                self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            except RuntimeError:
                self._baro_items_lay = None

    def _on_baro_hide_owned_toggled(self, checked: bool) -> None:
        self._baro_hide_owned = bool(checked)
        if not self._baro_hide_owned:
            self._baro_expanded_hidden_groups.clear()
        self.baro_owned_prefs_changed.emit(sorted(self._baro_owned_items), self._baro_hide_owned)
        if (
            self._snapshot is not None
            and self._snapshot.void_trader is not None
            and getattr(self, "_baro_items_lay", None) is not None
        ):
            try:
                self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            except RuntimeError:
                self._baro_items_lay = None

    def _on_baro_group_header_clicked(self, cat_key: str) -> None:
        if cat_key in self._baro_collapsed_groups:
            self._baro_collapsed_groups.discard(cat_key)
        else:
            self._baro_collapsed_groups.add(cat_key)
        if (
            self._snapshot is not None
            and self._snapshot.void_trader is not None
            and getattr(self, "_baro_items_lay", None) is not None
        ):
            try:
                self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            except RuntimeError:
                self._baro_items_lay = None

    def _on_baro_expand_hidden_clicked(self, cat_key: str) -> None:
        if cat_key in self._baro_expanded_hidden_groups:
            self._baro_expanded_hidden_groups.discard(cat_key)
        else:
            self._baro_expanded_hidden_groups.add(cat_key)
        if (
            self._snapshot is not None
            and self._snapshot.void_trader is not None
            and getattr(self, "_baro_items_lay", None) is not None
        ):
            try:
                self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            except RuntimeError:
                self._baro_items_lay = None

    def _on_baro_scroll_restore_timeout(self) -> None:
        target = self._baro_scroll_restore_target
        self._baro_scroll_restore_target = None
        if target is not None:
            self._restore_scroll_value(target)

    def _populate_baro_inventory(self, inventory: List[Any], *, preserve_scroll: bool = True) -> None:
        lang = self._lang
        if not preserve_scroll:
            self._populate_baro_inventory_inner(inventory, lang)
            return

        saved_scroll = (
            self._scroll_area.verticalScrollBar().value()
            if hasattr(self, "_scroll_area") and self._scroll_area.verticalScrollBar() is not None
            else 0
        )
        # Clear focus only if the focused widget is inside `_baro_items_container` (being rebuilt),
        # so Qt never transfers focus to the top search input and jumps the scroll area to top,
        # while keeping focus intact if the user is actively typing in the search box.
        fw = QApplication.focusWidget()
        baro_container = getattr(self, "_baro_items_container", None)
        if fw is not None and baro_container is not None:
            try:
                if baro_container.isAncestorOf(fw):
                    fw.clearFocus()
            except RuntimeError:
                self._baro_items_container = None

        if saved_scroll > 0:
            self._pending_scroll_restore = saved_scroll

        if hasattr(self, "_scroll_body"):
            self._scroll_body.setUpdatesEnabled(False)
        try:
            self._populate_baro_inventory_inner(inventory, lang)
        finally:
            if hasattr(self, "_scroll_body"):
                self._scroll_body.setUpdatesEnabled(True)
            if saved_scroll > 0:
                self._restore_scroll_value(saved_scroll)
                self._baro_scroll_restore_target = saved_scroll
                self._baro_scroll_restore_timer.start()
                self._scroll_restore_target = saved_scroll
                self._scroll_restore_timer.start()

    def _populate_baro_inventory_inner(self, inventory: List[Any], lang: str) -> None:
        while self._baro_items_lay.count():
            item = self._baro_items_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
            elif item.layout() is not None:
                self._clear_sublayout(item.layout())

        groups = group_and_sort_baro_inventory(inventory, query=self._baro_search, lang=lang)
        if not groups:
            if self._baro_hidden_summary_lbl is not None:
                try:
                    self._baro_hidden_summary_lbl.setText("")
                    self._baro_hidden_summary_lbl.hide()
                except RuntimeError:
                    self._baro_hidden_summary_lbl = None
            empty = QLabel(_t(lang, "未找到匹配的奸商商品。", "No matching Baro items found."))
            empty.setObjectName("WsCardMeta")
            self._baro_items_lay.addWidget(empty)
            if self._baro_search:
                btn_clr = QPushButton(_t(lang, "✕ 清空筛选", "✕ Clear Filters"))
                btn_clr.setObjectName("SecondaryBtn")
                btn_clr.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                btn_clr.setCursor(Qt.CursorShape.PointingHandCursor)
                btn_clr.clicked.connect(self._clear_baro_search)
                self._baro_items_lay.addWidget(btn_clr, 0, Qt.AlignmentFlag.AlignLeft)
            return

        cat_tinted_icons = {
            "mod": "mod",
            "weapon": "rifle",
        }
        cat_mono_icons = {
            "utility": "key",
            "cosmetic": "sparkle",
        }
        f11 = self._fpx(11)
        f12 = self._fpx(12)
        icon_sz = max(15, self._fpx(15))
        duc_w = max(46, int(round(f12 * 3.8)))
        cr_w = max(84, int(round(f12 * 7.2)))
        own_col_w = 24

        is_light = self._is_light_theme()
        is_brutal = is_paper_brutal_theme(self._theme_colors)
        badge_rad = "2px" if is_brutal else "4px"
        if is_light:
            badge_styles = {
                "must_buy": (
                    f"QLabel {{ background-color: #FEF3C7; color: #92400E; "
                    f"border: 1px solid #D97706; border-radius: {badge_rad}; "
                    f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; font-weight: bold; }}"
                ),
                "recommended": (
                    f"QLabel {{ background-color: #E0F2FE; color: #0369A1; "
                    f"border: 1px solid #0284C7; border-radius: {badge_rad}; "
                    f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; font-weight: bold; }}"
                ),
                "avoid": (
                    f"QLabel {{ background-color: #FEE2E2; color: #B91C1C; "
                    f"border: 1px solid #DC2626; border-radius: {badge_rad}; "
                    f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; }}"
                ),
            }
            wl_badge_style = (
                f"QLabel {{ background-color: #FEF3C7; color: #92400E; "
                f"border: 1px solid #D97706; border-radius: {badge_rad}; "
                f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; font-weight: bold; }}"
            )
            num_style_active = (
                f"QLabel {{ font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
                f"font-size: {f12}px; font-weight: bold; color: #B45309; background: transparent; }}"
            )
            num_style_cr = (
                f"QLabel {{ font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
                f"font-size: {f12}px; color: #334155; background: transparent; }}"
            )
            num_style_zero = (
                f"QLabel {{ font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
                f"font-size: {f12}px; color: #94A3B8; background: transparent; }}"
            )
            own_btn_style = (
                "QPushButton#WsBaroOwnedBtn { "
                "background-color: #FFFFFF; "
                "border: 1px solid rgba(24, 24, 24, 120); "
                f"border-radius: {badge_rad}; color: transparent; font-size: 12px; font-weight: bold; padding: 0px; }}"
                "QPushButton#WsBaroOwnedBtn:hover { "
                "border-color: #059669; background-color: #ECFDF5; }"
                "QPushButton#WsBaroOwnedBtn:checked { "
                "background-color: #D1FAE5; "
                "border: 1px solid #059669; color: #047857; }"
                "QPushButton#WsBaroOwnedBtn:checked:hover { "
                "background-color: #A7F3D0; border-color: #047857; }"
            )
            expand_btn_style = (
                f"QPushButton#WsBaroExpandHiddenBtn {{ "
                f"background-color: rgba(0, 0, 0, 8); "
                f"border: 1px dashed rgba(24, 24, 24, 95); "
                f"border-radius: {badge_rad}; color: #475569; "
                f"font-size: {f11}px; text-align: left; padding: 3px 8px; }}"
                f"QPushButton#WsBaroExpandHiddenBtn:hover {{ "
                f"background-color: rgba(0, 0, 0, 16); "
                f"border-color: #181818; color: #181818; }}"
            )
            grp_hdr_style = (
                f"QFrame#WsBaroGroupHeader {{ background-color: rgba(0, 0, 0, 12); "
                f"border-left: 3px solid {'#D62828' if is_brutal else '#0284C7'}; border-radius: {badge_rad}; }}"
                f"QFrame#WsBaroGroupHeader:hover {{ background-color: rgba(0, 0, 0, 22); }}"
            )
            grp_btn_fg = "#181818"
            wl_heart_on = "#E11D48"
            wl_heart_off = "#64748B"
        else:
            badge_styles = {
                "must_buy": (
                    f"QLabel {{ background-color: rgba(245, 158, 11, 52); color: #FDE68A; "
                    f"border: 1px solid rgba(251, 191, 36, 175); border-radius: 4px; "
                    f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; font-weight: bold; }}"
                ),
                "recommended": (
                    f"QLabel {{ background-color: rgba(14, 165, 233, 45); color: #7DD3FC; "
                    f"border: 1px solid rgba(56, 189, 248, 155); border-radius: 4px; "
                    f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; font-weight: bold; }}"
                ),
                "avoid": (
                    f"QLabel {{ background-color: rgba(153, 27, 27, 52); color: #FCA5A5; "
                    f"border: 1px solid rgba(248, 113, 113, 135); border-radius: 4px; "
                    f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; }}"
                ),
            }
            wl_badge_style = (
                f"QLabel {{ background-color: rgba(245, 158, 11, 65); color: #FDE68A; "
                f"border: 1px solid #F5C542; border-radius: 4px; "
                f"padding: 1px 5px; font-size: {max(10, f11 - 1)}px; font-weight: bold; }}"
            )
            num_style_active = (
                f"QLabel {{ font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
                f"font-size: {f12}px; font-weight: bold; color: #FDE68A; background: transparent; }}"
            )
            num_style_cr = (
                f"QLabel {{ font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
                f"font-size: {f12}px; color: #CBD5E1; background: transparent; }}"
            )
            num_style_zero = (
                f"QLabel {{ font-family: Consolas, 'Cascadia Mono', 'Segoe UI', monospace; "
                f"font-size: {f12}px; color: #64748B; background: transparent; }}"
            )
            own_btn_style = (
                "QPushButton#WsBaroOwnedBtn { "
                "background-color: rgba(0, 0, 0, 50); "
                "border: 1px solid rgba(148, 163, 184, 115); "
                "border-radius: 4px; color: transparent; font-size: 12px; font-weight: bold; padding: 0px; }"
                "QPushButton#WsBaroOwnedBtn:hover { "
                "border-color: #34D399; background-color: rgba(52, 211, 153, 28); }"
                "QPushButton#WsBaroOwnedBtn:checked { "
                "background-color: rgba(16, 185, 129, 75); "
                "border: 1px solid #34D399; color: #6EE7B7; }"
                "QPushButton#WsBaroOwnedBtn:checked:hover { "
                "background-color: rgba(16, 185, 129, 105); border-color: #6EE7B7; }"
            )
            expand_btn_style = (
                f"QPushButton#WsBaroExpandHiddenBtn {{ "
                f"background-color: rgba(255, 255, 255, 8); "
                f"border: 1px dashed rgba(148, 163, 184, 80); "
                f"border-radius: 4px; color: rgba(148, 163, 184, 220); "
                f"font-size: {f11}px; text-align: left; padding: 3px 8px; }}"
                f"QPushButton#WsBaroExpandHiddenBtn:hover {{ "
                f"background-color: rgba(255, 255, 255, 16); "
                f"border-color: rgba(56, 189, 248, 150); color: #E2E8F0; }}"
            )
            grp_hdr_style = (
                "QFrame#WsBaroGroupHeader { background-color: rgba(255, 255, 255, 14); "
                "border-left: 3px solid #38BDF8; border-radius: 4px; }"
                "QFrame#WsBaroGroupHeader:hover { background-color: rgba(255, 255, 255, 22); }"
            )
            grp_btn_fg = "#F8FAFC"
            wl_heart_on = "#FB7185"
            wl_heart_off = "#94A3B8"

        try:
            from src.wishlist_store import WishlistStore as _BaroWL
            _baro_wl = _BaroWL.instance()
        except Exception:
            _baro_wl = None

        def _append_baro_row(r: Dict[str, Any], *, cat_key: str, is_owned: bool, dimmed: bool) -> None:
            wl_match = (
                _baro_wl.match_baro_item(
                    item_id=r["item_id"],
                    raw_en=r["raw_en"],
                    en_clean=r["en_clean"],
                    display_name=r["display_name"],
                )
                if _baro_wl is not None
                else None
            )
            row_w = QWidget()
            row_w.setProperty("baro_item_en", r["raw_en"])
            row_w.setProperty("baro_item_id", r["item_id"])
            row_w.setProperty("baro_category", cat_key)
            row_w.setProperty("baro_rec_tier", r["rec_tier"])
            row_w.setProperty("baro_owned", is_owned)
            row_w.setProperty("baro_dimmed", dimmed)
            if wl_match is not None and not dimmed:
                row_w.setStyleSheet(
                    "QWidget { background-color: rgba(245, 197, 66, 0.12); border-radius: 5px; }"
                )
            irow = QHBoxLayout(row_w)
            irow.setContentsMargins(6, 2, 4, 2)
            irow.setSpacing(6)

            # Left: localized item name + optional recommendation badge (adaptive single-line on wide windows)
            left_box = QWidget()
            left_box.setMinimumWidth(0)
            left_box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            left_lay = QHBoxLayout(left_box)
            left_lay.setContentsMargins(0, 0, 0, 0)
            left_lay.setSpacing(6)

            baro_cat_key = infer_item_category_key(
                en_name=r["en_clean"] or r["raw_en"],
                zh_name=r["display_name"],
                baro_category=cat_key,
            )
            baro_ic = IconManager.instance().create_clickable_icon(
                baro_cat_key,
                r["display_name"],
                wiki_name=r["en_clean"] or r["raw_en"],
                en_name=r["en_clean"] or r["raw_en"],
                zh_name=r["display_name"],
                size=20,
                lang=lang,
                theme_colors=self._theme_colors,
                parent=left_box,
            )
            left_lay.addWidget(baro_ic, 0, Qt.AlignmentFlag.AlignVCenter)

            nm = _AdaptiveWrapLabel(r["display_name"])
            nm.setObjectName("WsCardMeta")
            nm.setProperty("baro_item_name_lbl", True)
            if _is_zh_lang(lang) and r["display_name"] != r["raw_en"]:
                nm.setToolTip(r["en_clean"] if r["en_clean"] != r["raw_en"] else r["raw_en"])
            left_lay.addWidget(nm, 0, Qt.AlignmentFlag.AlignVCenter)

            if wl_match is not None:
                wl_badge = QLabel(_t(lang, "★ 愿望单", "★ Wishlist"))
                wl_badge.setStyleSheet(wl_badge_style)
                left_lay.addWidget(wl_badge, 0, Qt.AlignmentFlag.AlignVCenter)

            if r["rec_tier"]:
                badge = QLabel(r["rec_label"])
                badge.setObjectName("WsBaroRecBadge")
                badge.setProperty("baro_rec_tier", r["rec_tier"])
                badge.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                badge.setStyleSheet(badge_styles.get(r["rec_tier"], ""))
                if r["rec_reason"]:
                    badge.setToolTip(r["rec_reason"])
                left_lay.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)

            left_lay.addStretch(1)
            if dimmed:
                eff_l = QGraphicsOpacityEffect(left_box)
                eff_l.setOpacity(0.45)
                left_box.setGraphicsEffect(eff_l)
            irow.addWidget(left_box, stretch=1)

            # Right: strictly aligned two-column Ducats + Credits with icons
            price_box = QWidget()
            price_box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            p_lay = QHBoxLayout(price_box)
            p_lay.setContentsMargins(0, 0, 0, 0)
            p_lay.setSpacing(4)

            duc_lbl = QLabel(f"{r['ducats']:,}")
            duc_lbl.setObjectName("WsBaroDucatsNum")
            duc_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            duc_lbl.setFixedWidth(duc_w)
            duc_lbl.setStyleSheet(num_style_active if r["ducats"] > 0 else num_style_zero)
            p_lay.addWidget(duc_lbl)

            duc_ic = self._make_icon_lbl("ducats", _t(lang, "杜卡德金币", "Ducats"), size_px=icon_sz)
            if duc_ic is not None:
                duc_ic.setFixedSize(icon_sz, icon_sz)
                p_lay.addWidget(duc_ic, 0, Qt.AlignmentFlag.AlignVCenter)

            p_lay.addSpacing(8)

            cr_lbl = QLabel(f"{r['credits']:,}")
            cr_lbl.setObjectName("WsBaroCreditsNum")
            cr_lbl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            cr_lbl.setFixedWidth(cr_w)
            cr_lbl.setStyleSheet(num_style_cr if r["credits"] > 0 else num_style_zero)
            p_lay.addWidget(cr_lbl)

            cr_ic = self._make_icon_lbl("credits", _t(lang, "星币", "Credits"), size_px=icon_sz)
            if cr_ic is not None:
                cr_ic.setFixedSize(icon_sz, icon_sz)
                p_lay.addWidget(cr_ic, 0, Qt.AlignmentFlag.AlignVCenter)

            if dimmed:
                eff_p = QGraphicsOpacityEffect(price_box)
                eff_p.setOpacity(0.45)
                price_box.setGraphicsEffect(eff_p)
            irow.addWidget(price_box, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            # Far right: wishlist heart + fixed-width compact "Mark as owned" checkbox button
            wl_btn = QPushButton("♥" if wl_match is not None else "♡")
            wl_btn.setFixedSize(20, 18)
            wl_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            wl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            wl_btn.setStyleSheet(
                f"QPushButton {{ background: transparent; border: none; color: {wl_heart_on}; font-size: 13px; font-weight: bold; padding: 0px; }}"
                if wl_match is not None
                else f"QPushButton {{ background: transparent; border: none; color: {wl_heart_off}; font-size: 13px; padding: 0px; }}"
            )
            wl_btn.setToolTip(
                _t(lang, "移出愿望单" if wl_match else "加入愿望单", "Remove from Wishlist" if wl_match else "Add to Wishlist")
            )
            def _toggle_baro_wl(_c=False, _r=r) -> None:
                from src.wishlist_store import WishlistStore as _WS
                st = _WS.instance()
                ex = st.match_baro_item(
                    item_id=_r["item_id"], raw_en=_r["raw_en"], en_clean=_r["en_clean"], display_name=_r["display_name"]
                )
                if ex is not None:
                    st.remove_item(ex.id)
                else:
                    st.add_rotation_item(
                        "baro",
                        _r["en_clean"] or _r["raw_en"],
                        _r["display_name"],
                        baro_key=_r["item_id"] or _r["norm_en"] or _r["raw_en"],
                        ducats=int(_r.get("ducats") or 0),
                        credits=int(_r.get("credits") or 0),
                    )
                if self._snapshot is not None and self._snapshot.void_trader is not None:
                    self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            wl_btn.clicked.connect(_toggle_baro_wl)
            irow.addWidget(wl_btn, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            own_slot = QWidget()
            own_slot.setFixedWidth(own_col_w)
            own_slot.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            own_lay = QHBoxLayout(own_slot)
            own_lay.setContentsMargins(4, 0, 0, 0)
            own_lay.setSpacing(0)

            own_btn = QPushButton("✓" if is_owned else "")
            own_btn.setObjectName("WsBaroOwnedBtn")
            own_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            own_btn.setProperty("baro_item_id", r["item_id"])
            own_btn.setProperty("baro_item_en", r["raw_en"])
            own_btn.setCheckable(True)
            own_btn.setChecked(is_owned)
            own_btn.setFixedSize(18, 18)
            own_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            own_btn.setToolTip(
                _t(lang, "已拥有（点击取消标记）", "Owned (click to unmark)")
                if is_owned
                else _t(lang, "标记为已拥有", "Mark as owned")
            )
            own_btn.setStyleSheet(own_btn_style)
            own_btn.clicked.connect(
                lambda checked, iid=r["item_id"], nen=r["norm_en"]: self._toggle_baro_item_owned(
                    iid, nen, bool(checked)
                )
            )
            own_lay.addWidget(own_btn, 0, Qt.AlignmentFlag.AlignCenter)
            irow.addWidget(own_slot, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            self._baro_items_lay.addWidget(row_w)

        total_hidden = 0
        for grp_idx, (cat_key, rows) in enumerate(groups):
            zh_lbl, en_lbl = BARO_CATEGORY_LABELS.get(cat_key, (cat_key, cat_key))
            unowned_rows = [r for r in rows if not self._is_baro_row_owned(r)]
            if _baro_wl is not None:
                unowned_rows.sort(
                    key=lambda r: 0
                    if _baro_wl.match_baro_item(
                        item_id=r["item_id"],
                        raw_en=r["raw_en"],
                        en_clean=r["en_clean"],
                        display_name=r["display_name"],
                    )
                    is not None
                    else 1
                )
            owned_rows = [r for r in rows if self._is_baro_row_owned(r)]
            total_cnt = len(rows)
            hidden_cnt = len(owned_rows) if self._baro_hide_owned else 0
            shown_cnt = len(unowned_rows) if self._baro_hide_owned else total_cnt
            total_hidden += hidden_cnt

            is_collapsed = cat_key in self._baro_collapsed_groups
            arrow = "▶" if is_collapsed else "▼"
            if hidden_cnt > 0:
                hdr_text = _t(
                    lang,
                    f"{arrow} {zh_lbl} (显示 {shown_cnt} / {total_cnt} · 已隐藏 {hidden_cnt} 项)",
                    f"{arrow} {en_lbl} (Showing {shown_cnt} / {total_cnt} · {hidden_cnt} hidden)",
                )
            else:
                hdr_text = f"{arrow} {_t(lang, zh_lbl, en_lbl)} ({total_cnt})"

            hdr_w = QFrame()
            hdr_w.setObjectName("WsBaroGroupHeader")
            hdr_w.setProperty("baro_group_key", cat_key)
            hdr_w.setStyleSheet(grp_hdr_style)
            hdr_lay = QHBoxLayout(hdr_w)
            hdr_lay.setContentsMargins(6, 2, 8, 2)
            hdr_lay.setSpacing(6)

            hdr_btn = QPushButton(hdr_text)
            hdr_btn.setObjectName("WsBaroGroupToggleBtn")
            hdr_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            hdr_btn.setProperty("baro_group_key", cat_key)
            hdr_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            hdr_btn.setIconSize(QSize(15, 15))
            if cat_key in cat_tinted_icons:
                hdr_btn.setIcon(
                    IconManager.instance().get_tinted_qicon(
                        cat_tinted_icons[cat_key], size=15, color_hex=grp_btn_fg
                    )
                )
            else:
                hdr_btn.setIcon(
                    IconManager.instance().get_mono_glyph_icon(
                        cat_mono_icons.get(cat_key, "pin"), size=15, color_hex=grp_btn_fg
                    )
                )
            hdr_btn.setStyleSheet(
                f"QPushButton#WsBaroGroupToggleBtn {{ background: transparent; border: none; "
                f"color: {grp_btn_fg}; font-size: {f12}px; font-weight: bold; text-align: left; padding: 1px 2px; }}"
            )
            hdr_btn.clicked.connect(lambda _checked=False, ck=cat_key: self._on_baro_group_header_clicked(ck))
            hdr_lay.addWidget(hdr_btn, stretch=1)

            if grp_idx > 0:
                spacer_wrap = QWidget()
                sw_lay = QVBoxLayout(spacer_wrap)
                sw_lay.setContentsMargins(0, 6, 0, 0)
                sw_lay.setSpacing(0)
                sw_lay.addWidget(hdr_w)
                self._baro_items_lay.addWidget(spacer_wrap)
            else:
                self._baro_items_lay.addWidget(hdr_w)

            if is_collapsed:
                continue

            if self._baro_hide_owned:
                for r in unowned_rows:
                    _append_baro_row(r, cat_key=cat_key, is_owned=False, dimmed=False)
                if hidden_cnt > 0:
                    expanded = cat_key in self._baro_expanded_hidden_groups
                    if expanded:
                        for r in owned_rows:
                            _append_baro_row(r, cat_key=cat_key, is_owned=True, dimmed=True)
                    toggle_lbl = (
                        _t(lang, f"− 收起 {hidden_cnt} 项已隐藏物品", f"− Collapse {hidden_cnt} hidden items")
                        if expanded
                        else _t(lang, f"+ 展开 {hidden_cnt} 项已隐藏物品", f"+ Show {hidden_cnt} hidden items")
                    )
                    exp_btn = QPushButton(toggle_lbl)
                    exp_btn.setObjectName("WsBaroExpandHiddenBtn")
                    exp_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                    exp_btn.setProperty("baro_expand_group", cat_key)
                    exp_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                    exp_btn.setStyleSheet(expand_btn_style)
                    exp_btn.clicked.connect(
                        lambda _checked=False, ck=cat_key: self._on_baro_expand_hidden_clicked(ck)
                    )
                    self._baro_items_lay.addWidget(exp_btn)
            else:
                for r in rows:
                    owned = self._is_baro_row_owned(r)
                    _append_baro_row(r, cat_key=cat_key, is_owned=owned, dimmed=owned)

        if self._baro_hidden_summary_lbl is not None:
            try:
                if total_hidden > 0:
                    self._baro_hidden_summary_lbl.setText(
                        _t(lang, f"已隐藏 {total_hidden} 项", f"{total_hidden} hidden")
                    )
                    self._baro_hidden_summary_lbl.show()
                else:
                    self._baro_hidden_summary_lbl.setText("")
                    self._baro_hidden_summary_lbl.hide()
            except RuntimeError:
                self._baro_hidden_summary_lbl = None

    def _on_baro_search_edited(self, text: str) -> None:
        self._baro_search = text
        if (
            self._snapshot is not None
            and self._snapshot.void_trader is not None
            and getattr(self, "_baro_items_lay", None) is not None
        ):
            try:
                self._populate_baro_inventory(self._snapshot.void_trader.inventory)
            except RuntimeError:
                self._baro_items_lay = None

    def _clear_baro_search(self) -> None:
        self._baro_search = ""
        self._on_baro_search_edited("")
        self._render_current_view(preserve_scroll=True)
