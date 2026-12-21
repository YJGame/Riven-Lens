# 裂罅透镜 (Riven Lens) — 完整功能说明与系统架构迁移手册

**[English](README_EN.md)** | **简体中文**

**裂罅透镜 (Riven Lens)** 是一款开源、免费、**纯视觉 OCR + 只读日志**驱动的 *Warframe* 桌面伴侣工具，覆盖紫卡扫描评估与配卡优化、开遗物（开核桃）自动比价、仓库/任意区域截图实时查价（Prime / 遗物 / Mod / 赋能）、免登录 Warframe.market 挂单管理与市场查价、低延迟私聊/组队弹窗、实时世界状态、仲裁排班、愿望单中枢、6 态遗物浏览器与全图鉴热更新系统。

---

## 一、不可违背的安全与架构红线

1. **纯只读 / 零入侵 / 反作弊安全**：
   - 仅使用操作系统原生截屏 API（`mss`）做本地 OCR，以及只读共享模式（`FILE_SHARE_READ | FILE_SHARE_WRITE`）尾追本地 `%LOCALAPPDATA%\Warframe\EE.log`。
   - **零进程内存读取、零 DLL 注入、零游戏文件修改、零模拟键鼠输入**（所有喊话/私聊回复/调价均为纯剪贴板复制）。
   - **零底层键盘钩子**：Windows 端已彻底移除 `WH_KEYBOARD_LL`（`requirements.txt` 不含 `keyboard` / `pynput`），统一改用原生 Win32 `RegisterHotKey` + 按需 `GetAsyncKeyState`。
2. **零账号登录 / 零 Token**：所有 Warframe.market 数据均走公开只读接口，仅通过公开游戏 ID（IGN）查询挂单，绝不要求输入账号、密码或 Cookie/JWT。
3. **全局统一串行限流**：所有 WM 请求共享进程级单实例 `WM_GLOBAL_RATE_LIMITER`（`src/wm_rate_limit.py`，间隔 `≥ 400ms`、`≤ 2.5 req/s`，自动处理 HTTP `429` 退避冷却）。
4. **零磁盘图片缓存**：全局采用 42 枚内置轻量静态单色/Wiki Text Icons（`data/icons/*.png`）与 62 枚世界状态/13 派系图标（`assets/icons/worldstate/`）+ 纯内存三态 Tint 与 LRU 点击预览高清大图（`ItemImagePreviewPopup`），不向磁盘写入远程图片缓存。
5. **冷启动零重型预加载与极速防连点**：主面板冷启动时 `cv2`、`numpy`、`onnxruntime`、`rapidocr_onnxruntime` 均保持 **0 预加载**；8 个一级 Tab 与资料图鉴 4 个子视图均按需懒加载；Windows 打包版支持 PyInstaller 原生 `Splash` 启动反馈与入口前置纯标准库单实例拦截（二次双击毫秒级关闭启动屏并唤醒已有主窗口）。
6. **原子持久化与安全生命周期**：所有配置与缓存通过 `src/io_utils.py` 的 `atomic_write_json`（临时文件 + `os.replace`）落盘；动态销毁 Qt 控件前严格执行 `w.hide()` + `deleteLater()` 防白框；后台线程统一接入 `shutdown()` 优雅退出链。
7. **价格与图标展示规范**：白金价格数字不带尾部 `p`；杜卡德与白金统一遵循「数字在前、图标在后」。

---

## 二、下载安装（Windows）

前往本仓库右侧的 **[Releases](../../releases/latest)** 页面下载（`v3.0.0` 滚动更新）：

- **推荐**：Windows 自解压安装包（`RivenLens_v3.0.0_Windows_Installer.exe`）
- **便携版**：Windows 绿色压缩包（`RivenLens_v3.0.0_Windows_Portable.zip`，解压后双击 `裂罅透镜.exe` 即用）

> **升级保留个人数据**：覆盖更新便携版时，仅需保留原目录中的 `data/` 文件夹（`user_settings.json`、`wishlist.json`、`roi_profiles.json`、`weekly_vendor_claims.json` 等个人配置）即可无缝继承全部设置与收藏。首次启动将自动弹出内置《用户手册》，之后随时可按 `Ctrl+Alt+D` 打开面板并点击顶栏 **`?`** 按钮查看。若 Warframe 以管理员权限运行，请使用 `启动悬浮窗_管理员.bat` 启动或在设置页一键重启为管理员。

---

## 三、全量功能全景

### A. 游戏内悬浮窗与视觉 OCR 系统

