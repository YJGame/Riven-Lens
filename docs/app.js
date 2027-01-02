/**
 * 裂罅透镜 (Riven Lens) · 静态信息整合门户
 * 纯原生 ES6 模块，零构建依赖，零后端，零投稿，零 WM 接口。
 */

const REPO_RAW_BASE = "https://raw.githubusercontent.com/YJGame/Riven-Lens/main/";
const REPO_CDN_BASE = "https://cdn.jsdelivr.net/gh/YJGame/Riven-Lens@main/";

const IS_LOCAL =
  window.location.protocol === "file:" ||
  window.location.hostname === "localhost" ||
  window.location.hostname === "127.0.0.1" ||
  window.location.hostname === "::1";

const ICON_BASE = IS_LOCAL ? "../data/icons/" : `${REPO_CDN_BASE}data/icons/`;
const WS_ICON_BASE = IS_LOCAL ? "../assets/icons/worldstate/" : `${REPO_CDN_BASE}assets/icons/worldstate/`;

function maskIconHtml(file, small = false) {
  const cls = small ? "ui-mask-icon ui-mask-icon-sm" : "ui-mask-icon";
  return `<span class="${cls}" style="--icon-url:url('${ICON_BASE}${file}')" aria-hidden="true"></span>`;
}

function colorIconHtml(file, small = false, alt = "") {
  const cls = small ? "ui-icon ui-icon-sm" : "ui-icon";
  return `<img class="${cls}" src="${ICON_BASE}${file}" alt="${esc(alt)}" loading="lazy" />`;
}

function wsColorIconHtml(file, small = false, alt = "") {
  const cls = small ? "ui-icon ui-icon-sm" : "ui-icon";
  return `<img class="${cls}" src="${WS_ICON_BASE}${file}" alt="${esc(alt)}" loading="lazy" />`;
}

function hydrateStaticIcons() {
  document.querySelectorAll("[data-mask-icon]").forEach((el) => {
    const f = el.getAttribute("data-mask-icon");
    if (f) el.style.setProperty("--icon-url", `url('${ICON_BASE}${f}')`);
  });
  document.querySelectorAll("[data-color-icon]").forEach((el) => {
    const f = el.getAttribute("data-color-icon");
    if (f) el.setAttribute("src", `${ICON_BASE}${f}`);
  });
}

const RELIC_TIER_ICON = {
  Lith: "relic_lith.png",
  Meso: "relic_meso.png",
  Neo: "relic_neo.png",
  Axi: "relic_axi.png",
  Requiem: "relic_requiem.png",
};

const POLARITY_ICON_FILES = new Set([
  "madurai",
  "naramon",
  "penjaga",
  "umbra",
  "unairu",
  "vazarin",
  "zenurik",
]);

const MOD_CAT_CANON = {
  "warframe mod": ["战甲 Mod", "Warframe Mod"],
  "primary mod": ["主武器 Mod", "Primary Mod"],
  primary: ["主武器 Mod", "Primary Mod"],
  "rifle mod": ["步枪 Mod", "Rifle Mod"],
  "shotgun mod": ["霰弹枪 Mod", "Shotgun Mod"],
  "secondary mod": ["副武器 Mod", "Secondary Mod"],
  secondary: ["副武器 Mod", "Secondary Mod"],
  "melee mod": ["近战 Mod", "Melee Mod"],
  "stance mod": ["架势 Mod", "Stance Mod"],
  stance: ["架势 Mod", "Stance Mod"],
  "aura mod": ["光环 Mod", "Aura Mod"],
  "companion mod": ["同伴 Mod", "Companion Mod"],
  "sentinel mod": ["守护 Mod", "Sentinel Mod"],
  sentinel: ["守护 Mod", "Sentinel Mod"],
  "archwing mod": ["曲翼 Mod", "Archwing Mod"],
  "arch-gun mod": ["曲翼枪械 Mod", "Arch-Gun Mod"],
  "arch-melee mod": ["曲翼近战 Mod", "Arch-Melee Mod"],
  "necramech mod": ["殁世机甲 Mod", "Necramech Mod"],
  "parazon mod": ["灭骸之刃 Mod", "Parazon Mod"],
  "plexus mod": ["舰融 Mod", "Plexus Mod"],
  "k-drive mod": ["K式悬浮板 Mod", "K-Drive Mod"],
  "posture mod": ["爪姿 Mod", "Posture Mod"],
  "beast claws mod": ["野兽利爪 Mod", "Beast Claws Mod"],
  mod: ["通用 Mod", "General Mod"],
};

const RARITY_ZH = {
  Common: "普通",
  Uncommon: "罕见",
  Rare: "稀有",
  Legendary: "传奇",
};

function getModCategoryLabel(tp) {
  const key = String(tp || "").trim().toLowerCase();
  const pair = MOD_CAT_CANON[key];
  if (pair) return isEn() ? pair[1] : pair[0];
  return tp || (isEn() ? "Mod" : "通用 Mod");
}

function getModCategoryKey(tp) {
  const key = String(tp || "").trim().toLowerCase();
  const pair = MOD_CAT_CANON[key];
  return pair ? pair[1] : String(tp || "Mod").trim();
}

const ROUTES = ["worldstate", "builds", "codex", "relics", "manual", "download"];

const FISSURE_SORT_STORAGE_KEY = "rl_fissure_sort";
const FISSURE_TYPES_STORAGE_KEY = "rl_fissure_types";
const VALID_FISSURE_SORTS = ["tier", "expiry_asc", "expiry_desc", "mission"];
const THEME_STORAGE_KEY = "riven_lens_theme";
const LANG_STORAGE_KEY = "riven_lens_lang";
const VALID_THEMES = [
  "orokin_prime",
  "orokin_void",
  "corpus_cyber",
  "kuva_crimson",
  "jade_emerald",
  "obsidian_minimal",
  "paper_brutal",
];

const THEME_LABELS = {
  "zh-CN": {
    orokin_prime: "奥罗金尊金",
    orokin_void: "虚空紫金",
    corpus_cyber: "科普斯赛博",
    kuva_crimson: "赤毒绯红",
    jade_emerald: "翡翠幽绿",
    obsidian_minimal: "黑曜极简",
    paper_brutal: "复古纸刊",
  },
  "en-US": {
    orokin_prime: "Orokin Prime",
    orokin_void: "Orokin Void",
    corpus_cyber: "Corpus Cyber",
    kuva_crimson: "Kuva Crimson",
    jade_emerald: "Jade Emerald",
    obsidian_minimal: "Obsidian Minimal",
    paper_brutal: "Paper Brutal",
  },
};

const I18N = {
  "zh-CN": {
    nav_worldstate: "实时世界状态",
    nav_builds: "玩家固定配卡库",
    nav_codex: "资料图鉴",
    nav_relics: "遗物速查",
    nav_manual: "用户手册",
    brand_name: "裂罅透镜",
    brand_sub: "Warframe 实时状态与配卡速查门户",
    badge_cycles_live: "6 大地区实时同步",
    badge_live_timers: "实时倒计时",
    ws_empty_title: "⏳ 世界状态快照尚未同步",
    ws_empty_body: "当前 ./worldstate.json 为初始占位骨架或暂无有效数据。启用仓库的 GitHub Actions 定时任务后，本页将自动展示虚空裂缝、虚空商人、仲裁与周常实时倒计时。",
    ws_all_hidden_title: "🙈 已隐藏全部模块",
    ws_all_hidden_body: "已隐藏全部模块，点击右上角「显示设置 ▾」重新开启需要查看的板块。",
    footer_brand: "裂罅透镜 (Riven Lens) · 零后端静态信息整合门户",
    footer_de: "Warframe 及相关游戏资料归 Digital Extremes Ltd. 所有",
    btn_download_desktop: "⬇ 桌面端 v3.0",
    btn_display_settings: "⚙ 显示设置 ▾",
    btn_refresh: "↻ 重新读取",
    pop_layout_title: "自定义显示与排版顺序",
    preset_all: "全部显示",
    preset_farm: "刷图精简",
    preset_weekly: "周常查缺",
    preset_reset: "重置默认排版",
    sec_cycles: "世界时间循环",
    sec_arbitration: "仲裁任务与排期",
    sec_weeklies: "本周周常（突击 / 执刑官 / 无尽回廊 / 深层与时光科研）",
    sec_fissures: "当前虚空裂缝",
    sec_invasions: "入侵任务",
    sec_bounties: "开放世界与集团赏金",
    sec_nightwave: "午夜电波",
    sec_baro: "虚空商人 (Baro Ki'Teer)",
    sec_resurgence: "Prime 重生 (瓦奇娅)",
    fissure_all: "全部",
    fissure_normal: "普通星图",
    fissure_steel: "钢铁之路",
    fissure_storm: "九重天虚空风暴",
    sort_tier: "按纪元分组（默认）",
    sort_asc: "剩余时间：少 → 多",
    sort_desc: "剩余时间：多 → 少",
    sort_mission: "按任务类型",
    mod_cycles: "🌍 世界时间循环",
    mod_arbitration: "⚖️ 当前仲裁 & 排期",
    mod_weeklies: "📅 本周周常",
    mod_fissures: "⚡ 虚空裂缝",
    mod_invasions: "⚔️ 入侵任务",
    mod_bounties: "🎯 赏金任务",
    mod_nightwave: "📻 午夜电波",
    mod_baro: "🪙 虚空商人 (Baro)",
    mod_resurgence: "✨ Prime 重生 (瓦奇娅)",
    btn_reset: "重置",
    builds_title: "玩家固定配卡库",
    builds_sub: "读取仓库社区模板库（战甲 / 同伴 / 武器 / 机甲 / 指挥官）",
    builds_search_ph: "中英文模糊搜索：战甲 / 流派 / Mod / 赋能 / 移植技能 / 备注...",
    btn_more_builds: "加载更多配卡",
    cat_all: "全部",
    cat_frame: "战甲",
    cat_primary: "主要武器",
    cat_secondary: "次要武器",
    cat_melee: "近战武器",
    cat_archwing: "空战武器",
    cat_companion: "同伴",
    cat_companion_weapon: "同伴武器",
    cat_necramech: "殁世机甲",
    cat_operator: "指挥官",
    codex_title: "资料图鉴",
    codex_sub: "材料速刷、Mod 获取、普通战甲与普通武器掉落出处",
    codex_resources: "材料",
    codex_mods: "Mod 获取",
    codex_warframes: "普通战甲",
    codex_weapons: "普通武器",
    codex_search_ph: "输入中英文名称、别名或掉落地点实时检索...",
    btn_more_codex: "加载更多条目",
    relics_title: "遗物速查",
    relics_sub: "遗物名 / Prime 部件双向模糊搜索，支持来源状态筛选与一键 Radshare 喊话",
    relic_st_all: "全部状态",
    relic_st_active: "常规在池",
    relic_st_tau: "Tau 永久",
    relic_st_rj: "九重天",
    relic_st_res: "Prime 重生",
    relic_st_baro: "奸商限定",
    relic_st_vaulted: "已入库",
    relics_search_ph: "搜遗物（如 古纪 A12 / Axi）或 Prime 部件（如 高斯 / Gauss / 蓝图）...",
    relic_tier_all: "全部纪元",
    tier_lith: "古纪 (Lith)",
    tier_meso: "前纪 (Meso)",
    tier_neo: "中纪 (Neo)",
    tier_axi: "后纪 (Axi)",
    tier_req: "安魂 (Requiem)",
    tier_van: "先锋 (Vanguard)",
    btn_more_relics: "加载更多遗物",
    dl_title: "桌面端下载",
    dl_loading: "正在获取 GitHub Releases 最新版本信息...",
    dl_refresh: "↻ 刷新版本",
    dl_github_link: "GitHub Release ↗",
  },
  "en-US": {
    nav_worldstate: "Worldstate",
    nav_builds: "Player Builds",
    nav_codex: "Codex",
    nav_relics: "Relics",
    nav_manual: "Manual",
    brand_name: "Riven Lens",
    brand_sub: "Warframe Live Status & Builds Hub",
    badge_cycles_live: "6 Regions Live",
    badge_live_timers: "Live Timers",
    ws_empty_title: "⏳ Worldstate Snapshot Not Synced",
    ws_empty_body: "./worldstate.json is currently a placeholder or empty. Once GitHub Actions syncs the live snapshot, Fissures, Baro, Arbitration, and Weeklies will appear automatically.",
    ws_all_hidden_title: "🙈 All Modules Hidden",
    ws_all_hidden_body: "All modules are hidden. Click Layout ▾ in the top-right toolbar to re-enable them.",
    footer_brand: "Riven Lens · Zero-Backend Static Portal",
    footer_de: "Warframe and related assets belong to Digital Extremes Ltd.",
    btn_download_desktop: "⬇ Desktop v3.0",
    btn_display_settings: "⚙ Layout ▾",
    btn_refresh: "↻ Refresh",
    pop_layout_title: "Customize Modules & Order",
    preset_all: "Show All",
    preset_farm: "Farm Focus",
    preset_weekly: "Weeklies",
    preset_reset: "Reset Layout",
    sec_cycles: "World Cycles",
    sec_arbitration: "Arbitration & Schedule",
    sec_weeklies: "Weeklies (Sortie / Archon / Circuit / Archimedea)",
    sec_fissures: "Void Fissures",
    sec_invasions: "Invasions",
    sec_bounties: "Open-World & Syndicate Bounties",
    sec_nightwave: "Nightwave",
    sec_baro: "Void Trader (Baro Ki'Teer)",
    sec_resurgence: "Prime Resurgence (Varzia)",
    fissure_all: "All",
    fissure_normal: "Normal",
    fissure_steel: "Steel Path",
    fissure_storm: "Void Storm",
    sort_tier: "Group by Tier (Default)",
    sort_asc: "Time Left: Low → High",
    sort_desc: "Time Left: High → Low",
    sort_mission: "Group by Mission",
    mod_cycles: "🌍 World Cycles",
    mod_arbitration: "⚖️ Arbitration & Schedule",
    mod_weeklies: "📅 Weeklies",
    mod_fissures: "⚡ Void Fissures",
    mod_invasions: "⚔️ Invasions",
    mod_bounties: "🎯 Bounties",
    mod_nightwave: "📻 Nightwave",
    mod_baro: "🪙 Void Trader (Baro)",
    mod_resurgence: "✨ Prime Resurgence",
    btn_reset: "Reset",
    builds_title: "Player Builds",
    builds_sub: "Community build library (Warframes / Weapons / Companions / Necramechs / Operator)",
    builds_search_ph: "Search Warframe / build / Mod / Arcane / Helminth / notes...",
    btn_more_builds: "Load More Builds",
    cat_all: "All",
    cat_frame: "Warframes",
    cat_primary: "Primary",
    cat_secondary: "Secondary",
    cat_melee: "Melee",
    cat_archwing: "Archwing",
    cat_companion: "Companions",
    cat_companion_weapon: "Companion Weapons",
    cat_necramech: "Necramechs",
    cat_operator: "Operator",
    codex_title: "Codex",
    codex_sub: "Resource farming, Mod drops, and standard Warframe & Weapon sources",
    codex_resources: "Resources",
    codex_mods: "Mods",
    codex_warframes: "Warframes",
    codex_weapons: "Weapons",
    codex_search_ph: "Search by name, alias, or drop location...",
    btn_more_codex: "Load More",
    relics_title: "Relic Lookup",
    relics_sub: "Search by Relic name or Prime part, filter by status, and copy Radshare messages",
    relic_st_all: "All",
    relic_st_active: "Active",
    relic_st_tau: "Tau Permanent",
    relic_st_rj: "Railjack",
    relic_st_res: "Resurgence",
    relic_st_baro: "Baro",
    relic_st_vaulted: "Vaulted",
    relics_search_ph: "Search Relic (e.g. Lith A12 / Axi) or Prime part (e.g. Gauss / Blueprint)...",
    relic_tier_all: "All Tiers",
    tier_lith: "Lith",
    tier_meso: "Meso",
    tier_neo: "Neo",
    tier_axi: "Axi",
    tier_req: "Requiem",
    tier_van: "Vanguard",
    btn_more_relics: "Load More Relics",
    dl_title: "Desktop Downloads",
    dl_loading: "Fetching latest GitHub Releases metadata...",
    dl_refresh: "↻ Refresh",
    dl_github_link: "GitHub Release ↗",
  },
};

function loadSavedTheme() {
  try {
    const v = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (v && VALID_THEMES.includes(v)) return v;
  } catch {}
  return "orokin_prime";
}

function loadSavedLang() {
  try {
    const v = window.localStorage.getItem(LANG_STORAGE_KEY);
    if (v === "en-US" || v === "zh-CN") return v;
  } catch {}
  return "zh-CN";
}

function t(key) {
  const dict = I18N[state.lang] || I18N["zh-CN"];
  return dict[key] || I18N["zh-CN"][key] || key;
}

function isEn() {
  return state.lang === "en-US";
}

/**
 * 统一双语字段取值：
 * - zh 模式优先 zhVal，缺失回退 enVal
 * - en 模式严格优先 enVal，仅当 enVal 为空时回退 zhVal
 */
function pickLang(zhVal, enVal) {
  const z = zhVal === undefined || zhVal === null ? "" : String(zhVal).trim();
  const e = enVal === undefined || enVal === null ? "" : String(enVal).trim();
  return isEn() ? (e || z) : (z || e);
}

const WS_LAYOUT_STORAGE_KEY = "riven_lens_ws_layout";
const WS_SECTIONS_LEGACY_KEY = "riven_lens_ws_sections";
const DEFAULT_WS_ORDER = [
  "cycles",
  "arbitration",
  "weeklies",
  "fissures",
  "invasions",
  "bounties",
  "nightwave",
  "baro",
  "resurgence",
];
const DEFAULT_WS_SECTIONS = {
  cycles: true,
  arbitration: true,
  weeklies: true,
  fissures: true,
  invasions: true,
  bounties: true,
  nightwave: true,
  baro: true,
  resurgence: true,
};
const WS_MODULE_LABELS = {
  cycles: "🌍 世界时间循环",
  arbitration: "⚖️ 当前仲裁 & 排期",
  weeklies: "📅 本周周常",
  fissures: "⚡ 虚空裂缝",
  invasions: "⚔️ 入侵任务",
  bounties: "🎯 赏金任务",
  nightwave: "📻 午夜电波",
  baro: "🪙 虚空商人 (Baro)",
  resurgence: "✨ Prime 重生 (瓦奇娅)",
};

function normalizeWsOrder(arr) {
  const out = [];
  if (Array.isArray(arr)) {
    for (const k of arr) {
      if (DEFAULT_WS_ORDER.includes(k) && !out.includes(k)) out.push(k);
    }
  }
  for (const k of DEFAULT_WS_ORDER) {
    if (!out.includes(k)) out.push(k);
  }
  return out;
}

function loadSavedWsLayout() {
  const sections = { ...DEFAULT_WS_SECTIONS };
  let order = [...DEFAULT_WS_ORDER];
  try {
    const rawNew = window.localStorage.getItem(WS_LAYOUT_STORAGE_KEY);
    if (rawNew) {
      const parsed = JSON.parse(rawNew);
      if (parsed && typeof parsed === "object") {
        if (Array.isArray(parsed.order)) order = normalizeWsOrder(parsed.order);
        if (parsed.sections && typeof parsed.sections === "object") {
          for (const k of DEFAULT_WS_ORDER) {
            if (typeof parsed.sections[k] === "boolean") sections[k] = parsed.sections[k];
          }
        }
        return { order, sections };
      }
    }
    // 兼容读取旧版仅显隐配置键名
    const rawOld = window.localStorage.getItem(WS_SECTIONS_LEGACY_KEY);
    if (rawOld) {
      const parsed = JSON.parse(rawOld);
      if (parsed && typeof parsed === "object") {
        for (const k of DEFAULT_WS_ORDER) {
          if (typeof parsed[k] === "boolean") sections[k] = parsed[k];
        }
      }
    }
  } catch {
    // ignore storage errors
  }
  return { order, sections };
}

function saveWsLayout() {
  try {
    window.localStorage.setItem(
      WS_LAYOUT_STORAGE_KEY,
      JSON.stringify({ order: state.wsOrder, sections: state.wsSections })
    );
  } catch {
    // ignore storage errors
  }
}

function loadSavedFissureSort() {
  try {
    const saved = window.localStorage.getItem(FISSURE_SORT_STORAGE_KEY);
    if (saved && VALID_FISSURE_SORTS.includes(saved)) return saved;
  } catch {
    // ignore storage errors
  }
  return "tier";
}

function loadSavedFissureTypes() {
  try {
    const raw = window.localStorage.getItem(FISSURE_TYPES_STORAGE_KEY);
    if (raw) {
      const arr = JSON.parse(raw);
      if (Array.isArray(arr)) {
        return new Set(arr.map((x) => String(x || "").trim()).filter(Boolean));
      }
    }
  } catch {
    // ignore storage errors
  }
  return new Set();
}

function saveFissureTypes() {
  try {
    window.localStorage.setItem(FISSURE_TYPES_STORAGE_KEY, JSON.stringify([...state.wsFissureTypes]));
  } catch {
    // ignore storage errors
  }
}

const _initialWsLayout = loadSavedWsLayout();

const state = {
  route: "worldstate",
  theme: loadSavedTheme(),
  lang: loadSavedLang(),
  wsData: null,
  wsFetchFailed: false,
  wsFetchError: "",
  baroCatalog: null,
  wsFissureMode: "all",
  wsFissureTypes: loadSavedFissureTypes(),
  wsFissureSort: loadSavedFissureSort(),
  wsOrder: _initialWsLayout.order,
  wsSections: _initialWsLayout.sections,
  resurgenceRelicSet: new Set(),

  buildsLoaded: false,
  buildsAll: [],
  buildsFiltered: [],
  buildsGroups: [],
  buildsActiveTab: "all",
  buildsSelectedIdx: new Map(),
  buildsExpanded: new Set(),
  buildsLimit: 36,
  buildsCat: "all",
  buildsSearch: "",
  buildsFrame: "",
  buildsAuthor: "",

  codexSub: "resources",
  codexCache: {
    resources: null,
    mods: null,
    gear: null,
  },
  codexFiltered: [],
  codexLimit: 48,
  codexSearch: "",
  codexTag: "",

  dlData: null,
  dlFetchedAt: 0,
  dlIsFallback: false,
  dlLoading: false,

  relicsLoaded: false,
  relicsAll: [],
  relicOverrides: null,
  relicsFiltered: [],
  relicsLimit: 48,
  relicsStatus: "all",
  relicsTier: "",
  relicsSearch: "",
};

/* ==========================================================================
   工具函数
   ========================================================================== */

function esc(val) {
  if (val === null || val === undefined) return "";
  return String(val)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function debounce(fn, wait = 120) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), wait);
  };
}

let toastTimer = null;
function showToast(msg) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {
    el.hidden = true;
  }, 2200);
}

async function copyText(text) {
  try {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // fallback below
  }
  const ta = document.createElement("textarea");
  ta.value = text;
  ta.style.position = "fixed";
  ta.style.opacity = "0";
  document.body.appendChild(ta);
  ta.select();
  let ok = false;
  try {
    ok = document.execCommand("copy");
  } catch {
    ok = false;
  }
  document.body.removeChild(ta);
  return ok;
}

/**
 * 智能拉取仓库内 JSON 文件：
 * - 本地服务（localhost/127.0.0.1）：优先读 ../<relPath>（零 404，即时反映本地文件）
 * - 线上 GitHub Pages：走 jsDelivr CDN + GitHub Raw 双源兜底
 */
async function fetchRepoJson(relPaths) {
  const paths = Array.isArray(relPaths) ? relPaths : [relPaths];
  const candidates = [];

  if (IS_LOCAL) {
    for (const p of paths) {
      candidates.push(`../${p.replace(/^\/+/, "")}`);
    }
  } else {
    for (const p of paths) {
      const clean = p.replace(/^\/+/, "");
      candidates.push(`${REPO_RAW_BASE}${clean}`);
      candidates.push(`${REPO_CDN_BASE}${clean}`);
    }
  }

  let lastErr = null;
  for (const url of candidates) {
    try {
      const res = await fetch(url, { cache: "no-cache" });
      if (res.ok) {
        return await res.json();
      }
      lastErr = new Error(`HTTP ${res.status} (${url})`);
    } catch (err) {
      lastErr = err;
    }
  }
  throw lastErr || new Error("无法加载数据文件");
}

function matchTokens(haystack, query) {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  const tokens = q.split(/\s+/).filter(Boolean);
  const text = haystack.toLowerCase();
  return tokens.every((t) => text.includes(t));
}

function formatDuration(ms) {
  if (!Number.isFinite(ms)) return "--:--";
  if (ms <= 0) return isEn() ? "Ended" : "已结束";
  const totalSec = Math.floor(ms / 1000);
  const d = Math.floor(totalSec / 86400);
  const h = Math.floor((totalSec % 86400) / 3600);
  const m = Math.floor((totalSec % 3600) / 60);
  const s = totalSec % 60;
  const pad = (n) => String(n).padStart(2, "0");
  if (d > 0) return `${d}d ${pad(h)}:${pad(m)}:${pad(s)}`;
  if (h > 0) return `${pad(h)}:${pad(m)}:${pad(s)}`;
  return `${pad(m)}:${pad(s)}`;
}

/* ==========================================================================
   1. 实时世界状态
   ========================================================================== */

const TIER_ORDER = {
  Lith: 1,
  古纪: 1,
  Meso: 2,
  前纪: 2,
  Neo: 3,
  中纪: 3,
  Axi: 4,
  后纪: 4,
  Requiem: 5,
  安魂: 5,
  Omnia: 6,
  全能: 6,
};

const TIER_ZH_MAP = {
  Lith: "古纪 (Lith)",
  Meso: "前纪 (Meso)",
  Neo: "中纪 (Neo)",
  Axi: "后纪 (Axi)",
  Requiem: "安魂 (Requiem)",
  Omnia: "全能 (Omnia)",
};

