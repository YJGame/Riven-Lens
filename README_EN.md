# Riven Lens (裂罅透镜) — Full Feature & Architecture Guide

**English** | **[简体中文](README_CN.md)**

**Riven Lens** is a free, open-source, **pure-vision OCR + read-only log** desktop companion app for *Warframe*, covering Riven Mod evaluation & local Build Optimization, Void Relic reward pricing, live Region-Snip pricing (Prime / Relics / Mods / Arcanes), zero-auth Warframe.market My Orders & Market Price dashboards, low-latency whisper/squad popups, Live Worldstate tracking, Arbitration schedules, a cross-module Wishlist Hub, a 6-state Relic browser, and a hot-reloadable Codex.

---

## 1. Security & Architecture Invariants

1. **Pure Read-Only / Zero Injection / Anti-Cheat Safe**:
   - Uses OS-native screen capture (`mss`) for local OCR and strict read-only shared tailing (`FILE_SHARE_READ | FILE_SHARE_WRITE`) of local `%LOCALAPPDATA%\Warframe\EE.log`.
   - **Zero memory reading, zero DLL injection, zero game file modification, zero simulated keyboard/mouse input** (all chat/whisper/reprice actions are clipboard-only).
   - **Zero low-level keyboard hooks**: Windows `WH_KEYBOARD_LL` has been completely removed (`requirements.txt` intentionally omits `keyboard` and `pynput`), replaced by native Win32 `RegisterHotKey` + on-demand `GetAsyncKeyState`.
2. **Zero Login / Zero Tokens**: All Warframe.market queries use public read-only endpoints via your public In-Game Name (IGN) only.
3. **Global Serial Rate Limiter**: All WM HTTP modules share a single process-wide limiter (`src/wm_rate_limit.py`, `≥ 400ms` spacing / `≤ 2.5 req/s`, automatic HTTP `429` cooldown).
4. **Zero Disk Image Cache**: Uses 42 bundled lightweight monochrome/Wiki Text Icons (`data/icons/*.png`) and 62 Worldstate/13-Faction icons (`assets/icons/worldstate/`) + in-memory 3-state Tint cache & LRU **click-to-preview HD popups** (`ItemImagePreviewPopup`).
5. **Zero Heavy Cold-Start Preloads & Fast Single-Instance Guard**: `cv2`, `numpy`, `onnxruntime`, and `rapidocr_onnxruntime` remain unloaded at startup; all 8 top-level tabs and 4 Codex subviews are lazy-loaded on demand; Windows frozen builds include a PyInstaller native `Splash` and an early pure-stdlib single-instance guard that immediately closes the splash and wakes the existing window on duplicate double-click.
6. **Atomic Persistence & Clean Shutdown**: All configs/caches write atomically via `src/io_utils.py` (`atomic_write_json`); dynamic Qt widgets hide before `deleteLater()`; all background workers hook into `shutdown()`.

---

## 2. Download & Installation (Windows)

Download the latest build from **[Releases](../../releases/latest)** (`v3.0.0` rolling release):

- **Recommended**: Windows self-extracting installer (`RivenLens_v3.0.0_Windows_Installer.exe`)
- **Portable**: Windows portable archive (`RivenLens_v3.0.0_Windows_Portable.zip` — extract and run `裂罅透镜.exe`)

> **Upgrading while keeping your settings**: When updating the Portable build, simply preserve your existing `data/` folder (`user_settings.json`, `wishlist.json`, `roi_profiles.json`, `weekly_vendor_claims.json`, etc.). On first launch, the built-in **User Manual** opens automatically (accessible anytime via `Ctrl+Alt+D` → top-bar **`?`** button). If Warframe runs elevated, launch via `启动悬浮窗_管理员.bat` or click **Restart as Administrator** in Settings.

---

## 3. Core Features

### A. In-Game Overlays & Vision OCR

