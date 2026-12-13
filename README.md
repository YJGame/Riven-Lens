# Riven Lens (裂罅透镜)

**[English](README_EN.md)** | **[简体中文](README_CN.md)**

**Riven Lens** is a **pure-vision OCR companion app for Warframe** featuring Riven Mod evaluation & pricing, Void Relic reward comparison, on-demand Inventory / Region-Snip pricing, a zero-auth **My Orders** & **Market Price** Warframe.market dashboard, low-latency whisper/squad alerts, interactive local Build Optimization, live Worldstate tracking, Arbitration schedules, and Weekly Vendor checklists.  
It operates strictly via screen capture OCR and optional read-only shared access (`FILE_SHARE_READ | FILE_SHARE_WRITE`) to local `EE.log` (**zero memory reading, zero game injection, zero file modification, zero WM login/tokens**), with support for **Windows**, **macOS (Apple Silicon & Intel — running Warframe via CrossOver)**, and **Linux Wayland** (untested).

This application is 100% AI-generated using Antigravity!

---

## Download & Installation (Windows)

Download the latest build from the **[Releases](../../releases/latest)** page (`v3.0.0` rolling release):

- **Recommended**: Windows self-extracting installer (`RivenLens_v3.0.0_Windows_Installer.exe` — double-click and choose an installation folder)
- **Portable**: Windows portable archive (`RivenLens_v3.0.0_Windows_Portable.zip` — extract and run `裂罅透镜.exe` directly)

> **What's New (2026-12-13 — Windows first, macOS / Linux to follow):**
> - **🧭 Streamlined 8-Tab Navigation & Zero-Disk Wiki Text Icons**:
>   - Streamlined top-level navigation to **8 draggable tabs** (`Settings & Controls / Live Worldstate / Arbitration / My Orders / Market Price / Codex / Wishlist / Relics`), moving the **User Manual** to a compact top-bar **`?`** button dialog.
>   - Adopted official lightweight **Wiki Text Icons** globally with **zero disk image cache** and pure in-memory LRU **click-to-preview HD popups** (no hover clutter).
> - **❤️ "Wishlist" Hub & Cross-Module Sync**:
>   - Unified **Omnibox** search-and-add bar covering **Prime Sets & Parts / Mods / Relics / Rotations (Baro, Circuit, Coda/Tenet) / Resources**.
>   - Two-way real-time sync with **Void Relic 4-card overlay missing-part highlights**, **Market Price watchlist & target price alerts**, and **Baro Ki'Teer arrival alerts**.
> - **🏺 Dedicated "Relics" Tab (6-State Live Engine)**:
>   - Syncs live `browse.wf` official public exports + DE `worldState.php` to auto-classify **Active / Prime Resurgence / Baro Ki'Teer / Railjack / Tau Permanent / Vaulted** without hardcoded vault tables.
>   - Displays right-aligned **Ducat icons** & **7-day sold Platinum averages**, accurate **Requiem Eterna** vs **Requiem I–IV (Iron Wake)** farming sources, expected farm-time ranking, and 1-click bilingual **Radshare** chat copy.
> - **📖 "Codex" Upgrade & Hot-Reload Data Engine**:
>   - Expanded Resources into a 4-subview **Codex**: **Resources (74)**, **Mod Drops** (including Nightwave / Syndicate / Bounty / Tau), **Standard Warframes**, and **Standard Weapons** (full per-part drop breakdown & localized enemy/node names).
>   - Added 1-click **`🔄 Update Data`** hot-swapping (atomic runtime JSON overrides + zero-restart `reload()`).
> - **📈 Market & Worldstate Polish**:
>   - **Market Price** watchlist panel now uses a draggable vertical **`QSplitter`** (with remembered split ratio) synced with Wishlist; removed redundant trailing `p` units across Platinum price displays.
>   - **Live Worldstate** gained **built-in multi-source automatic failover** with 15-minute circuit-breaker cooldowns and complete Simplified Chinese localization on direct DE `worldState.php` fallback.
>
> **Previous Highlights (2026-12-11):**
> - Categorized & collapsible **Baro Ki'Teer** inventory with community recommendation tags (`Must Buy` / `Rec` / `Skip`) and persistent owned-item auto-hide; pinned ★ Favorite fissures; Relic single-char wrap OCR fix.

