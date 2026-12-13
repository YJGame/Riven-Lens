"""Built-in themed User Manual dialog for 裂罅透镜 (Riven Lens).

Automatically displayed on first launch (`settings.first_run_guide_shown == False`),
and can be reopened anytime via the "用户手册 / User Manual" button in the Settings
& Control Panel. Live-syncs with the active color theme, UI language, and custom hotkeys.
"""

from __future__ import annotations

import html
from typing import Dict, Optional

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QGuiApplication
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from src.hotkey_manager import (
    DEFAULT_EXPORT_HOTKEY,
    DEFAULT_LOCK_HOTKEY,
    DEFAULT_OPEN_PANEL_HOTKEY,
    DEFAULT_SNIP_PRICE_HOTKEY,
)
from src.i18n import I18N, SUPPORTED_LANGS
from src.settings_manager import (
    DEFAULT_OVERLAY_FONT_PX,
    DEFAULT_THEME_PRESET,
    UserSettings,
    clamp_overlay_font_size,
    resolve_theme_colors,
    scale_ui_font_px,
)
from src.tray_manager import load_app_icon


def _blend_hex(c1_hex: str, c2_hex: str, ratio: float) -> str:
    a = QColor(c1_hex)
    b = QColor(c2_hex)
    r = max(0, min(255, int(round(a.red() * (1.0 - ratio) + b.red() * ratio))))
    g = max(0, min(255, int(round(a.green() * (1.0 - ratio) + b.green() * ratio))))
    bl = max(0, min(255, int(round(a.blue() * (1.0 - ratio) + b.blue() * ratio))))
    return f"#{r:02X}{g:02X}{bl:02X}"


def _contrast_text_hex(bg_hex: str) -> str:
    c = QColor(bg_hex)
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return "#0B0F19" if lum >= 150 else "#FFFFFF"


