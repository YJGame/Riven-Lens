# 裂罅透镜 (Riven Lens) — 完整功能说明与系统架构迁移手册

**[English](README_EN.md)** | **[简体中文](README_CN.md)**

> **文档定位**：本文档既是 **裂罅透镜 (Riven Lens)** 的最新功能总览，也是一份**面向项目迁移与 AI（Gemini）架构审核/讨论的完整技术蓝图**。文中全部模块路径、代码规模、依赖约束与测试数据均基于当前工作区实测核验（构建日期：`2026-12-26`；核心源码 `61` 文件；单元测试 `47` 文件 / `374` 用例）。

**裂罅透镜 (Riven Lens)** 是一款开源、免费、**纯视觉 OCR + 只读日志**驱动的 *Warframe* 桌面伴侣工具，覆盖紫卡扫描评估与配卡优化、开遗物（开核桃）自动比价、仓库/任意区域截图实时查价（Prime / 遗物 / Mod / 赋能）、免登录 Warframe.market 挂单管理与市场查价、低延迟私聊/组队弹窗、实时世界状态、仲裁排班、愿望单中枢、6 态遗物浏览器与全图鉴热更新系统。

---

## 一、不可违背的安全与架构红线

在任何二次开发、重构或跨平台迁移中，必须严格遵守以下 7 条底线：

1. **纯只读 / 零入侵 / 反作弊安全**：
   - 仅使用操作系统原生截屏 API（`mss`）做本地 OCR，以及只读共享模式（`FILE_SHARE_READ | FILE_SHARE_WRITE`）尾追本地 `%LOCALAPPDATA%\Warframe\EE.log`。
   - **零进程内存读取、零 DLL 注入、零游戏文件修改、零模拟键鼠输入**（所有喊话/私聊回复/调价均为纯剪贴板复制）。
   - **零底层键盘钩子**：Windows 端已彻底移除 `WH_KEYBOARD_LL`（`requirements.txt` 严禁引入 `keyboard` / `pynput`），统一改用原生 Win32 `RegisterHotKey` + 按需 `GetAsyncKeyState`。
2. **零账号登录 / 零 Token**：所有 Warframe.market 数据均走公开只读接口，仅通过公开游戏 ID（IGN）查询挂单，绝不要求输入账号、密码或 Cookie/JWT。
3. **全局统一串行限流**：所有 WM 请求共享进程级单实例 `WM_GLOBAL_RATE_LIMITER`（`src/wm_rate_limit.py`，间隔 `≥ 400ms`、`≤ 2.5 req/s`，自动处理 HTTP `429` 退避冷却）。
4. **零磁盘图片缓存**：全局采用 42 枚内置轻量静态单色/Wiki Text Icons（`data/icons/*.png`）与 62 枚世界状态/13 派系图标（`assets/icons/worldstate/`）+ 纯内存三态 Tint 与 LRU 点击预览高清大图（`ItemImagePreviewPopup`），不向磁盘写入远程图片缓存。
5. **冷启动零重型预加载与极速防连点**：主面板冷启动时 `cv2`、`numpy`、`onnxruntime`、`rapidocr_onnxruntime` 均保持 **0 预加载**；8 个一级 Tab 与资料图鉴 4 个子视图均按需懒加载；Windows 打包版支持 PyInstaller 原生 `Splash` 启动反馈与入口前置纯标准库单实例拦截（二次双击毫秒级关闭启动屏并唤醒已有主窗口）。
6. **原子持久化与安全生命周期**：所有配置与缓存通过 `src/io_utils.py` 的 `atomic_write_json`（临时文件 + `os.replace`）落盘；动态销毁 Qt 控件前严格执行 `w.hide()` + `deleteLater()` 防白框；后台线程统一接入 `shutdown()` 优雅退出链。
7. **价格与图标展示规范**：白金价格数字不带尾部 `p`；杜卡德与白金统一遵循「数字在前、图标在后」。

---

## 二、全量功能全景

### A. 游戏内悬浮窗与视觉 OCR 系统