> On first launch, the built-in **User Manual** opens automatically. You can view it anytime later by pressing `Ctrl+Alt+D` and clicking the top-bar **`?`** button.  
> If Warframe runs with Administrator privileges, launch via `启动悬浮窗_管理员.bat` (or click **Restart as Administrator** inside **Settings & Controls**).  
> **Antivirus False-Positive Notice**: Because of the unsigned PyInstaller bootloader and global hotkey hooks, Windows Defender or other security tools may occasionally trigger heuristic warnings. If blocked, add the app folder to your antivirus exclusions.

---

## Core Features

### 1. Riven Scanner · Void Relic Pricer · Inventory Region-Snip
- **Unified Riven Scanner (`F9` to wake & scan)**:
  - Idles at `0%` background CPU while standing by; press `F9` on any Riven screen to automatically detect **Single Rivens**, **Kuva Reroll Dual-Card comparisons**, and **Chat-linked Rivens**. Press `F9` again after detection to query live `warframe.market` listings (with 24-hour local caching), or click **`📤 Listing Copy`** to open a local always-on-top copy assistant formatted for Warframe.market's Create Auction page (zero login, per-field copy & direct browser jump).
  - **Riven Rank Detection & Dynamic Stat Bounds (`Rank 0/8 – 8/8`)**: Automatically detects upgrade rank from top-right drain (`10–18`), explicit rank text, bottom upgrade pips, or stat-ratio inference, scaling theoretical min/mid/max stat ranges and grade scoring by `(rank + 1) / 9` so unranked and partially upgraded Rivens are evaluated accurately.
  - **Live Warframe.market Top-10 Priority**: When `warframe.market` Top-10 high-value roll data is available, built-in recommendations are automatically disabled to focus cleanly on real-time market demand; falls back to built-in recommendations when WM data is unavailable.
- **Void Relic Pricer (Manual `F9` / Optional `EE.log` Auto-Trigger)**:
  - On the 4-choice reward screen, displays `warframe.market` Platinum averages, Ducat values, and Vaulted status, highlighting Gold 1st / Silver 2nd picks; automatically compacts and centers when `≤ 3` valid rewards are present.
  - **Optional Relic Auto-Trigger (off by default)**: Incrementally tails local `EE.log` in strict read-only shared mode, filtering out mission loading and mid-mission relic selection screens so it only triggers on the reward pick screen with configurable capture delay (`0.6s Fast / 1.0s Recommended / 1.4s Safe`) and one silent retry if the first frame misses. Enters a 20s anti-spam cooldown after a successful capture (`F9` manual trigger always overrides) and auto-resets when leaving the screen or pressing `ESC`.
- **Inventory / Region-Snip Price Check (`Alt+X`)**:
  - Press `Alt+X` in your Inventory, Ducat Kiosk, or Trade screen and drag over any grid of Prime parts. High-accuracy OCR + 2D spatial clustering places transparent **Platinum & Ducat** price badges directly beneath each item's text without covering labels, staying pinned until you press `ESC`.
- **Favorite Weapon Stats & Live Market Autocomplete**:
  - **Favorite Weapon Stats** lists canonical base weapons (removing redundant variants since Rivens are family-shared), adds trigger/type dropdowns (Sniper, Auto, Semi-Auto, Beam, Bow, etc.), and supports **Companion Weapons**;
  - **Market Lookup** supports live bilingual autocomplete matching and a quick weapon dropdown;
  - Covers all official Incarnon Genesis & Zariman Incarnon weapons, estimates Steel Path practical DPS deltas during reroll comparisons, and includes OCR correction for uncommon weapon names.