| 模块 | 触发方式 | 核心能力明细 |
| --- | --- | --- |
| **紫卡扫描与评估** | `F9` | 待机 `0%` CPU；自动识别单张紫卡、赤毒洗卡双卡对比、聊天链接紫卡；自动识别 `0–8` 级段位并按 `(rank+1)/9` 动态缩放理论词条区间与评级；优先展示 WM 实时 Top-10 热门词条（无数据时回退内置梯队）；支持「上架辅助复制」弹窗与 `Ctrl+Alt+S` 导出展示长图 PNG。 |
| **交互式本地配卡优化器（正常钢路基准）** | 紫卡浮窗按钮 | 支持 **`开荒过渡`（0–1 Forma）** 与 **`正常钢路`（1–3 Forma）** 两档切换、默认 **`不含紫卡（新手基准）`**、6 类武器画像、单基伤互斥、缺卡下位替代链、Top-N **WFSim (`wfsim.app`)** 复核与右上角 **`🔄 更新配装库`** 联网热更新（`builds_sp_cache.json` + 过期标黄提醒）。 |
| **开遗物（开核桃）浮窗** | `F9` 手动 / 双引擎自动触发 | **双引擎融合触发**：`EE.log` 进图/回飞船状态机（静默预热 OCR，飞船/星图自动休眠）+ 任务中 `0.8s` 轻量视觉探测（三层漏斗预检 + 屏幕左上角「虚空裂缝/报酬」正向标题验真，杜绝背包/星图误弹）+ `F9PagePresenceWatcher` 高相关性防误关。<br>**严格 4 槽布局**：展示白金均价、杜卡德、入库宝箱图标、金/银首选高亮、愿望单缺件高亮；按真实收垃圾汇率将建议换杜卡的部件杜卡德数字高亮为琥珀金 `#F59E0B`。 |
| **截图划屏实时查价** | `Alt+X` | 框选仓库、遗物台、Mod 库、赋能库或交易界面任意网格，一次性识别 **Prime 部件 / 虚空遗物（含光辉/无暇/优良/完整与安魂） / Mod / 赋能**（最多 36 项/帧）。<br>直连 WM 实时拉取 **在线前 5 均价 (`WM前5均价`)** 并渐进式刷新；单次请求同算 Mod/赋能的 **0 级 (`0级`) 与满级 (`满`)** 双价；底层修正 WM v2 `perTrade` 成组挂单单价；自动标注 **`垃圾`**（8 件永不入库常规 Prime 武器）与 **`换杜卡`**（`15d ≤ 3` / 未入库 `45d ≤ 5` / `100d ≤ 10` / `D/P ≥ 10`）；横幅动态显示用户修改后的隐藏热键。 |
| **私聊与组队低延迟提醒** | `EE.log` 实时尾追（`100ms`） | 仅弹出软件自带右下角非抢焦点深色堆叠浮窗（移除重复的 Windows 原生托盘通知），配合纯内存 WAV 合成的轻脆「哔-哔」双音提示，支持在设置页「提示音与音量」子折叠面板中独立开关、调节 `0–100%` 音量或替换自定义 `.wav`。<br>私聊弹窗内置一键复制 `/w <玩家>`、`/invite <玩家>` 及 **3 枚英文快捷交易回复**（`⏳ 副本稍等`、`⛩ 已邀道场`、`🙏 谢谢交易`）；组队/道场访客自动去重提醒。 |

### B. 主控面板 8 大一级标签页（可拖拽排序 + 懒加载 + `< 760px` 纯图标自适应）

顶栏提供状态点、版本标题、工作模式快速切换、`👁 预览` 与 **`?` 用户手册弹窗**；窗口宽度 `< 760px` 时 8 个一级标签自动收起文字切换为纯图标模式（完整名称保留在 Tooltip 中）。