| 模块 | 触发方式 | 核心能力明细 |
| --- | --- | --- |
| **紫卡扫描与评估** | `F9` | 待机 `0%` CPU；自动识别单张紫卡、赤毒洗卡双卡对比、聊天链接紫卡；自动识别 `0–8` 级段位并按 `(rank+1)/9` 动态缩放理论词条区间与评级；优先展示 WM 实时 Top-10 热门词条（无数据时回退内置梯队）；支持主控面板「上架复制」助手弹窗与 `Ctrl+Alt+S` 导出展示长图 PNG。 |
| **交互式本地配卡优化器 + 社区固定配卡库（121 套）** | 紫卡浮窗 / 资料图鉴按钮 | **武器本地配装器**：支持 `开荒过渡` 与 `正常钢路` 两档切换、53 家族灵化进化、空战武器、单基伤互斥、缺卡下位替代与 **WFSim (`wfsim.app`)** 分享导出。<br>**战甲/同伴社区固定配卡弹窗**（`player_builds_dialog.py`）：内置 **121 套** 社区流派（96 战甲 + 5 同伴 + 13 武器 + 4 通用参考 + 2 机甲 + 1 指挥官），100% 官方中英对齐；支持三栏布局（生命/能量/护盾/护甲 + 四维、Mod 极性/消耗、紧凑赋能图标）、源力石图标与 Tauforged 解析、左键复制 Mod、右键查看满级属性 & Top-3 获取途径，并支持 **`🔄 更新数据` / `↻ 刷新` 零重启云端热更新**。 |
| **开遗物（开核桃）浮窗** | `F9` 手动 / 双引擎自动触发 | **双引擎融合触发**：`EE.log` 进图/回飞船状态机（静默预热 OCR，飞船/星图自动休眠）+ 任务中 `0.8s` 轻量视觉探测（三层漏斗预检 + 屏幕左上角「虚空裂缝/报酬」正向标题验真，杜绝背包/星图误弹）+ `F9PagePresenceWatcher` 高相关性防误关。<br>**严格 4 槽布局**：展示白金均价、杜卡德、入库宝箱图标、金/银首选高亮、愿望单缺件高亮；按真实收垃圾汇率将建议换杜卡的部件杜卡德数字高亮为琥珀金 `#F59E0B`。 |
| **截图划屏实时查价** | `Alt+X` | 框选仓库、遗物台、Mod 库、赋能库或交易界面任意网格，一次性识别 **Prime 部件 / 虚空遗物（含光辉/无暇/优良/完整与安魂） / Mod / 赋能**（最多 36 项/帧，含 CJK 正则与网格行对齐修正）。<br>直连 WM 实时拉取 **在线前 5 均价 (`WM前5均价`)** 并渐进式刷新；单次请求同时算出 Mod/赋能的 **0 级 (`0级`) 与满级 (`满`)** 双价；已在解析底层修正 WM v2 `perTrade` 成组挂单单价（如 6 颗一组自动折算单价）；自动标注 **`垃圾`**（8 件永不入库常规 Prime 武器）与 **`换杜卡`**（`15d ≤ 3` / 未入库 `45d ≤ 5` / `100d ≤ 10` / `D/P ≥ 10`）；顶部横幅动态显示用户修改后的「隐藏悬浮窗」热键。 |
| **私聊与组队低延迟提醒** | `EE.log` 实时尾追（`100ms`） | 仅弹出软件自带右下角非抢焦点深色堆叠浮窗（已移除重复的 Windows 原生托盘通知），配合纯内存 WAV 合成的轻脆「哔-哔」双音提示，并可在设置页「提示音与音量」子折叠面板中独立开关、调节 `0–100%` 音量或替换自定义 `.wav`。<br>私聊弹窗内置一键复制 `/w <玩家>`、`/invite <玩家>` 及 **3 枚英文快捷交易回复**（`⏳ 副本稍等`、`⛩ 已邀道场`、`🙏 谢谢交易`）；组队/道场访客自动去重提醒。 |

---

### B. 主控面板 8 大一级标签页（统一单色居中图标 + 支持拖拽排序 + 三档窄屏自适应）

顶栏提供状态点、版本标题、工作模式快速切换、悬浮窗预览 (`👁 预览`) 与 **`?` v3.0 折叠手风琴用户手册弹窗**；支持 **`Ctrl+F`** 聚焦当前页搜索框与 **`Esc`** 逐级清空/收起；8 个一级标签采用三档窄屏自适应（`≥ 760px` 完整标题、`440–759px` 清晰 2 字中文简称、`< 440px` 居中单色图标 + Tooltip），彻底消除 `< >` 滚动箭头。

