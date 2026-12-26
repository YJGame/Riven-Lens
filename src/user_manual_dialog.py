"""Built-in themed User Manual dialog for 裂罅透镜 (Riven Lens).

Automatically displayed on first launch (`settings.first_run_guide_shown == False`),
and can be reopened anytime via the "用户手册 / User Manual" button in the Settings
& Control Panel. Live-syncs with the active color theme, UI language, and custom hotkeys.

Uses native PyQt6 collapsible accordion cards (all collapsed by default with an
Expand All / Collapse All toggle) so users can scan all 9 sections at a glance.
"""

from __future__ import annotations

import html
import math
from typing import Dict, List, Optional, Set, Tuple

from PyQt6.QtCore import QEvent, Qt
from PyQt6.QtGui import QColor, QFont, QGuiApplication, QTextDocument
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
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


def _is_light_hex(bg_hex: str) -> bool:
    c = QColor(bg_hex)
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return lum >= 150


def _contrast_text_hex(bg_hex: str) -> str:
    return "#0B0F19" if _is_light_hex(bg_hex) else "#FFFFFF"


def _build_manual_sections(
    *,
    lang: str,
    theme_colors: Dict[str, str],
    hotkey_toggle: str = "F8",
    hotkey_wm: str = "F9",
    hotkey_hide: str = "ESC",
    hotkey_open_panel: str = DEFAULT_OPEN_PANEL_HOTKEY,
    hotkey_snip_price: str = DEFAULT_SNIP_PRICE_HOTKEY,
    font_px: int = DEFAULT_OVERLAY_FONT_PX,
) -> Tuple[str, List[Tuple[str, str]]]:
    """Return `(css_style_tag, [(section_title, section_inner_html), ...])` for all 9 modules."""
    bg = theme_colors.get("bg", "#120C20")
    border = theme_colors.get("border", "#A876FF")
    accent = theme_colors.get("accent", "#FFD166")
    text = theme_colors.get("text", "#EFE4FF")
    is_light = _is_light_hex(bg)

    card_bg = _blend_hex(bg, "#000000" if is_light else "#FFFFFF", 0.04 if is_light else 0.065)
    card_border = _blend_hex(bg, "#000000" if is_light else "#FFFFFF", 0.14)
    row_border = _blend_hex(bg, "#000000" if is_light else "#FFFFFF", 0.10)
    muted = _blend_hex(text, bg, 0.36)
    kbd_bg = _blend_hex(bg, border, 0.22 if is_light else 0.26)
    kbd_fg = _blend_hex(accent, "#000000", 0.25) if is_light else accent
    note_bg = _blend_hex(bg, accent, 0.10)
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
        line-height: 1.65;
        margin: 0;
        padding: 2px 4px;
      }}
      .card {{
        background-color: {card_bg};
        border: 1px solid {card_border};
        border-radius: 8px;
        padding: 12px 14px;
        margin-bottom: 12px;
      }}
      .callout {{
        background-color: {note_bg};
        border: 1px solid {card_border};
        border-radius: 6px;
        padding: 7px 10px;
        margin: 2px 0 8px 0;
        font-size: {muted_px}px;
      }}
      h3 {{
        color: {accent};
        font-size: {h3_px}px;
        margin: 0 0 8px 0;
      }}
      ul, ol {{
        margin: 4px 0 2px 0;
        padding-left: 20px;
      }}
      li {{
        margin-bottom: 5px;
      }}
      .kbd {{
        background-color: {kbd_bg};
        color: {kbd_fg};
        font-family: Consolas, "Cascadia Mono", "Microsoft YaHei UI", monospace;
        font-weight: bold;
        padding: 1px 6px;
        border-radius: 4px;
      }}
      .muted {{
        color: {muted};
        font-size: {muted_px}px;
      }}
      table {{
        width: 100%;
        border-collapse: collapse;
        margin-top: 6px;
      }}
      th {{
        text-align: left;
        color: {accent};
        font-size: {muted_px}px;
        padding: 5px 6px;
        border-bottom: 1px solid {card_border};
      }}
      td {{
        padding: 5px 6px;
        vertical-align: top;
        border-bottom: 1px solid {row_border};
      }}
      td.keycol {{
        width: 145px;
        white-space: nowrap;
      }}
      td.tabcol {{
        width: 118px;
        white-space: nowrap;
        font-weight: bold;
        color: {accent};
      }}
    </style>
    """

    if lang == "zh_TW":
        sections: List[Tuple[str, str]] = [
            (
                "🚀 1. 快速上手（3 步驟）& 安全聲明",
                f"""
                <div class="callout">
                  <b>純唯讀、零入侵、免登入</b>：本軟體僅透過螢幕截圖 OCR、唯讀尾追本地 <span class="kbd">EE.log</span> 與公開 API 運作，<b>絕不讀取遊戲記憶體、不注入 DLL、不模擬按鍵巨集</b>。
                </div>
                <ol>
                  <li><b>管理員權限</b>：若 Warframe 以管理員身分執行，請至「設定與控制」點擊「以管理員身分重啟」，避免全域熱鍵與懸浮窗被系統攔截。</li>
                  <li><b>校準辨識框</b>：按下 <span class="kbd">{hk_p}</span> 開啟主控面板，點擊「設定與控制 → 校準辨識框」，依提示框選紫卡與開核桃區域；劃屏查價支援任意框選，免校準。</li>
                  <li><b>開始使用</b>：遊戲內按 <span class="kbd">{hk_t}</span> 切換工作模式，或按 <span class="kbd">{hk_x}</span> 隨時框選查價。</li>
                </ol>
                """,
            ),
            (
                "🎯 2. 核心功能與 3 大遊戲內懸浮窗",
                f"""
                <ul>
                  <li><b>紫卡掃描與評估（<span class="kbd">{hk_w}</span>）</b>：支援單卡 / 赤毒洗卡雙卡 / 聊天紫卡一體辨識，內建 0–8 級段位數值縮放、Top-10 熱門詞條、上架輔助複製，按 <span class="kbd">{hk_s}</span> 匯出紫卡展示長圖 PNG 並寫入剪貼簿。</li>
                  <li><b>本地配裝優化器</b>：涵蓋開荒過渡 / 正常鋼鐵之路雙檔位、53 家族靈化進化即時聯動、空戰武器（曲翼槍械），並支援一鍵匯出 WFSim 分享連結。</li>
                  <li><b>開遺物（開核桃）雙引擎自動觸發（<span class="kbd">{hk_w}</span> / <span class="kbd">EE.log</span> + 視覺）</b>：嚴格 4 槽展示白金均價、杜卡德、入庫寶箱、金/銀首選與願望單缺件金色高亮。</li>
                  <li><b>截圖劃屏即時查價（<span class="kbd">{hk_x}</span>）</b>：任意框選倉庫 / 遺物 / Mod / 賦能網格，即時浮出 Warframe.market 在線前 5 均價、0 級/滿級雙價、常駐垃圾與換杜卡標註，按 <span class="kbd">{hk_h}</span> 關閉。</li>
                  <li><b>遊戲內私聊與組隊堆疊跳窗</b>：統一右下角深色浮窗 + 雙音提示音，內建一鍵 <span class="kbd">/w</span>、<span class="kbd">/invite</span> 與 3 枚英文快捷交易回覆。</li>
                </ul>
                """,
            ),
            (
                "🗺️ 3. 主控面板 8 大頁籤功能地圖",
                """
                <table>
                  <tr><th>頁籤</th><th>核心用法</th></tr>
                  <tr><td class="tabcol">即時世界狀態</td><td>6 子視圖（總覽 / 裂縫 / 賞金 / 突擊與科研 / 午夜電波 / 虛空商人）+ 多源自動故障轉移 + 每週限購打卡（鋼鐵守望 / 夜帽鐵離石 / 言錄使 / 鳥三 / 泰辛）+ 終幕/信條高加成高亮（60% 彩色流光）。</td></tr>
                  <tr><td class="tabcol">我的掛單</td><td>公開掛單管理、7 天成交均價、48h 成交量、價差偏差徽章與一鍵 <span class="kbd">-1</span>/<span class="kbd">+1</span> 調價複製。</td></tr>
                  <tr><td class="tabcol">市場查價</td><td>3,990+ 詞條中英模糊搜尋、可拖拽釘盤清單（<span class="kbd">QSplitter</span>）與雙語 <span class="kbd">/w</span> 密語複製。</td></tr>
                  <tr><td class="tabcol">資料圖鑑</td><td>材料 88 / Mod / 戰甲 / 武器 / 同伴 / 賦能 6 分類 + 跨分類 Omnibox；內建獨立「戰甲/同伴固定配卡」視窗：<b>左鍵點擊 Mod 直接複製名稱</b>，右鍵可查滿級屬性與掉落途徑。</td></tr>
                  <tr><td class="tabcol">我想要</td><td>願望單中樞，統一追蹤 Prime 套裝、市場釘盤、輪換獎勵、遺物與材料，跨模組聯動高亮提醒。</td></tr>
                  <tr><td class="tabcol">遺物</td><td>6 態即時引擎、精煉期望（EV）排序與建議、Top 40 杜卡德榜與一鍵雙語 Radshare 喊話。</td></tr>
                  <tr><td class="tabcol">仲裁</td><td>即時與未來排班追蹤、88 節點 S–D 分級與收藏節點開局前提醒。</td></tr>
                  <tr><td class="tabcol">設定與控制</td><td>全域熱鍵自訂、6 套內建主題 + 4 自訂 HEX、全域字號縮放、15 語言、提示音與音量、手機 Webhook 推送。</td></tr>
                </table>
                """,
            ),
            (
                "⌨️ 4. 目前快捷鍵速查表（即時同步自訂熱鍵）",
                f"""
                <table>
                  <tr><td class="keycol"><span class="kbd">{hk_t}</span></td><td>切換工作模式（紫卡掃描 → 開核桃比價 → 暫停待命）</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_w}</span></td><td>紫卡掃描 / 查 WM 價格；開核桃手動觸發比價</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_x}</span></td><td>倉庫 / 任意區域截圖劃屏即時查價</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_h}</span></td><td>收起懸浮窗至待命膠囊 / 關閉截圖查價浮窗</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_p}</span></td><td>顯示 / 隱藏主控面板</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_s}</span></td><td>匯出紫卡展示長圖 PNG 並複製到剪貼簿</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_l}</span></td><td>鎖定 / 解鎖防誤觸熱鍵</td></tr>
                  <tr><td class="keycol"><span class="kbd">Ctrl+F</span> / <span class="kbd">Esc</span></td><td>主控面板內聚焦目前分頁搜尋框 / 逐級關閉下拉或清空搜尋</td></tr>
                </table>
                """,
            ),
            (
                "📱 5. 手機通知推送（Webhook）保姆級設定指南",
                """
                <div class="callout">
                  需保持本軟體在背景執行；所有推播資料<b>僅直連你填寫的推送位址，不經任何第三方中轉</b>，網址與金鑰亦不寫入明文日誌。
                </div>
                <ul>
                  <li><b>Bark（iOS）</b>：1) App Store 安裝 Bark 並開啟通知 → 2) 複製 App 內的專屬網址（如 <span class="kbd">https://api.day.app/你的Key</span>）→ 3) 在「設定與控制 → 手機通知推送」選擇 <b>Bark (iOS)</b> 貼上並點「發送測試訊息」（軟體已支援自動補全 <span class="kbd">https://</span>）。</li>
                  <li><b>ntfy（Android / iOS）</b>：1) 手機安裝 ntfy App → 2) 訂閱一個專屬主題（<b>強烈建議加上隨機尾碼</b>，如 <span class="kbd">WF_Lens_8k3p9</span>，避免他人猜中訂閱或誤發訊息）→ 3) 選擇 <b>ntfy</b> 並填入 <span class="kbd">https://ntfy.sh/你的隨機topic</span>（軟體已支援<b>自動補全 <span class="kbd">https://</span></b>，即使只填 <span class="kbd">ntfy.sh/xxx</span> 也能正常發送）。</li>
                  <li><b>群機器人（Discord / 飛書 / 釘釘 / 企業微信）</b>：渠道選擇 <b>自訂 Webhook</b>，直接貼上群機器人 Webhook URL 即可自動適配 JSON 格式。</li>
                </ul>
                <table>
                  <tr><th>微信通道</th><th>取得 Key / Token 入口</th><th>渠道選擇與填入格式</th></tr>
                  <tr><td><b>Server醬</b></td><td>sct.ftqq.com 登入取得 <span class="kbd">SCT...</span> SendKey</td><td>選 <b>Server醬 (微信)</b>，直接填 <span class="kbd">SCT...</span> 或完整 <span class="kbd">.send</span> 網址</td></tr>
                  <tr><td><b>PushPlus</b></td><td>pushplus.plus 登入取得一對一 <span class="kbd">token</span></td><td>選 <b>PushPlus (微信)</b>，直接填 <span class="kbd">token</span> 字串</td></tr>
                </table>
                """,
            ),
            (
                "🎨 6. 實用技巧、資料熱更新與升級防丟說明",
                f"""
                <ul>
                  <li><b>全站右鍵快捷選單與零重啟熱更新</b>：圖鑑、市場、願望單、杜卡德榜與配卡槽位均支援右鍵複製中/英文名或直跳查價；點擊頂欄 <span class="kbd">🔄 更新資料</span> 可零重啟熱重載最新詞庫與配裝。</li>
                  <li><b>個人設定升級防丟</b>：6 份個人設定（偏好、願望單、釘盤、辨識框、週常打卡、世界狀態任務）獨立保存於 <span class="kbd">%APPDATA%\\RivenLens\\</span>，覆蓋升級不會重置個人資料。</li>
                  <li><b>介面自訂與邊緣磁吸對齊</b>：支援分頁拖拽排序、<span class="kbd">16px</span> 邊緣磁吸對齊、6 套主題 + 4 自訂 HEX；關閉主視窗僅縮至系統匣常駐，雙擊匣圖示或按 <span class="kbd">{hk_p}</span> 喚醒。</li>
                </ul>
                """,
            ),
            (
                "🛠️ 7. 常見報錯排查 FAQ",
                """
                <ul>
                  <li><b>Webhook 回傳 <span class="kbd">404</span></b>：檢查網址是否多拼了 <span class="kbd">/json</span> 等尾碼，或確認下拉渠道是否選對（例如 <span class="kbd">ntfy</span> 不要誤選為 <span class="kbd">bark</span>）。</li>
                  <li><b>手機收不到推送</b>：確認軟體仍在背景系統匣運作，且總開關與對應通知分類勾選框已開啟。</li>
                  <li><b>開核桃不彈窗</b>：確認已開啟自動觸發開關並完成「設定與控制 → 校準辨識框」。</li>
                </ul>
                """,
            ),
            (
                "📡 8. 資料來源與致謝",
                """
                <ul>
                  <li><b>Digital Extremes 官方 CDN</b>（<span class="kbd">api.warframe.com/cdn/worldState.php</span>）：虛空裂縫與 Tau 裂縫即時輪換、開放世界週期校準與伺服器時鐘同步。</li>
                  <li><b>WarframeStatus API</b>（<span class="kbd">api.warframestat.us/pc</span>）：即時世界狀態（突擊、執刑官獵殺、科研、雙衍王境、午夜電波、警報、入侵、虛空風暴與虛空商人等）。</li>
                  <li><b>browse.wf / oracle.browse.wf</b>（<span class="kbd">browse.wf/arbys.txt</span>、<span class="kbd">browse.wf/sp-incursions.txt</span>、<span class="kbd">oracle.browse.wf/bounty-cycle</span>）：仲裁每小時排班、鋼鐵之路每日侵襲，以及札里曼 / 解剖聖所 / 霍瓦尼亞賞金輪換。</li>
                  <li><b>Warframe.market 公開唯讀介面</b>（<span class="kbd">api.warframe.market</span>）：市場查價、48 小時與 7 天成交均價、我的掛單與紫卡 / 玄骸拍賣公開查詢（全程免登入）。</li>
                  <li><b>WFSim</b>（<span class="kbd">wfsim.app</span>）：獨立社群開源武器配裝模擬器，支援從本地配裝優化器一鍵匯出分享連結進行進階傷害模擬。</li>
                  <li><b>Warframe 官方 Wiki 與 WFCD 開源詞庫</b>（<span class="kbd">wiki.warframe.com</span>、<span class="kbd">WFCD/warframe-items</span>）：材料與裝備圖鑑外鏈與本地靜態物品詞庫參考。</li>
                </ul>
                """,
            ),
            (
                "👤 9. 作者資訊",
                """
                <ul>
                  <li><b>B站</b>：<span class="kbd">海鹰S型</span></li>
                  <li><b>GitHub</b>：<span class="kbd">YJGame</span></li>
                </ul>
                """,
            ),
        ]
    elif lang == "zh_CN":
        sections = [
            (
                "🚀 1. 快速上手（3 步）& 安全声明",
                f"""
                <div class="callout">
                  <b>纯只读、零入侵、免登录</b>：本软件仅通过屏幕视觉 OCR、只读尾追本地 <span class="kbd">EE.log</span> 与公开 API 运行，<b>绝不读取游戏内存、不注入 DLL、不模拟按键宏</b>。
                </div>
                <ol>
                  <li><b>管理员权限</b>：若 Warframe 以管理员身份运行，请在「设置与控制」点击「以管理员身份重启」，避免全局快捷键与悬浮窗被系统拦截。</li>
                  <li><b>校准识别框</b>：按 <span class="kbd">{hk_p}</span> 打开主控面板，点击「设置与控制 → 校准识别框」，按提示框选紫卡与开核桃区域；截图划屏查价支持任意框选，无需预先校准。</li>
                  <li><b>开始使用</b>：在游戏内按 <span class="kbd">{hk_t}</span> 切换工作模式，或按 <span class="kbd">{hk_x}</span> 随时框选查价。</li>
                </ol>
                """,
            ),
            (
                "🎯 2. 核心功能与 3 大游戏内悬浮窗",
                f"""
                <ul>
                  <li><b>紫卡扫描与评估（<span class="kbd">{hk_w}</span>）</b>：单卡 / 赤毒洗卡双卡 / 聊天紫卡一体识别，支持 0–8 级段位缩放、Top-10 热门词条、上架辅助复制，按 <span class="kbd">{hk_s}</span> 导出展示长图 PNG 并复制到剪贴板。</li>
                  <li><b>本地配装优化器</b>：支持开荒过渡 / 正常钢铁之路双档位、53 家族灵化进化实时联动、空战武器（曲翼枪械），并可一键导出 WFSim 分享链接。</li>
                  <li><b>开遗物（开核桃）双引擎自动触发（<span class="kbd">{hk_w}</span> / <span class="kbd">EE.log</span> + 视觉）</b>：严格 4 槽显示白金均价、杜卡德、入库宝箱、金/银首选与愿望单缺件金色高亮。</li>
                  <li><b>截图划屏实时查价（<span class="kbd">{hk_x}</span>）</b>：框选仓库 / 遗物 / Mod / 赋能网格，即时显示 Warframe.market 在线前 5 均价、0 级/满级双价、常驻垃圾与换杜卡标注，按 <span class="kbd">{hk_h}</span> 关闭。</li>
                  <li><b>游戏内私聊与组队堆叠弹窗</b>：统一右下角深色浮窗 + 双音提示音 + 一键 <span class="kbd">/w</span>、<span class="kbd">/invite</span> 与 3 枚英文快捷交易回复。</li>
                </ul>
                """,
            ),
            (
                "🗺️ 3. 主控面板 8 大页签功能地图",
                """
                <table>
                  <tr><th>页签</th><th>核心用法</th></tr>
                  <tr><td class="tabcol">实时世界状态</td><td>6 子视图（总览 / 裂缝 / 赏金 / 突击与科研 / 午夜电波 / 虚空商人）+ 多源自动故障转移 + 周常限购打卡（钢铁守望 / 夜帽铁离石 / 言录使 / 鸟三 / 泰辛）+ 终幕/信条高加成高亮（60% 彩色流光）。</td></tr>
                  <tr><td class="tabcol">我的挂单</td><td>公开挂单管理、7 天成交均价、48h 成交量、偏差徽章与一键 <span class="kbd">-1</span>/<span class="kbd">+1</span> 调价复制。</td></tr>
                  <tr><td class="tabcol">市场查价</td><td>3,990+ 词条中英模糊搜索、可拖拽盯盘面板（<span class="kbd">QSplitter</span>）与双语 <span class="kbd">/w</span> 密语复制。</td></tr>
                  <tr><td class="tabcol">资料图鉴</td><td>材料 88 / Mod / 战甲 / 武器 / 同伴 / 赋能 6 分类 + 跨分类 Omnibox；独立「战甲/同伴固定配卡」弹窗：<b>左键点击 Mod 复制名称</b>，右键可查满级属性与获取途径。</td></tr>
                  <tr><td class="tabcol">我想要</td><td>愿望单中枢，统一追踪 Prime / 市场盯盘 / 轮换 / 遗物 / 材料，跨模块实时联动高亮。</td></tr>
                  <tr><td class="tabcol">遗物</td><td>6 态实时引擎、EV 排序与精炼建议、Top 40 杜卡德榜与一键双语 Radshare 喊话。</td></tr>
                  <tr><td class="tabcol">仲裁</td><td>实时与未来排班追踪、88 节点 S–D 分级与收藏节点开局前提醒。</td></tr>
                  <tr><td class="tabcol">设置与控制</td><td>自定义热键、6 主题 + 4 自定义 HEX、全局字号、15 语言、提示音与音量、手机通知推送（Webhook）。</td></tr>
                </table>
                """,
            ),
            (
                "⌨️ 4. 当前快捷键速查表（实时同步自定义热键）",
                f"""
                <table>
                  <tr><td class="keycol"><span class="kbd">{hk_t}</span></td><td>切换工作模式（紫卡扫描 → 开核桃比价 → 暂停待机）</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_w}</span></td><td>紫卡扫描 / 查 WM；开核桃手动触发比价</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_x}</span></td><td>仓库 / 任意区域截图划屏实时查价</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_h}</span></td><td>收起浮窗至待机胶囊 / 关闭截图查价浮窗</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_p}</span></td><td>显示 / 隐藏主控面板</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_s}</span></td><td>导出紫卡展示长图 PNG 并复制到剪贴板</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_l}</span></td><td>锁定 / 解锁防误触热键</td></tr>
                  <tr><td class="keycol"><span class="kbd">Ctrl+F</span> / <span class="kbd">Esc</span></td><td>主控面板内聚焦当前页签搜索框 / 逐级关闭浮窗或清空搜索</td></tr>
                </table>
                """,
            ),
            (
                "📱 5. 手机通知推送（Webhook）保姆级配置指南",
                """
                <div class="callout">
                  需保持本软件在后台运行；所有推送数据<b>仅直连你填写的推送地址，不经过任何第三方中转</b>，地址与密钥仅保存在本地且绝不写入明文日志。
                </div>
                <ul>
                  <li><b>Bark (iOS)</b>：1) 在 App Store 安装 Bark 并允许通知 → 2) 复制 App 内的专属推送地址（如 <span class="kbd">https://api.day.app/你的Key</span>）→ 3) 在「设置与控制 → 手机通知推送」选择 <b>Bark (iOS)</b> 粘贴并点击「发送测试消息」（软件已支持自动补全 <span class="kbd">https://</span>）。</li>
                  <li><b>ntfy (Android / iOS)</b>：1) 手机安装 ntfy App → 2) 订阅一个自定义主题（<b>强烈建议给 topic 加上随机后缀</b>，例如 <span class="kbd">WF_Lens_8k3p9</span>，避免他人猜中订阅或误发消息）→ 3) 选择 <b>ntfy</b> 并填入 <span class="kbd">https://ntfy.sh/你的随机topic</span>（软件已支持<b>自动补全 <span class="kbd">https://</span></b>，即使只填 <span class="kbd">ntfy.sh/xxx</span> 也能正常发送）。</li>
                  <li><b>群机器人（Discord / 飞书 / 钉钉 / 企业微信）</b>：渠道选择 <b>自定义 Webhook</b>，直接粘贴群机器人 URL 即可自动适配对应平台的 JSON 格式。</li>
                </ul>
                <table>
                  <tr><th>微信通道</th><th>获取 Key / Token 入口</th><th>渠道选择与填入格式</th></tr>
                  <tr><td><b>Server酱</b></td><td>访问 <span class="kbd">sct.ftqq.com</span> 微信扫码获取 <span class="kbd">SCT...</span> SendKey</td><td>选 <b>Server酱 (微信)</b>，填 <span class="kbd">SCT...</span> 或完整 <span class="kbd">.send</span> 网址</td></tr>
                  <tr><td><b>PushPlus</b></td><td>访问 <span class="kbd">pushplus.plus</span> 微信扫码获取一对一 <span class="kbd">token</span></td><td>选 <b>PushPlus (微信)</b>，直接填入 <span class="kbd">token</span> 字符串</td></tr>
                </table>
                """,
            ),
            (
                "🎨 6. 实用技巧、数据热更新与升级防丢说明",
                f"""
                <ul>
                  <li><b>全站右键快捷菜单 &amp; 零重启热更新</b>：图鉴、市场、愿望单、杜卡德榜与固定配卡槽位均支持右键复制中/英文名或直达查价；顶栏点击 <span class="kbd">🔄 更新数据</span> 可零重启热重载词库与配装。</li>
                  <li><b>个人配置独立保存，覆盖升级防丢</b>：6 份个人配置（偏好、愿望单、盯盘、识别框、周常打卡、世界状态任务）独立保存于 <span class="kbd">%APPDATA%\\RivenLens\\</span>，覆盖升级不会重置个人设置。</li>
                  <li><b>个性化布局与托盘常驻</b>：支持标签页拖拽排序、<span class="kbd">16px</span> 边缘磁吸对齐、6 套主题 + 4 自定义 HEX；关闭主窗口默认缩至托盘常驻，双击托盘图标或按 <span class="kbd">{hk_p}</span> 随时呼出。</li>
                </ul>
                """,
            ),
            (
                "🛠️ 7. 常见报错排查 FAQ",
                """
                <ul>
                  <li><b>Webhook 返回 <span class="kbd">404</span></b>：检查 URL 是否多拼了 <span class="kbd">/json</span> 等后缀，或确认下拉渠道是否选对（如 <span class="kbd">ntfy</span> 不要误选为 <span class="kbd">bark</span>）。</li>
                  <li><b>手机收不到推送</b>：确认软件仍在后台托盘运行，且总开关与对应通知分类的勾选框均已开启。</li>
                  <li><b>开核桃不弹窗</b>：检查自动触发开关是否开启，并在「设置与控制 → 校准识别框」重新校准识别区域。</li>
                </ul>
                """,
            ),
            (
                "📡 8. 数据来源与致谢",
                """
                <ul>
                  <li><b>Digital Extremes 官方 CDN</b>（<span class="kbd">api.warframe.com/cdn/worldState.php</span>）：虚空裂缝与 Tau 裂缝实时轮换、开放世界周期校准与服务器时钟同步。</li>
                  <li><b>WarframeStatus API</b>（<span class="kbd">api.warframestat.us/pc</span>）：实时世界状态（突击、执刑官猎杀、科研、双衍王境、午夜电波、警报、入侵、虚空风暴与虚空商人等）。</li>
                  <li><b>browse.wf / oracle.browse.wf</b>（<span class="kbd">browse.wf/arbys.txt</span>、<span class="kbd">browse.wf/sp-incursions.txt</span>、<span class="kbd">oracle.browse.wf/bounty-cycle</span>）：仲裁每小时排班、钢铁之路每日侵袭，以及扎里曼 / 解剖圣所 / 霍瓦尼亚赏金轮换。</li>
                  <li><b>Warframe.market 公开只读接口</b>（<span class="kbd">api.warframe.market</span>）：市场查价、48 小时与 7 天成交均价、我的挂单与紫卡 / 玄骸拍卖公开查询（全程免登录）。</li>
                  <li><b>WFSim</b>（<span class="kbd">wfsim.app</span>）：独立社区开源武器配装模拟器，支持从本地配装优化器一键导出分享链接进行进阶伤害模拟。</li>
                  <li><b>Warframe 官方 Wiki 与 WFCD 开源词库</b>（<span class="kbd">wiki.warframe.com</span>、<span class="kbd">WFCD/warframe-items</span>）：材料与装备图鉴外链与本地静态物品词库参考。</li>
                </ul>
                """,
            ),
            (
                "👤 9. 作者信息",
                """
                <ul>
                  <li><b>B站</b>：<span class="kbd">海鹰S型</span></li>
                  <li><b>GitHub</b>：<span class="kbd">YJGame</span></li>
                </ul>
                """,
            ),
        ]
    else:
        sections = [
            (
                "🚀 1. Quick Start (3 Steps) & Safety Notice",
                f"""
                <div class="callout">
                  <b>Read-Only, Zero-Injection, Zero-Login</b>: Riven Lens relies strictly on visual OCR, read-only tailing of local <span class="kbd">EE.log</span>, and public APIs. <b>Never reads game memory, never injects DLLs, and never sends macro inputs.</b>
                </div>
                <ol>
                  <li><b>Administrator Privileges</b>: If Warframe runs as Administrator, click "Restart as Administrator" in Settings &amp; Control so global hotkeys and overlays are not blocked by Windows.</li>
                  <li><b>Calibrate OCR Regions</b>: Press <span class="kbd">{hk_p}</span> to open the Control Panel and go to <b>Settings &amp; Control -&gt; Calibrate OCR Regions</b> for Riven &amp; Relic areas. Region Snip Pricer works anywhere without calibration.</li>
                  <li><b>Start Using</b>: Press <span class="kbd">{hk_t}</span> in-game to cycle modes, or press <span class="kbd">{hk_x}</span> anytime to drag-select items for instant pricing.</li>
                </ol>
                """,
            ),
            (
                "🎯 2. Core Features & 3 In-Game Overlays",
                f"""
                <ul>
                  <li><b>Riven Scanner &amp; Evaluator (<span class="kbd">{hk_w}</span>)</b>: Single Riven, Kuva Reroll comparison, and Chat-Link Riven OCR with Rank 0-8 scaling, Top-10 popular stats, listing copy helper, and <span class="kbd">{hk_s}</span> PNG showcase export.</li>
                  <li><b>Local Build Optimizer</b>: Starter &amp; Steel Path tiers, 53 Incarnon families with live Evo II-V stat overrides, Archguns support, and one-click WFSim share link export.</li>
                  <li><b>Dual-Engine Relic Pricer (<span class="kbd">{hk_w}</span> / <span class="kbd">EE.log</span> + Visual)</b>: Strict 4-slot reward bar showing Platinum average, Ducats, Vaulted indicator, Gold/Silver top picks, and golden Wishlist highlights.</li>
                  <li><b>Instant Snip Pricer (<span class="kbd">{hk_x}</span>)</b>: Drag-select inventory, Relics, Mods, or Arcanes to display Warframe.market top-5 online averages, R0/Max prices, Evergreen Junk tags, and Ducat value; press <span class="kbd">{hk_h}</span> to dismiss.</li>
                  <li><b>In-Game Whisper &amp; Squad Stacking Popups</b>: Unified bottom-right dark notification stack with dual audio cues, one-click <span class="kbd">/w</span> / <span class="kbd">/invite</span>, and 3 quick English trade replies.</li>
                </ul>
                """,
            ),
            (
                "🗺️ 3. Control Panel 8-Tab Feature Map",
                """
                <table>
                  <tr><th>Tab</th><th>Core Usage</th></tr>
                  <tr><td class="tabcol">Worldstate</td><td>6 sub-views (Overview / Fissures / Bounties / Sortie &amp; Archimedea / Nightwave / Baro) with multi-source failover, weekly vendor checklist, and Coda/Tenet high-bonus highlights.</td></tr>
                  <tr><td class="tabcol">My Orders</td><td>Public order dashboard with 7d sold average, 48h volume, price-diff badges, and one-click <span class="kbd">-1</span>/<span class="kbd">+1</span> undercut helpers.</td></tr>
                  <tr><td class="tabcol">Market Price</td><td>3,990+ bilingual fuzzy search, resizable watchlist (<span class="kbd">QSplitter</span>), and bilingual <span class="kbd">/w</span> whisper copy.</td></tr>
                  <tr><td class="tabcol">Codex</td><td>Resources (88) / Mods / Warframes / Weapons / Companions / Arcanes with cross-category Omnibox and standalone Warframe/Companion Fixed Builds dialog: <b>left-click a Mod to copy its name</b>, right-click for max-rank stats &amp; drops.</td></tr>
                  <tr><td class="tabcol">Wishlist</td><td>Central tracker for Prime Sets, Market Watchlist, Rotations, Relics, and Resources synced across all modules.</td></tr>
                  <tr><td class="tabcol">Relics</td><td>6-state live availability engine, Radiant/Intact EV ranking, Top 40 Ducanator list, and one-click bilingual Radshare chat generator.</td></tr>
                  <tr><td class="tabcol">Arbitrations</td><td>Live &amp; upcoming schedule, 88-node S-D tier list, and pre-start alerts for favorited nodes.</td></tr>
                  <tr><td class="tabcol">Settings</td><td>Custom hotkeys, 6 built-in themes + 4 custom HEX slots, global font scaling, 15 languages, audio cues &amp; volume, and Mobile Webhook Push.</td></tr>
                </table>
                """,
            ),
            (
                "⌨️ 4. Active Hotkeys Reference (Live-Synced)",
                f"""
                <table>
                  <tr><td class="keycol"><span class="kbd">{hk_t}</span></td><td>Cycle work mode (Riven Scanner -&gt; Relic Pricer -&gt; Paused)</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_w}</span></td><td>Scan Riven / Fetch WM prices; manually trigger Relic reward pricing</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_x}</span></td><td>Drag-select Inventory / anywhere for instant live pricing</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_h}</span></td><td>Collapse overlays to standby capsule / close Snip Pricer overlay</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_p}</span></td><td>Show / hide Control Panel</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_s}</span></td><td>Export Riven showcase PNG and copy to clipboard</td></tr>
                  <tr><td class="keycol"><span class="kbd">{hk_l}</span></td><td>Lock / unlock accidental-press hotkey guard</td></tr>
                  <tr><td class="keycol"><span class="kbd">Ctrl+F</span> / <span class="kbd">Esc</span></td><td>Focus active tab search box / close popups or clear search progressively</td></tr>
                </table>
                """,
            ),
            (
                "📱 5. Mobile Push Notifications (Webhook) Setup Guide",
                """
                <div class="callout">
                  Requires Riven Lens running in the background; all push payloads go <b>directly to your endpoint with no third-party relay</b>, and URLs/keys are never logged in plaintext.
                </div>
                <ul>
                  <li><b>Bark (iOS)</b>: 1) Install Bark from App Store and enable notifications -&gt; 2) Copy your personal push URL (e.g. <span class="kbd">https://api.day.app/YOUR_KEY</span>) -&gt; 3) In Settings -&gt; Mobile Push, select <b>Bark (iOS)</b>, paste it, and click "Send Test" (auto-prepends <span class="kbd">https://</span> if omitted).</li>
                  <li><b>ntfy (Android / iOS)</b>: 1) Install the ntfy app -&gt; 2) Subscribe to a custom topic (<b>strongly recommended: add a random suffix</b> like <span class="kbd">WF_Lens_8k3p9</span> so others cannot guess or spam your topic) -&gt; 3) Select <b>ntfy</b> and enter <span class="kbd">https://ntfy.sh/your-random-topic</span> (supports <b>auto-prepending <span class="kbd">https://</span></b>, so even <span class="kbd">ntfy.sh/xxx</span> works).</li>
                  <li><b>Group Bots (Discord / Feishu / DingTalk / WeCom)</b>: Select <b>Custom Webhook</b> and paste your bot Webhook URL directly for automatic JSON payload adaptation.</li>
                </ul>
                <table>
                  <tr><th>WeChat Provider</th><th>Where to Get Key / Token</th><th>Provider &amp; Input Format</th></tr>
                  <tr><td><b>ServerChan</b></td><td>Sign in at <span class="kbd">sct.ftqq.com</span> to copy your <span class="kbd">SCT...</span> SendKey</td><td>Select <b>ServerChan (WeChat)</b>, paste <span class="kbd">SCT...</span> or full <span class="kbd">.send</span> URL</td></tr>
                  <tr><td><b>PushPlus</b></td><td>Sign in at <span class="kbd">pushplus.plus</span> to copy your personal <span class="kbd">token</span></td><td>Select <b>PushPlus (WeChat)</b>, paste the <span class="kbd">token</span> string directly</td></tr>
                </table>
                """,
            ),
            (
                "🎨 6. Tips, Hot-Reload & Upgrade-Safe Configs",
                f"""
                <ul>
                  <li><b>Right-Click Menus &amp; Zero-Restart Hot-Reload</b>: Right-click items in Codex, Market, Wishlist, Ducanator, and Fixed Builds to copy CN/EN names or jump to Market; click <span class="kbd">🔄 Update Data</span> in the header to hot-reload without restarting.</li>
                  <li><b>Upgrade-Safe Personal Configs</b>: All 6 personal config files (settings, wishlist, watchlist, OCR ROIs, weekly claims, worldstate tasks) are stored under <span class="kbd">%APPDATA%\\RivenLens\\</span> so overwriting upgrades never reset your data.</li>
                  <li><b>Custom Layout &amp; System Tray</b>: Drag tabs to reorder, enjoy <span class="kbd">16px</span> edge magnetic snapping, 6 themes + 4 custom HEX colors; closing the panel minimizes to tray (double-click tray or press <span class="kbd">{hk_p}</span> to restore).</li>
                </ul>
                """,
            ),
            (
                "🛠️ 7. Troubleshooting FAQ",
                """
                <ul>
                  <li><b>Webhook returns <span class="kbd">404</span></b>: Check for extra suffixes like <span class="kbd">/json</span> in the URL, and make sure the selected provider matches your URL (e.g., do not pick <span class="kbd">bark</span> for an <span class="kbd">ntfy</span> URL).</li>
                  <li><b>No push arriving on phone</b>: Verify Riven Lens is still running in the system tray, and both the master switch and category checkboxes are enabled.</li>
                  <li><b>Relic overlay not appearing</b>: Ensure auto-trigger is enabled and re-calibrate the Relic region in Settings -&gt; Calibrate OCR Regions.</li>
                </ul>
                """,
            ),
            (
                "📡 8. Data Sources & Acknowledgments",
                """
                <ul>
                  <li><b>Digital Extremes Official CDN</b> (<span class="kbd">api.warframe.com/cdn/worldState.php</span>): Live Void &amp; Tau Fissures, Open-World cycle calibration, and server clock sync.</li>
                  <li><b>WarframeStatus API</b> (<span class="kbd">api.warframestat.us/pc</span>): Live Worldstate feeds (Sorties, Archon Hunts, Archimedea, Duviri Circuit, Nightwave, Alerts, Invasions, Void Storms, and Baro Ki'Teer).</li>
                  <li><b>browse.wf / oracle.browse.wf</b> (<span class="kbd">browse.wf/arbys.txt</span>, <span class="kbd">browse.wf/sp-incursions.txt</span>, <span class="kbd">oracle.browse.wf/bounty-cycle</span>): Hourly Arbitration schedule, daily Steel Path Incursions, and Zariman / Sanctum / Hollvania bounty rotations.</li>
                  <li><b>Warframe.market Public Read-Only API</b> (<span class="kbd">api.warframe.market</span>): Live market prices, 48h/7d averages, My Orders, and Riven/Lich auction lookups (zero login required).</li>
                  <li><b>WFSim</b> (<span class="kbd">wfsim.app</span>): Independent community weapon build simulator supporting one-click share link export from the Local Build Optimizer.</li>
                  <li><b>Official Warframe Wiki &amp; WFCD</b> (<span class="kbd">wiki.warframe.com</span>, <span class="kbd">WFCD/warframe-items</span>): Codex wiki links and static item catalog references.</li>
                </ul>
                """,
            ),
            (
                "👤 9. Author",
                """
                <ul>
                  <li><b>Bilibili</b>: <span class="kbd">海鹰S型</span></li>
                  <li><b>GitHub</b>: <span class="kbd">YJGame</span></li>
                </ul>
                """,
            ),
        ]

    return style, sections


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
    """Build full rich styled HTML content for the built-in User Manual (compatibility & export)."""
    style, sections = _build_manual_sections(
        lang=lang,
        theme_colors=theme_colors,
        hotkey_toggle=hotkey_toggle,
        hotkey_wm=hotkey_wm,
        hotkey_hide=hotkey_hide,
        hotkey_open_panel=hotkey_open_panel,
        hotkey_snip_price=hotkey_snip_price,
        font_px=font_px,
    )
    cards = "".join(
        f'<div class="card"><h3>{html.escape(title)}</h3>{body_html}</div>'
        for title, body_html in sections
    )
    return f"<!DOCTYPE html><html><head><meta charset='utf-8'>{style}</head><body>{cards}</body></html>"


class _AutoHeightRichText(QTextBrowser):
    """Frameless, scroll-free rich-text body that auto-fits its height and supports mouse text selection."""

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setOpenExternalLinks(False)
        self.setReadOnly(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.document().setDocumentMargin(2)
        self.document().contentsChanged.connect(self.sync_height)

    def sync_height(self) -> None:
        w = max(220, self.viewport().width() if self.viewport() is not None else self.width())
        self.document().setTextWidth(float(w))
        h = int(math.ceil(self.document().size().height())) + 8
        self.setFixedHeight(max(24, h))

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.sync_height()

    def wheelEvent(self, event) -> None:  # noqa: N802
        # Let parent QScrollArea handle wheel scrolling smoothly
        event.ignore()


class _ManualAccordionCard(QFrame):
    """Single collapsible section card with a full-width clickable header and auto-height rich body."""

    def __init__(
        self,
        index: int,
        title: str,
        body_html: str,
        *,
        expanded: bool = False,
        on_toggled=None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ManualAccordionCard")
        self._index = index
        self._title = title
        self._expanded = bool(expanded)
        self._on_toggled = on_toggled

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self._btn_header = QPushButton(self)
        self._btn_header.setObjectName("ManualAccordionHeader")
        self._btn_header.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_header.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_header.clicked.connect(self._toggle)
        lay.addWidget(self._btn_header)

        self._body_wrap = QFrame(self)
        self._body_wrap.setObjectName("ManualAccordionBody")
        b_lay = QVBoxLayout(self._body_wrap)
        b_lay.setContentsMargins(12, 4, 12, 10)
        b_lay.setSpacing(0)

        self._body_view = _AutoHeightRichText(self._body_wrap)
        self._body_view.setHtml(body_html)
        b_lay.addWidget(self._body_view)
        lay.addWidget(self._body_wrap)

        self.set_expanded(self._expanded, notify=False)

    def _toggle(self) -> None:
        self.set_expanded(not self._expanded, notify=True)

    def is_expanded(self) -> bool:
        return self._expanded

    def set_expanded(self, expanded: bool, *, notify: bool = False) -> None:
        from src.ui_animations import animate_widget_reveal, stop_widget_reveal

        target = bool(expanded)
        changed = self._expanded != target
        self._expanded = target
        arrow = "▾" if self._expanded else "▸"
        self._btn_header.setText(f"{arrow}  {self._title}")
        if not self._expanded:
            stop_widget_reveal(self._body_wrap)
        self._body_wrap.setVisible(self._expanded)
        if self._expanded:
            self._body_view.sync_height()
            if notify and changed:
                animate_widget_reveal(self._body_wrap)
        if notify and callable(self._on_toggled):
            self._on_toggled(self._index, self._expanded)

    def sync_body_height(self) -> None:
        if self._expanded:
            self._body_view.sync_height()


class _ManualDocProxy:
    """Lightweight read-only proxy exposing `.toHtml()` / `.toPlainText()` for test compatibility."""

    def __init__(self) -> None:
        self._doc = QTextDocument()
        self._raw_html = ""

    def setHtml(self, html_text: str) -> None:  # noqa: N802
        self._raw_html = html_text or ""
        self._doc.setHtml(self._raw_html)

    def toHtml(self) -> str:  # noqa: N802
        return self._raw_html or self._doc.toHtml()

    def toPlainText(self) -> str:  # noqa: N802
        return self._doc.toPlainText()


class _AccordionManualMixin:
    """Shared accordion rendering, expand/collapse-all toggle, and live theme/language sync."""

    _lang: str
    _theme_colors: Dict[str, str]
    _font_px: int
    _hk_toggle: str
    _hk_wm: str
    _hk_hide: str
    _hk_open_panel: str
    _hk_snip_price: str
    _expanded_indices: Set[int]
    _cards: List[_ManualAccordionCard]
    _cards_layout: QVBoxLayout
    _cards_container: QWidget
    _scroll: QScrollArea
    _btn_toggle_all: QPushButton
    _browser: _ManualDocProxy

    def _init_accordion_state(self) -> None:
        self._expanded_indices = set()  # All 9 sections collapsed by default
        self._cards = []
        self._browser = _ManualDocProxy()

    def _build_accordion_scroll_area(self, parent: QWidget) -> QScrollArea:
        scroll = QScrollArea(parent)
        scroll.setObjectName("ManualAccordionScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        container = QWidget(scroll)
        container.setObjectName("ManualAccordionContainer")
        lay = QVBoxLayout(container)
        lay.setContentsMargins(2, 2, 6, 4)
        lay.setSpacing(8)
        lay.addStretch(1)
        scroll.setWidget(container)
        self._scroll = scroll
        self._cards_container = container
        self._cards_layout = lay
        return scroll

    def _rebuild_accordion_cards(self) -> None:
        style, sections = _build_manual_sections(
            lang=self._lang,
            theme_colors=self._theme_colors,
            hotkey_toggle=self._hk_toggle,
            hotkey_wm=self._hk_wm,
            hotkey_hide=self._hk_hide,
            hotkey_open_panel=self._hk_open_panel,
            hotkey_snip_price=self._hk_snip_price,
            font_px=self._font_px,
        )
        full_html = render_user_manual_html(
            lang=self._lang,
            theme_colors=self._theme_colors,
            hotkey_toggle=self._hk_toggle,
            hotkey_wm=self._hk_wm,
            hotkey_hide=self._hk_hide,
            hotkey_open_panel=self._hk_open_panel,
            hotkey_snip_price=self._hk_snip_price,
            font_px=self._font_px,
        )
        self._browser.setHtml(full_html)

        self._cards_container.setUpdatesEnabled(False)
        try:
            for old in self._cards:
                old.hide()
                old.setParent(None)
                old.deleteLater()
            self._cards = []
            while self._cards_layout.count() > 0:
                item = self._cards_layout.takeAt(0)
                w = item.widget()
                if w is not None:
                    w.hide()
                    w.setParent(None)
                    w.deleteLater()

            for idx, (title, inner_html) in enumerate(sections):
                sec_doc = f"<!DOCTYPE html><html><head><meta charset='utf-8'>{style}</head><body>{inner_html}</body></html>"
                card = _ManualAccordionCard(
                    idx,
                    title,
                    sec_doc,
                    expanded=(idx in self._expanded_indices),
                    on_toggled=self._on_card_toggled,
                    parent=self._cards_container,
                )
                self._cards.append(card)
                self._cards_layout.addWidget(card)
            self._cards_layout.addStretch(1)
        finally:
            self._cards_container.setUpdatesEnabled(True)
        self._sync_toggle_all_button_text()

    def _on_card_toggled(self, index: int, expanded: bool) -> None:
        if expanded:
            self._expanded_indices.add(index)
        else:
            self._expanded_indices.discard(index)
        self._sync_toggle_all_button_text()

    def _toggle_all_cards(self) -> None:
        all_open = bool(self._cards) and len(self._expanded_indices) >= len(self._cards)
        target = not all_open
        if target:
            self._expanded_indices = set(range(len(self._cards)))
        else:
            self._expanded_indices.clear()
        for card in self._cards:
            card.set_expanded(target, notify=False)
        self._sync_toggle_all_button_text()

    def _sync_toggle_all_button_text(self) -> None:
        if not hasattr(self, "_btn_toggle_all"):
            return
        all_open = bool(self._cards) and len(self._expanded_indices) >= len(self._cards)
        if self._lang == "zh_TW":
            self._btn_toggle_all.setText("全部收起" if all_open else "全部展開")
        elif self._lang == "zh_CN":
            self._btn_toggle_all.setText("全部收起" if all_open else "全部展开")
        else:
            self._btn_toggle_all.setText("Collapse All" if all_open else "Expand All")

    def _accordion_qss(self, colors: Dict[str, str], font_px: int) -> str:
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        accent = colors.get("accent", "#FFD166")
        text = colors.get("text", "#EFE4FF")
        is_light = _is_light_hex(bg)
        card_bg = _blend_hex(bg, "#000000" if is_light else "#FFFFFF", 0.04 if is_light else 0.065)
        hover_bg = _blend_hex(bg, "#000000" if is_light else "#FFFFFF", 0.08 if is_light else 0.11)
        border_soft = _blend_hex(bg, "#000000" if is_light else "#FFFFFF", 0.14)
        f13 = scale_ui_font_px(13, font_px)
        f12 = scale_ui_font_px(12, font_px)
        return f"""
            QScrollArea#ManualAccordionScroll {{
                background: transparent;
                border: none;
            }}
            QWidget#ManualAccordionContainer {{
                background: transparent;
            }}
            QFrame#ManualAccordionCard {{
                background-color: {card_bg};
                border: 1px solid {border_soft};
                border-radius: 8px;
            }}
            QPushButton#ManualAccordionHeader {{
                background-color: transparent;
                color: {accent};
                border: none;
                border-radius: 8px;
                padding: 10px 14px;
                text-align: left;
                font-size: {f13}px;
                font-weight: bold;
            }}
            QPushButton#ManualAccordionHeader:hover {{
                background-color: {hover_bg};
            }}
            QFrame#ManualAccordionBody {{
                background: transparent;
                border: none;
            }}
            QFrame#ManualAccordionBody QTextBrowser {{
                background: transparent;
                color: {text};
                border: none;
                padding: 0px;
                font-size: {f13}px;
            }}
            QPushButton#ManualToggleAllBtn {{
                background-color: {card_bg};
                color: {text};
                border: 1px solid {border_soft};
                border-radius: 6px;
                padding: 4px 10px;
                font-size: {f12}px;
                font-weight: normal;
            }}
            QPushButton#ManualToggleAllBtn:hover {{
                background-color: {hover_bg};
                border-color: {border};
            }}
            QScrollArea#ManualAccordionScroll QScrollBar:vertical {{
                background: transparent;
                width: 7px;
                border-radius: 3px;
            }}
            QScrollArea#ManualAccordionScroll QScrollBar::handle:vertical {{
                background: {border_soft};
                min-height: 28px;
                border-radius: 3px;
            }}
            QScrollArea#ManualAccordionScroll QScrollBar::handle:vertical:hover {{
                background: {border};
            }}
            QScrollArea#ManualAccordionScroll QScrollBar::add-line:vertical,
            QScrollArea#ManualAccordionScroll QScrollBar::sub-line:vertical {{
                height: 0px;
                background: none;
            }}
        """


class UserManualTabWidget(_AccordionManualMixin, QWidget):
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
        self._init_accordion_state()

        self._build_ui()
        self._apply_theme()
        self._refresh_content()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 12, 14, 12)
        root.setSpacing(10)

        self._header_frame = QFrame(self)
        hdr_lay = QHBoxLayout(self._header_frame)
        hdr_lay.setContentsMargins(14, 10, 14, 10)
        hdr_lay.setSpacing(8)
        self._lbl_title = QLabel("", self._header_frame)
        self._lbl_title.setFont(QFont("Microsoft YaHei UI", 13, QFont.Weight.Bold))
        hdr_lay.addWidget(self._lbl_title)
        hdr_lay.addStretch(1)

        self._btn_toggle_all = QPushButton("", self._header_frame)
        self._btn_toggle_all.setObjectName("ManualToggleAllBtn")
        self._btn_toggle_all.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_toggle_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_all.clicked.connect(self._toggle_all_cards)
        hdr_lay.addWidget(self._btn_toggle_all)
        root.addWidget(self._header_frame)

        root.addWidget(self._build_accordion_scroll_area(self), stretch=1)

    def _apply_theme(self) -> None:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        bg = colors.get("bg", "#120C20")
        accent = colors.get("accent", "#FFD166")
        text = colors.get("text", "#EFE4FF")
        is_light = _is_light_hex(bg)
        hdr_bg = _blend_hex(bg, "#000000" if is_light else "#FFFFFF", 0.05 if is_light else 0.07)
        border_soft = _blend_hex(bg, "#000000" if is_light else "#FFFFFF", 0.14)
        f13 = scale_ui_font_px(13, self._font_px)
        title_px = scale_ui_font_px(16, self._font_px)

        title_font = QFont("Microsoft YaHei UI")
        title_font.setPixelSize(title_px)
        title_font.setBold(True)
        self._lbl_title.setFont(title_font)

        self.setStyleSheet(
            f"""
            UserManualTabWidget {{
                background-color: {bg};
                color: {text};
                font-family: "Microsoft YaHei UI", "Segoe UI";
                font-size: {f13}px;
            }}
            {self._accordion_qss(colors, self._font_px)}
            """
        )
        self._header_frame.setStyleSheet(
            f"QFrame {{ background-color: {hdr_bg}; border: 1px solid {border_soft}; border-radius: 8px; }}"
        )
        self._lbl_title.setStyleSheet(
            f"color: {accent}; font-size: {title_px}px; font-weight: bold; background: transparent; border: none;"
        )

    def _refresh_content(self) -> None:
        self._lbl_title.setText(I18N.t("panel.user_manual_title", self._lang))
        self._rebuild_accordion_cards()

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


class UserManualDialog(_AccordionManualMixin, QDialog):
    """Themed, scrollable accordion User Manual window shown on first launch and reopenable from Settings."""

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
        self._init_accordion_state()

        self.setWindowIcon(load_app_icon())
        screen = QGuiApplication.primaryScreen()
        avail = screen.availableGeometry() if screen is not None else None
        max_w = int(avail.width() * 0.90) if avail is not None else 640
        max_h = int(avail.height() * 0.88) if avail is not None else 700
        self.setMinimumSize(min(500, max(360, max_w)), min(440, max(320, max_h)))
        self.resize(min(660, max(460, max_w)), min(680, max(440, max_h)))
        self._build_ui()
        self._apply_theme()
        self._refresh_content()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        self._header_frame = QFrame(self)
        hdr_lay = QHBoxLayout(self._header_frame)
        hdr_lay.setContentsMargins(14, 10, 14, 10)
        hdr_lay.setSpacing(8)
        self._lbl_title = QLabel("", self._header_frame)
        self._lbl_title.setFont(QFont("Microsoft YaHei UI", 13, QFont.Weight.Bold))
        hdr_lay.addWidget(self._lbl_title)
        hdr_lay.addStretch(1)

        self._btn_toggle_all = QPushButton("", self._header_frame)
        self._btn_toggle_all.setObjectName("ManualToggleAllBtn")
        self._btn_toggle_all.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_toggle_all.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_toggle_all.clicked.connect(self._toggle_all_cards)
        hdr_lay.addWidget(self._btn_toggle_all)
        root.addWidget(self._header_frame)

        root.addWidget(self._build_accordion_scroll_area(self), stretch=1)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        self._btn_close = QPushButton("", self)
        self._btn_close.setObjectName("ManualCloseBtn")
        self._btn_close.setMinimumWidth(120)
        self._btn_close.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self._btn_close.clicked.connect(self.accept)
        btn_row.addWidget(self._btn_close)
        root.addLayout(btn_row)

    def _apply_theme(self) -> None:
        colors = self._theme_colors or resolve_theme_colors(DEFAULT_THEME_PRESET)
        bg = colors.get("bg", "#120C20")
        border = colors.get("border", "#A876FF")
        accent = colors.get("accent", "#FFD166")
        text = colors.get("text", "#EFE4FF")
        is_light = _is_light_hex(bg)
        hdr_bg = _blend_hex(bg, "#000000" if is_light else "#FFFFFF", 0.05 if is_light else 0.07)
        btn_bg = _blend_hex(bg, border, 0.68)
        btn_hover = _blend_hex(bg, border, 0.85)
        btn_fg = _contrast_text_hex(btn_bg)
        border_soft = _blend_hex(bg, "#000000" if is_light else "#FFFFFF", 0.14)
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
            {self._accordion_qss(colors, self._font_px)}
            QPushButton#ManualCloseBtn {{
                background-color: {btn_bg};
                color: {btn_fg};
                border: 1px solid {border};
                border-radius: 6px;
                padding: 7px 18px;
                font-size: {f13}px;
                font-weight: bold;
            }}
            QPushButton#ManualCloseBtn:hover {{
                background-color: {btn_hover};
            }}
            """
        )
        self._header_frame.setStyleSheet(
            f"QFrame {{ background-color: {hdr_bg}; border: 1px solid {border_soft}; border-radius: 8px; }}"
        )
        self._lbl_title.setStyleSheet(
            f"color: {accent}; font-size: {title_px}px; font-weight: bold; background: transparent; border: none;"
        )

    def _refresh_content(self) -> None:
        title = I18N.t("panel.user_manual_title", self._lang)
        self.setWindowTitle(title)
        self._lbl_title.setText(title)
        self._btn_close.setText(I18N.t("panel.user_manual_close_btn", self._lang))
        self._rebuild_accordion_cards()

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