1. **⚙ 设置与控制 (`src/control_panel.py`)**：工作模式、核心开关、热键自定义、**游戏 ID (IGN) 统一编辑与保存**、可折叠「提示音与音量」子面板（稀有属性与私聊提示音独立开关、自定义 `.wav` 与 `0–100%` 音量滑块）、6 套主题 + 4 自定义色槽、全局字号缩放（`10px–24px`）、15 种界面/OCR 语言与管理员重启。
2. **🌌 实时世界状态 (`src/worldstate_tab.py` & `src/worldstate_client.py`)**：大陆友好高速多镜像（`fastly.jsdelivr.net` → `cdn.jsdelivr.net` → `raw.githubusercontent.com`）与 DE 官方 `worldState.php` 4s 快速故障转移（15 分钟熔断 + 官方源完整汉化）；6 个可拖拽胶囊子视图（总览时间循环 / 虚空裂缝含收藏置顶、拉黑折叠与窄宽 3 列适配 / 日常周常含深层与时空科研、双衍王境相对边框、1999 日历 6 色源力石与官方「荧尘」汉化 / 入侵警报活动 / 电波赏金含 Tau 熔城 / 奸商与周常清单含娜塔喀萨 Wiki 实时轮换解析、终幕信条 55%/60% 边框高亮）。
3. **⚖ 仲裁 (`src/arbitration_tab.py` & `src/arbitration_client.py`)**：`browse.wf/arbys.txt` 实时排班、88 节点 S/A/B/C/D 效率分级、右键收藏喜爱节点与开局前去重提醒。
4. **📦 我的挂单 (`src/my_orders_tab.py`)**：只读游戏 ID（点击 `设置` 直达设置页修改）；公开在售/求购/紫卡/玄骸挂单；7 天成交均价 & 48h 成交量、偏差筛选徽章、全列排序、一键复制 `-1`/`+1` 调价、刷新自动清空残留搜索、`< 780px` 纯图标适配。
5. **🔍 市场查价 (`src/market_price_tab.py`)**：3,990+ 中英联想、最近 10 条历史、48h 均价与成交量、等级筛选、套装↔部件切换；可上下拖拽的垂直 **`QSplitter`** 盯盘面板（记忆占比、展开/拖拽紧凑透明排版，并与愿望单双向同步）；语言徽章与智能双语 `/w` 密语。
6. **📖 资料图鉴 (`src/resource_wiki_tab.py`、`src/mod_wiki_view.py`、`src/gear_wiki_view.py`)**：4 子视图懒加载（材料 88 含 12 种专属小图标+晶体图标、佩里塔/熔城 15 项「掉率待上游补全」降级条与全息密钥归入特殊/活动，Wiki 按钮统一收纳至展开区 / Mod 获取 / 普通战甲 / 普通武器），统一纯黑底大心形愿望单按钮与 `🔗` 超链接图标，**全图鉴跨分类 Omnibox 联想下拉 + 空结果一键跨分类跳转**，顶栏一键 **`🔄 更新数据`** 底层热拔插零重启重载（共享 `public_export_client.py` 与 `dict.en.json`+`dict.zh.json` 同 Key 对齐汉化）。
7. **💝 我想要 (`src/wishlist_tab.py` & `src/wishlist_store.py`)**：Omnibox 二合一添加 5 类目标，顶部「当前可执行」聚合栏，与开核桃浮窗缺件高亮、市场盯盘、虚空商人已拥有状态双向联动，`< 680px` 纯图标适配。
8. **💎 遗物 (`src/relic_tab.py` & `src/relic_data.py`)**：6 态实时引擎（常规在池 / Prime 重生 / 虚空商人 / 九重天常驻 / Tau 永久 / 已入库）、**5 项 EV 期望收益排序 + `✨ 建议光辉` / `完整即可` 徽章**、**`🪙 杜卡德榜` (Top 40 换杜卡排行 + `常驻垃圾` 标记 + 一键查价)**、杜卡德图标 + 7 天均价、安魂 Eterna 机制、Radshare 喊话、`< 680px` 纯图标适配。

---

## 四、默认热键一览（均可在设置中自定义）

| 热键 | 功能 |
| --- | --- |
| `F8` | 切换工作模式（紫卡扫描 → 开核桃比价 → 暂停待机） |
| `F9` | 紫卡模式：唤醒扫描 / 查 WM；开核桃模式：手动触发比价 |
| `Alt+X` | 仓库/任意区域截图实时查价（Prime / 遗物 / Mod / 赋能，WM 在线前 5 均价） |
| `ESC` | 收起浮窗至待机胶囊 & 关闭截图查价浮窗（横幅动态显示实际绑定热键） |
| `Ctrl+Alt+D` | 显示 / 隐藏主控面板 |
| `Ctrl+Alt+S` | 导出当前紫卡展示长图 PNG 并复制到剪贴板 |
| `Ctrl+Alt+L` | 锁定 / 解锁防误触热键 |

---

## 五、源码运行、测试与多平台打包

### Windows（源码运行 & 纯净瘦身打包）
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py

# 全量单元测试（316 项）
python -m unittest discover -s tests

# 本地打包（保留 dist\裂罅透镜\data\ 个人配置）
.\.venv_build\Scripts\python.exe build_local_dist.py

# 干净公开 Release（安装包 .exe + 便携版 .zip）
powershell -NoProfile -ExecutionPolicy Bypass -File installer\build_windows_release.ps1
```

### macOS & Linux (Wayland)
- **macOS (Apple Silicon & Intel — CrossOver)**：参见 [macos/README_MACOS.md](macos/README_MACOS.md)，执行 `bash macos/build_macos.sh`。
- **Linux (Wayland)**：参见 [linux/](linux/)，执行 `bash linux/build_linux.sh`。

---

## 六、开源协议与免责声明

- **开源协议**：基于 **[GNU General Public License v3.0 (GPL-3.0)](LICENSE)** 发布，按“现状 (AS-IS)”提供。
- **商标声明**：*Warframe* 及相关游戏名称、图标与数据归 **Digital Extremes Ltd.** 所有。本项目为非官方免费开源社区工具，与 Digital Extremes Ltd. 或 WFSim (`wfsim.app`) 无任何官方关联。