1. **⚙ 设置与控制 (`src/control_panel.py`)**
   - 常用工具箱、核心开关（开核桃自动触发、自动待机、私聊/仲裁/高价值世界状态提醒）、自定义热键、**游戏 ID (IGN) 统一编辑与保存**；
   - **个人配置独立持久化**：所有个人配置自动平滑迁往 `%APPDATA%\RivenLens\`（升级/重装零丢失）；
   - **手机通知推送（通用 Webhook，`src/webhook_notifier.py`）**：免登录支持 Bark / ntfy（自动补全 `https://`）/ Server酱 / PushPlus / Discord / 飞书 / 钉钉 / 企业微信，后台异步发送并自动打码脱敏；
   - 高级区内置可折叠 **「提示音与音量」子面板**：支持稀有属性提示音与私聊提示音独立开关、试听、自定义 `.wav` 替换/还原与 `0–100%` 音量滑块；
   - **7 套内置主题（含高对比浅色「复古纸刊」与全套浅色/深色图标自适应）+ 4 自定义色槽**、全局字号缩放（`10px–24px`，防滚轮误触）、15 种界面/OCR 语言、管理员重启与一键恢复默认。
2. **🌌 实时世界状态 (`src/worldstate_tab.py` & `src/worldstate_client.py`)**
   - **多源自动故障转移与大陆高速镜像**：在 DE 官方直连 `api.warframe.com/cdn/worldState.php` 与 WarframeStatus 镜像（`4s` 快速回退）间自动切换，内置 15 分钟冷却熔断器与官方源完整简体中文汉化；全量热更新与版本检测统一优先走 `fastly.jsdelivr.net` → `cdn.jsdelivr.net` → `raw.githubusercontent.com`（版本更新额外支持 GitHub Releases API 兜底）。
   - **6 个可拖拽胶囊子视图（统一单色图标 + 13 派系深色提亮徽章）**：
     - `总览·时间循环`：地球、希图斯（夜晚高亮）、福尔图娜（冰青/暖橙冷暖图标统一圆环）、魔胎之境（Fass/Vome 动态圆环）、扎里曼、双衍王境实时进度条与 1 秒本地倒计时；
     - `虚空裂缝`：支持普通 / 钢铁 / 虚空风暴 / Tau 筛选（低饱和克制色系防撞色）、纪元下拉、关键词、星球与任务类型多选（窄宽 `< 640px` 自动切 3 列且筛选条拆双行防裁切）、右键 `★ 收藏置顶` / `🚫 拉黑折叠`；
     - `日常/周常`：每日突击、每周执刑官猎杀、深层与时空科研（全汉化词条与风险变量）、双衍王境回廊（普通金银铜 / 钢铁彩虹金银铜灰相对边框）、1999 日历（6 色/神话执刑官源力石图标与汉化、未开裂罅 Mod、官方「荧尘储藏箱」翻译）与一键 `✓ 已完成` 打卡；
     - `入侵·警报·活动`：双派系 2 行卡片高亮催化剂/反应堆/Forma/亡魂破坏者部件，支持分组上下排序；
     - `电波·赏金`：午夜电波任务 + 各开放世界与 Tau 熔城集团赏金（支持分组排序）；
     - `奸商·兑换·新闻`：虚空商人 Baro 分类清单与社区推荐标签（必买/推荐/跳过）及已拥有隐藏、周常限购清单（钢铁守望、阿克里蒂斯、阳塔、鸟三、梅丽卡、Teshin、Flare、Nightcap、学徒佐巴、霍姆巴斯克、**娜塔喀萨周常商店**实时抓取 Warframe Wiki 当周轮换并校验周一 UTC 00:00 新鲜度，无有效数据时自动隐藏）、终幕/信条武器实时加成高亮（`60%` 彩虹动态边框 / `55%+` 金色边框）、Darvo 特惠与官方新闻。
3. **⚖ 仲裁 (`src/arbitration_tab.py` & `src/arbitration_client.py`)**
   - 拉取 `browse.wf/arbys.txt` 实时及未来排班，内置 88 节点 `S / A / B / C / D` 刷取效率分级、HTTP 服务器时间校准、右键收藏喜爱节点与开局前去重桌面提醒。