const PLANET_ZH_MAP = {
  Mercury: "水星",
  Venus: "金星",
  Earth: "地球",
  Lua: "月球",
  Mars: "火星",
  Phobos: "火卫一",
  Deimos: "火卫二",
  Ceres: "谷神星",
  Jupiter: "木星",
  Europa: "欧罗巴",
  Saturn: "土星",
  Uranus: "天王星",
  Neptune: "海王星",
  Pluto: "冥王星",
  Sedna: "赛德娜",
  Eris: "阋神星",
  Void: "虚空",
  "Kuva Fortress": "赤毒要塞",
  Zariman: "扎里曼",
  "Veil Proxima": "面纱比邻星",
  "Earth Proxima": "地球比邻星",
  "Venus Proxima": "金星比邻星",
  "Saturn Proxima": "土星比邻星",
  "Neptune Proxima": "海王星比邻星",
  "Pluto Proxima": "冥王星比邻星",
};

const MISSION_EN_TO_ZH = {
  Excavation: "挖掘",
  "Dark Sector Excavation": "黑暗地带挖掘",
  Survival: "生存",
  "Dark Sector Survival": "黑暗地带生存",
  Defense: "防御",
  "Dark Sector Defense": "黑暗地带防御",
  "Mobile Defense": "移动防御",
  Interception: "拦截",
  Disruption: "中断",
  Defection: "叛逃",
  "Infested Salvage": "Infested 资源回收",
  "Void Cascade": "虚空覆涌",
  "Void Flood": "虚空洪流",
  "Void Armageddon": "虚空决战",
  Alchemy: "炼金",
  Capture: "捕获",
  Extermination: "歼灭",
  Exterminate: "歼灭",
  Sabotage: "破坏",
  Spy: "间谍",
  Rescue: "救援",
  Assassination: "刺杀",
  Assault: "强袭",
  Hijack: "劫持",
  Hive: "清巢",
  Skirmish: "前哨战",
  Volatile: "爆发",
  Orphix: "奥菲斯",
  Convoy_defense: "护送防御",
  "Convoy Defense": "护送防御",
};

const BARO_INTERNAL_ZH = {
  WeaponMeleeFactionDamageGrineerExpert: "灭亡 Grineer Prime",
  WeaponMeleeFactionDamageCorpusExpert: "灭亡 Corpus Prime",
  WeaponMeleeFactionDamageInfestedExpert: "灭亡 Infested Prime",
  WeaponMeleeFactionDamageCorruptedExpert: "灭亡堕落者 Prime",
  WeaponMeleeRangeIncModExpert: "剑风 Prime",
  WeaponMeleeDamageModExpert: "压迫点 Prime",
  WeaponMeleeHeavyImpactModExpert: "重创 Prime",
  WeaponCritChanceModBeginnerExpert: "致命一击 Prime",
  WeaponPistolConvertAmmoModExpert: "手枪弹药转换 Prime",
  WeaponRifleConvertAmmoModExpert: "步枪弹药转换 Prime",
  WeaponShotgunConvertAmmoModExpert: "霰弹枪弹药转换 Prime",
  WeaponPistolFactionDamageInfestedExpert: "驱逐 Infested Prime",
  WeaponPistolFactionDamageGrineerExpert: "驱逐 Grineer Prime",
  WeaponPistolFactionDamageCorpusExpert: "驱逐 Corpus Prime",
  WeaponPistolFactionDamageCorruptedExpert: "驱逐堕落者 Prime",
  PrimedWeaponFactionDamageGrineer: "歧视 Grineer Prime",
  PrimedWeaponFactionDamageCorpus: "歧视 Corpus Prime",
  PrimedWeaponFactionDamageInfested: "歧视 Infested Prime",
  PrimedWeaponFactionDamageCorrupted: "歧视堕落者 Prime",
  WeaponDamageAmountModExpert: "抵近射击 Prime",
  WeaponReloadSpeedModExpert: "战术上膛 Prime",
  WeaponElectricityDamageModExpert: "充能弹头 Prime",
  WeaponFreezeDamageModExpert: "低温弹头 Prime",
  WeaponFireDamageModExpert: "火焰装填 Prime",
  WeaponEventSlashDamageMod: "活动切割卡",
  ElectEventShotgunMod: "电冲弹药",
  ElectEventPistolMod: "电流震击",
  ElectEventRifleMod: "高压电流",
  ElectEventMeleeMod: "伏打电能",
  PrismaMachete: "棱晶马谢特砍刀",
  PrismaSkana: "棱晶空刃",
  PrismaGrakata: "棱晶葛拉卡达",
  PrismaGorgon: "棱晶蛇发女妖",
  PrismaAngstrum: "棱晶安格斯壮",
  PrismaTwinGremlins: "棱晶双子小精灵",
  PrismaObex: "棱晶奥比克斯",
  PrismaShade: "棱晶阴影",
  SolsticeTnArmorCurveA: "冬至曲纹护甲",
  SolsticeBaroCape: "冬至奸商披饰",
  VTHornSkullScarf: "虚空角骨披饰",
  PlushyDesertSkate: "沙漠鳐鱼玩偶",
  PlushySunMonsterCommon: "太阳神兽玩偶",
  PlushyMoonMonsterCommon: "月亮神兽玩偶",
  PlushyBaro: "Baro 奸商玩偶",
  PlushyInaros: "Inaros 玩偶",
  PlushyNecraLoid: "洛德机甲玩偶",
};

const WARFRAME_CIRCUIT_ZH = {
  Excalibur: "Excalibur (圣剑)",
  Trinity: "Trinity (奶妈)",
  Ember: "Ember (火鸡)",
  Loki: "Loki (洛基)",
  Mag: "Mag (磁力)",
  Rhino: "Rhino (犀牛)",
  Ash: "Ash (灰烬)",
  Frost: "Frost (冰队)",
  Nyx: "Nyx (灵能)",
  Saryn: "Saryn (毒妈)",
  Vauban: "Vauban (工程)",
  Nova: "Nova (诺娃)",
  Nekros: "Nekros (摸尸)",
  Valkyr: "Valkyr (瓦尔基里)",
  Oberon: "Oberon (奥伯)",
  Hydroid: "Hydroid (水男)",
  Mirage: "Mirage (小丑)",
  Limbo: "Limbo (灵薄狱)",
  Mesa: "Mesa (女枪)",
  Chroma: "Chroma (龙甲)",
  Atlas: "Atlas (土甲)",
  Ivara: "Ivara (弓妹)",
  Inaros: "Inaros (沙甲)",
  Titania: "Titania (蝶妹)",
  Nidus: "Nidus (蛆甲)",
  Octavia: "Octavia (音妈)",
  Harrow: "Harrow (主教)",
  Gara: "Gara (玻璃甲)",
  Khora: "Khora (猫甲)",
  Revenant: "Revenant (不死鸟)",
  Garuda: "Garuda (血妈)",
  Baruuk: "Baruuk (武僧)",
  Hildryn: "Hildryn (盾姐)",
};

const EXTRA_ARCH_VAR_ZH = {
  InfectedWounds: { name_zh: "感染创伤", desc_zh: "每次受到伤害时，都会陷入毒素异常状态。" },
  "Infected Wounds": { name_zh: "感染创伤", desc_zh: "每次受到伤害时，都会陷入毒素异常状态。" },
  DullBlades: { name_zh: "钝化之刃", desc_zh: "近战连击获取几率降低 50%。" },
  "Dull Blades": { name_zh: "钝化之刃", desc_zh: "近战连击获取几率降低 50%。" },
};

const DUVIRI_NORMAL_WEEKS = [
  ["Excalibur (圣剑)", "Trinity (奶妈)", "Ember (火鸡)"],
  ["Loki (洛基)", "Mag (磁力)", "Rhino (犀牛)"],
  ["Ash (灰烬)", "Frost (冰队)", "Nyx (灵能)"],
  ["Saryn (毒妈)", "Vauban (工程)", "Nova (诺娃)"],
  ["Nekros (摸尸)", "Valkyr (瓦尔基里)", "Oberon (奥伯)"],
  ["Hydroid (水男)", "Mirage (小丑)", "Limbo (灵薄狱)"],
  ["Mesa (女枪)", "Chroma (龙甲)", "Atlas (土甲)"],
  ["Ivara (弓妹)", "Inaros (沙甲)", "Titania (蝶妹)"],
  ["Nidus (蛆甲)", "Octavia (音妈)", "Harrow (主教)"],
  ["Gara (玻璃甲)", "Khora (猫甲)", "Revenant (不死鸟)"],
  ["Garuda (血妈)", "Baruuk (武僧)", "Hildryn (盾姐)"],
];

const DUVIRI_SP_WEEKS = [
  ["布莱顿 (Braton)", "拉托 (Lato)", "空刃 (Skana)", "帕里斯 (Paris)", "苦无 (Kunai)"],
  ["野猪 (Boar)", "咖玛腕甲枪 (Gammacor)", "安格斯壮 (Angstrum)", "蛇发女妖 (Gorgon)", "安库 (Anku)"],
  ["玻之武杖 (Bo)", "拉特昂 (Latron)", "盗贼 (Furis)", "弗拉克斯 (Furax)", "斯特朗 (Strun)"],
  ["雷克斯 (Lex)", "执法者 (Magistar)", "螺钉步枪 (Boltor)", "野马 (Bronco)", "陶瓷匕首 (Ceramic Dagger)"],
  ["托里德 (Torid)", "双子毒囊 (Dual Toxocyst)", "恶脓双斧 (Dual Ichor)", "米特尔 (Miter)", "原子矿融炮 (Atomos)"],
  ["认知与冲击 (Ack & Brunt)", "月神 (Soma)", "瓦斯托 (Vasto)", "海波单剑 (Nami Solo)", "伯斯顿 (Burston)"],
  ["宰洛克 (Zylok)", "西伯利亚冰锤 (Sibear)", "恐惧 (Dread)", "绝望 (Despair)", "憎恨 (Hate)"],
  ["德拉 (Dera)", "锡斯特 (Cestra)", "翁 (Okina)", "席芭莉丝 (Sybaris)", "暗杀者 (Sicarus)"],
];

function computeFallbackCircuit() {
  // 基准锚点：2026-12-21T00:00:00Z 对应 Normal idx=3 (Saryn/Vauban/Nova), SP idx=7 (Dera/Cestra/Okina/Sybaris/Sicarus)
  const anchorMs = Date.UTC(2026, 11, 21, 0, 0, 0);
  const weekMs = 7 * 86400 * 1000;
  const nowMs = Date.now();
  const deltaWeeks = Math.floor((nowMs - anchorMs) / weekMs);
  const normIdx = ((3 + deltaWeeks) % DUVIRI_NORMAL_WEEKS.length + DUVIRI_NORMAL_WEEKS.length) % DUVIRI_NORMAL_WEEKS.length;
  const spIdx = ((7 + deltaWeeks) % DUVIRI_SP_WEEKS.length + DUVIRI_SP_WEEKS.length) % DUVIRI_SP_WEEKS.length;
  const nextResetMs = anchorMs + (deltaWeeks + 1) * weekMs;
  return {
    expiry: new Date(nextResetMs).toISOString(),
    normal: DUVIRI_NORMAL_WEEKS[normIdx],
    steel_path: DUVIRI_SP_WEEKS[spIdx],
  };
}

const PLANET_ZH_TO_EN = {
  水星: "Mercury", 金星: "Venus", 地球: "Earth", 月球: "Lua",
  火星: "Mars", 火卫一: "Phobos", 火卫二: "Deimos", 谷神星: "Ceres",
  木星: "Jupiter", 欧罗巴: "Europa", 土星: "Saturn", 天王星: "Uranus",
  海王星: "Neptune", 冥王星: "Pluto", 赛德娜: "Sedna", 阋神星: "Eris",
  虚空: "Void", 赤毒要塞: "Kuva Fortress", 扎里曼: "Zariman",
};

const MISSION_ZH_TO_EN = {
  捕获: "Capture", 歼灭: "Exterminate", 生存: "Survival", 防御: "Defense",
  移动防御: "Mobile Defense", 救援: "Rescue", 破坏: "Sabotage", 间谍: "Spy",
  拦截: "Interception", 挖掘: "Excavation", 中断: "Disruption", 强袭: "Assault",
  刺杀: "Assassination", 清巢: "Hive", 劫持: "Hijack", 叛逃: "Defection",
  虚空覆涌: "Void Cascade", 虚空洪流: "Void Flood", 虚空决战: "Void Armageddon",
  炼金: "Alchemy", 镜像防御: "Mirror Defense", 舞台防御: "Stage Defense",
  地狱净化: "Hell-Scrub", 传承种收割: "Legacyte Harvest", 前哨战: "Skirmish",
  爆发: "Volatile", 奥菲斯: "Orphix", 九重天虚空风暴: "Void Storm",
  护送防御: "Convoy Defense", 黑暗地带防御: "Dark Sector Defense",
  黑暗地带生存: "Dark Sector Survival", 黑暗地带挖掘: "Dark Sector Excavation",
  "Infested 资源回收": "Infested Salvage", 祭坛防御: "Shrine Defense",
};

const HUB_ZH_TO_EN = {
  "水星 · 拉伦达中继站": "Larunda Relay (Mercury)",
  "金星 · 维斯珀中继站": "Vesper Relay (Venus)",
  "地球 · 斯特拉塔中继站": "Strata Relay (Earth)",
  "土星 · 克罗尼亚中继站": "Kronia Relay (Saturn)",
  "欧罗巴 · 莱昂尼达斯中继站": "Leonidas Relay (Europa)",
  "冥王星 · 欧库斯中继站": "Orcus Relay (Pluto)",
  "阋神星 · 柯伊伯中继站": "Kuiper Relay (Eris)",
  "火星 · 玛鲁的市集": "Maroo's Bazaar (Mars)",
};

const INV_ITEM_ZH_TO_EN = [
  ["电磁力场装置", "Fieldron"],
  ["爆燃喷射器", "Detonite Injector"],
  ["突变原聚合物", "Mutagen Mass"],
  ["异融阿拉德 V 导航坐标", "Mutalist Alad V Nav Coordinate"],
  ["异融 Alad V 导航坐标", "Mutalist Alad V Nav Coordinate"],
  ["Orokin 反应堆蓝图", "Orokin Reactor Blueprint"],
  ["Orokin 催化剂蓝图", "Orokin Catalyst Blueprint"],
  ["Forma 蓝图", "Forma Blueprint"],
  ["特殊功能槽连接器蓝图", "Exilus Adapter Blueprint"],
];

const CYCLE_EN_NAMES = {
  cetus: "Cetus · Plains of Eidolon",
  vallis: "Orb Vallis · Fortuna",
  cambion: "Cambion Drift · Deimos",
  duviri: "Duviri",
  earth: "Earth",
  hollvania: "1999 · Höllvania",
};

const SYNDICATE_ZH_TO_EN = {
  "希图斯 · 夜灵平野": "Cetus · Plains of Eidolon",
  "福尔图纳 · 奥布山谷": "Fortuna · Orb Vallis",
  "魔胎之境 · 火卫二": "Cambion Drift · Deimos",
  "扎里曼 · 坚守者": "Zariman · The Holdfasts",
  "解剖圣所 · 科维兽": "Sanctum · Cavia",
  "1999 · 霍瓦尼亚六人组": "1999 · The Hex",
};

function fmtNodeByLang(str) {
  if (!str) return "";
  const s = String(str);
  if (!isEn()) return localizeNodeLabel(s);
  return s.replace(/\(([^()]+)\)/g, (full, inner) => {
    const en = PLANET_ZH_TO_EN[inner.trim()];
    return en ? `(${en})` : full;
  });
}

function fmtMissionByLang(str) {
  if (!str) return "";
  const s = String(str).trim();
  if (!isEn()) return localizeMissionType(s);
  if (MISSION_ZH_TO_EN[s]) return MISSION_ZH_TO_EN[s];
  return s;
}

function fmtHubByLang(str, fallbackEn = "Relay") {
  const s = String(str || "").trim();
  if (!isEn()) return s || "中继站";
  return HUB_ZH_TO_EN[s] || fmtNodeByLang(s) || fallbackEn;
}

function fmtInvasionDescByLang(str) {
  const s = String(str || "").trim();
  if (!isEn()) return s || "阵营入侵";
  if (s.includes("Corpus")) return "Corpus Siege";
  if (s.includes("Grineer")) return "Grineer Siege";
  if (s.includes("Infested")) return "Infested Outbreak";
  return "Invasion";
}

function fmtInvasionRewardByLang(str) {
  let s = String(str || "").trim();
  if (!isEn() || !s) return s;
  for (const [zh, en] of INV_ITEM_ZH_TO_EN) {
    s = s.split(zh).join(en);
  }
  return s;
}

function fmtCycleStateByLang(c) {
  const s = String(c.state_zh || "");
  if (!isEn()) return s;
  if (s.includes("黑夜（三傻）")) return "Night (Eidolon)";
  if (s.includes("白昼")) return "Day";
  if (s.includes("黑夜")) return "Night";
  if (s.includes("温暖")) return "Warm";
  if (s.includes("寒冷")) return "Cold";
  if (s.includes("Fass")) return "Fass";
  if (s.includes("Vome")) return "Vome";
  if (s.includes("喜悦")) return "Joy Spiral";
  if (s.includes("愤怒")) return "Anger Spiral";
  if (s.includes("嫉妒")) return "Envy Spiral";
  if (s.includes("悲伤")) return "Sorrow Spiral";
  if (s.includes("恐惧")) return "Fear Spiral";
  if (s.includes("春季")) return "Spring";
  if (s.includes("夏季")) return "Summer";
  if (s.includes("秋季")) return "Autumn";
  if (s.includes("冬季")) return "Winter";
  return s;
}

const INCARNON_ZH_TO_EN = {
  布莱顿: "Braton", 拉托: "Lato", 空刃: "Skana", 帕里斯: "Paris", 苦无: "Kunai",
  野猪: "Boar", 咖玛腕甲枪: "Gammacor", 安格斯壮: "Angstrum", 蛇发女妖: "Gorgon", 安库: "Anku",
  玻之武杖: "Bo", 拉特昂: "Latron", 盗贼: "Furis", 弗拉克斯: "Furax", 斯特朗: "Strun",
  雷克斯: "Lex", 执法者: "Magistar", 螺钉步枪: "Boltor", 野马: "Bronco", 陶瓷匕首: "Ceramic Dagger",
  托里德: "Torid", 双子毒囊: "Dual Toxocyst", 恶脓双斧: "Dual Ichor", 米特尔: "Miter", 原子矿融炮: "Atomos",
  "认知与冲击": "Ack & Brunt", 月神: "Soma", 瓦斯托: "Vasto", 海波单剑: "Nami Solo", 伯斯顿: "Burston",
  宰洛克: "Zylok", 西伯利亚冰锤: "Sibear", 恐惧: "Dread", 绝望: "Despair", 憎恨: "Hate",
  德拉: "Dera", 锡斯特: "Cestra", 翁: "Okina", 席芭莉丝: "Sybaris", 暗杀者: "Sicarus",
};

const BOSS_ZH_TO_EN = {
  "执刑官 · 欺谋狼主 (Amar)": "Archon Amar",
  "执刑官 · 诡文枭主 (Boreal)": "Archon Boreal",
  "执刑官 · 混沌蛇主 (Nira)": "Archon Nira",
  "Lech Kril 中尉": "Lt. Lech Kril",
  "Sargas Ruk 将军": "General Sargas Ruk",
  "Vay Hek 委员": "Councilor Vay Hek",
  堕落沃尔: "Corrupted Vor",
  鬣狗群: "Hyena Pack",
  豺狼: "Jackal",
  猛禽: "Raptor",
};

const FACTION_ZH_TO_EN = {
  低语者: "The Murmur",
  炽蛇军: "Scaldra",
  科腐者: "Techrot",
  堕落者: "Corrupted",
};

const RES_CAT_ZH_TO_EN = {
  稀有掉落: "Rare Drop",
  星图基础: "Star Chart",
  开放世界: "Open World",
  航道星舰: "Railjack",
  扎里曼与双衍王境: "Zariman & Duviri",
  "特殊/活动": "Special / Event",
  "商店/氏族": "Market / Clan",
  解剖圣所: "Sanctum",
  "1999 霍瓦尼亚": "1999 Höllvania",
};

const GEAR_SRC_ZH_TO_EN = {
  "星图/掉落": "Star Chart / Drop",
  道场实验室: "Clan Dojo",
  "声望/赏金": "Syndicate / Bounty",
  商店蓝图: "Market Blueprint",
  系列任务: "Quest",
  "任务/系列任务": "Quest",
  "刺杀/Boss": "Assassination",
  "氏族/道场": "Clan Dojo",
  "遗物/虚空": "Void / Relic",
  "活动/限定": "Event / Special",
  "九重天/航道星舰": "Railjack",
  "开放世界": "Open World",
};

function fmtBossByLang(str) {
  const s = String(str || "").trim();
  if (!isEn()) return s;
  return BOSS_ZH_TO_EN[s] || s;
}

function fmtFactionByLang(str) {
  const s = String(str || "").trim();
  if (!isEn()) return s;
  return FACTION_ZH_TO_EN[s] || s;
}

function fmtResCatByLang(str) {
  const s = String(str || "").trim();
  if (!isEn()) return s || "材料";
  return RES_CAT_ZH_TO_EN[s] || s || "Resource";
}

function fmtGearSrcByLang(str) {
  const s = String(str || "").trim();
  if (!isEn()) return s || "获取途径";
  return GEAR_SRC_ZH_TO_EN[s] || s || "Source";
}