### 2. 📦 My Orders · 🔍 Market Price · Low-Latency Whisper & Squad Alerts
- **📦 Dedicated "My Orders" Main Tab (Zero-Auth Public WM Dashboard)**:
  - Auto-discovers your In-Game Name from `EE.log` or binds it directly in the **My Orders** top bar (zero login, zero tokens; mirrored as a lightweight status strip in Settings). Displays your active **Selling (Sell)**, **Buying (Buy)**, **Riven Auctions**, and **Lich / Sister / Coda Auctions** with a **Visible Only** toggle and live bilingual keyword search.
  - **7-Day Closed Sold Average & 48h Closed Trade Volume**: Compares your price against the **7-day volume-weighted closed (sold) average** (strictly respecting `mod_rank`), alongside live online min/max prices, color-coded price deviation (`±10%` Fair, `>+15%` High, `<-15%` Low / underpriced warning), clickable **`▲ High X` / `▼ Low Y` filter pills**, and **48-hour closed trade volume** (backed by a 6-hour local disk+memory cache).
  - **Full Column Header Sorting & One-Click Reprice Copy**: Sort ascending/descending by Item Name (EN / Chinese Pinyin), My Price, Quantity, Price Deviation, or **48h Volume** via clickable column headers or dropdown (bidirectionally synced). Click any market min/max price chip or adjacent `-1` / `+1` chip to copy the target integer straight to your clipboard for instant `Ctrl+V` repricing on `warframe.market`.
  - **Unified Global Rate Limiter & Lifecycle Protection**: All Warframe.market HTTP modules share a single process-wide serial limiter (`≥ 400ms` spacing, `≤ 2.5 req/s`, automatic HTTP 429 cooldown) and polite `User-Agent`; switching tabs or minimizing the Control Panel immediately pauses the background queue and resumes seamlessly on return.
- **🔍 Dedicated "Market Price" Main Tab (Manual Lookup + Watchlist + Smart `/w`)**:
  - **Bilingual Fuzzy Search & History**: Autocomplete across 3,990+ items (`wm_items_dict.json`, incl. all 183 Arcanes) with recent 10 search chips, **48h closed average price & volume**, **Mod/Arcane rank filter (`All / R0 / Max`)**, and **Prime Set ↔ Parts** quick-switch chips, with clean unitless Platinum numbers (redundant `p` removed).
  - **Resizable Watchlist (`QSplitter`) & Wishlist Sync**: Pin favorite items into a collapsible, vertically resizable **`QSplitter`** panel synced directly with **Wishlist**, supporting batch rate-limited refresh, price delta indicators (`-5` / `+10`), and target price alerts (`≤ Buy` / `≥ Sell`) with green row highlights and deduplicated popup notifications.
  - **Leading Locale Pill Badges & Smart Bilingual `/w` Whisper**: Customizable order display limit (`10 / 20 / 30 / 50 / All`), fixed-width leading player language badges (`简中` / `繁中` / `EN` highlighted when matching your app language), and 1-click `/w` whisper copy that matches both local UI language and seller `user.locale` to avoid in-game `***` mojibake.
- **💬 Low-Latency `EE.log` Whisper Alerts & Stacking Queue**:
  - Uses a persistent read-only shared handle (`100ms` poll, bypassing Windows NTFS `st_size` metadata lag) for instant non-focus-stealing bottom-right whisper popups with 1-click `/w <player>` reply and `/invite <player>` copy buttons. Multiple simultaneous popups stack vertically upward with `8px` spacing and automatic reflow (never overlapping).
- **👥 Squad Invite & Squad/Dojo Join Toasts**: Detects incoming squad invites, squad joins (clean info-only toast without copy buttons), and dojo visitors from `EE.log` in the non-focus-stealing bottom-right stack.
- **🛡 Zero-UI Background State Machine**: Automatically resets internal debounce/cooldown locks on Warframe restart (`EE.log` rewrite/header) and auto-hibernates background OCR polling during Loading screens to reduce CPU/GPU usage.