4. **📦 我的挂单 (`src/my_orders_tab.py`)**
   - 游戏 ID 锁定为只读展示（点击 `设置` 按钮直达设置页修改，避免误改）；展示公开在售 / 求购 / 紫卡拍卖 / 玄骸姐妹终幕拍卖；
   - 对比 **7 天成交均价**（严格区分 `mod_rank`）与 **48 小时成交量**，提供高/低价偏差筛选徽章、全列排序、一键复制 `-1` / `+1` 调价整数；点击「刷新挂单」自动清空残留搜索词；`< 780px` 自动切换纯图标紧凑工具栏。
5. **🔍 市场查价 (`src/market_price_tab.py`)**
   - 覆盖 3,990+ 词条（含 183 枚赋能）双语模糊联想、最近 10 条历史、48h 均价/成交量、`全部 / 0级 / 满级` 等级筛选、Prime 套装↔部件一键切换；
   - 顶部「★ 我的盯盘」面板采用可上下拖拽的垂直 **`QSplitter`**（记忆占比，展开/拖拽始终保持紧凑透明行高与按钮对齐，与愿望单实时双向同步，支持到价高亮与去重提醒）；卖家列表带语言徽章与智能双语 `/w` 密语防游戏内 `***` 乱码。
6. **📖 资料图鉴 (`src/resource_wiki_tab.py`、`src/mod_wiki_view.py`、`src/gear_wiki_view.py`)**
   - **6 大子视图按需懒加载**（锁定高度 3×2 分类栏，三档窄屏自适应不裁切）：**材料 (88)**、**Mod 获取 (1,433)**（收起行右侧仅显示真实掉落来源徽章、展开区顶部展示「属性 + 极性 icon + 适用装备中文标签」）、**战甲 (68)**（直通社区固定配卡弹窗）、**武器 (478)**、**同伴 (33)**（直通同伴固定配卡弹窗）、**赋能 (180)**；全列表卡片支持窄宽防撑破（右侧 `♡` 愿望单按钮始终完整可见）、右键复制中/英文名与市场查价；
   - **全图鉴跨分类 Omnibox 联想**：在任意子视图搜索框输入关键词并按 Enter，自动跨 6 个分类跳转并精准过滤出目标条目；
   - 顶栏一键 **`🔄 更新数据`** 驱动底层热拔插（含社区固定配卡云端热更新），零重启热重载内存数据。
7. **💝 我想要 (`src/wishlist_tab.py` & `src/wishlist_store.py`)**
   - 统一 Omnibox 搜索添加 5 类目标（Prime 套装/部件、市场盯盘、轮换道具、遗物、材料）；顶部「当前可执行」聚合 Baro 到货、当周回廊命中与市场到价项；与开核桃浮窗缺件高亮、市场盯盘、虚空商人已拥有状态实时联动；`< 680px` 自动切换纯图标工具栏。
8. **💎 遗物 (`src/relic_tab.py` & `src/relic_data.py`)**
   - **6 态实时引擎**：结合 `browse.wf` 官方导出表与 DE `worldState.php` 自动判定 `常规在池 / Prime 重生 / 虚空商人 / 九重天常驻 / Tau 永久 / 已入库`，无需人工维护入库表；
   - **EV 期望排序与精炼建议**：支持 5 种排序（默认 / 光辉期望 EV↓ / 完整期望 EV↓ / 精炼增值↓ / 杜卡德期望↓），卡片折叠态直接标注 `✨ 建议光辉`（每 100 虚空光体增值 `≥ +10`）或 `完整即可`（`< 4`）；
   - **`🪙 杜卡德榜` (Ducanator)**：本地零 API 计算 Top 40 最划算换杜卡德 Prime 部件（结合真实收垃圾汇率与 `常驻垃圾` 标记），支持一键跳转市场查价；
   - 展开明细显示杜卡德静态图标（数字在前、图标在后）、7 天交易均价、安魂 Eterna 机制、节点刷取耗时参考与一键双语 Radshare 喊话；`< 680px` 自动切换纯图标工具栏。

---

## 三、系统分层架构与核心模块清单（迁移与审核参考）

