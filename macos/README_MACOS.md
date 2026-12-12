# 裂罅透镜 (Riven Lens) — macOS 适配版使用与编译指南

支持 **Apple Silicon (M1 / M2 / M3 / M4, `arm64`)** 与 **Intel (`x86_64`)**，最低要求 **macOS 12 Monterey** 及以上。  
所有核心功能与 Windows 版一致：单卡自动识别、洗卡双卡对比、聊天紫卡 F9 抓取、虚空遗物开核桃查价 + 入库标识、Warframe.market 实时行情与我的订单、材料图鉴（中英双语）、实时世界状态（含奸商分组与钢铁之路入侵）、6 套主题 + 4 项自定义配色、15 种语言自动切换、内置《用户手册》及高清紫卡 PNG 导出。

> **直接安装**：Apple Silicon (M1–M4) 用户可直接从 GitHub Releases 下载 `RivenLens_v3.0.0_macOS_arm64.dmg`，双击拖入 `/Applications` 即可使用（若提示未签名隔离，见下方第三节第 1 条 `xattr -cr`）。

---

## 一、一键编译 `.app` 与 `.dmg` 安装镜像（在 Mac 上运行）

> **前置要求**：Python 3.10 ~ 3.12（推荐通过 Homebrew 安装：`brew install python@3.12`）。

```bash
# 1. 解压源码包并进入目录
tar -xzf RivenLens_macOS_Source.tar.gz
cd RivenLens_macOS_Source

# 2. 一键创建虚拟环境、跑通全部单元测试、生成图标并编译 RivenLens.app 与 .dmg
bash macos/build_macos.sh
```

编译完成后将生成：
- **应用程序**：`dist_macos/RivenLens.app`（可直接拖进 `/Applications` 应用程序文件夹）
- **DMG 分发安装包**：`dist_macos/RivenLens_macOS_arm64.dmg`（或 `x86_64.dmg`，双击即可拖拽安装）

若不想打包，也可以在安装依赖后直接源码运行：
```bash
bash macos/run_macos.sh --source
```

---

## 二、首次运行必做：授予 macOS 隐私权限

由于 macOS 系统安全机制（TCC），请授予 **RivenLens** 以下隐私权限（如果从终端源码运行，则勾选 **Terminal / iTerm2**）。

> **快捷入口**：打开裂罅透镜控制面板 → **设置 → 常用开关 → macOS 系统权限快捷入口**，可直接查看 **录屏权限**、**辅助功能**、**输入监控** 的实时授权状态（`✓` / `⚠`），点击对应按钮即可一键注册并跳转至 **系统设置 → 隐私与安全性** 对应页面。

1. **录屏与系统录音 / 屏幕录制（Screen Recording）**（必选）
   - 用于纯视觉截屏 OCR 识别游戏画面；未授予或权限失效时只能截到桌面壁纸，无法读取无边框游戏画面。
2. **辅助功能（Accessibility）** 或 **输入监控（Input Monitoring）**（推荐）
   - 基于原生 `CoreGraphics`（`CGEventTap`）实现全局热键监听（非 `pynput`，避免现代 macOS 下 `HIToolbox` 后台线程崩溃），用于在《星际战甲》（CrossOver / Whisky / GeForce NOW / Parallels）前台时全局触发 `F8` / `F9` / `ESC` 或自定义 `Cmd`/`Option`/`Ctrl`/`Shift` 组合键（完全非拦截模式，游戏内 `ESC` 正常响应）。
   - 如果暂时不想开全局键盘监控，也可通过 macOS「快捷指令 / Hammerspoon / Raycast」调用内置 IPC 指令触发：
     ```bash
     /Applications/RivenLens.app/Contents/MacOS/RivenLens --trigger toggle
     /Applications/RivenLens.app/Contents/MacOS/RivenLens --trigger wm
     /Applications/RivenLens.app/Contents/MacOS/RivenLens --trigger hide
     /Applications/RivenLens.app/Contents/MacOS/RivenLens --trigger open_panel
     ```

> **重要提示**：
> - 勾选权限后，请**彻底退出并重新打开一次 RivenLens** 使权限生效。
> - 如果你本地重新执行了 `bash macos/build_macos.sh` 重新打包 `.app`，由于未公证本地签名（ad-hoc CDHash）会变化，旧权限记录会失效；可先在终端清理旧记录再重新勾选并重启软件：
>   ```bash
>   tccutil reset ScreenCapture com.rivenlens.warframe.overlay
>   tccutil reset Accessibility com.rivenlens.warframe.overlay
>   tccutil reset ListenEvent com.rivenlens.warframe.overlay
>   ```

---

## 三、macOS 专属注意点与常见问题

1. **未签名应用 Gatekeeper 提示「无法打开 / 已损坏」**
   - 自己编译或未通过 Apple 开发者公证的 `.app` 在发给其他 Mac 时，macOS 可能会拦截。在终端执行一次移除隔离属性即可：
     ```bash
     xattr -cr /Applications/RivenLens.app
     ```
2. **Mac 键盘功能键与自定义热键**
   - Mac 笔记本默认将顶排键设为音量/亮度键，需要按 **`Fn + F8`** / **`Fn + F9`**，或者在 **系统设置 → 键盘 → 键盘快捷键 → 功能键** 中勾选「将 F1、F2 等键用作标准功能键」。
   - 也可以直接在裂罅透镜控制面板自定义顺手的组合键，原生支持 `Cmd` / `Option (Alt)` / `Ctrl` / `Shift`（含 `Option` 组合键的物理键码映射）。
3. **《星际战甲》运行方式、校准识别框、弹窗置顶与悬浮窗拖拽**
   - 无论通过 **CrossOver / Whisky / Parallels Desktop / GeForce NOW / Moonlight** 游玩，建议将游戏设为 **无边框窗口 / 窗口化**，并首次使用「校准识别框」对齐卡片区域。
   - 校准识别框与区域截屏在 macOS 上直接以半透明悬浮层覆盖当前桌面/游戏空间（不再触发原生全屏黑屏空间）；主悬浮窗、私聊弹窗、截图查价结果浮层均通过原生 Cocoa `NSWindow` 设置 `setHidesOnDeactivate(NO)`、`CanJoinAllSpaces` 与 `FullScreenAuxiliary`，切回游戏时不消失，解锁拖拽后可自由拖动定位。
4. **`EE.log` 自动定位（私聊弹窗 / 核桃自动识别 / 组队提醒）**
   - 在 macOS 上无需手动填写路径，程序会自动扫描 **CrossOver**、**Whisky** 与 **Wine** 容器内的最新 `Warframe/EE.log`（只读监听，不修改游戏文件）。
5. **macOS 15+ 截屏兼容**
   - 默认优先使用高速 `mss` 截屏；若 `mss` 在特定环境下报错，会自动无缝回退到 macOS 原生无声 `screencapture -x -t png`。也可手动指定 `RIVEN_MAC_CAPTURE=screencapture`。
6. **配置文件、缓存路径与版本升级**
   - 打包为 `.app` 运行时，所有个人设置、校准框坐标、价格缓存和下载的多语言 OCR 模型均保存在：
     `~/Library/Application Support/WarframeRivenOverlay/`
   - 不会污染只读 `.app` 包内部；升级新版 `.app` 时，内置静态数据目录（如材料图鉴、奸商目录、星图节点等）会自动同步更新，同时完整保留个人设置与缓存。