| Module | Trigger | Highlights |
| --- | --- | --- |
| **Riven Scanner & Evaluator** | `F9` | `0%` idle CPU; detects Single Rivens, Kuva Reroll dual cards, and chat-linked Rivens; auto-detects Rank `0/8–8/8` and scales theoretical stat bounds by `(rank+1)/9`; prioritizes live WM Top-10 roll demand; includes zero-auth **Listing Copy** assistant and `Ctrl+Alt+S` showcase PNG export. |
| **Local Build Optimizer (Normal Steel Path Baseline)** | Overlay button | Built for newcomers & Normal Steel Path: **`Starter` (0–1 Forma, no high-end Arcane)** & **`SP Ready` (1–3 Forma, optional budget Arcane)** tiers, default **No-Riven baseline** with slot-replacement hint, 6 weapon profiles, single base-damage exclusivity, missing-mod downgrade substitutes, Top-N **WFSim (`wfsim.app`)** verification, and 1-click **`🔄 Update Builds`** hot-reloadable library (`builds_sp_cache.json`). |
| **Void Relic Rewards Overlay** | `F9` / Dual-Engine Auto-Trigger | **Dual-Engine Fusion Trigger**: `EE.log` mission/orbiter state machine (silently pre-warms OCR in mission, hibernates in Orbiter/Star Chart) + `0.8s` lightweight visual detector with top-left `"VOID FISSURE / REWARDS"` header verification (preventing Inventory/Star Chart false positives) + high-correlation exit guard.<br>**Strict 4-Slot Layout**: Shows Platinum avg, Ducats, Vaulted chest icon, Gold/Silver pick highlight, Wishlist missing-part highlight, and `#F59E0B` amber Ducat highlight aligned with real Prime-junk rates. |
| **Live Region-Snip Pricer** | `Alt+X` | Drag over any grid in Inventory, Relic Console, Mod Bench, Arcane screen, or Trade UI to recognize **Prime Parts, Void Relics (with refinement & Requiem), Mods, and Arcanes** (up to 36 items/frame).<br>Streams live WM **Ingame Top-5 Sell Averages**; computes both **R0 & Max Rank** prices in a single HTTP call; normalizes WM v2 `perTrade` bundle orders to unit price; tags **Evergreen Junk** (8 never-vaulted Prime weapons) and **Ducat Fodder** (`15d ≤ 3`, unvaulted `45d ≤ 5`, `100d ≤ 10`, `D/P ≥ 10`); banner dynamically displays your customized hide hotkey. |
| **Low-Latency Whisper & Squad Alerts** | `EE.log` (`100ms` shared tail) | Non-focus-stealing bottom-right dark stacked popups (no duplicate Windows native tray toasts) with an in-memory synthesized dual-tone beep, plus independent toggle, `0–100%` volume slider & custom `.wav` replacement inside the collapsible Audio Cues sub-dropdown in Settings.<br>Whisper popups include 1-click `/w`, `/invite`, and **3 clipboard-only English quick replies** (`In mission 2m`, `Invited dojo`, `Ty & gl`); squad/dojo joins are deduplicated. |

### B. Control Panel — 8 Draggable Lazy-Loaded Tabs (`< 760px` Icon-Only Responsive Mode)

The top bar houses status, mode selector, **`👁 Preview`**, and the **`?` User Manual** dialog. Below `760px` width, all 8 top-level tabs automatically switch to compact icon-only mode (full titles in tooltips).

