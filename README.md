# Riven Lens (裂罅透镜)

**[English](README_EN.md)** | **[简体中文](README_CN.md)**

**Riven Lens** is a **pure-vision OCR companion app for Warframe** featuring Riven Mod evaluation & pricing, Void Relic reward comparison, on-demand Inventory / Region-Snip pricing, interactive local Build Optimization, live Worldstate tracking, Arbitration schedules, and Weekly Vendor checklists.  
It operates strictly via screen capture OCR (with an optional read-only `EE.log` listener for Void Relic auto-trigger and in-game Whisper popups — **zero memory reading, zero game injection, zero file modification**), with support for **Windows**, **macOS (Apple Silicon & Intel)** (untested), and **Linux Wayland** (untested).

This application is 100% AI-generated using Antigravity!

---

## Download & Installation (Windows)

Download the latest build from the **[Releases](../../releases/latest)** page:

- **Recommended**: Windows self-extracting installer (`*_Windows_Installer.exe` / `裂罅透镜_Windows_安装包.exe` — double-click and choose an installation folder)
- **Portable**: Windows portable archive (`*_Windows_Portable.zip` / `裂罅透镜_Windows_绿色版.zip` — extract and run `裂罅透镜.exe` directly)

> On first launch, the built-in **User Manual** opens automatically. You can view it anytime later by pressing `Ctrl+Alt+D` and switching to the top **User Manual** tab.  
> If Warframe runs with Administrator privileges, launch via `启动悬浮窗_管理员.bat` (or click **Restart as Administrator** inside **Settings & Controls**).  
> **Antivirus False-Positive Notice**: Because of the unsigned PyInstaller bootloader and global hotkey hooks, Windows Defender or other security tools may occasionally trigger heuristic warnings. If blocked, add the app folder to your antivirus exclusions.

---

## Core Features

### 1. Riven Scanner · Void Relic Pricer · Inventory Region-Snip · Whisper Popup
- **Unified Riven Scanner (`F9` to wake & scan)**:
  - Idles at `0%` background CPU while standing by; press `F9` on any Riven screen to automatically detect **Single Rivens**, **Kuva Reroll Dual-Card comparisons**, and **Chat-linked Rivens**. Press `F9` again after detection to query live `warframe.market` listings (with 24-hour local caching).
  - **Riven Rank Detection & Dynamic Stat Bounds (`Rank 0/8 – 8/8`)**: Automatically detects upgrade rank from top-right drain (`10–18`), explicit rank text, bottom upgrade pips, or stat-ratio inference, scaling theoretical min/mid/max stat ranges and grade scoring by `(rank + 1) / 9` so unranked and partially upgraded Rivens are evaluated accurately.
  - **Live Warframe.market Top-10 Priority**: When `warframe.market` Top-10 high-value roll data is available, built-in recommendations are automatically disabled to focus cleanly on real-time market demand; falls back to built-in recommendations when WM data is unavailable.
- **Void Relic Pricer (Manual `F9` / Optional `EE.log` Auto-Trigger)**:
  - On the 4-choice reward screen, displays `warframe.market` Platinum averages, Ducat values, and Vaulted status, highlighting Gold 1st / Silver 2nd picks; automatically compacts and centers when `≤ 3` valid rewards are present.
  - **Optional Relic Auto-Trigger (off by default)**: Incrementally tails local `EE.log` in strict read-only mode, filtering out mission loading and mid-mission relic selection screens so it only triggers on the reward pick screen with configurable capture delay (`0.6s Fast / 1.0s Recommended / 1.4s Safe`) and one silent retry if the first frame misses. Enters a 20s anti-spam cooldown after a successful capture (`F9` manual trigger always overrides) and auto-resets when leaving the screen or pressing `ESC`.
- **Inventory / Region-Snip Price Check (`Alt+X`)**:
  - Press `Alt+X` in your Inventory, Ducat Kiosk, or Trade screen and drag over any grid of Prime parts. High-accuracy OCR + 2D spatial clustering places transparent **Platinum & Ducat** price badges directly beneath each item's text without covering labels, staying pinned until you press `ESC`.
- **In-Game Whisper Toast Notifications**:
  - Watches local `EE.log` (read-only) for incoming in-game whispers and displays a bottom-right popup toast so you never miss a trade buyer while alt-tabbed.
- **Custom Weapon Preferences & Full Incarnon Rules**: Customize desired positive/negative stats per weapon; covers all official Incarnon Genesis & Zariman Incarnon weapons, estimates Steel Path practical DPS deltas during reroll comparisons, and includes OCR correction for uncommon weapon names.