def render_user_manual_html(
    *,
    lang: str,
    theme_colors: Dict[str, str],
    hotkey_toggle: str = "F8",
    hotkey_wm: str = "F9",
    hotkey_hide: str = "ESC",
    hotkey_open_panel: str = DEFAULT_OPEN_PANEL_HOTKEY,
    hotkey_snip_price: str = DEFAULT_SNIP_PRICE_HOTKEY,
    font_px: int = DEFAULT_OVERLAY_FONT_PX,
) -> str:
    """Build rich styled HTML content for the built-in User Manual."""
    bg = theme_colors.get("bg", "#120C20")
    border = theme_colors.get("border", "#A876FF")
    accent = theme_colors.get("accent", "#FFD166")
    text = theme_colors.get("text", "#EFE4FF")
    card_bg = _blend_hex(bg, "#FFFFFF", 0.06)
    muted = _blend_hex(text, border, 0.30)
    kbd_bg = _blend_hex(bg, border, 0.28)
    body_px = scale_ui_font_px(13, font_px)
    h3_px = scale_ui_font_px(14, font_px)
    muted_px = scale_ui_font_px(12, font_px)

    hk_t = html.escape(hotkey_toggle or "F8")
    hk_w = html.escape(hotkey_wm or "F9")
    hk_h = html.escape(hotkey_hide or "ESC")
    hk_p = html.escape(hotkey_open_panel or DEFAULT_OPEN_PANEL_HOTKEY)
    hk_x = html.escape(hotkey_snip_price or DEFAULT_SNIP_PRICE_HOTKEY)
    hk_s = html.escape(DEFAULT_EXPORT_HOTKEY)
    hk_l = html.escape(DEFAULT_LOCK_HOTKEY)

    style = f"""
    <style>
      body {{
        color: {text};
        font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
        font-size: {body_px}px;
        line-height: 1.6;
        margin: 0;
        padding: 2px 4px;
      }}
      .card {{
        background-color: {card_bg};
        border: 1px solid {border};
        border-radius: 8px;
        padding: 10px 14px;
        margin-bottom: 12px;
      }}
      h3 {{
        color: {accent};
        font-size: {h3_px}px;
        margin: 0 0 6px 0;
      }}
      ul, ol {{
        margin: 4px 0 2px 0;
        padding-left: 20px;
      }}
      li {{
        margin-bottom: 4px;
      }}
      .kbd {{
        background-color: {kbd_bg};
        color: {accent};
        font-family: Consolas, "Microsoft YaHei UI", monospace;
        font-weight: bold;
        padding: 1px 5px;
        border-radius: 4px;
      }}
      .muted {{
        color: {muted};
        font-size: {muted_px}px;
      }}
      table {{
        width: 100%;
        border-collapse: collapse;
        margin-top: 4px;
      }}
      td {{
        padding: 4px 6px;
        border-bottom: 1px solid {_blend_hex(bg, border, 0.25)};
      }}
      td.keycol {{
        width: 155px;
        white-space: nowrap;
      }}
    </style>
    """

    if lang == "zh_TW":
        body = f"""
        <div class="card">
          <h3>🚀 快速上手（3 步驟）</h3>
          <ol>
            <li><b>管理員權限</b>：若 Warframe 以管理員身分執行，請在「設定與控制」點擊「以管理員身分重啟」，避免全域快捷鍵與懸浮窗被系統攔截。</li>
            <li><b>校準辨識框</b>：打開設定面板（預設 <span class="kbd">{hk_p}</span>）點擊「校準辨識框」，框選紫卡與開核桃識別區域；倉庫查價支援任意框選，無需預先校準。</li>
            <li><b>開始使用</b>：在遊戲內按 <span class="kbd">{hk_t}</span> 切換工作模式，或按 <span class="kbd">{hk_x}</span> 隨時框選查價；全程純視覺 OCR，零記憶體讀取。</li>
          </ol>
        </div>

        <div class="card">
          <h3>🎯 核心功能與工作模式</h3>
          <ul>
            <li><b>模式 1 · 紫卡辨識（單卡 / 洗卡雙卡 / 聊天紫卡合一）</b>：切入後零佔用待命，按 <span class="kbd">{hk_w}</span> 啟動自動偵測；洗卡出現 ≥90% 可熔接詞條自動列出複合配方，無鎖定 S 級核心詞條觸發提示音，≥98% 顯示流光邊框；辨識後再按 <span class="kbd">{hk_w}</span> 查詢 Warframe.market 實時價格與 Top10 高價詞條。</li>
            <li><b>模式 2 · 遺物開箱比價（支援 EE.log 自動觸發）</b>：虛空遺物 4 選 1 介面按 <span class="kbd">{hk_w}</span>（或開啟 EE.log 自動觸發），卡片上方顯示極簡橫向比價條（金色首選 / 銀色次選 · 白金均價 · 杜卡德 · 已入庫圖示）。</li>
            <li><b>倉庫 / 任意框選查價（按 <span class="kbd">{hk_x}</span>）</b>：任意介面按下 <span class="kbd">{hk_x}</span> 拖曳框選 Prime 部件或杜卡德亭列表，系統會在每個識別到的文字下方直接貼出透明白金 / 杜卡德價籤並持續顯示，按 <span class="kbd">{hk_h}</span> 即可關閉。</li>
            <li><b>遊戲內私聊跳窗提醒</b>：透過本地 EE.log 監測遊戲內私聊（Whisper），切出視窗時在螢幕右下角彈出氣泡提醒，不錯過交易買家。</li>
          </ul>
        </div>

        <div class="card">
          <h3>🌍 世界狀態、每週兌換與仲裁</h3>
          <ul>
            <li><b>每日 / 每週任務追蹤</b>：每日突擊、每週執刑官獵殺（科研同款階段卡片）、深層/時光科研、無盡迴廊、1999 日曆、午夜電波、警報與入侵均支援「✓ 完成」標記；日常/周常完成後自動收起並排至底部，總覽中已完成的輪換與已兌換的每週鋼鐵獎勵 / 今日特惠也會自動隱藏。</li>
            <li><b>雙衍王境邊框分級</b>：普通戰甲以 <b>金 / 銀 / 銅</b> 外框區分由難到易的獲取難度；鋼鐵之路靈化之源以 <b>彩（流光）/ 金 / 銀 / 銅 / 灰</b> 外框呈現熱門程度。</li>
            <li><b>終幕與信條武器高亮</b>：依單把武器屬性 % 獨立高亮，<b>60% 滿值</b>顯示彩色流光邊框，<b>55% 以上</b>顯示金色外框。</li>
            <li><b>仲裁輪換與每週限購</b>：獨立仲裁分頁即時顯示當前節點與未來排班；鋼鐵守望（含裂罅破解器）、夜帽（鐵離石）、言錄使、鳥三、泰辛每週限購勾選後自動隱藏，下週一 00:00 UTC 自動重置。</li>
          </ul>
        </div>

        <div class="card">
          <h3>⌨️ 快捷鍵一覽</h3>
          <table>
            <tr><td class="keycol"><span class="kbd">{hk_t}</span></td><td>輪詢切換工作模式（紫卡辨識 → 開核桃比價 → 暫停）</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_w}</span></td><td>紫卡模式啟動偵測 / 查 WM 價格；開核桃模式觸發比價</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_x}</span></td><td>手動框選查價（倉庫 / 杜卡德亭），文字下方常駐顯示白金與杜卡德，按 <span class="kbd">{hk_h}</span> 關閉</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_h}</span></td><td>收起懸浮窗為待命膠囊（同時關閉框選查價懸浮框）</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_p}</span></td><td>呼出 / 隱藏設定與控制面板（可自訂）</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_s}</span></td><td>匯出紫卡展示圖 PNG 並複製到剪貼簿</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_l}</span></td><td>鎖定 / 解鎖防誤觸熱鍵</td></tr>
          </table>
        </div>

        <div class="card">
          <h3>🎨 實用與個人化技巧</h3>
          <ul>
            <li><b>分頁自由拖拽排序</b>：頂部主分頁與世界狀態子分頁均可直接滑鼠左右拖拽調整順序並自動記憶。</li>
            <li><b>邊緣磁吸對齊與預覽</b>：在「設定與控制」可一鍵預覽懸浮窗或解鎖拖拽位置，靠近螢幕四邊或其他懸浮窗自動磁吸對齊。</li>
            <li><b>主題配色與多語言</b>：內建 6 套主題配色 + 4 槽位自由選色與字號縮放；支援全 15 種官方語言與按需自動下載 RapidOCR 模型。</li>
            <li><b>系統匣常駐</b>：關閉設定視窗僅縮小至右下角系統匣，雙擊匣圖示或按 <span class="kbd">{hk_p}</span> 重新開啟；右鍵系統匣選「退出軟體」徹底結束。</li>
          </ul>
        </div>

        <div class="card">
          <h3>📡 資料來源與致謝</h3>
          <ul>
            <li><b>Digital Extremes 官方 CDN</b>（<span class="kbd">api.warframe.com/cdn/worldState.php</span>）：虛空裂縫與 Tau 裂縫即時輪換、開放世界週期校準與伺服器時鐘同步。</li>
            <li><b>WarframeStatus API</b>（<span class="kbd">api.warframestat.us/pc</span>）：即時世界狀態（突擊、執刑官獵殺、科研、雙衍王境、午夜電波、警報、入侵、虛空風暴與虛空商人等）。</li>
            <li><b>browse.wf / oracle.browse.wf</b>（<span class="kbd">browse.wf/arbys.txt</span>、<span class="kbd">browse.wf/sp-incursions.txt</span>、<span class="kbd">oracle.browse.wf/bounty-cycle</span>）：仲裁每小時排班、鋼鐵之路每日侵襲，以及札里曼 / 解剖聖所 / 霍瓦尼亞賞金輪換。</li>
            <li><b>Warframe.market 公開唯讀介面</b>（<span class="kbd">api.warframe.market</span>）：市場查價、48 小時與 7 天成交均價、我的掛單與紫卡 / 玄骸拍賣公開查詢（全程免登入）。</li>
            <li><b>Warframe 官方 Wiki 與 WFCD 開源詞庫</b>（<span class="kbd">wiki.warframe.com</span>、<span class="kbd">WFCD/warframe-items</span>）：材料圖鑑外鏈與本地靜態物品詞庫參考。</li>
          </ul>
        </div>
        """
    elif lang == "zh_CN":
        body = f"""
        <div class="card">
          <h3>🚀 快速上手（3 步）</h3>
          <ol>
            <li><b>管理员权限</b>：若 Warframe 以管理员身份运行，请在「设置与控制」点击「以管理员身份重启」，防止全局快捷键或悬浮窗被系统拦截。</li>
            <li><b>校准识别框</b>：打开设置面板（默认 <span class="kbd">{hk_p}</span>）点击「校准识别框」，按提示框选紫卡和开核桃区域；手动框选/仓库查价无需预先校准。</li>
            <li><b>开始使用</b>：在游戏内按 <span class="kbd">{hk_t}</span> 切换工作模式，或按 <span class="kbd">{hk_x}</span> 随时框选查价；全程纯视觉 OCR，零内存读取。</li>
          </ol>
        </div>

        <div class="card">
          <h3>🎯 核心功能与工作模式</h3>
          <ul>
            <li><b>模式 1 · 紫卡识别（单卡 / 洗卡双卡 / 聊天紫卡合一）</b>：切入后零占用待命，按下 <span class="kbd">{hk_w}</span> 启动实时自动侦测；洗卡 2正1负 / 3正1负中出现 ≥90% 可熔接词条自动弹出复合配方，新卡无锁定 S 级核心词条触发提示音，≥98% 触发流光边框。识别后再按 <span class="kbd">{hk_w}</span> 查 Warframe.market 实时价格与 Top10 高价词条；按 <span class="kbd">{hk_h}</span> 回到待命。</li>
            <li><b>模式 2 · 开核桃比价（支持 EE.log 自动触发）</b>：虚空遗物 4 选 1 界面按 <span class="kbd">{hk_w}</span>（或开启 EE.log 结算自动识别，进图与图内选遗物不会误触发），在卡片上方弹出横向 4 列比价条（金色首选 / 银色次选 · 白金均价 · 杜卡德 · 已入库图标）。</li>
            <li><b>仓库 / 任意框选查价（按 <span class="kbd">{hk_x}</span>）</b>：在仓库、虚空商人亭或交易界面按 <span class="kbd">{hk_x}</span> 拖选任意范围，识别完成后会直接在每个物品文字正下方浮出白金价格与杜卡德币悬浮签并一直保持显示，按 <span class="kbd">{hk_h}</span> 关闭。</li>
            <li><b>游戏内私聊跳窗提醒</b>：通过本地 EE.log 实时监测游戏内私聊（Whisper），切屏查攻略或看剧时在屏幕右下角弹出消息卡片，不错过任何交易买家。</li>
          </ul>
        </div>

        <div class="card">
          <h3>🌍 世界状态、每周兑换与仲裁</h3>
          <ul>
            <li><b>日常 / 周常与任务完成管理</b>：每日突击与每周执刑官猎杀采用与科研一致的分阶段卡片展示；日常、周常、午夜电波、警报、入侵及 Darvo 特惠均带「✓ 完成」按钮。已完成的日常/周常会自动收起并排至底部，总览中的「本周钢铁奖励 &amp; 今日特惠」与「当前活跃轮换速览」也会自动隐藏已完成/已兑换项。</li>
            <li><b>双衍王境无尽回廊分色外框</b>：普通战甲使用 <b>金 / 银 / 铜</b> 外框表示从难到易的获取程度；钢铁灵化之源使用 <b>彩（流光）/ 金 / 银 / 铜 / 灰</b> 外框表示武器热门度从高到低。</li>
            <li><b>终幕 &amp; 信条武器单武器高亮</b>：按每把武器属性 % 独立框选高亮——<b>60% 满值</b>为彩色流光外框，<b>55% 及以上</b>为金色外框。</li>
            <li><b>每周限购与仲裁追踪</b>：钢铁守望（含裂罅破解器）、夜帽（铁离石）、言录使、鸟三、泰辛每周限购点击「✓ 已兑换」即隐藏至下周一 00:00 UTC 自动刷新；顶部「仲裁」分页实时追踪当前及后续轮换。</li>
          </ul>
        </div>

        <div class="card">
          <h3>⌨️ 快捷键一览</h3>
          <table>
            <tr><td class="keycol"><span class="kbd">{hk_t}</span></td><td>轮询切换工作模式（紫卡识别 → 开核桃比价 → 暂停）</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_w}</span></td><td>紫卡模式下：首次按下启动自动侦测，识别后再按查 WM 价格；开核桃模式下触发比价</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_x}</span></td><td>仓库 / 任意区域手动框选查价，文字下方常驻显示白金与杜卡德，按 <span class="kbd">{hk_h}</span> 关闭</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_h}</span></td><td>收起悬浮窗为待命胶囊（保留当前模式），同时关闭框选查价悬浮框</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_p}</span></td><td>呼出 / 隐藏设置与控制面板（可在设置中自定义）</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_s}</span></td><td>导出紫卡精美展示图 PNG 并复制到剪贴板</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_l}</span></td><td>锁定 / 解锁防误触热键</td></tr>
          </table>
        </div>

        <div class="card">
          <h3>🎨 实用与个性化技巧</h3>
          <ul>
            <li><b>标签页自由拖拽排序</b>：顶部主分页（设置 / 世界状态 / 仲裁 / 用户手册）与世界状态子分页均支持鼠标拖拽调整顺序并自动持久化。</li>
            <li><b>边缘磁吸对齐与悬浮窗预览</b>：在「设置与控制」中可点击「预览悬浮窗」实时查看样式，或「解锁拖拽位置」自由摆放并自动 16px 磁吸对齐。</li>
            <li><b>主题配色与全 15 种语言</b>：内置 6 套配色 + 4 槽位自由选色与全局字号调节；切换语种瞬间生效，后台按需自动拉取对应 RapidOCR 模型。</li>
            <li><b>系统托盘常驻</b>：关闭主窗口仅最小化至系统托盘，双击托盘图标或按 <span class="kbd">{hk_p}</span> 随时呼出；右键托盘选择「退出软件」彻底关闭。</li>
          </ul>
        </div>

        <div class="card">
          <h3>📡 数据来源与致谢</h3>
          <ul>
            <li><b>Digital Extremes 官方 CDN</b>（<span class="kbd">api.warframe.com/cdn/worldState.php</span>）：虚空裂缝与 Tau 裂缝实时轮换、开放世界周期校准与服务器时钟同步。</li>
            <li><b>WarframeStatus API</b>（<span class="kbd">api.warframestat.us/pc</span>）：实时世界状态汇总（突击、执刑官猎杀、深层/时光科研、双衍王境、午夜电波、警报、入侵、虚空风暴与虚空商人等）。</li>
            <li><b>browse.wf / oracle.browse.wf</b>（<span class="kbd">browse.wf/arbys.txt</span>、<span class="kbd">browse.wf/sp-incursions.txt</span>、<span class="kbd">oracle.browse.wf/bounty-cycle</span>）：仲裁每小时排期、钢铁之路每日侵袭，以及扎里曼 / 解剖圣所 / 霍瓦尼亚赏金轮换。</li>
            <li><b>Warframe.market 公开只读接口</b>（<span class="kbd">api.warframe.market</span>）：市场查价、48 小时与 7 天成交均价、我的挂单与紫卡 / 玄骸拍卖公开查询（全程免登录）。</li>
            <li><b>Warframe 官方 Wiki 与 WFCD 开源词库</b>（<span class="kbd">wiki.warframe.com</span>、<span class="kbd">WFCD/warframe-items</span>）：材料图鉴外链与本地静态物品词库参考。</li>
          </ul>
        </div>
        """
    else:
        body = f"""
        <div class="card">
          <h3>🚀 Quick Start (3 Steps)</h3>
          <ol>
            <li><b>Administrator Privileges</b>: If Warframe runs elevated, use <b>Restart as Administrator</b> in Settings &amp; Controls so global hotkeys and overlays stay responsive.</li>
            <li><b>Calibrate ROI</b>: Open the Settings Panel (default <span class="kbd">{hk_p}</span>) and click <b>Calibrate ROI</b> to align Riven and Void Relic regions. Manual region-snip pricing works anywhere without calibration.</li>
            <li><b>Start Scanning</b>: Press <span class="kbd">{hk_t}</span> in-game to switch modes, or <span class="kbd">{hk_x}</span> to snip-price any inventory grid. 100% pure-vision OCR with zero memory reading.</li>
          </ol>
        </div>

        <div class="card">
          <h3>🎯 Core Modes &amp; Instant Pricing</h3>
          <ul>
            <li><b>Mode 1 · Unified Riven Scanner (Single / Reroll / Chat)</b>: Idles at 0% CPU until you press <span class="kbd">{hk_w}</span>; auto-detects Single, Reroll Compare, and Chat-linked Rivens, shows Riven Splicing recipes for ≥90% stats, chimes on unlocked S-grade rolls, and highlights ≥98% rolls with a rainbow border. Press <span class="kbd">{hk_w}</span> again to query live Warframe.market prices &amp; Top 10 listings.</li>
            <li><b>Mode 2 · Void Relic Pricer (with EE.log Auto-Trigger)</b>: Press <span class="kbd">{hk_w}</span> on the 4-choice reward screen (or enable EE.log auto-trigger; mission loading and mid-mission relic picks are filtered out) for a compact horizontal price strip (Gold 1st / Silver 2nd · Platinum · Ducats · Vaulted status).</li>
            <li><b>Inventory / Region Snip Pricer (<span class="kbd">{hk_x}</span>)</b>: Press <span class="kbd">{hk_x}</span> and drag over any Prime parts or Ducat kiosk list. Platinum &amp; Ducat badges float directly beneath each item's text and stay visible until you press <span class="kbd">{hk_h}</span>.</li>
            <li><b>In-Game Whisper Popup</b>: Monitors local EE.log for incoming whispers and pops a crisp toast at the bottom-right corner so you never miss a trade buyer while alt-tabbed.</li>
          </ul>
        </div>

        <div class="card">
          <h3>🌍 Worldstate, Weekly Vendors &amp; Arbitration</h3>
          <ul>
            <li><b>Task Completion &amp; Smart Overview</b>: Daily Sortie and Weekly Archon Hunt render in Archimedea-style stage cards. Mark tasks done on Daily/Weekly, Nightwave, Alerts, Invasions, and Darvo Deals — completed Daily/Weekly sections auto-collapse and sort to the bottom, and completed/claimed items auto-hide in Overview.</li>
            <li><b>Duviri Circuit Color-Coded Frames</b>: Normal Warframes use <b>Gold / Silver / Bronze</b> borders by farm difficulty (hardest → easiest); Steel Path Incarnon Adapters use <b>Rainbow / Gold / Silver / Bronze / Gray</b> borders by meta popularity.</li>
            <li><b>Coda &amp; Tenet Weapon Highlights</b>: Individual weapons highlight by Valence % — <b>60% Max</b> gets an animated rainbow border, and <b>55%+</b> gets a gold border.</li>
            <li><b>Weekly-Limited Vendors &amp; Arbitration</b>: Track Iron Wake (incl. Riven Cipher), Nightcap (Fergolyte), Acrithis, Bird 3, and Teshin with Monday 00:00 UTC auto-reset, plus a dedicated Arbitration tracker tab.</li>
          </ul>
        </div>

        <div class="card">
          <h3>⌨️ Global Hotkeys</h3>
          <table>
            <tr><td class="keycol"><span class="kbd">{hk_t}</span></td><td>Cycle work modes (Riven Scanner → Relic Pricer → Paused)</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_w}</span></td><td>Start Riven scan / query Warframe.market; trigger Relic pricing</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_x}</span></td><td>Manual region-snip price check (persistent badges below text; press <span class="kbd">{hk_h}</span> to dismiss)</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_h}</span></td><td>Collapse overlay to standby pill &amp; dismiss snip price HUD</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_p}</span></td><td>Show / hide Settings &amp; Control Panel (customizable)</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_s}</span></td><td>Export showcase Riven PNG &amp; copy to clipboard</td></tr>
            <tr><td class="keycol"><span class="kbd">{hk_l}</span></td><td>Lock / unlock anti-mispress hotkeys</td></tr>
          </table>
        </div>

        <div class="card">
          <h3>🎨 Tips &amp; Customization</h3>
          <ul>
            <li><b>Draggable Tabs</b>: Reorder both the top-level tabs and Worldstate sub-tabs by dragging; your order is saved automatically.</li>
            <li><b>Magnetic Edge Snapping &amp; Preview</b>: Preview overlays or unlock drag in Settings with automatic 16px screen-edge &amp; sibling snapping.</li>
            <li><b>Themes &amp; 15 Languages</b>: 6 curated palettes + 4 custom color pickers, live font scaling, and on-demand RapidOCR models for all 15 official languages.</li>
            <li><b>System Tray</b>: Closing the window minimizes to tray; double-click the tray icon or press <span class="kbd">{hk_p}</span> to reopen, or right-click tray → Quit to exit completely.</li>
          </ul>
        </div>

        <div class="card">
          <h3>📡 Data Sources &amp; Credits</h3>
          <ul>
            <li><b>Digital Extremes Official CDN</b> (<span class="kbd">api.warframe.com/cdn/worldState.php</span>): Live Void &amp; Tau Fissure rotations, open-world cycle anchors, and server clock sync.</li>
            <li><b>WarframeStatus API</b> (<span class="kbd">api.warframestat.us/pc</span>): Live PC Worldstate overview (Sortie, Archon Hunt, Archimedea, Duviri Circuit, Nightwave, Alerts, Invasions, Void Storms, Void Trader, etc.).</li>
            <li><b>browse.wf / oracle.browse.wf</b> (<span class="kbd">browse.wf/arbys.txt</span>, <span class="kbd">browse.wf/sp-incursions.txt</span>, <span class="kbd">oracle.browse.wf/bounty-cycle</span>): Hourly Arbitration schedule, Steel Path Daily Incursions, and Zariman / Cavia / 1999 Hex bounty rotations.</li>
            <li><b>Warframe.market Public Read-Only API</b> (<span class="kbd">api.warframe.market</span>): Live market price lookup, 48h &amp; 7-day average statistics, personal orders, and public Riven / Adversary auctions (no login required).</li>
            <li><b>Warframe Official Wiki &amp; WFCD</b> (<span class="kbd">wiki.warframe.com</span>, <span class="kbd">WFCD/warframe-items</span>): Resource guide links and local static item reference data.</li>
          </ul>
        </div>
        """

    return f"<!DOCTYPE html><html><head><meta charset='utf-8'>{style}</head><body>{body}</body></html>"