1. **⚙ Settings & Controls (`src/control_panel.py`)**: Work modes, core toggles, custom hotkeys, centralized **Game ID (IGN)** editor, collapsible **Audio Cues & Volume** sub-dropdown (independent Rare Stat & Whisper toggles, custom `.wav` files & `0–100%` volume sliders), 6 curated themes + 4 custom slots, global font scaling (`10px–24px`), 15 UI/OCR languages.
2. **🌌 Live Worldstate (`src/worldstate_tab.py` & `src/worldstate_client.py`)**: Mainland-China-friendly CDN mirrors (`fastly.jsdelivr.net` → `cdn.jsdelivr.net` → `raw.githubusercontent.com`) & 4s fast-failover between DE `worldState.php` and WarframeStatus (15-min circuit breaker + full ZH localization); 6 draggable subviews (Overview & Cycles / Void Fissures with ★ favorites, 🚫 blacklist & narrow 3-column grid / Daily & Weekly incl. Deep & Temporal Archimedea, Circuit borders & 1999 Calendar with 6-color Archon Shard icons & official ZH `荧尘` Vosfor / Invasions, Alerts & Events / Nightwave & Bounties incl. Tau Fornax / Traders & Weekly Vendors incl. Baro recommendations, live Wiki-parsed Natahgasa Weekly Shop with Monday UTC 00:00 freshness validation & Coda/Tenet `55%`/`60%` highlights).
3. **⚖ Arbitration (`src/arbitration_tab.py` & `src/arbitration_client.py`)**: Live & upcoming `browse.wf/arbys.txt` schedule, 88-node S/A/B/C/D efficiency ratings, right-click ★ favorites & deduplicated alerts.
4. **📦 My Orders (`src/my_orders_tab.py`)**: Read-only IGN (links to Settings); active Sell/Buy/Riven/Nemesis listings; 7-day closed sold averages & 48h volume; deviation filters, column sorting, 1-click `-1`/`+1` reprice copy, auto-clear search on refresh, `< 780px` icon-only toolbar.
5. **🔍 Market Price (`src/market_price_tab.py`)**: 3,990+ bilingual autocomplete, 48h stats, rank filter, Prime Set ↔ Parts switcher, vertically resizable **`QSplitter`** Watchlist (compact transparent rows aligned cleanly across expand/drag states, synced with Wishlist), seller locale badges & smart bilingual `/w` whisper copy.
6. **📖 Codex (`src/resource_wiki_tab.py`, `src/mod_wiki_view.py`, `src/gear_wiki_view.py`)**: 4 lazy-loaded subviews (**Resources (88)** with 12 dedicated icons + crystal icon, 15 Perita/Fornax resources with graceful "drop rates pending upstream" banners, Corrupted Holokey under Special/Event, and Wiki button unified inside the expanded drawer; **Mod Drops**, **Warframes**, **Weapons**), unified black-background enlarged wishlist heart buttons & `🔗` Wiki hyperlink icons, **cross-category global Omnibox autocomplete** with empty-state cross-tab jump buttons, and 1-click **`🔄 Update Data`** zero-restart hot reload (shared `public_export_client.py` + `dict.en.json`/`dict.zh.json` alignment).
7. **💝 Wishlist (`src/wishlist_tab.py` & `src/wishlist_store.py`)**: Unified Omnibox for 5 target categories, top **Actionable Now** strip, real-time sync with Relic overlay highlights, Market Watchlist & Baro owned list, `< 680px` icon-only toolbar.
8. **💎 Relics (`src/relic_tab.py` & `src/relic_data.py`)**: 6-state live engine (`Active / Prime Resurgence / Baro / Railjack / Tau Permanent / Vaulted`), **5 EV sort modes + `✨ Radiant Rec` / `Intact OK` badges**, **`🪙 Ducanator` (Top 40 local zero-API Ducat ranking + Evergreen Junk badges + 1-click Market lookup)**, Ducat icons + 7-day averages, Requiem Eterna rules, 1-click Radshare copy, `< 680px` icon-only toolbar.

---

## 4. Default Hotkeys (Customizable in Settings)

| Hotkey | Action |
| --- | --- |
| `F8` | Cycle work mode (Riven Scanner → Void Relic Pricer → Paused) |
| `F9` | Riven mode: scan / query WM; Relic mode: manual price check |
| `Alt+X` | Region-Snip live price check (Prime / Relic / Mod / Arcane, WM Top-5 avg) |
| `ESC` | Collapse overlay to standby pill & dismiss Snip HUD (shows custom hotkey) |
| `Ctrl+Alt+D` | Show / hide Control Panel |
| `Ctrl+Alt+S` | Export showcase Riven PNG & copy to clipboard |
| `Ctrl+Alt+L` | Lock / unlock anti-mispress hotkeys |

---

## 5. Run from Source, Testing & Multi-Platform Packaging

### Windows
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python main.py

# Run full test suite (316 tests)
python -m unittest discover -s tests

# Local dist build (preserves personal settings in dist\裂罅透镜\data\)
.\.venv_build\Scripts\python.exe build_local_dist.py

# Clean public Release (installer .exe + portable .zip in release\)
powershell -NoProfile -ExecutionPolicy Bypass -File installer\build_windows_release.ps1
```

### macOS & Linux (Wayland)
- **macOS (Apple Silicon & Intel — CrossOver)**: See [macos/README_MACOS.md](macos/README_MACOS.md) (`bash macos/build_macos.sh`).
- **Linux (Wayland)**: See [linux/](linux/) (`bash linux/build_linux.sh`).

---

## 6. License & Disclaimers

- **License**: **[GNU General Public License v3.0 (GPL-3.0)](LICENSE)** (aligned with `PyQt6`), provided "AS-IS" without warranty.
- **Trademarks**: *Warframe* and all related assets belong to **Digital Extremes Ltd.** Riven Lens is an unofficial open-source community tool not affiliated with Digital Extremes Ltd. or WFSim (`wfsim.app`).