### 2. Live Worldstate · Arbitration · Daily/Weekly · Vendors & Weekly Claims
Integrated directly in the Control Panel (all network calls run in background threads with zero idle CPU usage, timers pause when hidden), backed by official DE CDN time synchronization, offline local cache fallback, optional custom mirror URL, and **31 official Warframe item icons** (Kuva, Orokin Catalyst/Reactor, Rivens, Riven Cipher/Transmuter, 4 Forma types, Credits, Endo, 1999 Arcane packs, 6 Archon Shards, 5 Boosters, and 7 Slot Adapters):
- **Overview & Planetary Cycles**: Live icons, animated progress bars, and local 1-second countdowns for Earth, Plains of Eidolon (Cetus, highlighted at night), Orb Vallis, Cambion Drift (Fass / Vome), Zariman, and Duviri; Overview's "This Week's Steel Path & Today's Deal" and "Active Rotations" automatically hide completed/claimed items.
- **Granular Void Fissure Filters**: Filter by Normal / Steel Path / Railjack Void Storms, Era dropdown, live keyword search, and multi-select checkboxes for **Planets** and **Mission Types** with faction icons (including Crossfire dual-swords).
- **⚖ Arbitration Tracker (Dedicated Tab)**: Fetches live & upcoming Arbitration schedules from `browse.wf/arbys.txt`, featuring a built-in **88-node S / A / B / C / D efficiency tier dictionary**, HTTP server time alignment, and live countdowns.
- **⚔ Daily / Weekly & Task Completion**:
  - **Daily Sortie & Weekly Archon Hunt** rendered in clean Archimedea-style stage cards; **Deep Archimedea & Temporal Archimedea** include localized Bosses, Deviations, Risk Variables, and Personal Modifiers.
  - **Duviri Circuit Weekly Relative Borders**: Normal Circuit (3 Warframes) uses **Gold / Silver / Bronze** borders ranked from hardest to easiest farm difficulty; Steel Path Circuit (5 Incarnon Genesis) uses **Rainbow / Gold / Silver / Bronze / Gray** borders ranked #1 to #5 by meta popularity.
  - **1999 Calendar**: Displays weekly 2-choice rewards in framed cards with color-coded boosters and 6-color Archon Shard icons.
  - **One-Click `✓ Done` Tracking**: Mark Daily/Weekly, Nightwave, Alerts, Invasions, and Darvo Deals as completed; completed Daily/Weekly sections auto-collapse and sort to the bottom.
- **Invasions · Alerts · Events · Nightwave · Bounties**:
  - Highlights high-value rewards (Catalysts, Reactors, Forma, Wraith/Vandal parts);
  - Covers Cetus, Fortuna, Necralisk, **Chrysalith (Holdfasts)**, **Sanctum Anatomica (Cavia)**, and **1999 (The Hex)** bounties with mission types and challenge conditions.
- **💎 Traders · Weekly Vendors · News**:
  - **Weekly-Limited Vendor Checklist**: Tracks Iron Wake (including Riven Cipher), Acrithis (live weekly Clamp rotation), Yonta, Bird 3 (Crimson → Azure → Amber 3-week cycle), Cephalon Melica, Teshin, Flare, Nightcap (Fergolyte), Apprentice Zobba, and Hombask; click `✓ Claimed` to hide items in place until Monday 00:00 UTC auto-reset.
  - **Coda & Tenet Weapon Live Valence `%` Highlights**: Fetches Eleanor's 7 active Coda weapons and Ergo Glast's 5 Tenet weapons with live element, Valence `%`, and 4-day rotation countdown; individual weapons highlight by roll quality — **60% Max** gets an animated **Rainbow border**, and **55%+** gets a **Gold border**.
  - Baro Ki'Teer arrival countdown & bilingual inventory search, Darvo Deal stock progress bar, and official news links.
- **Collapsible Sections & Deduplicated Alerts**: Every section folds/expands independently (with toolbar Expand All / Collapse All and persisted fold state); optional high-value tray notifications (Cetus Night, rare Invasions/Alerts, Baro arrival) persist single-fire deduplication so they never spam.

### 3. Interactive Local Build Optimizer (with WFSim Export)
- **Instant Anti-Dilution Modding**: Recommends 7 Mods + Weapon Arcane around your scanned Riven in milliseconds, with live slot swapping, Exilus / TennoKai 9th-slot editing, and real-time stat recalculation.
- **Category Hover & Combined-Element Search**: Browse mods by Damage/Multishot, Crit, Elemental, Physical, Faction, or Weapon-Specific categories; searching combined elements (`Corrosive`, `Viral`, `Radiation`, `Magnetic`) surfaces their constituent base elemental mods.
- **Variant Preference & Valence Bonus**: Automatically prefers top family variants (`Prime` / `Coda` / `Tenet` / `Kuva`) with quick switching; Kuva / Tenet / Coda weapons include editable **Valence Bonus** (default 60% + popular element, adjustable 25%–60%) factored into element combining and DPS math.
- **Weapon-Specific Playstyles & Live Stats**: Displays only relevant playstyles (Incarnon, Non-Crit Incarnon, Status, Melee Influence, Heavy / Heavy Slam, etc.) with live Damage, Multishot, Fire/Attack Rate, Range, Crit, Status, and per-element breakdowns.
- **One-Click WFSim Export (`wfsim.app`)**: Open the complete build (including 9th slot & Valence Bonus) or import just the Riven into WFSim via v2 share codes (independent unofficial integration).