### 3. Live Worldstate · Arbitration · Wishlist · Relics · Codex
Integrated directly in the Control Panel (all network calls run in background threads with zero idle CPU usage, timers pause when hidden), backed by **multi-source automatic failover** (15-minute cooldown circuit breaker across DE `worldState.php` & WarframeStatus mirrors with full ZH localization), offline local cache fallback, and zero-disk-cache **Wiki Text Icons** with click-to-preview HD popups:
- **Overview & Planetary Cycles**: Live icons, animated progress bars, and local 1-second countdowns for Earth, Plains of Eidolon (Cetus, highlighted at night), Orb Vallis, Cambion Drift (Fass / Vome), Zariman, and Duviri; Overview automatically hides completed/claimed items.
- **Granular Void Fissure Filters & Favorite/Disliked Maps**: Local Void Traces icon on navigation/headers; filter by Normal / Steel Path / Railjack Void Storms, Era dropdown, live keyword search, and multi-select checkboxes for **Planets** and **Mission Types** with faction icons (including Crossfire dual-swords). Right-click any fissure card to mark **★ Favorite** (pinned to top) or **🚫 Disliked** (hidden with an inline `👁 Show Hidden (N)` toggle).
- **⚖ Arbitration Tracker (Dedicated Tab)**: Fetches live & upcoming Arbitration schedules from `browse.wf/arbys.txt`, featuring a built-in **88-node S / A / B / C / D efficiency tier dictionary**, HTTP server time alignment, live countdowns, **right-click ★ Favorite node marking**, and an optional **Settings toggle for deduplicated desktop popup alerts** when a favorite Arbitration starts or is imminent.
- **⚔ Daily / Weekly & Task Completion**:
  - **Daily Sortie & Weekly Archon Hunt** rendered in clean Archimedea-style stage cards; **Deep Archimedea & Temporal Archimedea** include localized Bosses, Deviations, Risk Variables, and Personal Modifiers with full multi-font word-wrapping.
  - **Duviri Circuit Weekly Relative Borders**: Normal Circuit (3 Warframes) uses **Gold / Silver / Bronze** borders ranked by farm difficulty; Steel Path Circuit (5 Incarnon Genesis) uses **Rainbow / Gold / Silver / Bronze / Gray** borders ranked #1 to #5 by meta popularity.
  - **1999 Calendar** (fully localized with inline reward icons) and one-click `✓ Done` completion tracking across Daily/Weekly, Nightwave, Alerts, Invasions, and Darvo Deals.
- **Invasions · Alerts · Events · Nightwave · Bounties**: 2-row dual-faction Invasion cards highlighting Catalysts, Reactors, Forma, and Wraith/Vandal parts; fully localized Nightwave & Thermia Fractures rewards; persistent `↑` / `↓` reordering for top-level sections and individual Bounty hubs (Cetus, Fortuna, Necralisk, Chrysalith, Sanctum Anatomica, and 1999).
- **💎 Traders · Weekly Vendors · News**:
  - **Weekly-Limited Vendor Checklist**: Tracks Iron Wake (including Riven Cipher), Acrithis, Yonta, Bird 3 (3-week Archon Shard cycle), Cephalon Melica, Teshin, Flare, Nightcap (Fergolyte), Apprentice Zobba, and Hombask with Monday 00:00 UTC auto-reset;
  - **Coda & Tenet Weapon Live Valence `%` Highlights**: **60% Max** gets an animated **Rainbow border**, and **55%+** gets a **Gold border**;
  - Baro Ki'Teer arrival countdown & bilingual search, Darvo Deal stock bar, and official news links.