```mermaid
flowchart TD
    Main["main.py (入口 / 热键路由 / 生命周期协调)"]
    Main --> Core["1. 核心底座层"]
    Main --> Data["2. 数据与网络引擎层"]
    Main --> Vision["3. 视觉截屏与 OCR 层"]
    Main --> Panel["4. 主控面板 UI 层 (8 大一级 Tab)"]
    Main --> Overlays["5. 悬浮窗与独立弹窗层"]

    Core --> IO["io_utils / settings_manager / i18n / icon_manager / audio_cue"]
    Core --> Sys["hotkey_manager / focus_watcher / ee_log_watcher / tray_manager"]
    Data --> Pub["public_export_client / data_updater / build_updater (热更新总控)"]
    Data --> Repo["relic_data / relic_prices / mod_drop_data / gear_drop_data / wishlist_store / build_sp_engine"]
    Data --> Net["wm_client / wm_rate_limit / trade_helper / worldstate_client / arbitration_client"]
    Vision --> OCR["capture / ocr_engine / ocr_worker / riven_parser / evaluator / snip_price_matcher"]
    Panel --> Tabs["control_panel -> worldstate / arbitration / my_orders / market_price / resource_wiki / wishlist / relic"]
    Overlays --> Win["overlay_ui / companion_overlays / region_calibrator / build_optimizer_dialog / user_manual_dialog"]
```

### 全量核心源码清单（`55` 个 Python 文件，合计 `82,249` 行）