class UserManualTabWidget(QWidget):
    """Embedded themed User Manual tab shown directly inside the main top-level QTabWidget."""

    def __init__(
        self,
        settings: UserSettings,
        lang: str = "zh_CN",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = lang if lang in SUPPORTED_LANGS else "zh_CN"
        self._settings = settings
        self._theme_colors: Dict[str, str] = resolve_theme_colors(
            settings.theme_preset, settings.theme_colors
        )
        self._font_px: int = clamp_overlay_font_size(settings.overlay_font_size)
        self._hk_toggle = settings.hotkey_toggle_monitor or "F8"
        self._hk_wm = settings.hotkey_fetch_wm or "F9"
        self._hk_hide = settings.hotkey_hide_overlay or "ESC"
        self._hk_open_panel = settings.hotkey_open_panel or DEFAULT_OPEN_PANEL_HOTKEY
        self._hk_snip_price = getattr(settings, "hotkey_snip_price", "") or DEFAULT_SNIP_PRICE_HOTKEY

        self._build_ui()
        self._apply_theme()
        self._refresh_content()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        self._header_frame = QFrame()
        hdr_lay = QHBoxLayout(self._header_frame)
        hdr_lay.setContentsMargins(14, 10, 14, 10)
        self._lbl_title = QLabel("")
        self._lbl_title.setFont(QFont("Microsoft YaHei UI", 13, QFont.Weight.Bold))
        hdr_lay.addWidget(self._lbl_title)
        hdr_lay.addStretch(1)
        root.addWidget(self._header_frame)

        self._browser = QTextBrowser()
        self._browser.setOpenExternalLinks(False)
        self._browser.setReadOnly(True)
        root.addWidget(self._browser, stretch=1)

    def _apply_theme(self) -> None:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        accent = colors.get("accent", "#FFD166")
        text = colors.get("text", "#EFE4FF")
        hdr_bg = _blend_hex(bg, border, 0.16)
        border_soft = _blend_hex(bg, border, 0.50)
        f13 = scale_ui_font_px(13, self._font_px)
        title_px = scale_ui_font_px(16, self._font_px)

        title_font = QFont("Microsoft YaHei UI")
        title_font.setPixelSize(title_px)
        title_font.setBold(True)
        self._lbl_title.setFont(title_font)

        self._header_frame.setStyleSheet(
            f"QFrame {{ background-color: {hdr_bg}; border: 1px solid {border}; border-radius: 10px; }}"
        )
        self._lbl_title.setStyleSheet(
            f"color: {accent}; font-size: {title_px}px; font-weight: bold; background: transparent; border: none;"
        )
        self._browser.setStyleSheet(
            f"""
            QTextBrowser {{
                background-color: {bg};
                color: {text};
                border: 1px solid {border_soft};
                border-radius: 8px;
                padding: 6px;
                font-size: {f13}px;
            }}
            QScrollBar:vertical {{
                background: {bg};
                width: 8px;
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
            """
        )

    def _refresh_content(self) -> None:
        self._lbl_title.setText(I18N.t("panel.user_manual_title", self._lang))
        html_doc = render_user_manual_html(
            lang=self._lang,
            theme_colors=self._theme_colors,
            hotkey_toggle=self._hk_toggle,
            hotkey_wm=self._hk_wm,
            hotkey_hide=self._hk_hide,
            hotkey_open_panel=self._hk_open_panel,
            hotkey_snip_price=self._hk_snip_price,
            font_px=self._font_px,
        )
        self._browser.setHtml(html_doc)

    def set_font_size(self, px: int) -> None:
        self._font_px = clamp_overlay_font_size(px)
        self._apply_theme()
        self._refresh_content()

    def set_language(self, lang: str) -> None:
        if lang in SUPPORTED_LANGS:
            self._lang = lang
            self._refresh_content()

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        self._theme_colors = resolve_theme_colors("custom", colors)
        self._apply_theme()
        self._refresh_content()

    def refresh_hotkeys(
        self,
        toggle_hotkey: str,
        wm_hotkey: str,
        hide_hotkey: str,
        open_panel_hotkey: str,
        snip_price_hotkey: Optional[str] = None,
    ) -> None:
        self._hk_toggle = toggle_hotkey or "F8"
        self._hk_wm = wm_hotkey or "F9"
        self._hk_hide = hide_hotkey or "ESC"
        self._hk_open_panel = open_panel_hotkey or DEFAULT_OPEN_PANEL_HOTKEY
        if snip_price_hotkey is not None:
            self._hk_snip_price = snip_price_hotkey or DEFAULT_SNIP_PRICE_HOTKEY
        self._refresh_content()


class UserManualDialog(QDialog):
    """Themed, scrollable User Manual window shown on first launch and reopenable from Settings."""

    def __init__(
        self,
        settings: UserSettings,
        lang: str = "zh_CN",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._lang = lang if lang in SUPPORTED_LANGS else "zh_CN"
        self._settings = settings
        self._theme_colors: Dict[str, str] = resolve_theme_colors(
            settings.theme_preset, settings.theme_colors
        )
        self._font_px: int = clamp_overlay_font_size(settings.overlay_font_size)
        self._hk_toggle = settings.hotkey_toggle_monitor or "F8"
        self._hk_wm = settings.hotkey_fetch_wm or "F9"
        self._hk_hide = settings.hotkey_hide_overlay or "ESC"
        self._hk_open_panel = settings.hotkey_open_panel or DEFAULT_OPEN_PANEL_HOTKEY
        self._hk_snip_price = getattr(settings, "hotkey_snip_price", "") or DEFAULT_SNIP_PRICE_HOTKEY

        self.setWindowIcon(load_app_icon())
        screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
        max_w = int(avail.width() * 0.90) if avail is not None else 640
        max_h = int(avail.height() * 0.88) if avail is not None else 700
        self.setMinimumSize(min(500, max(360, max_w)), min(440, max(320, max_h)))
        self.resize(min(620, max(440, max_w)), min(680, max(440, max_h)))
        self._build_ui()
        self._apply_theme()
        self._refresh_content()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        self._header_frame = QFrame()
        hdr_lay = QHBoxLayout(self._header_frame)
        hdr_lay.setContentsMargins(14, 10, 14, 10)
        self._lbl_title = QLabel("")
        self._lbl_title.setFont(QFont("Microsoft YaHei UI", 13, QFont.Weight.Bold))
        hdr_lay.addWidget(self._lbl_title)
        hdr_lay.addStretch(1)
        root.addWidget(self._header_frame)

        self._browser = QTextBrowser()
        self._browser.setOpenExternalLinks(False)
        self._browser.setReadOnly(True)
        root.addWidget(self._browser, stretch=1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self._btn_close = QPushButton("")
        self._btn_close.setMinimumWidth(120)
        self._btn_close.clicked.connect(self.accept)
        btn_row.addWidget(self._btn_close)
        root.addLayout(btn_row)

    def _apply_theme(self) -> None:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        accent = colors.get("accent", "#FFD166")
        text = colors.get("text", "#EFE4FF")
        hdr_bg = _blend_hex(bg, border, 0.16)
        btn_bg = _blend_hex(bg, border, 0.68)
        btn_hover = _blend_hex(bg, border, 0.85)
        btn_fg = _contrast_text_hex(btn_bg)
        border_soft = _blend_hex(bg, border, 0.50)
        f13 = scale_ui_font_px(13, self._font_px)
        title_px = scale_ui_font_px(17, self._font_px)

        title_font = QFont("Microsoft YaHei UI")
        title_font.setPixelSize(title_px)
        title_font.setBold(True)
        self._lbl_title.setFont(title_font)

        self.setStyleSheet(
            f"""
            QDialog {{
                background-color: {bg};
                color: {text};
                font-family: "Microsoft YaHei UI", "Segoe UI";
                font-size: {f13}px;
            }}
            QTextBrowser {{
                background-color: {bg};
                color: {text};
                border: 1px solid {border_soft};
                border-radius: 8px;
                padding: 6px;
                font-size: {f13}px;
            }}
            QScrollBar:vertical {{
                background: {bg};
                width: 8px;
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
            QPushButton {{
                background-color: {btn_bg};
                color: {btn_fg};
                border: 1px solid {border};
                border-radius: 6px;
                padding: 7px 18px;
                font-size: {f13}px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {btn_hover};
            }}
            """
        )
        self._header_frame.setStyleSheet(
            f"QFrame {{ background-color: {hdr_bg}; border: 1px solid {border}; border-radius: 10px; }}"
        )
        self._lbl_title.setStyleSheet(
            f"color: {accent}; font-size: {title_px}px; font-weight: bold; background: transparent; border: none;"
        )

    def _refresh_content(self) -> None:
        title = I18N.t("panel.user_manual_title", self._lang)
        self.setWindowTitle(title)
        self._lbl_title.setText(title)
        self._btn_close.setText(I18N.t("panel.user_manual_close_btn", self._lang))
        html_doc = render_user_manual_html(
            lang=self._lang,
            theme_colors=self._theme_colors,
            hotkey_toggle=self._hk_toggle,
            hotkey_wm=self._hk_wm,
            hotkey_hide=self._hk_hide,
            hotkey_open_panel=self._hk_open_panel,
            hotkey_snip_price=self._hk_snip_price,
            font_px=self._font_px,
        )
        self._browser.setHtml(html_doc)

    def set_font_size(self, px: int) -> None:
        self._font_px = clamp_overlay_font_size(px)
        self._apply_theme()
        self._refresh_content()

    def set_language(self, lang: str) -> None:
        if lang in SUPPORTED_LANGS:
            self._lang = lang
            self._refresh_content()

    def set_theme_colors(self, colors: Dict[str, str]) -> None:
        self._theme_colors = resolve_theme_colors("custom", colors)
        self._apply_theme()
        self._refresh_content()

    def refresh_hotkeys(
        self,
        toggle_hotkey: str,
        wm_hotkey: str,
        hide_hotkey: str,
        open_panel_hotkey: str,
        snip_price_hotkey: Optional[str] = None,
    ) -> None:
        self._hk_toggle = toggle_hotkey or "F8"
        self._hk_wm = wm_hotkey or "F9"
        self._hk_hide = hide_hotkey or "ESC"
        self._hk_open_panel = open_panel_hotkey or DEFAULT_OPEN_PANEL_HOTKEY
        if snip_price_hotkey is not None:
            self._hk_snip_price = snip_price_hotkey or DEFAULT_SNIP_PRICE_HOTKEY
        self._refresh_content()

    def show_and_activate(self) -> None:
        self._refresh_content()
        self.showNormal()
        self.raise_()
        self.activateWindow()