- **Collapsible Sections & Deduplicated Alerts**: Per-section fold memory and persistent single-fire tray notifications.
- **❤️ Wishlist Hub (Dedicated Tab)**: Omnibox unified search-and-add across Prime sets/parts, Mods, Relics, Baro/Circuit/Coda/Tenet rotations, and Resources; top **Actionable Now** strip aggregates live Baro stock, active Circuit picks, and met market target prices, synced with Void Relic overlay missing-part highlights.
- **🏺 Relics 6-State Engine (Dedicated Tab)**: Powered by live `browse.wf` + DE `worldState.php` with automatic **Active / Prime Resurgence / Baro / Railjack / Tau Permanent / Vaulted** classification, Ducat icon & 7-day sold Platinum average columns, accurate Requiem Eterna & Requiem I–IV sources, and 1-click Radshare chat copy.
- **📖 Codex (Dedicated Tab + Hot Reload)**: 4 subviews — **Resources (74)**, **Mod Drops**, **Standard Warframes**, and **Standard Weapons** — featuring full per-part drop sources, localized enemy/node names, and 1-click **`🔄 Update Data`** zero-restart hot reload.

### 4. Interactive Local Build Optimizer (with WFSim Export)
- **Instant Anti-Dilution Modding**: Recommends 7 Mods + Weapon Arcane around your scanned Riven in milliseconds, with live slot swapping, Exilus / TennoKai 9th-slot editing, and real-time stat recalculation.
- **Category Hover & Combined-Element Search**: Browse mods by category or search combined elements (`Corrosive`, `Viral`, `Radiation`, `Magnetic`) to surface their constituent elemental mods.
- **Variant Preference & Valence Bonus**: Prefers top family variants (`Prime` / `Coda` / `Tenet` / `Kuva`) and includes editable **Valence Bonus** (`25%–60%`) factored into DPS math.
- **One-Click WFSim Export (`wfsim.app`)**: Open the complete build or import just the Riven into WFSim via v2 share codes (independent unofficial integration).

### 5. Clean Control Panel UI & Global Customization
- **De-Boxed, Responsive Control Panel**: Compact single-row status header with instant mode switching & overlay preview; **Common Toolbox** and **Core Toggles** sit upfront while **Custom Hotkeys** (with a live summary line) and **Advanced Settings & Appearance** collapse cleanly by default. Pure PyQt6 responsive wrapping layouts, concentric radii, 3-tier dynamic text contrast, and 3-state hover/pressed/disabled feedback ensure zero text or button overlap even at minimum window width (`600px`).
- **Unified Global Font Scaling (`10px – 24px`)**: Scales **the entire application** — all overlays, all 8 Control Panel tabs, dialogs, and menus — while blocking accidental mouse-wheel changes on sliders, spinboxes, and dropdowns.
- **8 Draggable Top-Level Tabs & Compact Pill Sub-Tabs**: **Settings & Controls / Live Worldstate / Arbitration / My Orders / Market Price / Codex / Wishlist / Relics** (with **User Manual** accessible via the top-bar **`?`** button) and all 6 Worldstate capsule sub-tabs can be freely reordered via drag-and-drop with persistent ordering.
- **Independent Overlay Drag, Resize & Preview**: Freely position and resize each overlay window with 16px magnetic edge & sibling snapping.
- **6 Curated Themes + 4 Custom Color Slots**, **Auto-Standby on Alt-Tab**, **15 Official UI & OCR Languages**, **`Ctrl+Alt+S` Showcase PNG Export**, and **One-Click Reset to Defaults**.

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
- **Technical & Data Sources Notice**: This tool relies exclusively on OS screen-capture APIs for OCR and optional read-only shared tailing of local `EE.log` text lines — it never reads game process memory, modifies game files, injects automated input, or asks for `warframe.market` login credentials/tokens. Game data, live worldstate, arbitration schedules, weekly vendors, and market prices are sourced from `warframe.market`, `WFCD/warframe-items`, `warframestat.us`, `api.warframe.com/cdn/worldState.php`, `browse.wf` (including `oracle.browse.wf` and `arbys.txt`), and `wiki.warframe.com`.
- **WFSim Compatibility Notice**: Compatible with [WFSim (wfsim.app)](https://wfsim.app) solely by opening your local browser when you click the export button; **Riven Lens** is an independent open-source project with no official affiliation with or endorsement from WFSim or its authors.