| 架构层 | 模块文件 | 行数 | 核心职责 |
| --- | --- | ---: | --- |
| **入口** | `main.py` | 2,000+ | 应用启动、单实例锁、热键回调路由、OCR/日志信号桥接、优雅退出 |
| **核心底座** | `src/io_utils.py` | 151 | 统一 HTTP GET（重试/UA）与 `atomic_write_json` 原子写盘 |
| | `src/settings_manager.py` | 759 | `UserSettings` 配置模型、原子读写、主题/字号/热键/Tab 顺序持久化 |
| | `src/i18n.py` | 273 | 15 种语言本地化加载与动态切换（`locales/zh_CN.json`、`en_US.json`、`multilang.json`） |
| | `src/icon_manager.py` | 1,548 | 29 枚本地 Wiki Text Icons 分类映射、中英归一化与纯内存 LRU 点击大图预览 |
| | `src/hotkey_manager.py` | 1,042 | 跨平台热键引擎（Win32 `RegisterHotKey` + 按需 `GetAsyncKeyState`，零钩子） |
| | `src/ee_log_watcher.py` | 1,329 | `EE.log` 只读共享尾追：进图/回飞船状态机、开核桃触发/关闭、私聊与组队事件、截断自愈 |
| | `src/focus_watcher.py` | 337 | 前台窗口焦点监测（自动待机与全屏焦点防抖） |
| | `src/audio_cue.py` | 313 | 纯标准库内存合成 WAV 提示音（「哔-哔」双音等，零外部音频文件） |
| | `src/tray_manager.py` | 271 | 系统托盘图标与右键菜单 |
| | `src/version_info.py` | 100 | 版本号、构建日期、开源协议与打包路径常量 |
| | `src/macos_support.py` / `src/wayland_support.py` | 449 / 651 | macOS CrossOver 与 Linux Wayland 平台兼容适配层 |
| **数据与网络** | `src/public_export_client.py` | 322 | 共享 `browse.wf` 官方导出客户端（会话级内存缓存 + 线程锁 + `dict.en`/`dict.zh` 同 Key 映射） |
| | `src/data_updater.py` | 1,519 | `HotDataManager` 热更新总控、`resolve_data_file()` 运行态优先路径解析与 `data_hot_reloaded` 信号 |
| | `src/wm_rate_limit.py` | 113 | 全局进程级 WM 串行限流器（`≤ 2.5 req/s` + 429 冷却） |
| | `src/wm_client.py` | 1,167 | Warframe.market 紫卡拍卖查询与 24h 缓存 |
| | `src/trade_helper.py` | 2,783 | WM 公开挂单/市场订单/48h&7d 统计解析（含 `perTrade` 单价归一化）、双语 `/w` 密语生成 |
| | `src/relic_data.py` | 2,166 | 6 态遗物引擎、九重天节点识别、安魂 Eterna 规则、掉落节点中文化 |
| | `src/relic_prices.py` | 1,460 | Prime 价格库、8 件常驻垃圾武器集合、`should_convert_to_ducats()` 与遗物奖励匹配 |
| | `src/mod_drop_data.py` | 2,392 | Mod 掉落数据引擎（过滤专精节点、敌人名英译中+拆词兜底、任务轮次去重） |
| | `src/gear_drop_data.py` | 2,325 | 普通战甲/武器按部件拆解掉落引擎（WFCD `components[].drops` + `browse.wf` 反向索引） |
| | `src/wishlist_store.py` | 2,028 | 愿望单 5 类持久化中枢（含旧版 `market_watchlist.json` 自动平滑迁移） |
| | `src/worldstate_client.py` | 4,718 | 多源世界状态客户端（15 分钟故障转移熔断、DE 官方直连解析与全量汉化） |
| | `src/weekly_vendors.py` | 1,605 | 周常限购清单（含娜塔喀萨）与每周一 UTC 00:00 自动重置 |
| | `src/arbitration_client.py` | 600 | `browse.wf/arbys.txt` 解析、88 节点效率评级与服务器时间校准 |
| **视觉与 OCR** | `src/capture.py` | 843 | 跨平台屏幕/窗口 ROI 截取（延迟导入 `cv2`/`numpy`） |
| | `src/ocr_engine.py` | 573 | RapidOCR (ONNX Runtime CPU) 延迟初始化引擎与图像预处理 |
| | `src/ocr_worker.py` | 2,027 | 紫卡扫描线程、开核桃多帧自适应重试、`RelicVisualWatcher` 轻量视觉触发、`F9PagePresenceWatcher`、`SnipPriceWorker` |
| | `src/snip_price_matcher.py` | 856 | 截图查价统一目录匹配引擎（Prime / 遗物 / Mod / 赋能）与 WM 实时前 5 均价调度 |
| | `src/riven_parser.py` | 1,551 | 紫卡 OCR 文本解析（武器名纠错、词条数值、0–8 级段位识别、极性、洗数） |
| | `src/evaluator.py` | 2,767 | 紫卡理论区间缩放、评分等级、洗卡双卡实战 DPS 对比引擎 |
| | `src/build_optimizer.py` / `src/wfsim_bridge.py` | 2,374 / 510 | 抗稀释配卡优化算法、元素加成 DPS 计算与 WFSim v2 分享码编码 |
| | `src/card_exporter.py` / `src/roi_manager.py` / `src/dummy_proof.py` | 487 / 437 / 317 | 紫卡展示 PNG 导出、分辨率自适应 ROI 管理、防误触工具 |
| **主控面板 UI** | `src/control_panel.py` | 3,704 | 主控面板容器、8 个可拖拽一级 Tab（懒加载 + `< 760px` 纯图标模式）、设置页与全局主题/字号广播 |
| | `src/worldstate_tab.py` | 6,737 | 实时世界状态 6 子视图 UI（窄宽自适应、收藏/拉黑、打卡与分组排序） |
| | `src/my_orders_tab.py` | 3,110 | 我的挂单 UI（只读 IGN、偏差徽章、列排序、一键调价、窄宽纯图标模式） |
| | `src/wishlist_tab.py` | 2,168 | 愿望单中枢 UI（内嵌 Omnibox、可执行聚合栏、Prime 部件勾选、窄宽纯图标模式） |
| | `src/market_price_tab.py` | 2,029 | 市场查价 UI（`QSplitter` 可拖拽盯盘、48h 统计、等级筛选、双语 `/w`） |
| | `src/resource_wiki_tab.py` | 1,689 | 资料图鉴容器（材料 74 + 跨分类全局 Omnibox + 3 子视图懒加载 + 热更新按钮） |
| | `src/relic_tab.py` | 1,496 | 遗物 6 态浏览 UI（5 项 EV 排序、建议光辉徽章、杜卡德榜、窄宽纯图标模式） |
| | `src/arbitration_tab.py` | 1,356 | 仲裁排班与效率分级 UI |
| | `src/mod_wiki_view.py` / `src/gear_wiki_view.py` | 931 / 836 | Mod 获取、普通战甲与普通武器子视图卡片与筛选 UI |
| **悬浮窗与弹窗** | `src/companion_overlays.py` | 3,722 | 开核桃 4 槽浮窗、截图查价浮窗、私聊/组队堆叠弹窗、WM 比价浮窗 |
| | `src/overlay_ui.py` | 2,636 | 紫卡主悬浮窗与待机胶囊（支持自由拖拽、16px 磁吸对齐与实时预览） |
| | `src/build_optimizer_dialog.py` | 1,883 | 交互式配卡优化器窗口 |
| | `src/favorite_stats_dialog.py` | 1,023 | 喜爱武器词条参考弹窗 |
| | `src/region_calibrator.py` | 917 | ROI 框选校准器与 `Alt+X` 截图划屏遮罩 |
| | `src/user_manual_dialog.py` / `src/riven_listing_dialog.py` | 674 / 618 | 顶栏 `?` 用户手册弹窗、WM 紫卡上架辅助复制弹窗 |