### 4. Global Customization & Quality of Life
- **Unified Global Font Scaling (`10px – 24px`)**: A single slider scales **the entire application** — all overlays, Settings & Controls, Worldstate, Arbitration, User Manual, Saved Stats, Build Optimizer, and menus/dialogs — while blocking accidental mouse-wheel changes on sliders, spinboxes, and dropdowns.
- **Embedded User Manual Tab & Draggable Tabs**: Top-level tabs (**Settings & Controls / Live Worldstate / Arbitration / User Manual**) and all 6 Worldstate sub-tabs can be freely reordered via drag-and-drop with persistent ordering.
- **Independent Overlay Drag, Resize & Preview**: Preview overlays or unlock drag mode from Settings & Controls to freely position and resize each overlay window with 16px magnetic edge & sibling snapping.
- **6 Curated Themes + 4 Custom Color Slots**, **Auto-Standby on Alt-Tab**, **15 Official UI & OCR Languages** (on-demand RapidOCR ONNX model downloads), **`Ctrl+Alt+S` Showcase PNG Export**, and **One-Click Reset to Defaults**.

---

## Default Hotkeys (Customizable in Settings)

| Hotkey | Action |
| --- | --- |
| `F8` | Cycle work mode (Riven Scanner → Void Relic Pricer → Paused) |
| `F9` | Riven mode: start scan / query Warframe.market; Relic mode: manually trigger price check (overrides 20s auto-cooldown) |
| `Alt+X` | Inventory / Region-Snip price check (pins Platinum & Ducat badges beneath text; press `ESC` to close) |
| `ESC` | Collapse overlay to standby pill (keeps current mode; restores prior mode after auto-relic trigger) & dismiss snip price HUD |
| `Ctrl+Alt+D` | Show / hide Settings & Control Panel |
| `Ctrl+Alt+S` | Export showcase Riven PNG & copy to clipboard |
| `Ctrl+Alt+L` | Lock / unlock anti-mispress hotkeys |

---

## Run from Source & Packaging

### Windows

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py
```

Build the Windows executable and distributable packages:

```powershell
# 1. Build with PyInstaller to dist\裂罅透镜
.\.venv_build\Scripts\pyinstaller.exe RivenOverlay.spec --clean -y

# 2. Generate self-extracting installer (.exe) and portable archive (.zip) in release\
powershell -NoProfile -ExecutionPolicy Bypass -File installer\build_windows_release.ps1
```

### macOS (Apple Silicon & Intel)

See [macos/README_MACOS.md](macos/README_MACOS.md) to build `.app` and `.dmg` packages:

```bash
bash macos/build_macos.sh
```

### Linux (Wayland)

See the [linux/](linux/) directory and build script for KDE Plasma / GNOME / Hyprland / Sway Wayland environments:

```bash
bash linux/build_linux.sh
```

---

## License & Disclaimers

- **License**: Released under the **[GNU General Public License v3.0 (GPL-3.0)](LICENSE)** (aligned with `PyQt6`). Anyone may freely use, modify, and redistribute this software under GPL-3.0 terms; redistributed derivative works must also remain open source under GPL-3.0. Provided "AS-IS" without warranty of any kind.
- **Game & Trademark Notice**: *Warframe* and all related game names, icons, and data are the property of **Digital Extremes Ltd.** **Riven Lens** is an unofficial, free, open-source community tool not affiliated with or endorsed by Digital Extremes Ltd.
- **Technical & Data Sources Notice**: This tool relies exclusively on OS screen-capture APIs for OCR and optional read-only tailing of local `EE.log` text lines — it never reads game process memory, modifies game files, or injects automated input. Game data, live worldstate, arbitration schedules, weekly vendors, and market prices are sourced from `warframe.market`, `WFCD/warframe-items`, `warframestat.us`, `api.warframe.com/cdn/worldState.php`, `browse.wf` (including `oracle.browse.wf` and `arbys.txt`), and `wiki.warframe.com`.
- **WFSim Compatibility Notice**: Compatible with [WFSim (wfsim.app)](https://wfsim.app) solely by opening your local browser when you click the export button; **Riven Lens** is an independent open-source project with no official affiliation with or endorsement from WFSim or its authors.