function fmtCircuitItemByLang(str) {
  const s = String(str || "").trim();
  if (!isEn()) return s;
  if (INCARNON_ZH_TO_EN[s]) return INCARNON_ZH_TO_EN[s];
  // "Saryn (毒妈)" -> "Saryn"; "德拉 (Dera)" -> "Dera"
  const mEnParen = s.match(/\(([A-Za-z0-9 &'\-]+)\)$/);
  if (mEnParen) return mEnParen[1].trim();
  const mEnHead = s.match(/^([A-Za-z0-9 &'\-]+)\s*\(/);
  if (mEnHead) return mEnHead[1].trim();
  return s;
}

function localizeNodeLabel(str) {
  if (!str) return "";
  return String(str).replace(/\(([^()]+)\)/g, (full, inner) => {
    const zh = PLANET_ZH_MAP[inner.trim()];
    return zh ? `(${zh})` : full;
  });
}

function localizeMissionType(str) {
  if (!str) return "";
  const s = String(str).trim();
  return MISSION_EN_TO_ZH[s] || s;
}

function localizeBaroItem(rawName) {
  const s = String(rawName || "").trim();
  if (!s) return "";
  if (BARO_INTERNAL_ZH[s]) return BARO_INTERNAL_ZH[s];

  // 遗物内部名如 T4VoidProjectionPBronze -> 后纪 P 遗物
  const relicMatch = s.match(/^T([1-4])VoidProjection([A-Z]\d*)(?:Bronze|Silver|Gold)?$/i);
  if (relicMatch) {
    const tierZh = { "1": "古纪", "2": "前纪", "3": "中纪", "4": "后纪" }[relicMatch[1]] || "虚空";
    return `${tierZh} ${relicMatch[2].toUpperCase()} 遗物`;
  }

  // 拆驼峰查 baro_catalog.json 的 zh_overrides
  const spaced = s
    .replace(/([a-z0-9])([A-Z])/g, "$1 $2")
    .replace(/([A-Z]+)([A-Z][a-z])/g, "$1 $2")
    .replace(/_/g, " ")
    .trim();
  const key = spaced.toLowerCase();
  const zhMap = state.baroCatalog?.zh_overrides;
  if (zhMap && zhMap[key]) return zhMap[key];

  // 兜底清洗 DE 内部驼峰类名
  const isPrimed = /Expert$/i.test(s) || /^Primed/i.test(s);
  let cleaned = spaced
    .replace(/^Weapon\s+/i, "")
    .replace(/^Tn\s+/i, "")
    .replace(/^VT\s+/i, "虚空 ")
    .replace(/^Plushy\s+/i, "玩偶 · ")
    .replace(/\s+Mod\s+Expert$/i, "")
    .replace(/\s+Expert$/i, "")
    .replace(/\s+Mod$/i, "")
    .replace(/^Primed\s+/i, "")
    .trim();
  if (!cleaned) cleaned = spaced;
  return isPrimed && !/Prime/i.test(cleaned) ? `${cleaned} Prime` : cleaned;
}

const WS_LAST_FISSURES_KEY = "riven_lens_ws_last_fissures";

function saveLastFissures(fissures, updatedAt) {
  try {
    if (Array.isArray(fissures) && fissures.length > 0) {
      window.localStorage.setItem(
        WS_LAST_FISSURES_KEY,
        JSON.stringify({ fissures, updated_at: updatedAt || "" })
      );
    }
  } catch {}
}

function loadLastFissures() {
  try {
    const raw = window.localStorage.getItem(WS_LAST_FISSURES_KEY);
    if (!raw) return null;
    const obj = JSON.parse(raw);
    if (obj && Array.isArray(obj.fissures) && obj.fissures.length > 0) return obj;
  } catch {}
  return null;
}

function formatTimestampYMDHMS(isoStr) {
  if (!isoStr) return "";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (x) => String(x).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

function updateGlobalDataStatusBar() {
  const bar = document.getElementById("globalDataStatusBar");
  const textEl = document.getElementById("globalDataStatusText");
  if (!bar || !textEl) return;

  const d = state.wsData;
  const tsIso = (d && (d.updated_at || d._fissures_retained_at)) || "";
  const tsFormatted = formatTimestampYMDHMS(tsIso);
  const hasSnapshot = Boolean(d && d.status !== "placeholder" && tsFormatted);

  bar.classList.remove("is-ok", "is-warn", "is-error");

  if (state.wsFetchFailed) {
    bar.classList.add("is-error");
    if (hasSnapshot) {
      textEl.textContent = isEn()
        ? `Fetch failed (showing cached snapshot) · Last fetched: ${tsFormatted}`
        : `读取失败（展示历史快照） · 上次读取数据：${tsFormatted}`;
    } else {
      textEl.textContent = isEn()
        ? "Fetch failed (no data)"
        : "读取失败（无数据）";
    }
    return;
  }

  if (hasSnapshot) {
    bar.classList.add("is-ok");
    textEl.textContent = isEn()
      ? `Last fetched: ${tsFormatted}`
      : `上次读取数据：${tsFormatted}`;
    return;
  }

  bar.classList.add("is-warn");
  textEl.textContent = isEn() ? "Last fetched: No data" : "上次读取数据：无数据";
}

async function loadWorldstate() {
  const metaLine = document.getElementById("wsMetaLine");
  const notice = document.getElementById("wsEmptyNotice");
  const prevData = state.wsData;
  const cachedFissuresObj = loadLastFissures();
  try {
    if (!state.baroCatalog) {
      fetchRepoJson("data/baro_catalog.json")
        .then((bc) => {
          state.baroCatalog = bc;
          if (state.wsData) {
            renderBaroCard(state.wsData);
            renderResurgenceCard(state.wsData);
            applyWsLayout();
          }
        })
        .catch(() => {});
    }

    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timeoutId = controller ? setTimeout(() => controller.abort(), 12000) : null;
    let res;
    try {
      res = await fetch(`./worldstate.json?t=${Date.now()}`, {
        cache: "no-cache",
        ...(controller ? { signal: controller.signal } : {}),
      });
    } finally {
      if (timeoutId) clearTimeout(timeoutId);
    }
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    // 若新快照中 fissures 为空，保持已有/本地缓存的 fissures，直到拉取到非空数据再覆盖
    if (Array.isArray(data.fissures) && data.fissures.length > 0) {
      saveLastFissures(data.fissures, data.updated_at);
    } else if (prevData && Array.isArray(prevData.fissures) && prevData.fissures.length > 0) {
      data.fissures = prevData.fissures;
      data._fissures_retained = true;
    } else if (cachedFissuresObj) {
      data.fissures = cachedFissuresObj.fissures;
      data._fissures_retained = true;
      data._fissures_retained_at = cachedFissuresObj.updated_at;
    }

    state.wsData = data;
    state.wsFetchFailed = false;
    state.wsFetchError = "";

    const isPlaceholder =
      !data ||
      data.status === "placeholder" ||
      (!data.updated_at &&
        (!Array.isArray(data.fissures) || data.fissures.length === 0) &&
        !(data.arbitration && data.arbitration.node));

    notice.hidden = !isPlaceholder;
    if (isPlaceholder) {
      metaLine.textContent = isEn()
        ? "Last fetched: No data (placeholder snapshot)"
        : "上次读取数据：无数据（当前为占位骨架）";
    } else {
      const ts = formatTimestampYMDHMS(data.updated_at) || (isEn() ? "No data" : "无数据");
      metaLine.textContent = isEn()
        ? `Last synced: ${ts} · Source: ${data.source || "GitHub Actions"}`
        : `最近同步：${ts} · 来源：${data.source || "GitHub Actions"}`;
    }

    // 同步 Prime 重生在售遗物集合给遗物速查视图
    state.resurgenceRelicSet = new Set(
      (data?.vault_trader?.active_relics || []).map((x) => String(x).toLowerCase())
    );

    updateGlobalDataStatusBar();
    renderWorldstate();
  } catch (err) {
    state.wsFetchFailed = true;
    state.wsFetchError = err && err.name === "AbortError" ? (isEn() ? "Timeout" : "请求超时") : (err?.message || "Unknown error");
    // 拉取失败时保持原有数据，直到拉取到新数据再覆盖
    if (prevData) {
      state.wsData = prevData;
      notice.hidden = true;
      metaLine.textContent = isEn()
        ? `Fetch failed (${state.wsFetchError}), showing cached snapshot`
        : `读取失败（展示历史快照 · ${state.wsFetchError}）`;
    } else if (cachedFissuresObj) {
      state.wsData = {
        updated_at: cachedFissuresObj.updated_at,
        fissures: cachedFissuresObj.fissures,
        _fissures_retained: true,
        _fissures_retained_at: cachedFissuresObj.updated_at,
      };
      notice.hidden = true;
      metaLine.textContent = isEn()
        ? `Fetch failed (${state.wsFetchError}), showing cached snapshot`
        : `读取失败（展示历史快照 · ${state.wsFetchError}）`;
    } else {
      state.wsData = null;
      notice.hidden = false;
      metaLine.textContent = isEn()
        ? `Fetch failed (no data · ${state.wsFetchError})`
        : `读取失败（无数据 · ${state.wsFetchError}）`;
    }
    updateGlobalDataStatusBar();
    renderWorldstate();
  }
}

const WS_CARD_ID_MAP = {
  cycles: "wsCyclesCard",
  arbitration: "wsArbyCard",
  weeklies: "wsWeeklyCard",
  fissures: "wsFissuresCard",
  invasions: "wsInvasionsCard",
  bounties: "wsBountiesCard",
  nightwave: "wsNightwaveCard",
  baro: "wsBaroCard",
  resurgence: "wsResurgenceCard",
};

function applyTheme(themeId) {
  const valid = VALID_THEMES.includes(themeId) ? themeId : "orokin_prime";
  state.theme = valid;
  document.documentElement.dataset.theme = valid;
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, valid);
  } catch {}
  const sel = document.getElementById("theme-select");
  if (sel && sel.value !== valid) sel.value = valid;
}

function applyLanguage(lang) {
  state.lang = lang === "en-US" ? "en-US" : "zh-CN";
  document.documentElement.lang = state.lang;
  document.title = isEn() ? "Riven Lens · Warframe Info Portal" : "裂罅透镜 (Riven Lens) · 信息整合门户";
  try {
    window.localStorage.setItem(LANG_STORAGE_KEY, state.lang);
  } catch {}

  document.querySelectorAll("[data-i18n]").forEach((el) => {
    const key = el.getAttribute("data-i18n");
    if (key) el.textContent = t(key);
  });

  document.querySelectorAll("[data-i18n-placeholder]").forEach((el) => {
    const key = el.getAttribute("data-i18n-placeholder");
    if (key) el.setAttribute("placeholder", t(key));
  });

  document.querySelectorAll("[data-lang-block]").forEach((el) => {
    const blockLang = el.getAttribute("data-lang-block");
    el.hidden = (blockLang === "en") !== isEn();
  });

  const themeSel = document.getElementById("theme-select");
  if (themeSel) {
    const labels = THEME_LABELS[state.lang] || THEME_LABELS["zh-CN"];
    themeSel.querySelectorAll("option").forEach((opt) => {
      if (labels[opt.value]) opt.textContent = labels[opt.value];
    });
  }

  const langBtn = document.getElementById("lang-toggle");
  if (langBtn) langBtn.textContent = isEn() ? "中文" : "EN";

  // 立即重绘当前视图（零重复 fetch，保留倒计时）
  updateGlobalDataStatusBar();
  if (state.wsData) {
    const metaLine = document.getElementById("wsMetaLine");
    if (metaLine && !state.wsFetchFailed && state.wsData.updated_at) {
      const ts = formatTimestampYMDHMS(state.wsData.updated_at) || (isEn() ? "No data" : "无数据");
      metaLine.textContent = isEn()
        ? `Last synced: ${ts} · Source: ${state.wsData.source || "GitHub Actions"}`
        : `最近同步：${ts} · 来源：${state.wsData.source || "GitHub Actions"}`;
    }
    renderWorldstate();
  } else applyWsLayout();
  if (state.buildsLoaded) {
    updateBuildsMetaLine();
    populateBuildFilters();
    renderBuilds();
  }
  if (state.codexFiltered.length) {
    populateCodexTags();
    renderCodex();
  }
  if (state.relicsLoaded) {
    renderAyaBanner();
    renderRelics();
  }
  if (state.dlData) {
    renderDownloads();
  }
}

function renderWsSettingsList() {
  const listEl = document.getElementById("wsSettingsList");
  if (!listEl) return;
  const ord = state.wsOrder;
  listEl.innerHTML = ord
    .map((key, idx) => {
      const checked = state.wsSections[key] ? " checked" : "";
      const upDisabled = idx === 0 ? " disabled" : "";
      const downDisabled = idx === ord.length - 1 ? " disabled" : "";
      const label = t(`mod_${key}`) || WS_MODULE_LABELS[key] || key;
      return `
        <div class="ws-check-row">
          <label class="ws-check-item">
            <input type="checkbox" data-ws-sec="${esc(key)}"${checked} />
            <span>${esc(label)}</span>
          </label>
          <span class="ws-move-btns">
            <button type="button" class="ws-move-btn" data-ws-move="${esc(key)}" data-dir="-1" title="↑"${upDisabled}>↑</button>
            <button type="button" class="ws-move-btn" data-ws-move="${esc(key)}" data-dir="1" title="↓"${downDisabled}>↓</button>
          </span>
        </div>
      `;
    })
    .join("");
}

function applyWsLayout() {
  const grid = document.getElementById("wsGrid");
  const s = state.wsSections;
  const ord = state.wsOrder;

  if (grid) {
    for (const key of ord) {
      const el = document.getElementById(WS_CARD_ID_MAP[key]);
      if (el) {
        el.hidden = !s[key];
        grid.appendChild(el);
      }
    }
  }

  // 当 arbitration 与 weeklies 相邻且都可见时并排双栏；否则各自全宽避免右侧留白
  const arbyCard = document.getElementById("wsArbyCard");
  const weeklyCard = document.getElementById("wsWeeklyCard");
  const visibleOrder = ord.filter((k) => s[k]);
  const arbyIdx = visibleOrder.indexOf("arbitration");
  const weeklyIdx = visibleOrder.indexOf("weeklies");
  const sideBySide = arbyIdx !== -1 && weeklyIdx !== -1 && Math.abs(arbyIdx - weeklyIdx) === 1;
  if (arbyCard) arbyCard.classList.toggle("ws-solo-full", !sideBySide);
  if (weeklyCard) weeklyCard.classList.toggle("ws-solo-full", !sideBySide);

  const allHiddenNotice = document.getElementById("wsAllHiddenNotice");
  if (allHiddenNotice) allHiddenNotice.hidden = visibleOrder.length > 0;

  renderWsSettingsList();
}

function rollCycleForward(c) {
  const now = Date.now();
  let exp = c.expiry ? new Date(c.expiry).getTime() : 0;
  if (!Number.isFinite(exp) || exp > now) return c;
  const copy = { ...c };
  if (c.key === "cetus") {
    let isDay = !String(c.state_zh || "").includes("黑夜");
    while (exp <= now) {
      isDay = !isDay;
      exp += (isDay ? 6000 : 3000) * 1000;
    }
    copy.state_zh = isDay ? "白昼" : "黑夜（三傻）";
    copy.highlight = !isDay;
    copy.expiry = new Date(exp).toISOString();
  } else if (c.key === "cambion") {
    let isFass = String(c.state_zh || "").includes("Fass");
    while (exp <= now) {
      isFass = !isFass;
      exp += (isFass ? 6000 : 3000) * 1000;
    }
    copy.state_zh = isFass ? "Fass (混乱)" : "Vome (秩序)";
    copy.highlight = !isFass;
    copy.expiry = new Date(exp).toISOString();
  } else if (c.key === "vallis") {
    let isWarm = String(c.state_zh || "").includes("温暖");
    while (exp <= now) {
      isWarm = !isWarm;
      exp += (isWarm ? 400 : 1200) * 1000;
    }
    copy.state_zh = isWarm ? "温暖" : "寒冷";
    copy.highlight = isWarm;
    copy.expiry = new Date(exp).toISOString();
  } else if (c.key === "earth") {
    let isDay = String(c.state_zh || "").includes("白昼");
    while (exp <= now) {
      isDay = !isDay;
      exp += 14400 * 1000;
    }
    copy.state_zh = isDay ? "白昼" : "黑夜";
    copy.expiry = new Date(exp).toISOString();
  } else if (c.key === "duviri") {
    const moods = ["喜悦", "愤怒", "嫉妒", "悲伤", "恐惧"];
    const step = Math.floor((now / 1000 - 1682553600) / 7200);
    copy.state_zh = `${moods[((step % 5) + 5) % 5]}螺旋`;
    copy.expiry = new Date((1682553600 + (step + 1) * 7200) * 1000).toISOString();
  }
  return copy;
}

function renderCyclesCard(d) {
  const bodyEl = document.getElementById("wsCyclesBody");
  const list = Array.isArray(d.cycles) ? d.cycles.map(rollCycleForward) : [];
  if (!list.length) {
    bodyEl.innerHTML = `<div class="empty-state">${isEn() ? "No data" : "无数据"}</div>`;
    return;
  }
  bodyEl.innerHTML = `<div class="cycles-grid">${list
    .map((c) => {
      let stateIcon = "";
      if (c.key === "vallis") {
        const isWarm = String(c.state_zh || "").includes("温暖");
        stateIcon = wsColorIconHtml(isWarm ? "vallis_warm.png" : "vallis_cold.png", true);
      }
      const cycleTitle = pickLang(c.name_zh || c.key, c.name_en || CYCLE_EN_NAMES[c.key] || c.key);
      const cycleState = pickLang(c.state_zh, c.state_en || fmtCycleStateByLang(c));
      return `
      <div class="cycle-tile ${c.highlight ? "is-highlight" : ""}">
        <span class="cycle-name">${esc(cycleTitle)}</span>
        <div class="cycle-row">
          <span class="cycle-state icon-inline">${stateIcon}<span>${esc(cycleState)}</span></span>
          <span class="countdown" data-target="${esc(c.expiry || "")}">--:--</span>
        </div>
      </div>
    `;
    })
    .join("")}</div>`;
}

function getFactionBarClass(name) {
  const s = String(name || "").toLowerCase();
  if (s.includes("grineer")) return "fac-grineer";
  if (s.includes("corpus")) return "fac-corpus";
  if (s.includes("infest")) return "fac-infested";
  return "fac-other";
}

function renderInvasionsCard(d) {
  const countEl = document.getElementById("wsInvasionsCount");
  const bodyEl = document.getElementById("wsInvasionsBody");
  const rawList = Array.isArray(d.invasions) ? d.invasions : [];
  // 已结束的入侵任务不显示
  const list = rawList.filter((inv) => {
    if (!inv || inv.completed === true) return false;
    const pct = Number(inv.completion);
    if (Number.isFinite(pct) && (pct >= 100 || pct <= 0)) return false;
    return true;
  });
  countEl.textContent = isEn() ? `${list.length} Active` : `${list.length} 项进行中`;

  if (!list.length) {
    bodyEl.innerHTML = `<div class="empty-state">${isEn() ? "No data" : "无数据"}</div>`;
    return;
  }

  bodyEl.innerHTML = `<div class="invasions-grid">${list
    .map((inv) => {
      const pct = Number.isFinite(Number(inv.completion)) ? Number(inv.completion) : 50;
      const atkCls = getFactionBarClass(inv.attacking);
      const defCls = getFactionBarClass(inv.defending);
      const atkRew = pickLang(inv.attacker_reward_zh, inv.attacker_reward_en || fmtInvasionRewardByLang(inv.attacker_reward_zh)) || (inv.vs_infested ? (isEn() ? "No Reward" : "无奖励") : (isEn() ? "Attacker" : "进攻方"));
      const defRew = pickLang(inv.defender_reward_zh, inv.defender_reward_en || fmtInvasionRewardByLang(inv.defender_reward_zh)) || (isEn() ? "Defender" : "防守方");
      const invNode = pickLang(localizeNodeLabel(inv.node || ""), inv.node_en || fmtNodeByLang(inv.node || ""));
      const invDesc = pickLang(inv.desc_zh || "阵营入侵", inv.desc_en || fmtInvasionDescByLang(inv.desc_zh));
      const sep = isEn() ? ": " : "：";
      return `
        <div class="inv-card">
          <div class="inv-head">
            <span class="inv-node">${esc(invNode)}</span>
            <span class="badge mono">${esc(invDesc)} · ${pct.toFixed(1)}%</span>
          </div>
          <div class="inv-bar-track" title="${esc(inv.attacking)} vs ${esc(inv.defending)}">
            <div class="inv-bar-atk ${atkCls}" style="width:${Math.max(2, Math.min(98, pct))}%"></div>
            <div class="inv-bar-def ${defCls}"></div>
          </div>
          <div class="inv-rewards">
            <span class="inv-rew-side" title="${esc(inv.attacking)}: ${esc(atkRew)}">${esc(inv.attacking)}${sep}<strong>${esc(atkRew)}</strong></span>
            <span class="inv-rew-side" style="text-align:right" title="${esc(inv.defending)}: ${esc(defRew)}">${esc(inv.defending)}${sep}<strong>${esc(defRew)}</strong></span>
          </div>
        </div>
      `;
    })
    .join("")}</div>`;
}

function renderBountiesCard(d) {
  const timerEl = document.getElementById("wsBountiesTimer");
  const bodyEl = document.getElementById("wsBountiesBody");
  const now = Date.now();
  const rawList = Array.isArray(d.bounties) ? d.bounties : [];
  // 已过期的赏金不显示
  const list = rawList.filter((b) => !b?.expiry || new Date(b.expiry).getTime() > now);

  if (!list.length) {
    timerEl.textContent = "--:--";
    timerEl.removeAttribute("data-target");
    bodyEl.innerHTML = `<div class="empty-state">${isEn() ? "No data" : "无数据"}</div>`;
    return;
  }

  const firstExp = list.find((b) => b.expiry)?.expiry || "";
  if (firstExp) {
    timerEl.setAttribute("data-target", firstExp);
    timerEl.classList.add("countdown");
  } else {
    timerEl.textContent = "同步中";
  }

  bodyEl.innerHTML = `<div class="bounties-grid">${list
    .map(
      (b) => {
        const synTitle = pickLang(b.syndicate_zh, b.syndicate_en || SYNDICATE_ZH_TO_EN[b.syndicate_zh]);
        const rotLabel = pickLang(
          b.rotation,
          b.rotation_en || String(b.rotation || "").replace(/([A-Z])\s*轮/, "Rot $1")
        );
        return `
      <div class="weekly-box">
        <div class="weekly-box-head">
          <span class="weekly-box-title">${esc(synTitle)}</span>
          <span class="badge mono">${esc(rotLabel)}</span>
        </div>
        <div>
          ${(b.jobs || [])
            .map(
              (j) => {
                let jobTitle = pickLang(j.title_zh, j.title_en);
                if (isEn() && !j.title_en) {
                  const mTier = jobTitle.match(/^(\d+)\s*级赏金/);
                  if (mTier) jobTitle = `Tier ${mTier[1]} Bounty`;
                  else {
                    const parts = jobTitle.split(" · ");
                    jobTitle = parts.map((p, idx) => (idx === 0 ? fmtMissionByLang(p) : fmtNodeByLang(p))).join(" · ");
                  }
                }
                const jobRew = pickLang(j.reward_zh, j.reward_en || (isEn() ? "Syndicate Standing & Rewards" : ""));
                return `
            <div class="bounty-job-row">
              <div style="min-width:0">
                <div style="font-weight:600;color:var(--text-primary)">${esc(jobTitle)}</div>
                <div style="color:var(--text-muted);font-size:11.5px">${esc(jobRew)}</div>
              </div>
              ${j.level ? `<span class="badge mono" style="flex-shrink:0">${esc(j.level)}</span>` : ""}
            </div>
          `;
              }
            )
            .join("")}
        </div>
      </div>
    `;
      }
    )
    .join("")}</div>`;
}

function renderNightwaveCard(d) {
  const titleEl = document.getElementById("wsNightwaveTitle");
  const countEl = document.getElementById("wsNightwaveCount");
  const bodyEl = document.getElementById("wsNightwaveBody");
  const nw = d.nightwave || null;
  const now = Date.now();
  const rawList = Array.isArray(nw?.challenges) ? nw.challenges : [];
  // 已过期的电波挑战不显示
  const list = rawList.filter((ch) => !ch?.expiry || new Date(ch.expiry).getTime() > now);

  titleEl.textContent = isEn()
    ? (nw?.season ? `📻 Nightwave · Season ${nw.season}` : "📻 Nightwave")
    : (nw?.tag_zh ? `📻 ${nw.tag_zh}` : "📻 午夜电波");
  countEl.textContent = isEn() ? `${list.length} Acts` : `${list.length} 项挑战`;

  if (!list.length) {
    bodyEl.innerHTML = `<div class="empty-state">${isEn() ? "No data" : "无数据"}</div>`;
    return;
  }

  const buckets = { daily: [], weekly: [], elite: [] };
  for (const ch of list) {
    const k = buckets[ch.tier] ? ch.tier : "weekly";
    buckets[k].push(ch);
  }

  const sections = isEn()
    ? [
        { key: "daily", label: "☀️ Daily Acts (+1,000)" },
        { key: "weekly", label: "📆 Weekly Acts (+4,500)" },
        { key: "elite", label: "🔥 Elite Weekly (+7,000)" },
      ]
    : [
        { key: "daily", label: "☀️ 每日挑战 (+1,000)" },
        { key: "weekly", label: "📆 每周挑战 (+4,500)" },
        { key: "elite", label: "🔥 精英每周 (+7,000)" },
      ];

  bodyEl.innerHTML = `<div class="nw-grid">${sections
    .map((sec) => {
      const arr = buckets[sec.key];
      if (!arr.length) return "";
      return `
        <div class="weekly-box">
          <div class="weekly-box-head">
            <span class="weekly-box-title">${esc(sec.label)}</span>
            <span class="badge mono">${arr.length}</span>
          </div>
          <div>
            ${arr
              .map(
                (ch) => {
                  const chTitle = pickLang(ch.title_zh, ch.title_en);
                  const chDesc = pickLang(ch.desc_zh, ch.desc_en);
                  return `
              <div class="nw-item">
                <div class="nw-item-top">
                  <strong style="color:var(--text-primary)">${esc(chTitle)}</strong>
                  <span class="badge badge-gold mono">+${esc(ch.reputation)}</span>
                </div>
                ${chDesc ? `<div class="nw-item-desc">${esc(chDesc)}</div>` : ""}
              </div>
            `;
                }
              )
              .join("")}
          </div>
        </div>
      `;
    })
    .join("")}</div>`;
}

function renderWorldstate() {
  const d = state.wsData || {};
  renderCyclesCard(d);
  renderInvasionsCard(d);
  renderBountiesCard(d);
  renderNightwaveCard(d);
  renderBaroCard(d);
  renderResurgenceCard(d);
  renderArbyCard(d);
  renderWeeklyCard(d);
  renderFissuresCard(d);
  applyWsLayout();
  tickCountdowns();
}

function formatCreditsShort(credits) {
  const n = Number(credits || 0);
  if (!n) return "";
  if (n >= 1000000) return `${(n / 1000000).toFixed(1).replace(/\.0$/, "")}M`;
  if (n >= 1000) return `${Math.round(n / 1000)}k`;
  return String(n);
}

function formatLocalHHMM(iso) {
  if (!iso) return "--:--";
  const dt = new Date(iso);
  if (Number.isNaN(dt.getTime())) return "--:--";
  const pad = (n) => String(n).padStart(2, "0");
  return `${pad(dt.getHours())}:${pad(dt.getMinutes())}`;
}

function classifyBaroItem(it, displayName) {
  const cat = String(it.category || "").toLowerCase();
  const en = String(it.name || it.item || "").toLowerCase();
  const zh = String(displayName || "");
  const text = `${zh} ${en}`.toLowerCase();
  const ov = state.baroCatalog?.category_overrides?.[en] || "";

  if (cat === "relic" || /遗物|\brelic\b|voidprojection/i.test(text)) return "relic";
  if (cat === "mod" || ov === "mod" || /\bprimed\b|prime$|弹药|精通|剑风|毁灭|驱逐|抵近|上膛|装填|震击|电流|电能|压迫点|重创|暴击|触发|歧视/i.test(text)) {
    if (!/棱晶|护甲|披饰|玩偶|组合包|蓝图|基座|浮印|外观|皮肤|纹章|饰物|头盔/i.test(zh)) {
      return "mod";
    }
  }
  if (cat === "cosmetic" || ov === "cosmetic" || /玩偶|披饰|护甲|肩甲|胸甲|腿甲|头盔|外观|皮肤|浮印|纹章|徽章|基座|饰物|色板|装饰|场景|摆件|syandana|armor|floof|skin|glyph|sigil|emblem|pedestal|noggle|ephemera|sugatra|palette/i.test(text)) {
    return "cosmetic";
  }
  if (cat === "weapon" || ov === "weapon" || /棱晶|亡魂|破坏者|玛谢特|砍刀|步枪|手枪|霰弹|狙击|近战|双枪|弓|锤|矛|剑|刀|斧|棍|枪|炮|鞭|爪|prisma|vandal|wraith|mara|viper|machete|ignis|opticor|supra|veritux|grakata|gorgon|skana|angstrum/i.test(text)) {
    return "weapon";
  }
  return "cosmetic";
}

function classifyVarziaItem(it, displayName) {
  const cat = String(it.category || "").toLowerCase();
  const en = String(it.name || it.item || "").toLowerCase();
  const zh = String(displayName || "");
  const text = `${zh} ${en}`.toLowerCase();

  if (cat === "relic" || /遗物|\brelic\b|voidprojection/i.test(text)) return "relic";
  if (cat === "frame_pack" || /组合包|礼包|双重|\bpack\b|\bbundle\b/i.test(text)) return "frame_pack";
  if (cat === "cosmetic" || /披饰|护甲|肩甲|胸甲|腿甲|外观|皮肤|浮印|纹章|饰物|装饰|幻纹|坠饰|syandana|armor|skin|glyph|sigil|ephemera|sugatra|extract|noggle/i.test(text)) {
    return "cosmetic";
  }
  if (cat === "weapon" || /葬铭|鹦鹉螺|步枪|手枪|霰弹|近战|双枪|枪|炮|剑|刀|锤|弓|蓝图|部件|epitaph|nautilus|nami|ballistica|soma|vectis|galatine|tigris|nikana|akstiletto|spira/i.test(text)) {
    return "weapon";
  }
  // 单独战甲 Prime（如 Sevagoth Prime / Hydroid Prime）归入战甲 / 礼包
  if (/prime$/i.test(en.trim()) || /Prime$/.test(zh.trim())) return "frame_pack";
  return "cosmetic";
}

function renderGroupedTraderItems(items, groupsMeta, classifyFn, renderPriceFn) {
  const buckets = new Map(groupsMeta.map((g) => [g.key, []]));
  for (const it of items) {
    const rawEn = it.name || it.item || "";
    const displayName = isEn() ? (it.name || it.name_zh || localizeBaroItem(rawEn)) : (it.name_zh || localizeBaroItem(rawEn));
    const key = classifyFn(it, it.name_zh || displayName);
    const bucket = buckets.get(key) || buckets.get(groupsMeta[groupsMeta.length - 1].key);
    bucket.push({ it, rawEn, displayName });
  }

  return groupsMeta
    .map((g) => {
      const list = buckets.get(g.key) || [];
      if (list.length === 0) return "";
      const openAttr = g.defaultOpen ? " open" : "";
      return `
        <details class="cat-group"${openAttr}>
          <summary class="cat-summary">
            <span class="cat-summary-left">
              ${g.icon ? maskIconHtml(g.icon, true) : ""}
              <span>${esc(g.label)}</span>
              <span class="badge mono">${list.length}</span>
            </span>
          </summary>
          <div class="trader-items-grid">
            ${list
              .map(({ it, rawEn, displayName }) => {
                const priceHtml = renderPriceFn(it);
                return `<div class="trader-item">
                  <span class="trader-item-name" title="${esc(displayName)}${rawEn && rawEn !== displayName ? ` (${esc(rawEn)})` : ""}">${esc(displayName)}</span>
                  ${priceHtml ? `<span class="trader-item-price mono icon-inline">${priceHtml}</span>` : ""}
                </div>`;
              })
              .join("")}
          </div>
        </details>
      `;
    })
    .join("");
}

function renderBaroCard(d) {
  const statusEl = document.getElementById("wsBaroStatus");
  const bodyEl = document.getElementById("wsBaroBody");
  const vt = d.void_trader || {};

  if (!vt.activation && !vt.expiry && !(Array.isArray(vt.inventory) && vt.inventory.length)) {
    statusEl.textContent = isEn() ? "No data" : "无数据";
    bodyEl.innerHTML = `<div class="ws-kv-row"><span class="ws-kv-label">Baro Ki'Teer</span><span class="ws-kv-val">${isEn() ? "No data" : "无数据"}</span></div>`;
    return;
  }

  const invList = Array.isArray(vt.inventory) ? vt.inventory : [];
  const now = Date.now();
  const baroActiveRaw = vt.status ? vt.status === "active" : Boolean(vt.active);
  const baroExpired = Boolean(baroActiveRaw && vt.expiry && new Date(vt.expiry).getTime() <= now);
  const baroActive = baroActiveRaw && !baroExpired;

  statusEl.textContent = isEn()
    ? (baroActive ? `Active (${invList.length})` : (baroExpired ? "Departed" : "Away"))
    : (baroActive ? `已抵达 (${invList.length}件)` : (baroExpired ? "已离开" : "巡航中"));

  const baroTargetTime = baroActive ? vt.expiry : (!baroExpired ? vt.activation : "");
  const baroLabel = isEn()
    ? (baroActive ? "Leaves in" : (baroExpired ? "Status" : "Arrives in"))
    : (baroActive ? "离开倒计时" : (baroExpired ? "当前状态" : "抵达倒计时"));

  const BARO_GROUPS = [
    { key: "mod", label: isEn() ? "Prime / Mods" : "Prime / Mod", icon: "mod.png", defaultOpen: true },
    { key: "weapon", label: isEn() ? "Weapons" : "武器", icon: "rifle.png", defaultOpen: true },
    { key: "relic", label: isEn() ? "Relics" : "遗物", icon: "nav_relic.png", defaultOpen: true },
    { key: "cosmetic", label: isEn() ? "Cosmetics / Misc" : "外观 / 装饰 / 其他", icon: "cosmetic.png", defaultOpen: false },
  ];

  let invHtml = "";
  if (baroActive && invList.length > 0) {
    invHtml = renderGroupedTraderItems(invList, BARO_GROUPS, classifyBaroItem, (it) => {
      const cr = formatCreditsShort(it.credits);
      const ducatPart = `${esc(it.ducats ?? 0)}${colorIconHtml("ducats.png", true, "D")}`;
      const crPart = cr ? ` · ${esc(cr)}${colorIconHtml("credits.png", true, "cr")}` : "";
      return `${ducatPart}${crPart}`;
    });
  } else {
    invHtml = `<div class="notice-card" style="margin:10px 0 0;padding:10px 12px">
      <div class="notice-body">${
        baroExpired
          ? (isEn() ? "⏳ Baro Ki'Teer has departed the relay. Inventory will refresh on next arrival." : "⏳ 虚空商人已离开中继站，本期商品已隐藏，将在下次抵达后刷新。")
          : (isEn() ? "⏳ Baro Ki'Teer has not arrived yet. Inventory will appear upon arrival." : "⏳ 虚空商人暂未抵达中继站，商品将在抵达后刷新。")
      }</div>
    </div>`;
  }

  const timeValHtml = baroExpired
    ? `<span>${isEn() ? "Departed" : "已离开"}</span>`
    : `<span class="countdown" data-target="${esc(baroTargetTime || "")}">--:--</span>`;

  bodyEl.innerHTML = `
    <div class="ws-kv-row">
      <span class="ws-kv-label">${isEn() ? "Location: " : "当前位置："}${esc(fmtHubByLang(vt.location, "Relay"))}</span>
      <span class="ws-kv-val">
        ${baroLabel}${isEn() ? ": " : "："}
        ${timeValHtml}
      </span>
    </div>
    ${invHtml}
  `;
}

function renderResurgenceCard(d) {
  const statusEl = document.getElementById("wsResurgenceStatus");
  const bodyEl = document.getElementById("wsResurgenceBody");
  const vault = d.vault_trader || {};
  const vaultInv = Array.isArray(vault.inventory) ? vault.inventory : [];
  const vaultExpired = Boolean(vault.expiry && new Date(vault.expiry).getTime() <= Date.now());
  const activeInv = vaultExpired ? [] : vaultInv;

  statusEl.textContent = isEn()
    ? (activeInv.length > 0 ? `Active (${activeInv.length})` : (vaultExpired ? "Ended" : "At Maroo's Bazaar"))
    : (activeInv.length > 0 ? `在售 (${activeInv.length}项)` : (vaultExpired ? "已结束" : "常驻玛鲁市集"));

  const VARZIA_GROUPS = [
    { key: "frame_pack", label: isEn() ? "Warframes / Packs" : "战甲 / 礼包", icon: "warframe.png", defaultOpen: true },
    { key: "weapon", label: isEn() ? "Weapons / Parts" : "武器 / 部件", icon: "rifle.png", defaultOpen: true },
    { key: "relic", label: isEn() ? "Relics" : "遗物", icon: "nav_relic.png", defaultOpen: true },
    { key: "cosmetic", label: isEn() ? "Cosmetics / Misc" : "外观 / 其他", icon: "cosmetic.png", defaultOpen: false },
  ];

  const listHtml =
    activeInv.length > 0
      ? renderGroupedTraderItems(activeInv, VARZIA_GROUPS, classifyVarziaItem, (it) =>
          it.regal_aya
            ? `${esc(it.regal_aya)}${colorIconHtml("aya.png", true, "Aya")}`
            : it.aya
              ? `${esc(it.aya)}${colorIconHtml("aya.png", true, "Aya")}`
              : ""
        )
      : `<div class="notice-card" style="margin:10px 0 0;padding:10px 12px">
          <div class="notice-body">${
            vaultExpired
              ? (isEn() ? "✨ This rotation has ended. Waiting for the next Prime Resurgence sync." : "✨ 本期重生商品已结束并隐藏，等待新一轮轮换同步。")
              : (isEn() ? "✨ Varzia is always at Maroo's Bazaar (Mars). Use the Relics tab to filter Resurgence relics." : "✨ 瓦奇娅常驻火星玛鲁市集，可前往「遗物速查」视图筛选 Prime 重生遗物。")
          }</div>
        </div>`;

  bodyEl.innerHTML = `
    <div class="ws-kv-row">
      <span class="ws-kv-label">${esc(isEn() ? "Varzia" : (vault.character || "瓦奇娅 (Varzia)"))} · ${esc(fmtHubByLang(vault.location, "Maroo's Bazaar (Mars)"))}</span>
      <span class="ws-kv-val">
        ${
          vault.expiry
            ? `${isEn() ? "Time left: " : "本期剩余："}<span class="countdown" data-target="${esc(vault.expiry)}">--:--</span>`
            : (isEn() ? "Always at Maroo's Bazaar" : "常驻玛鲁市集")
        }
      </span>
    </div>
    ${listHtml}
  `;
}

function renderArbyCard(d) {
  const timerEl = document.getElementById("wsArbyTimer");
  const bodyEl = document.getElementById("wsArbyBody");
  const now = Date.now();
  const rawA = d.arbitration || {};
  const rawUpcoming = Array.isArray(rawA.upcoming) ? rawA.upcoming : [];
  const isCurrentActive =
    (rawA.node || rawA.type) && (!rawA.expiry || new Date(rawA.expiry).getTime() > now);

  // 过滤掉已结束的排期（每个仲裁持续 1 小时）
  const futureUpcoming = rawUpcoming.filter((u) => {
    if (!u || !u.start) return true;
    const startMs = new Date(u.start).getTime();
    if (!Number.isFinite(startMs)) return true;
    return startMs + 3600000 > now;
  });

  let a = isCurrentActive ? rawA : {};
  let upcoming = futureUpcoming;
  if (!isCurrentActive && futureUpcoming.length > 0) {
    const promoted = futureUpcoming.find((u) => {
      const startMs = u.start ? new Date(u.start).getTime() : 0;
      return startMs <= now && startMs + 3600000 > now;
    });
    if (promoted) {
      a = {
        node: promoted.node,
        node_en: promoted.node_en,
        type: promoted.type,
        type_en: promoted.type_en,
        enemy: promoted.enemy,
        expiry: new Date(new Date(promoted.start).getTime() + 3600000).toISOString(),
      };
      upcoming = futureUpcoming.filter((u) => u !== promoted);
    }
  }

  if (!a.node && !a.type && upcoming.length === 0) {
    timerEl.textContent = "--:--";
    timerEl.removeAttribute("data-target");
    bodyEl.innerHTML = `<div class="ws-kv-list"><div class="ws-kv-row"><span class="ws-kv-label">${isEn() ? "Current Node" : "当前节点"}</span><span class="ws-kv-val">${isEn() ? "No data" : "无数据"}</span></div></div>`;
    return;
  }

  if (a.expiry) {
    timerEl.setAttribute("data-target", a.expiry);
    timerEl.classList.add("countdown");
  } else {
    timerEl.textContent = isEn() ? "Hourly rotation" : "每小时整点轮换";
    timerEl.removeAttribute("data-target");
  }

  const upcomingHtml =
    upcoming.length > 0
      ? `
        <div class="arby-upcoming-title">${isEn() ? `📅 Upcoming (Next ${upcoming.length}h Schedule)` : `📅 即将到来（未来 ${upcoming.length} 小时排期）`}</div>
        <div class="arby-upcoming-list">
          ${upcoming
            .map(
              (u) => {
                const uNode = pickLang(localizeNodeLabel(u.node || "未知"), u.node_en || fmtNodeByLang(u.node || "Unknown"));
                const uType = pickLang(localizeMissionType(u.type || ""), u.type_en || fmtMissionByLang(u.type || ""));
                return `
            <div class="arby-upcoming-row">
              <span class="arby-up-time mono">${esc(formatLocalHHMM(u.start))}</span>
              <span class="arby-up-node" title="${esc(uNode)}">${esc(uNode)}</span>
              <span class="arby-up-type">${esc(uType)} · ${esc(u.enemy || "")}</span>
            </div>
          `;
              }
            )
            .join("")}
        </div>
      `
      : "";

  const currentBoxHtml =
    a.node || a.type
      ? (() => {
          const curArbyNode = pickLang(localizeNodeLabel(a.node || "未知"), a.node_en || fmtNodeByLang(a.node || "Unknown"));
          const curArbyType = pickLang(localizeMissionType(a.type || "未知"), a.type_en || fmtMissionByLang(a.type || "Unknown"));
          return `
    <div class="arby-current-box">
      <div class="arby-current-head">
        <span class="arby-current-node">${esc(curArbyNode)}</span>
        <span class="badge badge-gold">${isEn() ? "Active" : "进行中"}</span>
      </div>
      <div class="arby-current-meta">
        ${esc(curArbyType)} · ${esc(a.enemy || (isEn() ? "Unknown" : "未知"))}
        ${a.tier ? ` · <span class="mono" style="color:var(--gold-bright)">${esc(a.tier)} ${esc(a.multiplier || "")}</span>` : ""}
      </div>
    </div>`;
        })()
      : "";

  bodyEl.innerHTML = `${currentBoxHtml}${upcomingHtml}`;
}

function renderArchimedeaBox(fallbackTitle, data) {
  if (!data || !Array.isArray(data.missions) || data.missions.length === 0) {
    return `
      <div class="weekly-box">
        <div class="weekly-box-head">
          <span class="weekly-box-title">${esc(fallbackTitle)}</span>
          <span class="badge">待同步</span>
        </div>
        <p class="section-desc">当前快照未包含该科研字段（请确保 GitHub Actions 使用最新版 update-worldstate.yml）。</p>
      </div>
    `;
  }
  const boxTitle = `${data.kind === "CT_HEX" ? "⏳" : "🔬"} ${pickLang(data.title_zh, data.title_en) || fallbackTitle}`;

  const missionsHtml = `<ol class="weekly-items">${data.missions
    .map((m) => {
      const mType = pickLang(m.missionType, m.missionType_en || fmtMissionByLang(m.missionType));
      const mFac = pickLang(m.faction, m.faction_en || fmtFactionByLang(m.faction));
      const devName = pickLang(m.deviation_zh, m.deviation_en);
      const devDesc = pickLang(m.deviation_desc, m.deviation_desc_en);
      const dev = devName
        ? ` · <span style="color:var(--gold-bright)" title="${esc(devDesc)}">${esc(devName)}</span>`
        : "";
      let risksHtml = "";
      if (Array.isArray(m.risks) && m.risks.length) {
        risksHtml = `<div style="font-size:11.5px;color:var(--text-muted);margin-top:2px">${isEn() ? "Risks: " : "风险："}${m.risks
          .map((r) => {
            const rName = pickLang(r.name_zh, r.name_en);
            const rDesc = pickLang(r.desc_zh, r.desc_en);
            const tag = r.is_hard ? `<span style="color:#fca5a5" title="${esc(rDesc)}">[${isEn() ? "Elite" : "精英"}]${esc(rName)}</span>` : `<span title="${esc(rDesc)}">${esc(rName)}</span>`;
            return tag;
          })
          .join(" / ")}</div>`;
      } else if (Array.isArray(m.risks_zh) && m.risks_zh.length) {
        const rArr = isEn() && Array.isArray(m.risks_en) && m.risks_en.length ? m.risks_en : m.risks_zh;
        risksHtml = `<div style="font-size:11.5px;color:var(--text-muted);margin-top:2px">${isEn() ? "Risks: " : "风险："}${esc(rArr.join(" / "))}</div>`;
      }
      return `<li><strong>${esc(mType)}</strong>${mFac ? ` (${esc(mFac)})` : ""}${dev}${risksHtml}</li>`;
    })
    .join("")}</ol>`;

  const varsList = Array.isArray(data.variables)
    ? data.variables
    : Array.isArray(data.personal_modifiers)
      ? data.personal_modifiers
      : [];
  const varsHtml =
    varsList.length > 0
      ? `<div class="tag-list" style="margin-top:8px">${varsList
          .map((v) => {
            const rawZh = v.name_zh || v.name || "";
            const mapped = EXTRA_ARCH_VAR_ZH[rawZh];
            const dispName = pickLang(mapped ? mapped.name_zh : rawZh, v.name_en || rawZh);
            const dispDesc = pickLang(v.desc_zh || v.description || (mapped ? mapped.desc_zh : ""), v.desc_en || "");
            return `<span class="mini-tag" title="${esc(dispDesc)}">${esc(dispName)}</span>`;
          })
          .join("")}</div>`
      : "";

  return `
    <div class="weekly-box">
      <div class="weekly-box-head">
        <span class="weekly-box-title">${esc(boxTitle)}</span>
        <span class="countdown" data-target="${esc(data.expiry || "")}">--:--</span>
      </div>
      ${missionsHtml}
      ${varsHtml}
    </div>
  `;
}

function renderWeeklyCard(d) {
  const bodyEl = document.getElementById("wsWeeklyBody");
  const sortie = d.sortie || {};
  const archon = d.archon_hunt || {};
  const circuit = d.duviri_circuit || {};
  const archList = Array.isArray(d.archimedea) ? d.archimedea : [];
  const deepArch =
    d.deep_archimedea ||
    d.deepArchimedea ||
    archList.find((x) => x.kind === "CT_LAB" || x.type === "CT_LAB") ||
    null;
  const tempArch =
    d.temporal_archimedea ||
    d.temporalArchimedea ||
    archList.find((x) => x.kind === "CT_HEX" || x.type === "CT_HEX") ||
    null;

  const renderMissionList = (items) => {
    if (!Array.isArray(items) || items.length === 0) {
      return `<p class="section-desc">${isEn() ? "No data" : "无数据"}</p>`;
    }
    return `<ol class="weekly-items">${items
      .map((m) => {
        const type = pickLang(localizeMissionType(m.missionType || m.type || ""), m.missionType_en || m.type_en || fmtMissionByLang(m.missionType || m.type || ""));
        const node = pickLang(localizeNodeLabel(m.node || ""), m.node_en || fmtNodeByLang(m.node || ""));
        const modVal = pickLang(m.modifier || "", m.modifier_en || "");
        const mod = modVal ? (isEn() ? ` (${modVal})` : `（${modVal}）`) : "";
        return `<li><strong>${esc(type)}</strong> · ${esc(node)}${esc(mod)}</li>`;
      })
      .join("")}</ol>`;
  };

  const hasCircuitData =
    (Array.isArray(circuit.normal) && circuit.normal.length > 0) ||
    (Array.isArray(circuit.steel_path) && circuit.steel_path.length > 0);
  const effCircuit = hasCircuitData ? circuit : computeFallbackCircuit();

  const normList = isEn() && Array.isArray(effCircuit.normal_en) && effCircuit.normal_en.length
    ? effCircuit.normal_en
    : Array.isArray(effCircuit.normal)
      ? effCircuit.normal.map((w) => fmtCircuitItemByLang(WARFRAME_CIRCUIT_ZH[w] || w))
      : [];
  const spList = isEn() && Array.isArray(effCircuit.steel_path_en) && effCircuit.steel_path_en.length
    ? effCircuit.steel_path_en
    : Array.isArray(effCircuit.steel_path)
      ? effCircuit.steel_path.map((w) => fmtCircuitItemByLang(w))
      : [];

  const renderCircuitChips = (arr) =>
    arr.length
      ? arr.map((x) => `<span class="mini-tag">${esc(x)}</span>`).join("")
      : `<span style="color:var(--text-muted);font-size:12px">${isEn() ? "No data" : "无数据"}</span>`;

  const now = Date.now();
  const isLive = (obj) => obj && (!obj.expiry || new Date(obj.expiry).getTime() > now);

  const boxes = [];
  if (isLive(sortie) && Array.isArray(sortie.variants) && sortie.variants.length) {
    boxes.push(`
      <div class="weekly-box">
        <div class="weekly-box-head">
          <span class="weekly-box-title">${isEn() ? "🎯 Daily Sortie" : "🎯 每日突击"} ${sortie.boss || sortie.boss_en ? `· ${esc(pickLang(sortie.boss, sortie.boss_en || fmtBossByLang(sortie.boss)))}` : ""}</span>
          <span class="countdown" data-target="${esc(sortie.expiry || "")}">--:--</span>
        </div>
        ${renderMissionList(sortie.variants)}
      </div>
    `);
  }

  if (isLive(archon) && Array.isArray(archon.missions) && archon.missions.length) {
    boxes.push(`
      <div class="weekly-box">
        <div class="weekly-box-head">
          <span class="weekly-box-title">${isEn() ? "💎 Archon Hunt" : "💎 执刑官猎杀"} ${archon.boss || archon.boss_en ? `· ${esc(pickLang(archon.boss, archon.boss_en || fmtBossByLang(archon.boss)))}` : ""}</span>
          <span class="countdown" data-target="${esc(archon.expiry || "")}">--:--</span>
        </div>
        ${renderMissionList(archon.missions)}
      </div>
    `);
  }

  if (normList.length || spList.length) {
    // 无尽回廊按每周一 00:00 UTC（与深层/时光科研、执刑官同周期）刷新，不使用 2 小时双衍螺旋倒计时
    const nowMs = Date.now();
    const weeklyResetExpiry =
      [deepArch?.expiry, tempArch?.expiry, archon?.expiry].find(
        (ts) => ts && new Date(ts).getTime() > nowMs
      ) || computeFallbackCircuit().expiry;
    const circuitExpiry = weeklyResetExpiry || effCircuit.expiry || "";
    boxes.push(`
      <div class="weekly-box">
        <div class="weekly-box-head">
          <span class="weekly-box-title">${isEn() ? "🌀 Duviri · The Circuit" : "🌀 双衍王境 · 无尽回廊"}</span>
          <span class="countdown" data-target="${esc(circuitExpiry)}">--:--</span>
        </div>
        <div class="circuit-groups">
          <div class="circuit-group">
            <div class="circuit-label">${isEn() ? "Normal Warframes" : "普通战甲"}</div>
            <div class="circuit-chips">${renderCircuitChips(normList)}</div>
          </div>
          <div class="circuit-group">
            <div class="circuit-label">${isEn() ? "Steel Path Incarnons" : "钢铁灵化"}</div>
            <div class="circuit-chips">${renderCircuitChips(spList)}</div>
          </div>
        </div>
      </div>
    `);
  }

  if (isLive(deepArch)) {
    boxes.push(renderArchimedeaBox(isEn() ? "🔬 Deep Archimedea" : "🔬 深层科研 (Deep Archimedea)", deepArch));
  }
  if (isLive(tempArch)) {
    boxes.push(renderArchimedeaBox(isEn() ? "⏳ Temporal Archimedea" : "⏳ 时光科研 (Temporal Archimedea)", tempArch));
  }

  bodyEl.innerHTML = boxes.length
    ? `<div class="weekly-grid">${boxes.join("")}</div>`
    : `<div class="empty-state">${isEn() ? "No data" : "无数据"}</div>`;
}

const TIER_SHORT_ZH = {
  Lith: "古纪",
  Meso: "前纪",
  Neo: "中纪",
  Axi: "后纪",
  Requiem: "安魂",
  Omnia: "全能",
};

function updateFissureTypeButtonLabel(totalCount) {
  const btn = document.getElementById("wsFissureTypeBtn");
  const labelEl = document.getElementById("wsFissureTypeLabel");
  const titleEl = document.getElementById("wsFissureTypeTitle");
  const clearBtn = document.getElementById("btnClearFissureTypes");
  if (titleEl) titleEl.textContent = isEn() ? "Mission Types (Multi)" : "任务类型（可多选）";
  if (clearBtn) clearBtn.textContent = isEn() ? "Clear" : "清空";

  const selected = [...state.wsFissureTypes];
  const selectedDisp = selected.map((mt) => fmtMissionByLang(mt));
  if (btn) {
    btn.classList.toggle("has-selection", selected.length > 0);
    btn.title = selectedDisp.length > 0 ? selectedDisp.join(" / ") : "";
  }
  if (!labelEl) return;
  if (selected.length === 0) {
    labelEl.textContent = isEn() ? `All Missions (${totalCount})` : `全部任务 (${totalCount})`;
  } else if (selected.length <= 2) {
    labelEl.textContent = selectedDisp.join(isEn() ? ", " : "、");
  } else {
    labelEl.textContent = isEn() ? `${selected.length} selected` : `已选 ${selected.length} 项`;
  }
}

function populateFissureTypeSelect(all) {
  const listEl = document.getElementById("wsFissureTypeList");
  if (!listEl) return;
  const now = Date.now();
  const typeCounts = new Map();
  for (const f of all) {
    if (f.expiry && new Date(f.expiry).getTime() <= now) continue;
    const mt = localizeMissionType(f.missionType || f.mission || "");
    if (!mt) continue;
    typeCounts.set(mt, (typeCounts.get(mt) || 0) + 1);
  }
  const sorted = [...typeCounts.keys()].sort((a, b) => a.localeCompare(b, "zh-CN"));

  // 将当前已选但暂未出现在活跃列表中的类型也保留显示（计数 0），避免用户误以为丢失勾选
  const allOptions = [...sorted];
  for (const sel of state.wsFissureTypes) {
    if (!typeCounts.has(sel)) allOptions.push(sel);
  }

  updateFissureTypeButtonLabel(sorted.length);

  if (allOptions.length === 0) {
    listEl.innerHTML = `<div class="empty-state" style="padding:10px;font-size:12px">${isEn() ? "No data" : "无数据"}</div>`;
    return;
  }

  listEl.innerHTML = allOptions
    .map((mt) => {
      const checked = state.wsFissureTypes.has(mt) ? " checked" : "";
      const cnt = typeCounts.get(mt) || 0;
      return `
        <label class="ws-type-option">
          <span class="ws-type-option-left">
            <input type="checkbox" data-fissure-type="${esc(mt)}"${checked} />
            <span>${esc(fmtMissionByLang(mt))}</span>
          </span>
          <span class="ws-type-option-count">${cnt}</span>
        </label>
      `;
    })
    .join("");
}

function renderFissureItemCard(f, showTierBadge = false) {
  const isSteel = Boolean(f.isHard || f.steel_path);
  const isStorm = Boolean(f.isStorm || f.void_storm);
  const tierLabel = isEn() ? (f.tier || "") : (TIER_SHORT_ZH[f.tier] || f.tier || "");
  const missionLabel = pickLang(
    localizeMissionType(f.missionType || f.mission || "未知任务"),
    f.missionType_en || fmtMissionByLang(f.missionType || f.mission || "Unknown")
  );
  const nodeLabel = pickLang(localizeNodeLabel(f.node || ""), f.node_en || fmtNodeByLang(f.node || ""));
  return `
    <div class="fissure-item ${isSteel ? "is-steel" : ""}">
      <div class="fissure-top">
        <span class="fissure-mission">
          ${showTierBadge && tierLabel ? `<span class="badge badge-gold" style="margin-right:5px">${esc(tierLabel)}</span>` : ""}${esc(missionLabel)}
        </span>
        <span class="countdown" data-target="${esc(f.expiry || "")}">--:--</span>
      </div>
      <div class="fissure-node">
        ${esc(nodeLabel)} ${f.enemy ? `· ${esc(f.enemy)}` : ""}
        ${isSteel ? ` <span class="badge badge-steel">${isEn() ? "Steel Path" : "钢铁"}</span>` : ""}
        ${isStorm ? ` <span class="badge badge-accent">${isEn() ? "Void Storm" : "九重天"}</span>` : ""}
      </div>
    </div>
  `;
}

function renderFissuresCard(d) {
  const bodyEl = document.getElementById("wsFissuresBody");
  const all = Array.isArray(d.fissures) ? d.fissures : [];
  const now = Date.now();

  const retainedBanner = d._fissures_retained
    ? (() => {
        const tsRaw = d._fissures_retained_at || d.updated_at;
        const tsText = tsRaw ? new Date(tsRaw).toLocaleString(isEn() ? "en-US" : "zh-CN") : "";
        const msg = isEn()
          ? `Latest sync had no fissure data; keeping previous valid snapshot${tsText ? ` (${tsText})` : ""} until fresh data arrives.`
          : `本次未拉取到裂缝数据，已保留原有快照${tsText ? `（${tsText}）` : ""}，等待新数据覆盖。`;
        return `<div class="ws-retained-note">${esc(msg)}</div>`;
      })()
    : "";

  populateFissureTypeSelect(all);

  const filtered = all.filter((f) => {
    if (f.expiry && new Date(f.expiry).getTime() <= now) return false;
    if (state.wsFissureMode === "steel" && !(f.isHard || f.steel_path)) return false;
    if (state.wsFissureMode === "storm" && !(f.isStorm || f.void_storm)) return false;
    if (state.wsFissureMode === "normal" && (f.isHard || f.steel_path || f.isStorm || f.void_storm)) return false;
    if (state.wsFissureTypes.size > 0) {
      const mt = localizeMissionType(f.missionType || f.mission || "");
      if (!state.wsFissureTypes.has(mt)) return false;
    }
    return true;
  });

  if (filtered.length === 0) {
    const hasFilter =
      state.wsFissureMode !== "all" || state.wsFissureTypes.size > 0;
    const hasActiveRaw = all.some((f) => !f.expiry || new Date(f.expiry).getTime() > now);
    const emptyMsg =
      hasActiveRaw && hasFilter
        ? isEn()
          ? "No matches for current filters."
          : "当前筛选无匹配。"
        : isEn()
          ? "No data"
          : "无数据";
    bodyEl.innerHTML = `${retainedBanner}<div class="empty-state">${emptyMsg}</div>`;
    return;
  }

  const getExpMs = (f) => {
    const t = f.expiry ? new Date(f.expiry).getTime() : Number.POSITIVE_INFINITY;
    return Number.isFinite(t) ? t : Number.POSITIVE_INFINITY;
  };

  if (state.wsFissureSort === "expiry_asc" || state.wsFissureSort === "expiry_desc") {
    const dir = state.wsFissureSort === "expiry_asc" ? 1 : -1;
    const sorted = [...filtered].sort((a, b) => (getExpMs(a) - getExpMs(b)) * dir);
    bodyEl.innerHTML = `${retainedBanner}<div class="fissure-grid">${sorted.map((f) => renderFissureItemCard(f, true)).join("")}</div>`;
    return;
  }

  if (state.wsFissureSort === "mission") {
    const groups = new Map();
    for (const f of filtered) {
      const mt = localizeMissionType(f.missionType || f.mission || "未知任务");
      if (!groups.has(mt)) groups.set(mt, []);
      groups.get(mt).push(f);
    }
    const sortedTypes = [...groups.keys()].sort((a, b) => a.localeCompare(b, "zh-CN"));
    bodyEl.innerHTML = `${retainedBanner}<div class="fissure-groups">${sortedTypes
      .map((mt) => {
        const list = groups
          .get(mt)
          .sort((a, b) => (TIER_ORDER[a.tier] || 99) - (TIER_ORDER[b.tier] || 99) || getExpMs(a) - getExpMs(b));
        return `
          <div>
            <h3 class="fissure-tier-title">
              <span>${esc(mt)}</span>
              <span class="badge mono">${list.length}</span>
            </h3>
            <div class="fissure-grid">${list.map((f) => renderFissureItemCard(f, true)).join("")}</div>
          </div>
        `;
      })
      .join("")}</div>`;
    return;
  }

  // 默认：按纪元分组（组内按剩余时间升序）
  const groups = new Map();
  for (const f of filtered) {
    const tier = f.tier || "Other";
    if (!groups.has(tier)) groups.set(tier, []);
    groups.get(tier).push(f);
  }

  const sortedTiers = [...groups.keys()].sort(
    (a, b) => (TIER_ORDER[a] || 99) - (TIER_ORDER[b] || 99)
  );

  bodyEl.innerHTML = `${retainedBanner}<div class="fissure-groups">${sortedTiers
    .map((tier) => {
      const list = groups.get(tier).sort((a, b) => getExpMs(a) - getExpMs(b));
      const label = isEn() ? tier : (TIER_ZH_MAP[tier] || tier);
      const tierIcon = RELIC_TIER_ICON[tier] ? maskIconHtml(RELIC_TIER_ICON[tier], true) : "";
      return `
        <div>
          <h3 class="fissure-tier-title">
            ${tierIcon}
            <span>${esc(label)}</span>
            <span class="badge mono">${list.length}</span>
          </h3>
          <div class="fissure-grid">
            ${list.map((f) => renderFissureItemCard(f, false)).join("")}
          </div>
        </div>
      `;
    })
    .join("")}</div>`;
}

function tickCountdowns() {
  const now = Date.now();
  const clockEl = document.getElementById("wsClockBadge");
  if (clockEl) {
    const dt = new Date(now);
    const pad = (n) => String(n).padStart(2, "0");
    clockEl.textContent = `${pad(dt.getUTCHours())}:${pad(dt.getUTCMinutes())}:${pad(dt.getUTCSeconds())} UTC`;
  }

  document.querySelectorAll("[data-target]").forEach((el) => {
    const iso = el.getAttribute("data-target");
    if (!iso) {
      el.textContent = "--:--";
      return;
    }
    const targetMs = new Date(iso).getTime();
    if (!Number.isFinite(targetMs)) {
      el.textContent = "--:--";
      return;
    }
    el.textContent = formatDuration(targetMs - now);
  });
}

/* ==========================================================================
   2. 玩家固定配卡库
   ========================================================================== */

const BUILD_CAT_LABEL = {
  frame: "战甲",
  primary: "主要武器",
  secondary: "次要武器",
  melee: "近战武器",
  archwing: "空战武器",
  companion: "同伴",
  companion_weapon: "同伴武器",
  necramech: "殁世机甲",
  operator: "指挥官",
};

const BUILD_CAT_LABEL_EN = {
  frame: "Warframe",
  primary: "Primary",
  secondary: "Secondary",
  melee: "Melee",
  archwing: "Archwing",
  companion: "Companion",
  companion_weapon: "Companion Weapon",
  necramech: "Necramech",
  operator: "Operator",
};

function getBuildCatLabel(cat) {
  return isEn() ? (BUILD_CAT_LABEL_EN[cat] || cat) : (BUILD_CAT_LABEL[cat] || cat);
}

const BUILD_ARCANE_ZH_TO_EN = {
  "主要·激昂": "Primary Exhilarate",
  "主要·过载": "Primary Overcharge",
  "次要·失活": "Secondary Enervate",
  "次要·筑垒": "Secondary Fortifier",
  "永恒·流转": "Eternal Logistics",
  "永恒·湮灭": "Eternal Eradicate",
  "蜕化·升腾": "Molt Augmented",
  "蜕化·效能": "Molt Efficiency",
  "蜕化·活力": "Molt Vigor",
  "蜕化·重塑": "Molt Reconstruct",
  "赋能·专注": "Arcane Concentration",
  "赋能·优雅": "Arcane Grace",
  "赋能·保卫者": "Arcane Guardian",
  "赋能·偏折": "Arcane Deflection",
  "赋能·充沛": "Arcane Energize",
  "赋能·力升": "Arcane Power Ramp",
  "赋能·加速": "Arcane Acceleration",
  "赋能·坚定": "Arcane Steadfast",
  "赋能·坚韧": "Arcane Persistence",
  "赋能·复仇者": "Arcane Avenger",
  "赋能·奇袭": "Arcane Camisado",
  "赋能·影袭": "Arcane Crepuscular",
  "赋能·抗毒": "Arcane Resistance",
  "赋能·收割": "Arcane Reaper",
  "赋能·枪炮": "Arcane Pistoleer",
  "赋能·消磁": "Arcane Nullifier",
  "赋能·激励": "Arcane Impetus",
  "赋能·热学": "Arcane Thermodynamic",
  "赋能·热火": "Arcane Hot Shot",
  "赋能·狂怒": "Arcane Fury",
  "赋能·电池": "Arcane Battery",
  "赋能·神盾": "Arcane Aegis",
  "赋能·精湛": "Arcane Expertise",
  "赋能·结果": "Arcane Consequence",
  "赋能·转化": "Arcane Transposition",
  "赋能·辐照": "Arcane Universal Fallout",
  "赋能·迅速": "Arcane Velocity",
  "赋能·速攻": "Arcane Strike",
  "赋能·雕塑": "Arcane Sculptor",
  "赋能·黩武": "Arcane Bellicose",
  "近战·侵染": "Melee Influence",
  "近战·暴露": "Melee Exposure",
  "近战·灾祸": "Melee Scourge",
  "魔导·封锁": "Magus Lockdown",
  "魔导·热熔": "Magus Melt",
};

const BUILD_MOD_FALLBACK_EN = {
  "腐蚀瞄具": "Corrosive Sight",
  "齐乌": "Zid-an Uskos",
  "待补(截图被遮挡)": "TBD (obscured in screenshot)",
  "待补(截图被遮挡，预计为延伸)": "TBD (likely Stretch)",
  "待补(截图被遮挡，预计为执刑官 川流不息)": "TBD (likely Archon Flow)",
  "紫卡(巴托腾 Cori-visidex)": "Riven (Batoten Cori-visidex)",
};

const BUILD_TRAIT_EN = {
  "适应性外皮": "Adaptive Coat",
};

const BUILD_PANEL_STAT_LABELS = {
  strength: ["技能强度", "Strength"],
  duration: ["持续时间", "Duration"],
  efficiency: ["技能效率", "Efficiency"],
  range: ["技能范围", "Range"],
  health: ["生命值", "Health"],
  shield: ["护盾", "Shield"],
  armor: ["护甲", "Armor"],
  energy: ["能量", "Energy"],
};

function normBuildKey(s) {
  return String(s || "").replace(/[\s·・]/g, "").trim().toLowerCase();
}

function buildModZhToEnMap(modsCatalog) {
  const map = new Map();
  const list = (modsCatalog && Array.isArray(modsCatalog.mods)) ? modsCatalog.mods : [];
  for (const m of list) {
    if (m && m.zh && m.en) {
      map.set(normBuildKey(m.zh), String(m.en).trim());
    }
  }
  return map;
}

function formatBuildMod(name) {
  const raw = String(name || "").trim();
  if (!raw || !isEn()) return raw;
  if (BUILD_MOD_FALLBACK_EN[raw]) return BUILD_MOD_FALLBACK_EN[raw];
  const k = normBuildKey(raw);
  if (state.modZhToEn && state.modZhToEn.has(k)) return state.modZhToEn.get(k);
  return raw;
}

function formatBuildArcane(name) {
  const raw = String(name || "").trim();
  if (!raw || !isEn()) return raw;
  if (BUILD_ARCANE_ZH_TO_EN[raw]) return BUILD_ARCANE_ZH_TO_EN[raw];
  const k = normBuildKey(raw);
  for (const [zh, en] of Object.entries(BUILD_ARCANE_ZH_TO_EN)) {
    if (normBuildKey(zh) === k) return en;
  }
  return raw;
}

function formatArchonShard(raw) {
  const s = String(raw || "").trim();
  if (!s || !isEn()) return s;
  const colorMap = {
    "红": "Crimson",
    "黄": "Amber",
    "蓝": "Azure",
    "绿": "Emerald",
    "紫": "Violet",
    "橙": "Topaz",
  };
  const effectReplace = [
    ["毒素异常状态造成额外+45%伤害", "+45% Toxin Status Damage"],
    ["腐蚀异常状态最高叠加层数+2", "+2 Max Corrosive Stacks"],
    ["腐蚀层数上限", "Max Corrosive Stacks"],
    ["腐蚀层数", "Corrosive Stacks"],
    ["火杀次要暴击率", "Secondary Crit Chance on Heat Kill"],
    ["电击异常+技能伤害", "Ability Damage vs Electricity"],
    ["技能持续时间或技能强度", "Duration or Strength"],
    ["强度或持续皆可", "Strength or Duration"],
    ["技能施放速度", "Casting Speed"],
    ["施放速度", "Casting Speed"],
    ["释放速度", "Casting Speed"],
    ["跑酷速度", "Parkour Velocity"],
    ["技能持续时间", "Ability Duration"],
    ["持续时间", "Duration"],
    ["技能强度", "Ability Strength"],
    ["强度", "Strength"],
    ["近战暴击伤害", "Melee Crit Damage"],
    ["近战暴击伤", "Melee Crit Damage"],
    ["近战37%爆伤", "Melee +37% Crit Damage"],
    ["近战爆伤", "Melee Crit Damage"],
    ["均衡点", "Equilibrium"],
    ["开局能量", "Energy on Spawn"],
    ["进图45%能量", "45% Energy on Spawn"],
    ["进图能量", "Energy on Spawn"],
    ["能量球效果", "Energy Orb Effectiveness"],
    ["能量上限", "Max Energy"],
    ["每秒回血", "Health/s"],
    ["生命值", "Health"],
    ["护甲，凑至860", "Armor (to 860)"],
    ["护甲", "Armor"],
  ];
  const wholeMap = {
    "其余随意": "Rest Flexible",
    "无所谓": "Any",
    "建议含黄石(开局能量)": "Amber Recommended (Energy on Spawn)",
    "娱乐甲随意上": "Optional (Fun Frame)",
    "娱乐甲，不推荐上源力石": "Optional (No Shards Needed)",
    "工具甲不推荐上源力石": "Optional (Utility Frame)",
    "工具甲不配上源力石": "Optional (Utility Frame)",
  };
  if (wholeMap[s]) return wholeMap[s];
  let out = s
    .replace(/（可选）|\(可选\)/g, "(Optional) ")
    .replace(/（可换黄T施放速度）/g, " (or Tau Amber Casting Speed)")
    .replace(/（可以换1黄T施放速度）/g, " (or 1 Tau Amber Casting Speed)")
    .replace(/(\d+)(?:个|小)?(陶融)?(红|黄|蓝|绿|紫|橙)(T)?/g, (_, n, tau1, c, t) => {
      return `${n} ${(tau1 || t) ? "Tau " : ""}${colorMap[c] || c} `;
    })
    .replace(/足以/g, "")
    .replace(/[（]/g, "(")
    .replace(/[）]/g, ")");
  for (const [zh, en] of effectReplace) {
    out = out.split(zh).join(en);
  }
  return out.replace(/\s+/g, " ").trim();
}

const SHARD_ICON_MAP = {
  "红": { file: "shard_crimson.png", zh: "绯红", en: "Crimson" },
  "绯红": { file: "shard_crimson.png", zh: "绯红", en: "Crimson" },
  crimson: { file: "shard_crimson.png", zh: "绯红", en: "Crimson" },
  red: { file: "shard_crimson.png", zh: "绯红", en: "Crimson" },
  "黄": { file: "shard_amber.png", zh: "琥珀", en: "Amber" },
  "琥珀": { file: "shard_amber.png", zh: "琥珀", en: "Amber" },
  amber: { file: "shard_amber.png", zh: "琥珀", en: "Amber" },
  yellow: { file: "shard_amber.png", zh: "琥珀", en: "Amber" },
  "蓝": { file: "shard_azure.png", zh: "蔚蓝", en: "Azure" },
  "蔚蓝": { file: "shard_azure.png", zh: "蔚蓝", en: "Azure" },
  azure: { file: "shard_azure.png", zh: "蔚蓝", en: "Azure" },
  blue: { file: "shard_azure.png", zh: "蔚蓝", en: "Azure" },
  "紫": { file: "shard_violet.png", zh: "紫罗兰", en: "Violet" },
  "紫罗兰": { file: "shard_violet.png", zh: "紫罗兰", en: "Violet" },
  violet: { file: "shard_violet.png", zh: "紫罗兰", en: "Violet" },
  purple: { file: "shard_violet.png", zh: "紫罗兰", en: "Violet" },
  "绿": { file: "shard_emerald.png", zh: "翠绿", en: "Emerald" },
  "翠绿": { file: "shard_emerald.png", zh: "翠绿", en: "Emerald" },
  emerald: { file: "shard_emerald.png", zh: "翠绿", en: "Emerald" },
  green: { file: "shard_emerald.png", zh: "翠绿", en: "Emerald" },
  "橙": { file: "shard_topaz.png", zh: "黄玉", en: "Topaz" },
  "黄玉": { file: "shard_topaz.png", zh: "黄玉", en: "Topaz" },
  topaz: { file: "shard_topaz.png", zh: "黄玉", en: "Topaz" },
  orange: { file: "shard_topaz.png", zh: "黄玉", en: "Topaz" },
};

const SHARD_ENTRY_RE =
  /^(?:[（(](?:可选|optional)[）)]\s*)?(\d+)\s*(?:个|小|颗|枚)?\s*(?:陶融|tauforged|tau)?\s*(绯红|琥珀|蔚蓝|紫罗兰|翠绿|黄玉|红|黄|蓝|紫|绿|橙|crimson|red|amber|yellow|azure|blue|violet|purple|emerald|green|topaz|orange)(?:\s*(?:tauforged|tau|t))?/i;

function parseArchonShard(raw) {
  const text = String(raw || "").trim();
  if (!text) return null;
  const label = isEn() ? formatArchonShard(text) : text;
  const m = text.match(SHARD_ENTRY_RE);
  if (!m) {
    return { matched: false, count: 0, icon: null, label };
  }
  const count = Math.min(Math.max(parseInt(m[1], 10) || 1, 1), 10);
  const colorKey = m[2].toLowerCase();
  const icon = SHARD_ICON_MAP[colorKey] || null;
  if (!icon) {
    return { matched: false, count: 0, icon: null, label };
  }
  return { matched: true, count, icon, label };
}

function renderArchonShards(shards) {
  if (!Array.isArray(shards) || !shards.length) return "";
  const chips = shards
    .map((entry) => {
      const parsed = parseArchonShard(entry);
      if (!parsed) return "";
      if (!parsed.matched) {
        return `<span class="build-shard-chip build-shard-text">${esc(parsed.label)}</span>`;
      }
      const alt = isEn() ? parsed.icon.en : parsed.icon.zh;
      const imgs = `<img class="shard-icon" src="${WS_ICON_BASE}${parsed.icon.file}" alt="${esc(alt)}" loading="lazy" />`.repeat(
        parsed.count
      );
      return `<span class="build-shard-chip"><span class="shard-icon-group">${imgs}</span><span class="shard-label">${esc(parsed.label)}</span></span>`;
    })
    .filter(Boolean)
    .join("");
  return `<div class="build-shards-row">${chips}</div>`;
}

function renderArcaneChips(arcanes) {
  const list = Array.isArray(arcanes) ? arcanes : arcanes ? [arcanes] : [];
  const cleaned = list.map((a) => String(a || "").trim()).filter(Boolean);
  if (!cleaned.length) return "";
  return `<div class="build-arcanes-row">${cleaned
    .map((a) => `<span class="build-arcane-chip">${esc(formatBuildArcane(a))}</span>`)
    .join("")}</div>`;
}

function renderSpecialMods(aura, exilus) {
  const slots = [];
  if (aura) {
    slots.push(
      `<div class="mod-slot mod-slot-special"><span class="mod-slot-tag">${isEn() ? "Aura" : "光环"}</span><span class="mod-slot-name">${esc(formatBuildMod(aura))}</span></div>`
    );
  }
  if (exilus) {
    slots.push(
      `<div class="mod-slot mod-slot-special"><span class="mod-slot-tag">${isEn() ? "Exilus" : "特殊"}</span><span class="mod-slot-name">${esc(formatBuildMod(exilus))}</span></div>`
    );
  }
  return slots.length ? `<div class="build-special-mods">${slots.join("")}</div>` : "";
}

function updateBuildsMetaLine() {
  const meta = document.getElementById("buildsMetaLine");
  if (!meta) return;
  const raw = state.buildsMetaRaw;
  if (!raw) return;
  meta.textContent = isEn()
    ? `Patch: ${raw.game_patch_target || "-"} · Updated: ${raw.updated_at || "-"} · ${state.buildsAll.length} builds`
    : `版本目标：${raw.game_patch_target || "-"} · 更新日期：${raw.updated_at || "-"} · 共 ${state.buildsAll.length} 套配卡`;
}

function classifyWeaponTemplate(it) {
  const rawCat = String(it.category || it.weapon_type || it.slot || "").trim().toLowerCase();
  const text = `${it.id || ""} ${it.name || ""} ${it.name_en || ""} ${it.notes || ""}`.toLowerCase();
  const arcanes = []
    .concat(it.arcane || [])
    .concat(it.arcanes || [])
    .join(" ")
    .toLowerCase();
  const modsText = (it.mods || []).join(" ").toLowerCase();

  if (rawCat === "archgun" || rawCat === "archmelee" || rawCat === "archwing" || /曲翼|archgun|archmelee|archwing/.test(text)) {
    return "archwing";
  }
  if (
    rawCat === "companion_weapon" ||
    rawCat === "sentinel_weapon" ||
    /batoten|巴托腾|akaten|阿卡腾|lacerten|拉卡腾|verglas|维格拉斯|helstrum|tazicor|同伴武器|机械狗.*爪/.test(text)
  ) {
    return "companion_weapon";
  }
  if (rawCat === "primary") return "primary";
  if (rawCat === "secondary") return "secondary";
  if (rawCat === "melee") return "melee";

  if (/次要·|secondary/.test(arcanes) || /黄蜂蛰刺|手枪弹药|双枪|手枪|野火充能者|balefire/.test(`${text} ${modsText}`)) {
    return "secondary";
  }
  if (/近战·|melee/.test(arcanes) || /压迫点|急进猛突|创口溃烂|异况超量|剑|爪|拳|土石坍方|长鞭利爪|仙女剑|diwata|whipclaw|landslide/.test(`${text} ${modsText}`)) {
    return "melee";
  }
  if (/主要·|primary/.test(arcanes) || /膛线|分裂膛室|步枪|霰弹|重炮/.test(`${text} ${modsText}`)) {
    return "primary";
  }
  return "primary";
}

async function loadBuildsOnce() {
  if (state.buildsLoaded) return;
  const listEl = document.getElementById("buildsList");
  listEl.innerHTML = `<div class="empty-state">${isEn() ? "Loading player builds..." : "正在加载玩家固定配卡库..."}</div>`;

  try {
    // 优先读取仓库真实路径 data/Build/companion_and_frame_templates.json，同时兼容 data/companion_and_frame_templates.json
    const [raw, modsCat] = await Promise.all([
      fetchRepoJson([
        "data/Build/companion_and_frame_templates.json",
        "data/companion_and_frame_templates.json",
      ]),
      state.codexCache.mods
        ? Promise.resolve({ mods: state.codexCache.mods })
        : fetchStaticCatalog("./data/mods.json", "data/mod_drops_cache.json").catch(() => null),
    ]);
    if (modsCat) {
      state.modZhToEn = buildModZhToEnMap(modsCat);
    }

    const items = [];
    const pushItem = (cat, subLabel, subject, subjectEn, obj) => {
      const searchParts = [
        subject,
        subjectEn,
        obj.name,
        obj.name_en,
        obj.source_author,
        obj.source_author_en,
        obj.helminth,
        obj.helminth_en,
        obj.aura,
        obj.exilus,
        obj.arcane,
        obj.trait,
        obj.notes,
        obj.notes_en,
        ...(obj.arcanes || []),
        ...(obj.mods || []),
        ...(obj.archon_shards || []),
        ...(obj.signature_mechanics || []),
        ...(obj.operator_arcanes || []),
        ...(obj.amp_arcanes || []),
        ...(obj.focus_mods || []),
        ...(obj.recommended_stats || []),
        obj.exalted_weapon?.name || "",
        obj.exalted_weapon?.name_en || "",
        ...(obj.exalted_weapon?.mods || []),
      ];
      items.push({
        cat,
        subLabel,
        subject: subject || obj.name || "",
        subjectEn: subjectEn || "",
        raw: obj,
        searchBlob: searchParts.filter(Boolean).join(" "),
      });
    };

    for (const it of raw.frame_templates || []) {
      const zh = it.frame_zh || it.frame || "";
      const en = it.frame || "";
      const subj = zh && en && zh !== en ? `${zh} (${en})` : zh || en;
      pushItem("frame", "战甲配卡", subj, en, it);
    }
    for (const it of raw.generic_archetypes || []) {
      pushItem("frame", "通用战甲流派", "通用流派模板", "Generic Archetype", it);
    }
    for (const it of raw.companion_templates || []) {
      pushItem("companion", "同伴配卡", it.name || "同伴", it.name_en || "", it);
    }
    for (const it of raw.companion_riven_recommendations || []) {
      pushItem("companion_weapon", "同伴武器紫卡推荐", it.target || "同伴武器", it.target_en || "", {
        ...it,
        name: `${it.target || "同伴武器"} · 紫卡词条推荐`,
        name_en: it.target_en || "",
      });
    }
    for (const it of raw.weapon_templates || []) {
      const wCat = classifyWeaponTemplate(it);
      pushItem(wCat, BUILD_CAT_LABEL[wCat] || "武器", it.name || "武器", it.name_en || "", it);
    }
    for (const it of raw.necramech_templates || []) {
      const subj = it.necramech_zh ? `${it.necramech_zh} (${it.necramech || ""})` : it.name || "殁世机甲";
      pushItem("necramech", "殁世机甲", subj, it.necramech || "", it);
    }
    for (const it of raw.operator_templates || []) {
      pushItem("operator", "指挥官 / 增幅器", "指挥官 & 专精", "Operator", it);
    }

    state.buildsAll = items;
    state.buildsMetaRaw = {
      game_patch_target: raw.game_patch_target,
      updated_at: raw.updated_at,
    };
    state.buildsLoaded = true;

    updateBuildsMetaLine();

    populateBuildFilters();
    applyBuildFilters();
  } catch (err) {
    listEl.innerHTML = `<div class="empty-state">${isEn() ? "Failed to load builds: " : "加载配卡库失败："}${esc(err.message)}</div>`;
  }
}

function populateBuildFilters() {
  const frameSel = document.getElementById("buildFrameSelect");
  const authorSel = document.getElementById("buildAuthorSelect");

  const frames = new Set();
  const authors = new Set();
  for (const it of state.buildsAll) {
    if (it.cat === "frame" && it.raw.frame) {
      const label = it.raw.frame_zh ? `${it.raw.frame_zh} / ${it.raw.frame}` : it.raw.frame;
      frames.add(`${it.raw.frame}|||${label}`);
    }
    if (it.raw.source_author) {
      authors.add(it.raw.source_author);
    }
  }

  frameSel.innerHTML =
    `<option value="">${isEn() ? `All Warframes (${frames.size})` : `全部战甲 (${frames.size})`}</option>` +
    [...frames]
      .sort((a, b) => a.localeCompare(b, isEn() ? "en-US" : "zh-CN"))
      .map((entry) => {
        const [val, label] = entry.split("|||");
        return `<option value="${esc(val)}">${esc(isEn() ? val : label)}</option>`;
      })
      .join("");
  frameSel.value = state.buildsFrame;

  authorSel.innerHTML =
    `<option value="">${isEn() ? `All Authors (${authors.size})` : `全部来源作者 (${authors.size})`}</option>` +
    [...authors]
      .sort((a, b) => a.localeCompare(b, "zh-CN"))
      .map((a) => `<option value="${esc(a)}">${esc(a)}</option>`)
      .join("");
  authorSel.value = state.buildsAuthor;
}

function isDraftModPlaceholder(name) {
  const s = String(name || "").trim();
  if (!s) return false;
  return /^(?:待补|待确认|未确认|todo|tbd)\b|^(?:待补|待确认|未确认)[(（]/i.test(s);
}

function renderModSlotHtml(modName, idxLabel) {
  const raw = String(modName || "").trim();
  if (isDraftModPlaceholder(raw)) {
    const label = isEn() ? "Unconfirmed" : "未确认";
    return `<div class="mod-slot mod-slot-unconfirmed" title="${esc(raw)}"><span class="mod-idx">${esc(idxLabel)}</span><span class="mod-slot-name">${esc(label)}</span></div>`;
  }
  const formatted = formatBuildMod(raw);
  return `<div class="mod-slot" title="${esc(formatted)}"><span class="mod-idx">${esc(idxLabel)}</span><span class="mod-slot-name">${esc(formatted)}</span></div>`;
}

function highlightBuildNumbers(text) {
  const escaped = esc(text);
  return escaped.replace(
    /([+\-]?\d+(?:\.\d+)?(?:%|x|×|s|秒|米|m|层|发|颗|倍|段)?)/gi,
    '<strong class="build-num">$1</strong>'
  );
}

function buildCopyTextForItem(item) {
  const r = item.raw;
  const subj = isEn() && item.subjectEn ? item.subjectEn : item.subject;
  const name = pickLang(r.name, r.name_en) || subj;
  const lines = [`[${subj}] ${name}`];
  if (r.source_author) lines.push(`${isEn() ? "Author" : "作者"}: ${r.source_author}`);
  if (r.helminth) lines.push(`${isEn() ? "Helminth" : "移植技能"}: ${pickLang(r.helminth, r.helminth_en)}`);
  if (r.aura) lines.push(`${isEn() ? "Aura" : "光环"}: ${formatBuildMod(r.aura)}`);
  if (r.exilus) lines.push(`${isEn() ? "Exilus" : "特殊"}: ${formatBuildMod(r.exilus)}`);
  const arcaneList = Array.isArray(r.arcanes) ? r.arcanes : r.arcane ? [r.arcane] : [];
  if (arcaneList.length) {
    lines.push(`${isEn() ? "Arcanes" : "赋能"}: ${arcaneList.map((a) => formatBuildArcane(a)).join(" / ")}`);
  }
  if (Array.isArray(r.mods) && r.mods.length) {
    lines.push(
      `Mods: ${r.mods
        .map((m) => (isDraftModPlaceholder(m) ? (isEn() ? "Unconfirmed" : "未确认") : formatBuildMod(m)))
        .join(" | ")}`
    );
  }
  if (r.exalted_weapon && Array.isArray(r.exalted_weapon.mods) && r.exalted_weapon.mods.length) {
    const ewName = pickLang(r.exalted_weapon.name, r.exalted_weapon.name_en);
    lines.push(
      `${isEn() ? "Exalted" : "显赫"} (${ewName}): ${r.exalted_weapon.mods.map((m) => formatBuildMod(m)).join(" | ")}`
    );
  }
  const notes = pickLang(r.notes, r.notes_en);
  if (notes) lines.push(`${isEn() ? "Notes" : "备注"}: ${notes}`);
  return lines.join("\n");
}

function getBuildGroupKey(item) {
  if (item.cat === "frame" && item.raw.frame) return `frame:${item.raw.frame}`;
  return `${item.cat}:${item.subjectEn || item.subject}`;
}

function getBuildGroupLabel(group) {
  if (!group || !group.items.length) return "";
  const first = group.items[0];
  return isEn() && first.subjectEn ? first.subjectEn : first.subject;
}

function computeBuildGroups(items) {
  const map = new Map();
  for (const it of items) {
    const key = getBuildGroupKey(it);
    if (!map.has(key)) {
      map.set(key, { key, cat: it.cat, subLabel: it.subLabel, items: [] });
    }
    map.get(key).items.push(it);
  }
  return [...map.values()];
}

function applyBuildFilters(resetLimit = true) {
  if (resetLimit) state.buildsLimit = 36;
  state.buildsFiltered = state.buildsAll.filter((it) => {
    if (state.buildsCat !== "all" && it.cat !== state.buildsCat) return false;
    if (state.buildsFrame && (it.raw.frame || "") !== state.buildsFrame) return false;
    if (state.buildsAuthor && (it.raw.source_author || "") !== state.buildsAuthor) return false;
    if (state.buildsSearch && !matchTokens(it.searchBlob, state.buildsSearch)) return false;
    return true;
  });
  state.buildsGroups = computeBuildGroups(state.buildsFiltered);
  if (
    state.buildsActiveTab !== "all" &&
    !state.buildsGroups.some((g) => g.key === state.buildsActiveTab)
  ) {
    state.buildsActiveTab = "all";
  }
  renderBuilds();
}

function resolveSourceLink(raw) {
  if (raw.source_url) return raw.source_url;
  const plat = String(raw.source_platform || "").toLowerCase();
  const sid = String(raw.source_id || "").trim();
  if (!sid) return "";
  if (plat === "bilibili" && /^BV/i.test(sid)) return `https://www.bilibili.com/video/${encodeURIComponent(sid)}`;
  if (plat === "nga" && /^\d+$/.test(sid)) return `https://bbs.nga.cn/read.php?tid=${encodeURIComponent(sid)}`;
  return "";
}

function renderBuilds() {
  const tabsEl = document.getElementById("buildSubjectTabs");
  const listEl = document.getElementById("buildsList");
  const countEl = document.getElementById("buildsCountBadge");
  const moreWrap = document.getElementById("buildsMoreWrap");

  const groups = state.buildsGroups || computeBuildGroups(state.buildsFiltered);
  countEl.textContent = isEn()
    ? `${state.buildsFiltered.length} builds · ${groups.length} groups`
    : `${state.buildsFiltered.length} 套 · ${groups.length} 组`;

  if (tabsEl) {
    if (groups.length > 1) {
      const allBtn = `<button type="button" class="build-subject-tab${state.buildsActiveTab === "all" ? " active" : ""}" data-group-tab="all" role="tab" aria-selected="${state.buildsActiveTab === "all"}">${isEn() ? "All" : "全部"} <span class="build-tab-count">${groups.length}</span></button>`;
      const groupBtns = groups
        .map((g) => {
          const active = state.buildsActiveTab === g.key;
          const label = getBuildGroupLabel(g);
          return `<button type="button" class="build-subject-tab${active ? " active" : ""}" data-group-tab="${esc(g.key)}" role="tab" aria-selected="${active}">${esc(label)} <span class="build-tab-count">${g.items.length}</span></button>`;
        })
        .join("");
      tabsEl.innerHTML = allBtn + groupBtns;
    } else {
      tabsEl.innerHTML = "";
    }
  }

  if (groups.length === 0) {
    listEl.innerHTML = `<div class="empty-state">${isEn() ? "No matching builds found. Try adjusting search terms or filters." : "未找到匹配的配卡，请尝试调整搜索词或筛选条件。"}</div>`;
    moreWrap.hidden = true;
    return;
  }

  const visibleGroups =
    state.buildsActiveTab === "all"
      ? groups
      : groups.filter((g) => g.key === state.buildsActiveTab);

  const slice = state.buildsActiveTab === "all" ? visibleGroups.slice(0, state.buildsLimit) : visibleGroups;
  listEl.innerHTML = slice.map(renderBuildGroupCard).join("");
  moreWrap.hidden = state.buildsActiveTab !== "all" || visibleGroups.length <= state.buildsLimit;
}

function renderBuildGroupCard(group) {
  const savedIdx = state.buildsSelectedIdx.get(group.key) || 0;
  const activeIdx = Math.min(Math.max(savedIdx, 0), group.items.length - 1);
  const activeItem = group.items[activeIdx];
  const isExpanded = state.buildsExpanded.has(group.key);
  const groupLabel = getBuildGroupLabel(group);

  const optionsHtml = group.items
    .map((it, idx) => {
      const variantName = pickLang(it.raw.name, it.raw.name_en) || groupLabel;
      const authorSuffix = it.raw.source_author ? ` · ${it.raw.source_author}` : "";
      return `<option value="${idx}"${idx === activeIdx ? " selected" : ""}>${esc(variantName + authorSuffix)}</option>`;
    })
    .join("");

  const toggleText = isExpanded
    ? isEn() ? "Collapse ▴" : "收起 ▴"
    : isEn() ? "Expand ▾" : "展开详情 ▾";

  return `
    <article class="build-card${isExpanded ? " is-expanded" : ""}" data-group-key="${esc(group.key)}">
      <div class="build-row-bar">
        <div class="build-row-left">
          <span class="badge badge-gold">${esc(getBuildCatLabel(group.cat) || group.subLabel)}</span>
          <span class="build-subject" title="${esc(groupLabel)}">${esc(groupLabel)}</span>
        </div>
        <div class="build-row-controls">
          <select class="select-field build-variant-select" data-variant-for="${esc(group.key)}" aria-label="${esc(groupLabel)}">
            ${optionsHtml}
          </select>
          <button type="button" class="btn btn-secondary build-toggle-btn" data-toggle-for="${esc(group.key)}" aria-expanded="${isExpanded}">${toggleText}</button>
        </div>
      </div>
      ${isExpanded ? renderBuildDetailBody(activeItem, group.key, activeIdx) : ""}
    </article>
  `;
}

function renderBuildDetailBody(item, groupKey, activeIdx) {
  const r = item.raw;
  const link = resolveSourceLink(r);
  const authorHtml = r.source_author
    ? `<span>👤 ${esc(r.source_author)}${r.source_platform ? ` · ${esc(r.source_platform.toUpperCase())}` : ""}</span>`
    : "";

  const kvRows = [];
  if (r.helminth) kvRows.push([isEn() ? "Helminth" : "移植技能", pickLang(r.helminth, r.helminth_en)]);
  if (r.trait) kvRows.push([isEn() ? "Trait" : "专属特性", isEn() ? (BUILD_TRAIT_EN[r.trait] || r.trait) : r.trait]);
  if (Array.isArray(r.archon_shards) && r.archon_shards.length) {
    kvRows.push([isEn() ? "Archon Shards" : "执刑官源力石", renderArchonShards(r.archon_shards), true]);
  }
  const arcaneList = Array.isArray(r.arcanes) ? r.arcanes : r.arcane ? [r.arcane] : [];
  if (arcaneList.length) {
    kvRows.push([isEn() ? "Arcanes" : "赋能", renderArcaneChips(arcaneList), true]);
  }
  if (Array.isArray(r.operator_arcanes) && r.operator_arcanes.length) {
    kvRows.push([isEn() ? "Operator Arcanes" : "指挥官赋能", renderArcaneChips(r.operator_arcanes), true]);
  }
  if (Array.isArray(r.amp_arcanes) && r.amp_arcanes.length) {
    kvRows.push([isEn() ? "Amp Arcanes" : "增幅器赋能", renderArcaneChips(r.amp_arcanes), true]);
  }
  if (Array.isArray(r.recommended_stats) && r.recommended_stats.length) {
    kvRows.push([isEn() ? "Riven Stats" : "推荐紫卡词条", r.recommended_stats.join(" / ")]);
  }

  // 四维面板统一对齐（缺失统一显示 —）
  const ps = r.panel_stats && typeof r.panel_stats === "object" ? r.panel_stats : {};
  const coreKeys = [
    ["strength", isEn() ? "Strength" : "强度"],
    ["duration", isEn() ? "Duration" : "持续"],
    ["efficiency", isEn() ? "Efficiency" : "效率"],
    ["range", isEn() ? "Range" : "范围"],
  ];
  const corePanelHtml = `<div class="build-panel-stats">${coreKeys
    .map(([k, label]) => {
      const val = ps[k];
      const hasVal = val !== undefined && val !== null && String(val).trim() !== "";
      return `<div class="build-panel-cell"><span class="build-panel-label">${esc(label)}</span><span class="build-panel-value${hasVal ? "" : " is-empty"}">${hasVal ? esc(val) : "—"}</span></div>`;
    })
    .join("")}</div>`;

  const extraStats = Object.entries(ps).filter(
    ([k]) => !["strength", "duration", "efficiency", "range"].includes(String(k).toLowerCase())
  );
  const extraPanelHtml = extraStats.length
    ? `<div class="tag-list">${extraStats
        .map(([k, v]) => {
          const pair = BUILD_PANEL_STAT_LABELS[String(k).toLowerCase()];
          const label = pair ? (isEn() ? pair[1] : pair[0]) : k;
          return `<span class="mini-tag mono">${esc(label)}: ${esc(v)}</span>`;
        })
        .join("")}</div>`
    : "";

  const specialModsHtml = renderSpecialMods(r.aura, r.exilus);
  const modsHtml =
    Array.isArray(r.mods) && r.mods.length
      ? `<div class="mod-grid">${r.mods
          .map((m, i) => renderModSlotHtml(m, String(i + 1).padStart(2, "0")))
          .join("")}</div>`
      : "";

  let operatorExtra = "";
  if (r.amp_builds && typeof r.amp_builds === "object") {
    const ampRows = Object.entries(r.amp_builds)
      .map(
        ([k, parts]) =>
          `<div class="build-kv-row"><span class="build-kv-key mono">${esc(k)}</span><span class="build-kv-val">${esc((parts || []).join(" + "))}</span></div>`
      )
      .join("");
    operatorExtra += `<div class="sub-block"><div class="sub-block-title">${isEn() ? "Amp Builds" : "增幅器组合"}</div>${ampRows}</div>`;
  }
  if (Array.isArray(r.focus_mods) && r.focus_mods.length) {
    operatorExtra += `<div class="sub-block"><div class="sub-block-title">${isEn() ? "Focus Mods" : "专精配卡"}</div><div class="tag-list">${r.focus_mods
      .map((m) => `<span class="mini-tag">${esc(formatBuildMod(m))}</span>`)
      .join("")}</div></div>`;
  }

  let exaltedHtml = "";
  if (r.exalted_weapon && typeof r.exalted_weapon === "object") {
    const ew = r.exalted_weapon;
    const ewArcanes = Array.isArray(ew.arcanes) ? ew.arcanes : ew.arcane ? [ew.arcane] : [];
    const ewArcanesHtml = ewArcanes.length
      ? `<div class="build-kv-row"><span class="build-kv-key">${isEn() ? "Arcane" : "赋能"}</span><span class="build-kv-val">${renderArcaneChips(ewArcanes)}</span></div>`
      : "";
    const ewSpecialModsHtml = renderSpecialMods(ew.aura, ew.exilus);
    const ewName = pickLang(ew.name, ew.name_en);
    const ewNotes = pickLang(ew.notes, ew.notes_en);
    exaltedHtml = `
      <div class="sub-block">
        <div class="sub-block-title">⚔️ ${isEn() ? "Exalted Weapon: " : "显赫武器："}${esc(ewName)}</div>
        ${ewArcanesHtml}
        ${ewSpecialModsHtml}
        ${
          Array.isArray(ew.mods) && ew.mods.length
            ? `<div class="mod-grid">${ew.mods
                .map((m, i) => renderModSlotHtml(m, String(i + 1).padStart(2, "0")))
                .join("")}</div>`
            : ""
        }
        ${ewNotes ? `<div style="font-size:12px;color:var(--text-secondary)">${highlightBuildNumbers(ewNotes)}</div>` : ""}
      </div>
    `;
  }

  const mechList =
    isEn() && Array.isArray(r.signature_mechanics_en) && r.signature_mechanics_en.length
      ? r.signature_mechanics_en
      : r.signature_mechanics;
  const mechHtml =
    Array.isArray(mechList) && mechList.length
      ? `<div class="tag-list">${mechList.map((s) => `<span class="mini-tag">✦ ${esc(s)}</span>`).join("")}</div>`
      : "";

  const notesText = pickLang(r.notes, r.notes_en);

  return `
    <div class="build-detail-body">
      <div class="build-meta-bar">
        <div class="build-meta">
          ${authorHtml}
          ${r.updated_at ? `<span class="mono">📅 ${esc(r.updated_at)}</span>` : ""}
        </div>
        <div class="build-action-btns">
          <button type="button" class="btn btn-secondary btn-xs btn-copy-build" data-copy-group="${esc(groupKey)}" data-copy-idx="${activeIdx}">${isEn() ? "Copy Build" : "复制配卡"}</button>
          ${link ? `<a class="btn btn-secondary btn-xs" href="${esc(link)}" target="_blank" rel="noopener noreferrer">${isEn() ? "Source ↗" : "原视频 ↗"}</a>` : ""}
        </div>
      </div>

      ${
        kvRows.length
          ? `<div class="build-kv">${kvRows
              .map(
                ([k, v, isHtml]) =>
                  `<div class="build-kv-row"><span class="build-kv-key">${esc(k)}</span><span class="build-kv-val">${isHtml ? v : esc(v)}</span></div>`
              )
              .join("")}</div>`
          : ""
      }

      ${corePanelHtml}
      ${extraPanelHtml}
      ${specialModsHtml}
      ${modsHtml}
      ${operatorExtra}
      ${exaltedHtml}
      ${mechHtml}
      ${notesText ? `<div class="build-notes">${highlightBuildNumbers(notesText)}</div>` : ""}
    </div>
  `;
}

function renderBuildCard(item) {
  return renderBuildDetailBody(item, getBuildGroupKey(item), 0);
}

/* ==========================================================================
   3. 资料图鉴
   ========================================================================== */

async function fetchStaticCatalog(localDocsPath, fallbackRepoPath) {
  try {
    const res = await fetch(localDocsPath, { cache: "default" });
    if (res.ok) return await res.json();
  } catch {}
  return await fetchRepoJson(fallbackRepoPath);
}

async function ensureCodexSubLoaded(sub) {
  const listEl = document.getElementById("codexList");
  const needKey = sub === "warframes" || sub === "weapons" ? "gear" : sub;
  if (state.codexCache[needKey]) return;

  listEl.innerHTML = `<div class="empty-state">正在加载图鉴数据...</div>`;
  if (needKey === "resources") {
    state.codexCache.resources = await fetchRepoJson("data/resources_wiki.json");
  } else if (needKey === "mods") {
    const d = await fetchStaticCatalog("./data/mods.json", "data/mod_drops_cache.json");
    state.codexCache.mods = d.mods || [];
  } else if (needKey === "gear") {
    const d = await fetchStaticCatalog("./data/gear.json", "data/gear_drops_cache.json");
    state.codexCache.gear = d.gear || [];
  }
}

async function switchCodexSub(sub) {
  state.codexSub = sub;
  state.codexTag = "";
  state.codexLimit = 48;

  document.querySelectorAll("#codexSubChips .chip").forEach((b) => {
    b.classList.toggle("active", b.dataset.sub === sub);
  });

  try {
    await ensureCodexSubLoaded(sub);
    populateCodexTags();
    applyCodexFilters();
  } catch (err) {
    document.getElementById("codexList").innerHTML = `<div class="empty-state">加载图鉴失败：${esc(err.message)}</div>`;
  }
}

function getCurrentCodexSource() {
  if (state.codexSub === "resources") return state.codexCache.resources || [];
  if (state.codexSub === "mods") return state.codexCache.mods || [];
  const gear = state.codexCache.gear || [];
  if (state.codexSub === "warframes") return gear.filter((g) => g.kind === "warframe");
  if (state.codexSub === "weapons") return gear.filter((g) => g.kind === "weapon");
  return [];
}

function populateCodexTags() {
  const sel = document.getElementById("codexTagSelect");
  const src = getCurrentCodexSource();
  const tagMap = new Map();

  for (const item of src) {
    if (state.codexSub === "resources" && item.category) {
      tagMap.set(item.category, fmtResCatByLang(item.category));
    } else if (state.codexSub === "mods" && item.tp) {
      const canonKey = getModCategoryKey(item.tp);
      tagMap.set(canonKey, getModCategoryLabel(item.tp));
    } else if ((state.codexSub === "warframes" || state.codexSub === "weapons") && item.primary_source_zh) {
      tagMap.set(item.primary_source_zh, fmtGearSrcByLang(item.primary_source_zh));
    }
  }

  const allLabel = isEn() ? `All Categories (${tagMap.size})` : `全部分类 (${tagMap.size})`;
  sel.innerHTML =
    `<option value="">${esc(allLabel)}</option>` +
    [...tagMap.entries()]
      .sort((a, b) => a[1].localeCompare(b[1], "zh-CN"))
      .map(([val, label]) => `<option value="${esc(val)}">${esc(label)}</option>`)
      .join("");
  sel.value = state.codexTag;
}

function applyCodexFilters(resetLimit = true) {
  if (resetLimit) state.codexLimit = 48;
  const src = getCurrentCodexSource();
  const q = state.codexSearch;
  const tag = state.codexTag;

  state.codexFiltered = src.filter((item) => {
    if (state.codexSub === "resources") {
      if (tag && item.category !== tag) return false;
      if (q) {
        const blob = [
          item.name_zh,
          item.name_en,
          item.category,
          ...(item.aliases || []),
          ...(item.top_methods || []).map((m) => `${m.title} ${m.location} ${m.tips}`),
        ].join(" ");
        if (!matchTokens(blob, q)) return false;
      }
      return true;
    }

    if (state.codexSub === "mods") {
      if (tag && getModCategoryKey(item.tp) !== tag) return false;
      if (q) {
        const blob = [
          item.zh,
          item.en,
          item.tp,
          getModCategoryLabel(item.tp),
          item.rar,
          ...(item.sr || []).slice(0, 8).map((s) => `${s.zh || ""} ${s.en || ""}`),
        ].join(" ");
        if (!matchTokens(blob, q)) return false;
      }
      return true;
    }

    // warframes / weapons
    if (tag && item.primary_source_zh !== tag) return false;
    if (q) {
      const compText = (item.components || [])
        .map((c) => `${c.name_zh || ""} ${(c.sources || []).slice(0, 3).map((s) => `${s.location_zh || ""} ${s.location_en || ""}`).join(" ")}`)
        .join(" ");
      const blob = `${item.name_zh || ""} ${item.name_en || ""} ${item.primary_source_zh || ""} ${compText}`;
      if (!matchTokens(blob, q)) return false;
    }
    return true;
  });

  renderCodex();
}

function renderCodex() {
  const listEl = document.getElementById("codexList");
  const countEl = document.getElementById("codexCountBadge");
  const moreWrap = document.getElementById("codexMoreWrap");

  countEl.textContent = isEn() ? `${state.codexFiltered.length} items` : `${state.codexFiltered.length} 项`;
  if (state.codexFiltered.length === 0) {
    listEl.innerHTML = `<div class="empty-state">未找到匹配的图鉴条目。</div>`;
    moreWrap.hidden = true;
    return;
  }

  const slice = state.codexFiltered.slice(0, state.codexLimit);
  if (state.codexSub === "resources") {
    listEl.innerHTML = slice.map(renderResourceCard).join("");
  } else if (state.codexSub === "mods") {
    listEl.innerHTML = slice.map(renderModCard).join("");
  } else {
    listEl.innerHTML = slice.map(renderGearCard).join("");
  }
  moreWrap.hidden = state.codexFiltered.length <= state.codexLimit;
}

function renderResourceCard(item) {
  const methods = (item.top_methods || []).slice(0, 3);
  const titleMain = isEn() ? (item.name_en || item.name_zh) : (item.name_zh || item.name_en);
  const titleSub = isEn() ? (item.name_zh || "") : (item.name_en || "");
  const wikiLabel = isEn() ? "Wiki ↗" : "Wiki 详情 ↗";
  return `
    <details class="codex-card collapsible-card">
      <summary class="card-fold-summary">
        <div class="card-fold-summary-left">
          <h3 class="codex-name"${titleSub ? ` title="${esc(titleSub)}"` : ""}>${esc(titleMain)}</h3>
        </div>
        <div class="card-fold-summary-right">
          <span class="badge badge-gold">${esc(fmtResCatByLang(item.category))}</span>
          <span class="fold-chevron" aria-hidden="true">▸</span>
        </div>
      </summary>
      <div class="card-fold-body">
        <div class="drop-list">
          ${methods
            .map((m, i) => {
              const rankNum = m.rank || i + 1;
              const rankLabel = isEn() ? `Top ${rankNum}` : `#${rankNum}`;
              const mTitle = pickLang(m.title, m.title_en);
              const mLoc = pickLang(m.location, m.location_en);
              const mTips = pickLang(m.tips, m.tips_en);
              return `
            <div class="drop-row">
              <div class="drop-row-top">
                <span class="drop-loc">${esc(rankLabel)} ${esc(mTitle)}</span>
              </div>
              ${mLoc ? `<div class="drop-tip" style="color:var(--gold-bright)">📍 ${esc(mLoc)}</div>` : ""}
              ${mTips ? `<div class="drop-tip">${esc(mTips)}</div>` : ""}
            </div>
          `;
            })
            .join("")}
        </div>
        ${
          item.wiki_url
            ? `<div style="margin-top:auto;font-size:12px"><a href="${esc(item.wiki_url)}" target="_blank" rel="noopener noreferrer">🔗 ${wikiLabel}</a></div>`
            : ""
        }
      </div>
    </details>
  `;
}

function renderModCard(item) {
  const sources = (item.sr || []).slice(0, 4);
  const catLabel = getModCategoryLabel(item.tp);
  const rarLabel = isEn() ? (item.rar || "") : (RARITY_ZH[item.rar] || item.rar || "");
  const polKey = String(item.pol || "").toLowerCase();
  const polIcon = POLARITY_ICON_FILES.has(polKey) ? maskIconHtml(`polarities/pol_${polKey}.png`, true) : "";
  const titleMain = isEn() ? (item.en || item.zh) : (item.zh || item.en);
  const titleSub = isEn() ? (item.zh || "") : (item.en || "");
  return `
    <details class="codex-card collapsible-card">
      <summary class="card-fold-summary">
        <div class="card-fold-summary-left">
          <h3 class="codex-name"${titleSub ? ` title="${esc(titleSub)}"` : ""}>${esc(titleMain)}</h3>
        </div>
        <div class="card-fold-summary-right">
          <span class="badge badge-gold">${esc(catLabel)}</span>
          <span class="fold-chevron" aria-hidden="true">▸</span>
        </div>
      </summary>
      <div class="card-fold-body">
        <div class="tag-list">
          ${rarLabel ? `<span class="mini-tag">${isEn() ? "Rarity" : "稀有度"}：${esc(rarLabel)}</span>` : ""}
          ${item.pol ? `<span class="mini-tag icon-inline">${polIcon}<span>${isEn() ? "Polarity" : "极性"}：${esc(item.pol)}</span></span>` : ""}
        </div>
        <div class="drop-list">
          ${
            sources.length
              ? sources
                  .map(
                    (s) => `
                <div class="drop-row">
                  <div class="drop-row-top">
                    <span class="drop-loc">${esc(s.zh || s.en || "未知出处")}${s.rot ? ` [${esc(s.rot)}轮]` : ""}</span>
                    ${s.ch ? `<span class="drop-chance">${Number(s.ch).toFixed(2)}%</span>` : ""}
                  </div>
                  ${s.nz ? `<div class="drop-tip">${esc(s.nz)}</div>` : ""}
                </div>
              `
                  )
                  .join("")
              : `<div class="drop-tip">暂无掉落明细，请查阅 Wiki。</div>`
          }
        </div>
        ${
          item.wu
            ? `<div style="margin-top:auto;font-size:12px"><a href="${esc(item.wu)}" target="_blank" rel="noopener noreferrer">🔗 ${isEn() ? "Wiki ↗" : "Wiki 详情 ↗"}</a></div>`
            : ""
        }
      </div>
    </details>
  `;
}

function renderGearCard(item) {
  const comps = (item.components || []).slice(0, 4);
  const titleMain = isEn() ? (item.name_en || item.name_zh) : (item.name_zh || item.name_en);
  const titleSub = isEn() ? (item.name_zh || "") : (item.name_en || "");
  return `
    <details class="codex-card collapsible-card">
      <summary class="card-fold-summary">
        <div class="card-fold-summary-left">
          <h3 class="codex-name"${titleSub ? ` title="${esc(titleSub)}"` : ""}>${esc(titleMain)}</h3>
          ${item.mastery_req ? `<div class="codex-en">MR ${esc(item.mastery_req)}</div>` : ""}
        </div>
        <div class="card-fold-summary-right">
          <span class="badge badge-gold">${esc(fmtGearSrcByLang(item.primary_source_zh))}</span>
          <span class="fold-chevron" aria-hidden="true">▸</span>
        </div>
      </summary>
      <div class="card-fold-body">
        <div class="drop-list">
          ${
            comps.length
              ? comps
                  .map((c) => {
                    const topSrc = (c.sources || [])[0];
                    return `
                      <div class="drop-row">
                        <div class="drop-row-top">
                          <span class="drop-loc">${esc(c.name_zh || c.name_en)}</span>
                          ${topSrc?.chance ? `<span class="drop-chance">${Number(topSrc.chance).toFixed(1)}%</span>` : ""}
                        </div>
                        <div class="drop-tip">${esc(topSrc ? topSrc.location_zh || topSrc.location_en : "详见 Wiki")}${topSrc?.rotation ? ` (${esc(topSrc.rotation)}轮)` : ""}</div>
                      </div>
                    `;
                  })
                  .join("")
              : `<div class="drop-tip">${isEn() ? "Core source: " : "核心途径："}${esc(item.primary_source_zh || (isEn() ? "Market / Missions" : "商店 / 任务"))}</div>`
          }
        </div>
        ${
          item.wiki_url
            ? `<div style="margin-top:auto;font-size:12px"><a href="${esc(item.wiki_url)}" target="_blank" rel="noopener noreferrer">🔗 ${isEn() ? "Wiki ↗" : "Wiki 详情 ↗"}</a></div>`
            : ""
        }
      </div>
    </details>
  `;
}

/* ==========================================================================
   4. 遗物速查（零 WM 查价，仅展示掉落、稀有度、杜卡德与 Radshare 喊话）
   ========================================================================== */

const RELIC_STATUS_META = {
  active: { label: "常规在池", label_en: "Active", cls: "st-active" },
  tau_legends: { label: "Tau 永久", label_en: "Tau Permanent", cls: "st-tau_legends" },
  railjack: { label: "九重天", label_en: "Railjack", cls: "st-railjack" },
  resurgence: { label: "Prime 重生", label_en: "Resurgence", cls: "st-resurgence" },
  baro: { label: "奸商限定", label_en: "Baro", cls: "st-baro" },
  vaulted: { label: "已入库", label_en: "Vaulted", cls: "st-vaulted" },
};

async function loadRelicsOnce() {
  if (state.relicsLoaded) return;
  const listEl = document.getElementById("relicsList");
  listEl.innerHTML = `<div class="empty-state">正在加载遗物目录...</div>`;

  try {
    const [catalog, overrides] = await Promise.all([
      fetchStaticCatalog("./data/relics.json", "data/relic_catalog_cache.json"),
      fetchRepoJson("data/relic_overrides.json").catch(() => null),
    ]);

    state.relicOverrides = overrides;
    state.relicsAll = (catalog.relics || []).map((r) => {
      const dropsBlob = (r.dr || []).map((d) => `${d.zh || ""} ${d.en || ""}`).join(" ");
      return {
        ...r,
        searchBlob: `${r.zh || ""} ${r.en || ""} ${r.t || ""} ${r.c || ""} ${dropsBlob}`,
      };
    });
    state.relicsLoaded = true;

    renderAyaBanner();
    applyRelicFilters();
  } catch (err) {
    listEl.innerHTML = `<div class="empty-state">加载遗物目录失败：${esc(err.message)}</div>`;
  }
}

function getRelicEffectiveStatus(r) {
  const enLower = String(r.en || "").toLowerCase();
  if (state.resurgenceRelicSet.has(enLower)) return "resurgence";
  return RELIC_STATUS_META[r.bs] ? r.bs : "vaulted";
}

function renderAyaBanner() {
  const el = document.getElementById("ayaBanner");
  const recs = state.relicOverrides?.aya_farming_recommendations;
  if (!Array.isArray(recs) || recs.length === 0) {
    el.hidden = true;
    return;
  }
  el.hidden = false;
  el.innerHTML = `
    <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap">
      <strong style="color:var(--gold-bright);font-size:13px">${isEn() ? "✨ Efficient Aya Farming Spots (Prime Resurgence)" : "✨ 阿耶精华（Prime 重生兑换）高效率速刷点"}</strong>
      <span class="badge mono">${isEn() ? "from relic_overrides.json" : "来自 relic_overrides.json"}</span>
    </div>
    <div class="aya-grid">
      ${recs
        .map(
          (it) => `
        <div class="aya-item">
          <div style="font-weight:600;color:var(--text-primary)">${esc(isEn() ? (it.node_en || it.node_zh) : (it.node_zh || it.node_en))}</div>
          <div class="mono" style="color:var(--gold-bright);margin-top:2px">${isEn() ? `~${esc(it.avg_min)} min` : `约 ${esc(it.avg_min)} 分钟`} · ${esc(it.drop_chance)}%</div>
          <div style="color:var(--text-muted);margin-top:2px">${esc(isEn() ? (it.note_en || it.note_zh || "") : (it.note_zh || ""))}</div>
        </div>
      `
        )
        .join("")}
    </div>
  `;
}

function applyRelicFilters(resetLimit = true) {
  if (resetLimit) state.relicsLimit = 48;
  state.relicsFiltered = state.relicsAll.filter((r) => {
    const st = getRelicEffectiveStatus(r);
    if (state.relicsStatus !== "all" && st !== state.relicsStatus) return false;
    if (state.relicsTier && r.t !== state.relicsTier) return false;
    if (state.relicsSearch && !matchTokens(r.searchBlob, state.relicsSearch)) return false;
    return true;
  });
  renderRelics();
}

function renderRelics() {
  const listEl = document.getElementById("relicsList");
  const countEl = document.getElementById("relicsCountBadge");
  const moreWrap = document.getElementById("relicsMoreWrap");

  countEl.textContent = isEn() ? `${state.relicsFiltered.length} relics` : `${state.relicsFiltered.length} 枚`;
  if (state.relicsFiltered.length === 0) {
    listEl.innerHTML = `<div class="empty-state">未找到匹配的遗物或 Prime 部件。</div>`;
    moreWrap.hidden = true;
    return;
  }

  const slice = state.relicsFiltered.slice(0, state.relicsLimit);
  listEl.innerHTML = slice.map(renderRelicCard).join("");
  moreWrap.hidden = state.relicsFiltered.length <= state.relicsLimit;
}

function renderRelicCard(r) {
  const st = getRelicEffectiveStatus(r);
  const stMeta = RELIC_STATUS_META[st] || RELIC_STATUS_META.vaulted;
  const drops = Array.isArray(r.dr) ? r.dr : [];
  const topSrc = Array.isArray(r.sr) && r.sr.length ? r.sr[0] : null;
  const stLabel = isEn() ? (stMeta.label_en || stMeta.label) : stMeta.label;
  const srcHint = topSrc
    ? isEn()
      ? `Recommended: ${topSrc.pe || topSrc.pz || ""}-${topSrc.ne || topSrc.nz || ""} (${topSrc.me || topSrc.mz || ""}${topSrc.rot ? ` Rot ${topSrc.rot}` : ""})`
      : `推荐刷点：${topSrc.pz || topSrc.pe || ""}-${topSrc.nz || topSrc.ne || ""} (${topSrc.mz || topSrc.me || ""}${topSrc.rot ? ` ${topSrc.rot}轮` : ""})`
    : stLabel;
  const radText = isEn()
    ? `H [${r.en || r.zh}] Radshare 1/4`
    : `开 [${r.zh || r.en}] 光辉 4=1`;
  const radBtnLabel = isEn() ? "Copy Radshare" : "复制 Radshare 喊话";
  const tierIcon = RELIC_TIER_ICON[r.t] ? maskIconHtml(RELIC_TIER_ICON[r.t], true) : "";

  const titleMain = isEn() ? (r.en || r.zh) : (r.zh || r.en);
  const titleSub = isEn() ? (r.zh || "") : (r.en || "");

  return `
    <details class="relic-card collapsible-card">
      <summary class="card-fold-summary">
        <div class="card-fold-summary-left">
          <h3 class="relic-title icon-inline"${titleSub ? ` title="${esc(titleSub)}"` : ""}>${tierIcon}<span>${esc(titleMain)}</span></h3>
        </div>
        <div class="card-fold-summary-right">
          <span class="status-badge ${stMeta.cls}">${esc(stLabel)}</span>
          <span class="fold-chevron" aria-hidden="true">▸</span>
        </div>
      </summary>

      <div class="card-fold-body">
        <div class="relic-drops">
          ${drops
            .map((d) => {
              const rar = d.rarity || "Common";
              const ducatHtml = d.ducats ? `<span class="icon-inline" style="color:var(--gold-bright)">${esc(d.ducats)}${colorIconHtml("ducats.png", true, "D")}</span>` : "";
              const chanceStr =
                d.intact !== undefined && d.radiant !== undefined
                  ? `${d.intact}% / ${d.radiant}%`
                  : "";
              return `
                <div class="relic-drop-row rar-${esc(rar)}">
                  <span class="rar-text-${esc(rar)}">${esc(isEn() ? (d.en || d.zh) : (d.zh || d.en))}</span>
                  <span class="relic-drop-meta">
                    ${chanceStr ? `<span title="完整 / 光辉概率">${esc(chanceStr)}</span>` : ""}
                    ${ducatHtml}
                  </span>
                </div>
              `;
            })
            .join("")}
        </div>

        <div class="relic-foot">
          <span class="relic-src-note" title="${esc(srcHint)}">${esc(srcHint)}</span>
          <button type="button" class="btn btn-secondary btn-sm btn-radshare" data-rad="${esc(radText)}">
            ${esc(radBtnLabel)}
          </button>
        </div>
      </div>
    </details>
  `;
}

/* ==========================================================================
   6. 桌面端下载页 (#download)
   ========================================================================== */

const RELEASE_API_URL = "https://api.github.com/repos/YJGame/Riven-Lens/releases/latest";
const RELEASE_CACHE_TTL_MS = 10 * 60 * 1000;

// 仅在 GitHub API 限流或离线时作为兜底快照使用
const RELEASE_FALLBACK = {
  tag_name: "v3.0.0",
  name: "Riven Lens v3.0.0 (2026-12-29)",
  html_url: "https://github.com/YJGame/Riven-Lens/releases/tag/v3.0.0",
  published_at: "2026-11-25T23:11:15Z",
  assets: [
    {
      name: "RivenLens_v3.0.0_Windows_Installer.exe",
      size: 75073587,
      updated_at: "2026-12-29T22:41:39Z",
      browser_download_url: "https://github.com/YJGame/Riven-Lens/releases/download/v3.0.0/RivenLens_v3.0.0_Windows_Installer.exe",
    },
    {
      name: "RivenLens_v3.0.0_Windows_Portable.zip",
      size: 101172208,
      updated_at: "2026-12-29T22:41:39Z",
      browser_download_url: "https://github.com/YJGame/Riven-Lens/releases/download/v3.0.0/RivenLens_v3.0.0_Windows_Portable.zip",
    },
    {
      name: "RivenLens_v3.0.0_macOS_arm64.dmg",
      size: 115894727,
      updated_at: "2026-12-12T01:47:48Z",
      browser_download_url: "https://github.com/YJGame/Riven-Lens/releases/download/v3.0.0/RivenLens_v3.0.0_macOS_arm64.dmg",
    },
    {
      name: "RivenLens_v3.0.0_macOS_Source.tar.gz",
      size: 3726039,
      updated_at: "2026-12-29T03:53:12Z",
      browser_download_url: "https://github.com/YJGame/Riven-Lens/releases/download/v3.0.0/RivenLens_v3.0.0_macOS_Source.tar.gz",
    },
    {
      name: "RivenLens_v3.0.0_macOS_Source.zip",
      size: 3751526,
      updated_at: "2026-12-29T03:53:12Z",
      browser_download_url: "https://github.com/YJGame/Riven-Lens/releases/download/v3.0.0/RivenLens_v3.0.0_macOS_Source.zip",
    },
    {
      name: "RivenLens_v3.0.0_Linux_Wayland_Source.tar.gz",
      size: 3725772,
      updated_at: "2026-12-29T03:53:12Z",
      browser_download_url: "https://github.com/YJGame/Riven-Lens/releases/download/v3.0.0/RivenLens_v3.0.0_Linux_Wayland_Source.tar.gz",
    },
    {
      name: "RivenLens_v3.0.0_Linux_Wayland_Source.zip",
      size: 3755791,
      updated_at: "2026-12-29T03:53:12Z",
      browser_download_url: "https://github.com/YJGame/Riven-Lens/releases/download/v3.0.0/RivenLens_v3.0.0_Linux_Wayland_Source.zip",
    },
  ],
};

function formatFileSize(bytes) {
  const n = Number(bytes || 0);
  if (!Number.isFinite(n) || n <= 0) return "--";
  if (n >= 1024 * 1024 * 1024) return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
  if (n >= 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${n} B`;
}

function formatReleaseDateTime(isoStr) {
  if (!isoStr) return "--";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return String(isoStr);
  const pad = (x) => String(x).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function formatRelativeTime(isoStr) {
  if (!isoStr) return "";
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return "";
  const diffSec = Math.floor((Date.now() - d.getTime()) / 1000);
  if (diffSec < 60) return isEn() ? "just now" : "刚刚";
  const diffMin = Math.floor(diffSec / 60);
  if (diffMin < 60) return isEn() ? `${diffMin}m ago` : `${diffMin} 分钟前`;
  const diffHour = Math.floor(diffMin / 60);
  if (diffHour < 24) return isEn() ? `${diffHour}h ago` : `${diffHour} 小时前`;
  const diffDay = Math.floor(diffHour / 24);
  if (diffDay < 30) return isEn() ? `${diffDay}d ago` : `${diffDay} 天前`;
  return "";
}

function describeReleaseAsset(asset) {
  const name = String(asset?.name || "");
  const lower = name.toLowerCase();

  let platform = "other";
  let formatTagZh = "下载文件";
  let formatTagEn = "File";
  let labelZh = name;
  let labelEn = name;
  let descZh = "GitHub Release 附件文件。";
  let descEn = "GitHub Release attachment.";
  let recommended = false;
  let order = 90;

  if (lower.includes("win") || lower.endsWith(".exe") || lower.endsWith(".msi")) {
    platform = "windows";
    if (lower.includes("installer") || lower.endsWith(".exe") || lower.endsWith(".msi")) {
      formatTagZh = "EXE 安装包";
      formatTagEn = "EXE Installer";
      labelZh = "Windows 安装包（推荐）";
      labelEn = "Windows Installer (Recommended)";
      descZh = "标准安装向导，开箱即用，自动创建桌面/开始菜单快捷方式；覆盖升级会保留 %APPDATA%\\RivenLens\\ 中的个人配置与愿望单。";
      descEn = "Standard setup wizard with desktop/Start Menu shortcuts. Ready to run out of the box; upgrades keep your personal settings and wishlist in %APPDATA%\\RivenLens\\.";
      recommended = true;
      order = 10;
    } else if (lower.includes("portable") || lower.endsWith(".zip")) {
      formatTagZh = "ZIP 便携版";
      formatTagEn = "Portable ZIP";
      labelZh = "Windows 绿色便携版（免安装）";
      labelEn = "Windows Portable Edition";
      descZh = "解压即可直接运行，适合 U 盘随身携带或不想写入系统安装目录的玩家；配置可放在同目录 data/ 文件夹中。";
      descEn = "Extract and run without installing. Great for portable drives or avoiding system directories; keeps data alongside the app.";
      order = 20;
    }
  } else if (lower.includes("mac") || lower.includes("darwin") || lower.endsWith(".dmg")) {
    platform = "macos";
    if (lower.endsWith(".dmg")) {
      const isArm = lower.includes("arm64") || lower.includes("apple");
      formatTagZh = isArm ? "DMG (arm64)" : "DMG 镜像";
      formatTagEn = isArm ? "DMG (arm64)" : "DMG Image";
      labelZh = isArm ? "macOS 安装镜像（Apple Silicon M1/M2/M3/M4）" : "macOS 安装镜像 (.dmg)";
      labelEn = isArm ? "macOS Installer (Apple Silicon arm64)" : "macOS Installer (.dmg)";
      descZh = "预编译 macOS 应用镜像，打开后拖入「应用程序」即可使用（首次运行若遇拦截可在系统隐私设置中允许打开）。";
      descEn = "Pre-built macOS disk image. Open and drag to Applications (allow in Privacy & Security if Gatekeeper prompts on first launch).";
      order = 10;
    } else if (lower.includes("source")) {
      const isTar = lower.endsWith(".tar.gz");
      formatTagZh = isTar ? "源码 tar.gz" : "源码 zip";
      formatTagEn = isTar ? "Source tar.gz" : "Source zip";
      labelZh = isTar ? "macOS 独立运行源码包（tar.gz）" : "macOS 独立运行源码包（zip）";
      labelEn = isTar ? "macOS Source Bundle (tar.gz)" : "macOS Source Bundle (zip)";
      descZh = isTar
        ? "含 macOS 适配源码与本地启动脚本，适合开发者或 Intel Mac 用户在 Python 环境下自行运行/打包（tar.gz 适合终端解压）。"
        : "含 macOS 适配源码与本地启动脚本，适合开发者或 Intel Mac 用户在 Python 环境下自行运行/打包（zip 适合访达双击解压）。";
      descEn = isTar
        ? "Contains macOS-adapted source code and startup scripts for developers or Intel Mac users (tar.gz for terminal extraction)."
        : "Contains macOS-adapted source code and startup scripts for developers or Intel Mac users (zip for Finder extraction).";
      order = isTar ? 30 : 25;
    }
  } else if (lower.includes("linux") || lower.endsWith(".appimage") || lower.endsWith(".deb") || lower.endsWith(".rpm")) {
    platform = "linux";
    if (lower.endsWith(".appimage")) {
      formatTagZh = "AppImage";
      formatTagEn = "AppImage";
      labelZh = "Linux AppImage 免安装程序";
      labelEn = "Linux AppImage";
      descZh = "赋予可执行权限后直接运行，无需系统安装。";
      descEn = "Mark as executable and run directly on Linux.";
      order = 10;
    } else if (lower.endsWith(".deb")) {
      formatTagZh = "DEB 包";
      formatTagEn = "DEB Package";
      labelZh = "Linux Debian / Ubuntu 安装包";
      labelEn = "Linux Debian / Ubuntu Package";
      descZh = "适用于 Ubuntu / Debian / Linux Mint 等发行版。";
      descEn = "Package for Ubuntu, Debian, Linux Mint, and derivatives.";
      order = 15;
    } else if (lower.includes("source")) {
      const isWayland = lower.includes("wayland");
      const isTar = lower.endsWith(".tar.gz");
      formatTagZh = isTar ? "源码 tar.gz" : "源码 zip";
      formatTagEn = isTar ? "Source tar.gz" : "Source zip";
      labelZh = isWayland
        ? `Linux (Wayland) 源码包（${isTar ? "tar.gz" : "zip"}）`
        : `Linux 源码包（${isTar ? "tar.gz" : "zip"}）`;
      labelEn = isWayland
        ? `Linux (Wayland) Source Bundle (${isTar ? "tar.gz" : "zip"})`
        : `Linux Source Bundle (${isTar ? "tar.gz" : "zip"})`;
      descZh = isTar
        ? "适配 Linux Wayland 环境的源码包与运行脚本，推荐终端解压后按说明在 Python 环境中运行。"
        : "适配 Linux Wayland 环境的源码包与运行脚本，适合图形界面直接解压后按说明运行。";
      descEn = isTar
        ? "Source code and launcher scripts tailored for Linux Wayland (tar.gz for terminal extraction)."
        : "Source code and launcher scripts tailored for Linux Wayland (zip for GUI archive managers).";
      order = isTar ? 30 : 25;
    }
  } else if (lower.includes("android") || lower.endsWith(".apk")) {
    platform = "android";
    formatTagZh = "APK 安装包";
    formatTagEn = "APK";
    labelZh = "Android 客户端安装包";
    labelEn = "Android APK Package";
    descZh = "Android 移动端安装包，下载后允许安装未知来源应用即可。";
    descEn = "Android package; download and allow installation from unknown sources.";
    order = 10;
  } else if (lower.includes("sha256") || lower.includes("checksum")) {
    formatTagZh = "校验文件";
    formatTagEn = "Checksum";
    labelZh = "SHA-256 文件校验和";
    labelEn = "SHA-256 Checksum File";
    descZh = "用于验证下载文件完整性和防篡改。";
    descEn = "Verify integrity of downloaded release files.";
    order = 95;
  }

  return {
    platform,
    formatTag: isEn() ? formatTagEn : formatTagZh,
    label: isEn() ? labelEn : labelZh,
    desc: isEn() ? descEn : descZh,
    recommended,
    order,
  };
}

function getPlatformMeta(platform) {
  const map = {
    windows: { icon: "nav_worldstate.png", zh: "Windows 桌面版", en: "Windows Desktop", emoji: "🪟" },
    macos: { icon: "nav_codex.png", zh: "macOS 版本", en: "macOS", emoji: "🍎" },
    linux: { icon: "nav_relic.png", zh: "Linux 版本", en: "Linux", emoji: "🐧" },
    android: { icon: "loot.png", zh: "Android 版本", en: "Android", emoji: "🤖" },
    other: { icon: "loot.png", zh: "其他文件 / 附件", en: "Other Files", emoji: "📦" },
  };
  const info = map[platform] || map.other;
  return {
    title: isEn() ? info.en : info.zh,
    emoji: info.emoji,
  };
}

async function loadDownloads(forceRefresh = false) {
  if (state.dlLoading) return;
  if (!forceRefresh && state.dlData && Date.now() - state.dlFetchedAt < RELEASE_CACHE_TTL_MS) {
    renderDownloads();
    return;
  }

  state.dlLoading = true;
  const metaLine = document.getElementById("dlMetaLine");
  if (metaLine && !state.dlData) {
    metaLine.textContent = t("dl_loading");
  }

  try {
    const resp = await fetch(RELEASE_API_URL, {
      headers: { Accept: "application/vnd.github+json" },
      cache: forceRefresh ? "no-cache" : "default",
    });
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const data = await resp.json();
    if (!data || !Array.isArray(data.assets)) throw new Error("Invalid release payload");
    state.dlData = data;
    state.dlIsFallback = false;
    state.dlFetchedAt = Date.now();
    if (forceRefresh) {
      showToast(isEn() ? "Release metadata refreshed" : "已刷新最新版本信息");
    }
  } catch (err) {
    if (!state.dlData) {
      state.dlData = RELEASE_FALLBACK;
      state.dlIsFallback = true;
      state.dlFetchedAt = Date.now();
    } else if (forceRefresh) {
      showToast(
        isEn()
          ? `Refresh failed (${err.message}), keeping current list`
          : `刷新失败（${err.message}），保留当前列表`
      );
    }
  } finally {
    state.dlLoading = false;
    renderDownloads();
  }
}

function renderDownloads() {
  const data = state.dlData || RELEASE_FALLBACK;
  const assets = Array.isArray(data.assets) ? data.assets : [];

  // 计算所有附件中最新的 updated_at，若无则退回 published_at
  let latestUpdatedIso = data.published_at || "";
  let latestMs = latestUpdatedIso ? Date.parse(latestUpdatedIso) : 0;
  for (const a of assets) {
    const tMs = a.updated_at ? Date.parse(a.updated_at) : 0;
    if (tMs > latestMs) {
      latestMs = tMs;
      latestUpdatedIso = a.updated_at;
    }
  }

  const latestFormatted = formatReleaseDateTime(latestUpdatedIso);
  const latestRel = formatRelativeTime(latestUpdatedIso);
  const publishedFormatted = formatReleaseDateTime(data.published_at);

  const metaLine = document.getElementById("dlMetaLine");
  if (metaLine) {
    metaLine.textContent = isEn()
      ? `Latest update: ${latestFormatted}${latestRel ? ` (${latestRel})` : ""} · ${assets.length} files available · Source: ${state.dlIsFallback ? "Cached fallback" : "GitHub Releases API"}`
      : `最新更新时间：${latestFormatted}${latestRel ? `（${latestRel}）` : ""} · 共 ${assets.length} 个下载文件 · 数据源：${state.dlIsFallback ? "本地兜底快照" : "GitHub Releases 实时接口"}`;
  }

  const ghLink = document.getElementById("dlGithubReleaseLink");
  if (ghLink && data.html_url) {
    ghLink.href = data.html_url;
  }

  const hero = document.getElementById("dlHero");
  if (hero) {
    hero.innerHTML = `
      <div class="dl-hero-main">
        <div>
          <div class="dl-hero-title-row">
            <h2 class="dl-version">${esc(data.name || data.tag_name || "Latest Release")}</h2>
            <span class="badge badge-accent">${esc(data.tag_name || "latest")}</span>
            <span class="badge">${state.dlIsFallback ? (isEn() ? "Offline Fallback" : "兜底快照") : (isEn() ? "Live from GitHub" : "实时同步")}</span>
          </div>
          <p class="section-desc" style="margin:6px 0 0;">
            ${isEn()
              ? "Choose the build that matches your operating system. Every file below links directly to official GitHub Releases."
              : "请选择适合你操作系统的版本下载。下方所有链接均直连 GitHub 官方 Releases。"}
          </p>
        </div>
        <div class="dl-hero-stats">
          <div class="dl-stat">
            <span class="dl-stat-label">${isEn() ? "Latest File Update" : "最新更新时间"}</span>
            <span class="dl-stat-value">${esc(latestFormatted)}</span>
          </div>
          <div class="dl-stat">
            <span class="dl-stat-label">${isEn() ? "Initial Release" : "版本发布日期"}</span>
            <span class="dl-stat-value">${esc(publishedFormatted)}</span>
          </div>
          <div class="dl-stat">
            <span class="dl-stat-label">${isEn() ? "Total Assets" : "下载项数量"}</span>
            <span class="dl-stat-value">${assets.length}</span>
          </div>
        </div>
      </div>
    `;
  }

  const notice = document.getElementById("dlNotice");
  const noticeTitle = document.getElementById("dlNoticeTitle");
  const noticeBody = document.getElementById("dlNoticeBody");
  if (notice && noticeTitle && noticeBody) {
    if (state.dlIsFallback) {
      notice.hidden = false;
      noticeTitle.textContent = isEn()
        ? "Showing cached release metadata"
        : "当前展示的是本地兜底版本信息";
      noticeBody.textContent = isEn()
        ? "GitHub API could not be reached right now (network or rate limit). You can still download directly using the links below or open GitHub Releases."
        : "暂时无法访问 GitHub API（可能是网络波动或频率限制）。下方链接仍可正常直连下载，你也可以点击右上角前往 GitHub Release 页面查看最新附件。";
    } else {
      notice.hidden = true;
    }
  }

  const groupsEl = document.getElementById("dlGroups");
  if (groupsEl) {
    const grouped = { windows: [], macos: [], linux: [], android: [], other: [] };
    for (const asset of assets) {
      const info = describeReleaseAsset(asset);
      (grouped[info.platform] || grouped.other).push({ asset, info });
    }

    const platformOrder = ["windows", "macos", "linux", "android", "other"];
    groupsEl.innerHTML = platformOrder
      .filter((p) => grouped[p].length > 0)
      .map((p) => {
        const meta = getPlatformMeta(p);
        const items = grouped[p].sort((a, b) => a.info.order - b.info.order);
        const cardsHtml = items
          .map(({ asset, info }) => {
            const updatedStr = formatReleaseDateTime(asset.updated_at);
            const relStr = formatRelativeTime(asset.updated_at);
            const sizeStr = formatFileSize(asset.size);
            return `
              <div class="dl-card${info.recommended ? " dl-card-recommended" : ""}">
                <div class="dl-card-top">
                  <h3 class="dl-card-title">${esc(info.label)}</h3>
                  <div class="dl-badges">
                    ${info.recommended ? `<span class="badge dl-badge-rec">${isEn() ? "Recommended" : "推荐"}</span>` : ""}
                    <span class="badge">${esc(info.formatTag)}</span>
                  </div>
                </div>
                <p class="dl-card-desc">${esc(info.desc)}</p>
                <div class="dl-file-name" title="${esc(asset.name)}">${esc(asset.name)}</div>
                <div class="dl-meta">
                  <span>${isEn() ? "Updated" : "更新"}: ${esc(updatedStr)}${relStr ? ` (${esc(relStr)})` : ""}</span>
                  <span>${esc(sizeStr)}</span>
                </div>
                <div class="dl-actions">
                  <a class="btn ${info.recommended ? "btn-primary" : "btn-secondary"}" href="${esc(asset.browser_download_url)}" target="_blank" rel="noopener noreferrer">
                    ⬇ ${isEn() ? "Download" : "立即下载"} (${esc(sizeStr)})
                  </a>
                </div>
              </div>
            `;
          })
          .join("");

        return `
          <article class="card">
            <div class="dl-group-head">
              <h2 class="dl-group-title"><span aria-hidden="true">${meta.emoji}</span> ${esc(meta.title)}</h2>
              <span class="badge">${items.length} ${isEn() ? (items.length === 1 ? "file" : "files") : "个文件"}</span>
            </div>
            <div class="dl-grid">${cardsHtml}</div>
          </article>
        `;
      })
      .join("");
  }

  const guideEl = document.getElementById("dlGuide");
  if (guideEl) {
    guideEl.innerHTML = isEn()
      ? `
        <h2 class="dl-guide-title">How to Choose?</h2>
        <ul class="dl-guide-list">
          <li><strong>Windows users</strong>: Pick <code>Windows Installer (.exe)</code> for the simplest setup and smooth upgrades. Choose <code>Portable (.zip)</code> if you prefer extract-and-run without installation.</li>
          <li><strong>macOS users</strong>: Apple Silicon (M1–M4) Macs can use the pre-built <code>arm64.dmg</code> directly. Note its update timestamp above; for the newest cross-platform updates or Intel Macs, use the <code>macOS Source</code> bundle.</li>
          <li><strong>Linux users</strong>: Grab <code>Linux Wayland Source</code> (<code>.tar.gz</code> for terminal or <code>.zip</code> for GUI) and follow the included launch instructions.</li>
          <li><strong>Data safety</strong>: User configs and wishlists are stored locally in <code>%APPDATA%\\RivenLens\\</code> (or portable <code>data/</code>) and are preserved across upgrades.</li>
        </ul>
      `
      : `
        <h2 class="dl-guide-title">怎么选最适合你的版本？</h2>
        <ul class="dl-guide-list">
          <li><strong>Windows 玩家（绝大多数用户）</strong>：优先下载带「推荐」标签的 <code>Windows 安装包 (.exe)</code>；如果你不想走安装向导或想放进 U 盘随身使用，选择 <code>绿色便携版 (.zip)</code>。</li>
          <li><strong>macOS 用户</strong>：Apple Silicon（M1–M4）芯片可直接下载预编译 <code>arm64.dmg</code>；留意上方标注的各自更新时间，若需最新源码适配或使用 Intel Mac，请下载 <code>macOS 独立运行源码包</code>。</li>
          <li><strong>Linux 用户</strong>：下载 <code>Linux (Wayland) 源码包</code>（终端推荐 <code>.tar.gz</code>，图形界面推荐 <code>.zip</code>），解压后按包内说明在 Python 环境中运行。</li>
          <li><strong>升级不丢数据</strong>：个人配置与愿望单存储在本地 <code>%APPDATA%\\RivenLens\\</code>（便携版亦可存放在同目录 <code>data/</code>），覆盖升级绝不会清空个人数据。</li>
        </ul>
      `;
  }
}

/* ==========================================================================
   路由与事件绑定
   ========================================================================== */

function parseRouteFromHash() {
  const raw = (window.location.hash || "").replace(/^#\/?/, "").split("?")[0].trim().toLowerCase();
  return ROUTES.includes(raw) ? raw : "worldstate";
}

function setRoute(route) {
  state.route = route;

  document.querySelectorAll("#mainNav .nav-link").forEach((a) => {
    a.classList.toggle("active", a.dataset.route === route);
  });

  const dlBtn = document.getElementById("headerDownloadBtn");
  if (dlBtn) {
    dlBtn.classList.toggle("active", route === "download");
  }

  ROUTES.forEach((r) => {
    const sec = document.getElementById(`view-${r}`);
    if (sec) sec.hidden = r !== route;
  });

  if (route === "builds") {
    loadBuildsOnce();
  } else if (route === "codex") {
    switchCodexSub(state.codexSub);
  } else if (route === "relics") {
    loadRelicsOnce();
  } else if (route === "download") {
    loadDownloads(false);
  }
}

function bindEvents() {
  window.addEventListener("hashchange", () => {
    setRoute(parseRouteFromHash());
  });

  // 0. 顶栏主题与语言切换
  document.getElementById("theme-select")?.addEventListener("change", (e) => {
    applyTheme(e.target.value);
  });

  document.getElementById("lang-toggle")?.addEventListener("click", () => {
    applyLanguage(isEn() ? "zh-CN" : "en-US");
  });

  // 1. 世界状态控件
  document.getElementById("btnRefreshWs")?.addEventListener("click", () => {
    loadWorldstate();
    showToast("已重新读取世界状态快照");
  });

  // 5. 下载页刷新
  document.getElementById("btnRefreshDownloads")?.addEventListener("click", () => {
    loadDownloads(true);
  });

  // 世界状态显示设置浮层
  const wsSetBtn = document.getElementById("btnWsSettings");
  const wsSetMenu = document.getElementById("wsSettingsMenu");
  const wsSetWrap = document.getElementById("wsSettingsWrap");
  if (wsSetBtn && wsSetMenu) {
    wsSetBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const willOpen = wsSetMenu.hidden;
      wsSetMenu.hidden = !willOpen;
      wsSetBtn.setAttribute("aria-expanded", String(willOpen));
    });

    wsSetMenu.addEventListener("change", (e) => {
      const cb = e.target.closest("input[data-ws-sec]");
      if (!cb) return;
      state.wsSections[cb.dataset.wsSec] = cb.checked;
      saveWsLayout();
      applyWsLayout();
    });

    wsSetMenu.addEventListener("click", (e) => {
      const moveBtn = e.target.closest("button[data-ws-move]");
      if (moveBtn) {
        const key = moveBtn.dataset.wsMove;
        const dir = Number(moveBtn.dataset.dir || 0);
        const idx = state.wsOrder.indexOf(key);
        const targetIdx = idx + dir;
        if (idx !== -1 && targetIdx >= 0 && targetIdx < state.wsOrder.length) {
          const next = [...state.wsOrder];
          [next[idx], next[targetIdx]] = [next[targetIdx], next[idx]];
          state.wsOrder = next;
          saveWsLayout();
          applyWsLayout();
        }
        return;
      }

      const presetBtn = e.target.closest("button[data-ws-preset]");
      if (!presetBtn) return;
      const mode = presetBtn.dataset.wsPreset;
      if (mode === "all") {
        state.wsSections = { ...DEFAULT_WS_SECTIONS };
      } else if (mode === "farm") {
        state.wsSections = {
          cycles: true,
          arbitration: true,
          fissures: true,
          weeklies: false,
          invasions: false,
          bounties: false,
          nightwave: false,
          baro: false,
          resurgence: false,
        };
      } else if (mode === "weekly") {
        state.wsSections = {
          cycles: false,
          arbitration: false,
          fissures: false,
          weeklies: true,
          invasions: true,
          bounties: false,
          nightwave: true,
          baro: true,
          resurgence: true,
        };
      } else if (mode === "reset") {
        state.wsOrder = [...DEFAULT_WS_ORDER];
        state.wsSections = { ...DEFAULT_WS_SECTIONS };
        showToast("已重置默认排版与全部显示");
      }
      saveWsLayout();
      applyWsLayout();
    });

    document.addEventListener("click", (e) => {
      if (!wsSetMenu.hidden && wsSetWrap && !wsSetWrap.contains(e.target)) {
        wsSetMenu.hidden = true;
        wsSetBtn.setAttribute("aria-expanded", "false");
      }
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !wsSetMenu.hidden) {
        wsSetMenu.hidden = true;
        wsSetBtn.setAttribute("aria-expanded", "false");
      }
    });
  }

  // PC 端卡片标题栏 / 把手拖拽排序（原生 HTML5 Drag & Drop）
  const wsGrid = document.getElementById("wsGrid");
  if (wsGrid) {
    let draggingKey = null;
    let dropPos = "after";

    const clearDropIndicators = () => {
      wsGrid.querySelectorAll(".ws-card").forEach((c) => {
        c.classList.remove("drag-over-top", "drag-over-bottom");
      });
    };

    // 仅按在把手或标题栏空白区域时临时开启 draggable，避免干扰卡片内复制文本与按钮交互
    wsGrid.addEventListener("pointerdown", (e) => {
      const card = e.target.closest(".ws-card[data-ws-card]");
      if (!card) return;
      const onHandle = Boolean(e.target.closest(".drag-handle"));
      const onHeader = Boolean(e.target.closest(".card-header"));
      const onInteractive = Boolean(e.target.closest("button, select, input, a, option"));
      card.draggable = onHandle || (onHeader && !onInteractive);
    });

    wsGrid.addEventListener("pointerup", () => {
      wsGrid.querySelectorAll(".ws-card[draggable='true']").forEach((c) => {
        c.draggable = false;
      });
    });

    wsGrid.addEventListener("dragstart", (e) => {
      const card = e.target.closest(".ws-card[data-ws-card]");
      if (!card || !card.draggable) {
        e.preventDefault();
        return;
      }
      draggingKey = card.dataset.wsCard;
      card.classList.add("is-dragging");
      if (e.dataTransfer) {
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", draggingKey);
      }
    });

    wsGrid.addEventListener("dragover", (e) => {
      if (!draggingKey) return;
      const target = e.target.closest(".ws-card[data-ws-card]");
      if (!target || target.dataset.wsCard === draggingKey) return;
      e.preventDefault();
      if (e.dataTransfer) e.dataTransfer.dropEffect = "move";
      const rect = target.getBoundingClientRect();
      dropPos = e.clientY < rect.top + rect.height / 2 ? "before" : "after";
      clearDropIndicators();
      target.classList.add(dropPos === "before" ? "drag-over-top" : "drag-over-bottom");
    });

    wsGrid.addEventListener("drop", (e) => {
      if (!draggingKey) return;
      e.preventDefault();
      const target = e.target.closest(".ws-card[data-ws-card]");
      clearDropIndicators();
      if (!target || target.dataset.wsCard === draggingKey) return;
      const targetKey = target.dataset.wsCard;
      const next = state.wsOrder.filter((k) => k !== draggingKey);
      const tIdx = next.indexOf(targetKey);
      if (tIdx === -1) return;
      next.splice(dropPos === "before" ? tIdx : tIdx + 1, 0, draggingKey);
      state.wsOrder = next;
      saveWsLayout();
      applyWsLayout();
    });

    wsGrid.addEventListener("dragend", () => {
      draggingKey = null;
      clearDropIndicators();
      wsGrid.querySelectorAll(".ws-card").forEach((c) => {
        c.classList.remove("is-dragging");
        c.draggable = false;
      });
    });
  }

  document.getElementById("wsFissureModeChips")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-ws-mode]");
    if (!btn) return;
    state.wsFissureMode = btn.dataset.wsMode;
    document.querySelectorAll("#wsFissureModeChips .chip").forEach((c) => {
      c.classList.toggle("active", c === btn);
    });
    renderFissuresCard(state.wsData || {});
    tickCountdowns();
  });

  const fTypeWrap = document.getElementById("wsFissureTypeWrap");
  const fTypeBtn = document.getElementById("wsFissureTypeBtn");
  const fTypeMenu = document.getElementById("wsFissureTypeMenu");
  const fTypeList = document.getElementById("wsFissureTypeList");
  const fTypeClear = document.getElementById("btnClearFissureTypes");

  if (fTypeBtn && fTypeMenu) {
    fTypeBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const willOpen = fTypeMenu.hidden;
      fTypeMenu.hidden = !willOpen;
      fTypeBtn.setAttribute("aria-expanded", String(willOpen));
    });

    fTypeList?.addEventListener("change", (e) => {
      const cb = e.target.closest("input[type='checkbox'][data-fissure-type]");
      if (!cb) return;
      const mt = cb.dataset.fissureType;
      if (cb.checked) state.wsFissureTypes.add(mt);
      else state.wsFissureTypes.delete(mt);
      saveFissureTypes();
      renderFissuresCard(state.wsData || {});
      tickCountdowns();
    });

    fTypeClear?.addEventListener("click", (e) => {
      e.stopPropagation();
      if (state.wsFissureTypes.size === 0) return;
      state.wsFissureTypes.clear();
      saveFissureTypes();
      renderFissuresCard(state.wsData || {});
      tickCountdowns();
    });

    document.addEventListener("click", (e) => {
      if (!fTypeMenu.hidden && fTypeWrap && !fTypeWrap.contains(e.target)) {
        fTypeMenu.hidden = true;
        fTypeBtn.setAttribute("aria-expanded", "false");
      }
    });

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !fTypeMenu.hidden) {
        fTypeMenu.hidden = true;
        fTypeBtn.setAttribute("aria-expanded", "false");
      }
    });
  }

  const sortSel = document.getElementById("wsFissureSortSelect");
  if (sortSel) {
    sortSel.value = state.wsFissureSort;
    sortSel.addEventListener("change", (e) => {
      const val = e.target.value;
      state.wsFissureSort = VALID_FISSURE_SORTS.includes(val) ? val : "tier";
      try {
        window.localStorage.setItem(FISSURE_SORT_STORAGE_KEY, state.wsFissureSort);
      } catch {
        // ignore storage errors
      }
      renderFissuresCard(state.wsData || {});
      tickCountdowns();
    });
  }

  // 2. 配卡库控件
  document.getElementById("buildCategoryChips")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-cat]");
    if (!btn) return;
    state.buildsCat = btn.dataset.cat;
    document.querySelectorAll("#buildCategoryChips .chip").forEach((c) => {
      c.classList.toggle("active", c === btn);
    });
    applyBuildFilters();
  });

  document.getElementById("buildSearchInput")?.addEventListener(
    "input",
    debounce((e) => {
      state.buildsSearch = e.target.value;
      applyBuildFilters();
    })
  );

  document.getElementById("buildFrameSelect")?.addEventListener("change", (e) => {
    state.buildsFrame = e.target.value;
    applyBuildFilters();
  });

  document.getElementById("buildAuthorSelect")?.addEventListener("change", (e) => {
    state.buildsAuthor = e.target.value;
    applyBuildFilters();
  });

  document.getElementById("btnResetBuilds")?.addEventListener("click", () => {
    state.buildsCat = "all";
    state.buildsSearch = "";
    state.buildsFrame = "";
    state.buildsAuthor = "";
    document.getElementById("buildSearchInput").value = "";
    document.getElementById("buildFrameSelect").value = "";
    document.getElementById("buildAuthorSelect").value = "";
    document.querySelectorAll("#buildCategoryChips .chip").forEach((c) => {
      c.classList.toggle("active", c.dataset.cat === "all");
    });
    applyBuildFilters();
  });

  document.getElementById("btnBuildsMore")?.addEventListener("click", () => {
    state.buildsLimit += 36;
    renderBuilds();
  });

  // 战甲/装备 Tab 切换
  document.getElementById("buildSubjectTabs")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-group-tab]");
    if (!btn) return;
    state.buildsActiveTab = btn.dataset.groupTab;
    renderBuilds();
  });

  // 单列分组卡片：流派下拉切换、展开/收起、复制配卡
  document.getElementById("buildsList")?.addEventListener("change", (e) => {
    const sel = e.target.closest("[data-variant-for]");
    if (!sel) return;
    const key = sel.dataset.variantFor;
    const idx = parseInt(sel.value, 10) || 0;
    state.buildsSelectedIdx.set(key, idx);
    renderBuilds();
  });

  document.getElementById("buildsList")?.addEventListener("click", async (e) => {
    const toggleBtn = e.target.closest("[data-toggle-for]");
    if (toggleBtn) {
      const key = toggleBtn.dataset.toggleFor;
      if (state.buildsExpanded.has(key)) {
        state.buildsExpanded.delete(key);
      } else {
        state.buildsExpanded.add(key);
      }
      renderBuilds();
      return;
    }
    const copyBtn = e.target.closest("[data-copy-group]");
    if (copyBtn) {
      const key = copyBtn.dataset.copyGroup;
      const idx = parseInt(copyBtn.dataset.copyIdx, 10) || 0;
      const group = (state.buildsGroups || []).find((g) => g.key === key);
      const item = group && group.items[idx];
      if (!item) return;
      const ok = await copyText(buildCopyTextForItem(item));
      showToast(
        ok
          ? isEn() ? "Build copied to clipboard" : "配卡已复制到剪贴板"
          : isEn() ? "Copy failed" : "复制失败，请检查剪贴板权限"
      );
    }
  });

  // 3. 资料图鉴控件
  document.getElementById("codexSubChips")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-sub]");
    if (!btn) return;
    switchCodexSub(btn.dataset.sub);
  });

  document.getElementById("codexSearchInput")?.addEventListener(
    "input",
    debounce((e) => {
      state.codexSearch = e.target.value;
      applyCodexFilters();
    })
  );

  document.getElementById("codexTagSelect")?.addEventListener("change", (e) => {
    state.codexTag = e.target.value;
    applyCodexFilters();
  });

  document.getElementById("btnResetCodex")?.addEventListener("click", () => {
    state.codexSearch = "";
    state.codexTag = "";
    document.getElementById("codexSearchInput").value = "";
    document.getElementById("codexTagSelect").value = "";
    applyCodexFilters();
  });

  document.getElementById("btnCodexMore")?.addEventListener("click", () => {
    state.codexLimit += 48;
    renderCodex();
  });

  // 4. 遗物速查控件
  document.getElementById("relicStatusChips")?.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-status]");
    if (!btn) return;
    state.relicsStatus = btn.dataset.status;
    document.querySelectorAll("#relicStatusChips .chip").forEach((c) => {
      c.classList.toggle("active", c === btn);
    });
    applyRelicFilters();
  });

  document.getElementById("relicSearchInput")?.addEventListener(
    "input",
    debounce((e) => {
      state.relicsSearch = e.target.value;
      applyRelicFilters();
    })
  );

  document.getElementById("relicTierSelect")?.addEventListener("change", (e) => {
    state.relicsTier = e.target.value;
    applyRelicFilters();
  });

  document.getElementById("btnResetRelics")?.addEventListener("click", () => {
    state.relicsStatus = "all";
    state.relicsTier = "";
    state.relicsSearch = "";
    document.getElementById("relicSearchInput").value = "";
    document.getElementById("relicTierSelect").value = "";
    document.querySelectorAll("#relicStatusChips .chip").forEach((c) => {
      c.classList.toggle("active", c.dataset.status === "all");
    });
    applyRelicFilters();
  });

  document.getElementById("btnRelicsMore")?.addEventListener("click", () => {
    state.relicsLimit += 48;
    renderRelics();
  });

  // 复制 Radshare 喊话（事件委托）
  document.getElementById("relicsList")?.addEventListener("click", async (e) => {
    const btn = e.target.closest(".btn-radshare");
    if (!btn) return;
    const text = btn.getAttribute("data-rad") || "";
    if (!text) return;
    const ok = await copyText(text);
    if (ok) {
      const origLabel = btn.textContent;
      btn.textContent = isEn() ? "✓ Copied" : "✓ 已复制";
      btn.classList.add("btn-copied");
      showToast(`${isEn() ? "Copied: " : "已复制："}${text}`);
      setTimeout(() => {
        btn.textContent = origLabel;
        btn.classList.remove("btn-copied");
      }, 2000);
    } else {
      showToast("复制失败，请检查浏览器剪贴板权限");
    }
  });
}

function init() {
  applyTheme(state.theme);
  hydrateStaticIcons();
  bindEvents();
  applyLanguage(state.lang);
  loadWorldstate();
  setRoute(parseRouteFromHash());
  tickCountdowns();
  setInterval(tickCountdowns, 1000);
}

init();