---

## 四、数据源、静态词库与运行态缓存边界

### 1. 外部只读数据源（全部零鉴权）
- **Warframe.market v2 API (`api.warframe.market`)**：公开挂单、在线前 5 均价、48h/7d 成交均价与成交量、紫卡/玄骸拍卖。
- **DE 官方世界状态 (`api.warframe.com/cdn/worldState.php`)** & **WarframeStatus (`api.warframestat.us`)**：主备自动故障转移（15 分钟冷却熔断）。
- **browse.wf (`browse.wf/warframe-public-export-plus/` & `oracle.browse.wf` & `arbys.txt`)**：官方导出 JSON（遗物/Mod/战甲武器/任务轮次/集团/敌人、`dict.en.json` + `dict.zh.json`）、仲裁排班、科研/周常轮换。
- **WFCD (`WFCD/warframe-items` & `warframe-drop-data`)**：装备子部件 `components[].drops` 与任务掉落补充。
- **Warframe Wiki (`wiki.warframe.com`)**：纯内存按需拉取点击预览高清图与 Wiki 外链。

### 2. 仓库静态数据 vs 运行态个人/缓存数据
- **仓库内置静态数据（随包发布，Git 追踪）**：`data/` 下 13 个基础词库 JSON（`weapons.json`、`weapons_riven.json`、`riven_attributes.json`、`recommended_tiers.json`、`custom_riven_stats.json`、`optimizer_catalog.json`、`prime_prices.json`、`wm_items_dict.json`、`resources_wiki.json`、`sol_nodes.json`、`archimedea_dict.json`、`baro_catalog.json`、`bounty_challenges.json`、`relic_overrides.json`）及 `data/icons/` 下 29 枚静态图标。
- **运行态缓存与个人配置（严格 `.gitignore` 且打包排除，严禁提交/泄漏）**：`data/user_settings.json`、`data/wishlist.json`、`data/roi_profiles.json`、`data/weekly_vendor_claims.json`、`data/data_versions.json`、`data/*_cache.json`、`data/worldstate_*.json`、`data/arbitration_*.json`。

---

## 五、环境搭建、测试与多平台打包指南

### 1. 源码运行（开发环境）
- **Python 版本**：`Python 3.10+`（当前 Windows 构建基准为 `Python 3.12.10`）。
- **核心依赖（`requirements.txt`）**：`PyQt6>=6.6.0`、`mss>=9.0.1`、`numpy>=1.24.0`、`Pillow>=10.0.0`、`opencv-python-headless>=4.10,<4.11`、`onnxruntime>=1.19,<1.21`、`rapidocr-onnxruntime>=1.3.24`。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

### 2. 全量单元测试与静态校验
```powershell
# 运行全部 374 项单元测试（47 个测试文件）
.\.venv_build\Scripts\python.exe -m unittest discover -s tests
```

### 3. Windows 纯净瘦身打包（`.venv_build`）
为将打包体积压缩至最小，推荐使用独立构建环境 `.venv_build`（锁定 `opencv-python-headless==4.10.0.84` + `onnxruntime==1.20.1` + `PyInstaller`，并由 `RivenOverlay.spec` 裁剪 `qtiff.dll`、`Qt6Svg.dll` 及重复的 `PyQt6/Qt6/bin/MSVCP140.dll`，**保留 `qwebp.dll`** 以支持远程 `.webp` 高清图预览）：

```powershell
# 1. 本地验证打包（自动结束运行中进程，保留 dist\裂罅透镜\data\ 个人配置与缓存）
.\.venv_build\Scripts\python.exe build_local_dist.py

# 2. 生成不含个人数据的干净公开 Release（安装包 .exe + 便携版 .zip 输出至 release\）
powershell -NoProfile -ExecutionPolicy Bypass -File installer\build_windows_release.ps1
```

### 4. macOS 与 Linux (Wayland)
- **macOS (Apple Silicon & Intel — CrossOver)**：参见 [macos/README_MACOS.md](macos/README_MACOS.md)，执行 `bash macos/build_macos.sh`。
- **Linux (Wayland — KDE / GNOME / Hyprland / Sway)**：参见 [linux/](linux/)，执行 `bash linux/build_linux.sh`。

---

## 六、默认热键一览（均可在设置中自定义）

| 热键 | 功能 |
| --- | --- |
| `F8` | 切换工作模式（紫卡扫描 → 开核桃比价 → 暂停待机） |
| `F9` | 紫卡模式：唤醒扫描 / 查 WM；开核桃模式：手动触发比价（无视自动冷却） |
| `Alt+X` | 仓库/任意区域截图实时查价（Prime / 遗物 / Mod / 赋能，WM 在线前 5 均价） |
| `ESC` | 收起浮窗至待机胶囊 & 关闭截图查价浮窗（横幅动态显示实际绑定热键） |
| `Ctrl+Alt+D` | 显示 / 隐藏主控面板 |
| `Ctrl+Alt+S` | 导出当前紫卡展示长图 PNG 并复制到剪贴板 |
| `Ctrl+Alt+L` | 锁定 / 解锁防误触热键 |

---

## 七、已知上游限制与架构演进议题（供 Gemini 审核讨论）

为方便项目迁移或进一步架构演进，以下列出当前实测确认的外部限制与技术债候选议题：

1. **上游数据暂未开放项**：
   - 经实测 `api.warframe.com/cdn/worldState.php` 中 `TauFornaxSyndicate` 仅返回 `Seed` 与空 `Nodes: []`（无 `Jobs` 字段），且 `oracle.browse.wf/bounty-cycle` 尚未解码 Tau 熔城实时赏金，目前客户端保留安全空态降级，待上游开放后可无缝接入（娜塔喀萨周常商店已接入 Warframe Wiki 实时轮换解析）。
2. **大型单文件 UI 拆分建议**：
   - `src/worldstate_tab.py`（6,737 行）、`src/worldstate_client.py`（4,718 行）、`src/companion_overlays.py`（3,722 行）、`src/control_panel.py`（3,704 行）体量较大，后续迁移或迭代时可按子视图/独立浮窗拆分为子包（如 `src/worldstate/`、`src/overlays/`）以降低单文件维护成本。
3. **安装包进一步瘦身空间**：
   - 目前通过 `.venv_build` 与 `RivenOverlay.spec` 二进制裁剪已完成第一阶段瘦身；后续可评估将 `wm_items_dict.json`、`prime_prices.json` 等可热更新大词库从安装包移出、改为首次联网按需拉取（同时保留极简离线兜底）。
4. **多平台功能同步**：
   - Windows 端已落地最新全部功能（截图全品类查价、杜卡德榜、EV 排序、超窄纯图标适配、跨分类全图鉴 Omnibox、无钩子热键）；macOS 与 Linux 分支构建脚本已就绪，迁移后可按需同步验证 Wayland 截图权限与 CrossOver 焦点检测。

---

## 八、开源协议与免责声明

- **开源协议**：本项目基于 **[GNU General Public License v3.0 (GPL-3.0)](LICENSE)** 发布（与 `PyQt6` 协议对齐），按“现状 (AS-IS)”提供，不附带任何明示或暗示担保。
- **商标声明**：*Warframe* 及相关游戏名称、图标与数据归 **Digital Extremes Ltd.** 所有。本项目为非官方免费开源社区工具，与 Digital Extremes Ltd. 或 WFSim (`wfsim.app`) 无任何官方关联。
