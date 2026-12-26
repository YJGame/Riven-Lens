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

const ROUTES = ["worldstate", "builds", "codex", "relics", "manual"];

const state = {
  route: "worldstate",
  wsData: null,
  wsFissureMode: "all",
  resurgenceRelicSet: new Set(),

  buildsLoaded: false,
  buildsAll: [],
  buildsFiltered: [],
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
      candidates.push(`${REPO_CDN_BASE}${clean}`);
      candidates.push(`${REPO_RAW_BASE}${clean}`);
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
  if (ms <= 0) return "已结束";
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

async function loadWorldstate() {
  const metaLine = document.getElementById("wsMetaLine");
  const notice = document.getElementById("wsEmptyNotice");
  try {
    const res = await fetch(`./worldstate.json?t=${Date.now()}`, { cache: "no-cache" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    state.wsData = data;

    const isPlaceholder =
      !data ||
      data.status === "placeholder" ||
      (!data.updated_at &&
        (!Array.isArray(data.fissures) || data.fissures.length === 0) &&
        !(data.arbitration && data.arbitration.node));

    notice.hidden = !isPlaceholder;
    if (isPlaceholder) {
      metaLine.textContent = "等待世界状态快照同步（当前为占位骨架）";
    } else {
      const ts = data.updated_at ? new Date(data.updated_at).toLocaleString("zh-CN") : "未知时间";
      metaLine.textContent = `最近同步：${ts} · 来源：${data.source || "GitHub Actions"}`;
    }

    // 同步 Prime 重生在售遗物集合给遗物速查视图
    state.resurgenceRelicSet = new Set(
      (data?.vault_trader?.active_relics || []).map((x) => String(x).toLowerCase())
    );

    renderWorldstate();
  } catch (err) {
    state.wsData = null;
    notice.hidden = false;
    metaLine.textContent = `未读取到 ./worldstate.json（${err.message}）`;
    renderWorldstate();
  }
}

function renderWorldstate() {
  const d = state.wsData || {};
  renderTraderCard(d);
  renderArbyCard(d);
  renderWeeklyCard(d);
  renderFissuresCard(d);
  tickCountdowns();
}

function renderTraderCard(d) {
  const statusEl = document.getElementById("wsTraderStatus");
  const bodyEl = document.getElementById("wsTraderBody");
  const vt = d.void_trader || {};
  const vault = d.vault_trader || {};

  if (!vt.activation && !vt.expiry && !vault.expiry) {
    statusEl.textContent = "待同步";
    bodyEl.innerHTML = `<div class="ws-kv-list"><div class="ws-kv-row"><span class="ws-kv-label">虚空商人 Baro Ki'Teer</span><span class="ws-kv-val">暂无快照数据</span></div><div class="ws-kv-row"><span class="ws-kv-label">瓦奇娅 Prime 重生</span><span class="ws-kv-val">暂无快照数据</span></div></div>`;
    return;
  }

  const baroActive = Boolean(vt.active);
  statusEl.textContent = baroActive ? "奸商已抵达" : "奸商巡航中";

  const baroTargetTime = baroActive ? vt.expiry : vt.activation;
  const baroLabel = baroActive ? "离开倒计时" : "抵达倒计时";

  const invHtml =
    baroActive && Array.isArray(vt.inventory) && vt.inventory.length > 0
      ? `<div class="trader-items-grid">${vt.inventory
          .slice(0, 24)
          .map(
            (it) => `<div class="trader-item">
              <span>${esc(it.item || it.name || "")}</span>
              <span class="mono" style="color:var(--gold-bright)">${esc(it.ducats ?? "")}D</span>
            </div>`
          )
          .join("")}</div>`
      : "";

  bodyEl.innerHTML = `
    <div class="ws-kv-list">
      <div class="ws-kv-row">
        <span class="ws-kv-label">虚空商人（${esc(vt.location || "中继站")}）</span>
        <span class="ws-kv-val">
          ${baroLabel}：
          <span class="countdown" data-target="${esc(baroTargetTime || "")}">--:--</span>
        </span>
      </div>
      <div class="ws-kv-row">
        <span class="ws-kv-label">瓦奇娅 · Prime 重生</span>
        <span class="ws-kv-val">
          ${
            vault.expiry
              ? `本期剩余：<span class="countdown" data-target="${esc(vault.expiry)}">--:--</span>`
              : "常驻玛鲁市集"
          }
        </span>
      </div>
    </div>
    ${invHtml}
  `;
}

function renderArbyCard(d) {
  const timerEl = document.getElementById("wsArbyTimer");
  const bodyEl = document.getElementById("wsArbyBody");
  const a = d.arbitration || {};

  if (!a.node && !a.type) {
    timerEl.textContent = "--:--";
    timerEl.removeAttribute("data-target");
    bodyEl.innerHTML = `<div class="ws-kv-list"><div class="ws-kv-row"><span class="ws-kv-label">当前节点</span><span class="ws-kv-val">暂无仲裁快照数据</span></div></div>`;
    return;
  }

  if (a.expiry) {
    timerEl.setAttribute("data-target", a.expiry);
    timerEl.classList.add("countdown");
  } else {
    timerEl.textContent = "每小时整点轮换";
    timerEl.removeAttribute("data-target");
  }

  bodyEl.innerHTML = `
    <div class="ws-kv-list">
      <div class="ws-kv-row">
        <span class="ws-kv-label">任务节点</span>
        <span class="ws-kv-val">${esc(a.node || "未知")}</span>
      </div>
      <div class="ws-kv-row">
        <span class="ws-kv-label">任务类型 / 派系</span>
        <span class="ws-kv-val">${esc(a.type || "未知")} · ${esc(a.enemy || "未知")}</span>
      </div>
      <div class="ws-kv-row">
        <span class="ws-kv-label">效率评级 / 倍率</span>
        <span class="ws-kv-val mono" style="color:var(--gold-bright)">${esc(a.tier || "-")} ${esc(a.multiplier || "")}</span>
      </div>
    </div>
  `;
}

function renderWeeklyCard(d) {
  const bodyEl = document.getElementById("wsWeeklyBody");
  const sortie = d.sortie || {};
  const archon = d.archon_hunt || {};
  const circuit = d.duviri_circuit || {};

  const renderMissionList = (items) => {
    if (!Array.isArray(items) || items.length === 0) {
      return `<p class="section-desc">暂无数据</p>`;
    }
    return `<ol class="weekly-items">${items
      .map((m) => {
        const type = m.missionType || m.type || "";
        const node = m.node || "";
        const mod = m.modifier ? `（${m.modifier}）` : "";
        return `<li><strong>${esc(type)}</strong> · ${esc(node)}${esc(mod)}</li>`;
      })
      .join("")}</ol>`;
  };

  const circuitNormal = Array.isArray(circuit.normal) && circuit.normal.length
    ? circuit.normal.join(" / ")
    : "暂无数据";
  const circuitSp = Array.isArray(circuit.steel_path) && circuit.steel_path.length
    ? circuit.steel_path.join(" / ")
    : "暂无数据";

  bodyEl.innerHTML = `
    <div class="weekly-grid">
      <div class="weekly-box">
        <div class="weekly-box-head">
          <span class="weekly-box-title">🎯 每日突击 ${sortie.boss ? `· ${esc(sortie.boss)}` : ""}</span>
          <span class="countdown" data-target="${esc(sortie.expiry || "")}">--:--</span>
        </div>
        ${renderMissionList(sortie.variants)}
      </div>

      <div class="weekly-box">
        <div class="weekly-box-head">
          <span class="weekly-box-title">💎 执刑官猎杀 ${archon.boss ? `· ${esc(archon.boss)}` : ""}</span>
          <span class="countdown" data-target="${esc(archon.expiry || "")}">--:--</span>
        </div>
        ${renderMissionList(archon.missions)}
      </div>

      <div class="weekly-box">
        <div class="weekly-box-head">
          <span class="weekly-box-title">🌀 双衍王境 · 无尽回廊</span>
          <span class="countdown" data-target="${esc(circuit.expiry || "")}">--:--</span>
        </div>
        <div class="ws-kv-list" style="margin-top:4px">
          <div class="ws-kv-row">
            <span class="ws-kv-label">普通战甲</span>
            <span class="ws-kv-val">${esc(circuitNormal)}</span>
          </div>
          <div class="ws-kv-row">
            <span class="ws-kv-label">钢铁灵化</span>
            <span class="ws-kv-val">${esc(circuitSp)}</span>
          </div>
        </div>
      </div>
    </div>
  `;
}

function renderFissuresCard(d) {
  const bodyEl = document.getElementById("wsFissuresBody");
  const all = Array.isArray(d.fissures) ? d.fissures : [];
  const now = Date.now();

  const filtered = all.filter((f) => {
    if (f.expiry && new Date(f.expiry).getTime() <= now) return false;
    if (state.wsFissureMode === "steel") return Boolean(f.isHard || f.steel_path);
    if (state.wsFissureMode === "storm") return Boolean(f.isStorm || f.void_storm);
    if (state.wsFissureMode === "normal") return !f.isHard && !f.steel_path && !f.isStorm && !f.void_storm;
    return true;
  });

  if (filtered.length === 0) {
    bodyEl.innerHTML = `<div class="empty-state">当前筛选条件下暂无进行中的虚空裂缝快照。</div>`;
    return;
  }

  const groups = new Map();
  for (const f of filtered) {
    const tier = f.tier || "Other";
    if (!groups.has(tier)) groups.set(tier, []);
    groups.get(tier).push(f);
  }

  const sortedTiers = [...groups.keys()].sort(
    (a, b) => (TIER_ORDER[a] || 99) - (TIER_ORDER[b] || 99)
  );

  bodyEl.innerHTML = `<div class="fissure-groups">${sortedTiers
    .map((tier) => {
      const list = groups.get(tier);
      const label = TIER_ZH_MAP[tier] || tier;
      return `
        <div>
          <h3 class="fissure-tier-title">
            <span>${esc(label)}</span>
            <span class="badge mono">${list.length}</span>
          </h3>
          <div class="fissure-grid">
            ${list
              .map((f) => {
                const isSteel = Boolean(f.isHard || f.steel_path);
                const isStorm = Boolean(f.isStorm || f.void_storm);
                return `
                  <div class="fissure-item ${isSteel ? "is-steel" : ""}">
                    <div class="fissure-top">
                      <span class="fissure-mission">${esc(f.missionType || f.mission || "未知任务")}</span>
                      <span class="countdown" data-target="${esc(f.expiry || "")}">--:--</span>
                    </div>
                    <div class="fissure-node">
                      ${esc(f.node || "")} ${f.enemy ? `· ${esc(f.enemy)}` : ""}
                      ${isSteel ? ` <span class="badge" style="color:#fca5a5;border-color:rgba(248,113,113,0.4)">钢铁</span>` : ""}
                      ${isStorm ? ` <span class="badge badge-accent">九重天</span>` : ""}
                    </div>
                  </div>
                `;
              })
              .join("")}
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
  companion: "同伴",
  weapon: "曲翼与终幕武器",
  necramech: "殁世机甲",
  operator: "指挥官",
};

async function loadBuildsOnce() {
  if (state.buildsLoaded) return;
  const listEl = document.getElementById("buildsList");
  listEl.innerHTML = `<div class="empty-state">正在加载玩家固定配卡库...</div>`;

  try {
    // 优先读取仓库真实路径 data/Build/companion_and_frame_templates.json，同时兼容 data/companion_and_frame_templates.json
    const raw = await fetchRepoJson([
      "data/Build/companion_and_frame_templates.json",
      "data/companion_and_frame_templates.json",
    ]);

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
      pushItem("companion", "同伴紫卡推荐", it.target || "同伴紫卡", it.target_en || "", {
        ...it,
        name: `${it.target || "同伴武器"} · 紫卡词条推荐`,
        name_en: it.target_en || "",
      });
    }
    for (const it of raw.weapon_templates || []) {
      pushItem("weapon", "曲翼 / 终幕 / 武器", it.name || "武器", it.name_en || "", it);
    }
    for (const it of raw.necramech_templates || []) {
      const subj = it.necramech_zh ? `${it.necramech_zh} (${it.necramech || ""})` : it.name || "殁世机甲";
      pushItem("necramech", "殁世机甲", subj, it.necramech || "", it);
    }
    for (const it of raw.operator_templates || []) {
      pushItem("operator", "指挥官 / 增幅器", "指挥官 & 专精", "Operator", it);
    }

    state.buildsAll = items;
    state.buildsLoaded = true;

    const meta = document.getElementById("buildsMetaLine");
    meta.textContent = `版本目标：${raw.game_patch_target || "-"} · 更新日期：${raw.updated_at || "-"} · 共 ${items.length} 套配卡`;

    populateBuildFilters();
    applyBuildFilters();
  } catch (err) {
    listEl.innerHTML = `<div class="empty-state">加载配卡库失败：${esc(err.message)}</div>`;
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
    `<option value="">全部战甲 (${frames.size})</option>` +
    [...frames]
      .sort((a, b) => a.localeCompare(b, "zh-CN"))
      .map((entry) => {
        const [val, label] = entry.split("|||");
        return `<option value="${esc(val)}">${esc(label)}</option>`;
      })
      .join("");

  authorSel.innerHTML =
    `<option value="">全部来源作者 (${authors.size})</option>` +
    [...authors]
      .sort((a, b) => a.localeCompare(b, "zh-CN"))
      .map((a) => `<option value="${esc(a)}">${esc(a)}</option>`)
      .join("");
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
  const listEl = document.getElementById("buildsList");
  const countEl = document.getElementById("buildsCountBadge");
  const moreWrap = document.getElementById("buildsMoreWrap");

  countEl.textContent = `${state.buildsFiltered.length} 套`;

  if (state.buildsFiltered.length === 0) {
    listEl.innerHTML = `<div class="empty-state">未找到匹配的配卡，请尝试调整搜索词或筛选条件。</div>`;
    moreWrap.hidden = true;
    return;
  }

  const slice = state.buildsFiltered.slice(0, state.buildsLimit);
  listEl.innerHTML = slice.map(renderBuildCard).join("");
  moreWrap.hidden = state.buildsFiltered.length <= state.buildsLimit;
}

function renderBuildCard(item) {
  const r = item.raw;
  const link = resolveSourceLink(r);
  const authorHtml = r.source_author
    ? link
      ? `<a href="${esc(link)}" target="_blank" rel="noopener noreferrer">👤 ${esc(r.source_author)}${r.source_platform ? ` · ${esc(r.source_platform.toUpperCase())}` : ""} ↗</a>`
      : `<span>👤 ${esc(r.source_author)}</span>`
    : "";

  const kvRows = [];
  if (r.helminth) kvRows.push(["移植技能", r.helminth]);
  if (r.trait) kvRows.push(["专属特性", r.trait]);
  if (Array.isArray(r.archon_shards) && r.archon_shards.length) {
    kvRows.push(["执刑官源力石", r.archon_shards.join(" · ")]);
  }
  if (r.aura || r.exilus) {
    const parts = [];
    if (r.aura) parts.push(`光环：${r.aura}`);
    if (r.exilus) parts.push(`特殊功能：${r.exilus}`);
    kvRows.push(["光环 / 特殊", parts.join(" / ")]);
  }
  const arcaneList = Array.isArray(r.arcanes) ? r.arcanes : r.arcane ? [r.arcane] : [];
  if (arcaneList.length) kvRows.push(["赋能", arcaneList.join(" · ")]);
  if (Array.isArray(r.operator_arcanes) && r.operator_arcanes.length) {
    kvRows.push(["指挥官赋能", r.operator_arcanes.join(" · ")]);
  }
  if (Array.isArray(r.amp_arcanes) && r.amp_arcanes.length) {
    kvRows.push(["增幅器赋能", r.amp_arcanes.join(" · ")]);
  }
  if (Array.isArray(r.recommended_stats) && r.recommended_stats.length) {
    kvRows.push(["推荐紫卡词条", r.recommended_stats.join(" / ")]);
  }

  const modsHtml =
    Array.isArray(r.mods) && r.mods.length
      ? `<div class="mod-grid">${r.mods
          .map(
            (m, i) =>
              `<div class="mod-slot"><span class="mod-idx">${String(i + 1).padStart(2, "0")}</span><span>${esc(m)}</span></div>`
          )
          .join("")}</div>`
      : "";

  // 指挥官增幅器组合 + 专精配卡
  let operatorExtra = "";
  if (r.amp_builds && typeof r.amp_builds === "object") {
    const ampRows = Object.entries(r.amp_builds)
      .map(([k, parts]) => `<div class="build-kv-row"><span class="build-kv-key mono">${esc(k)}</span><span class="build-kv-val">${esc((parts || []).join(" + "))}</span></div>`)
      .join("");
    operatorExtra += `<div class="sub-block"><div class="sub-block-title">增幅器组合</div>${ampRows}</div>`;
  }
  if (Array.isArray(r.focus_mods) && r.focus_mods.length) {
    operatorExtra += `<div class="sub-block"><div class="sub-block-title">专精配卡</div><div class="tag-list">${r.focus_mods
      .map((m) => `<span class="mini-tag">${esc(m)}</span>`)
      .join("")}</div></div>`;
  }

  // 显赫武器
  let exaltedHtml = "";
  if (r.exalted_weapon && typeof r.exalted_weapon === "object") {
    const ew = r.exalted_weapon;
    const ewMeta = [ew.arcane ? `赋能：${ew.arcane}` : "", ew.exilus ? `特殊：${ew.exilus}` : ""]
      .filter(Boolean)
      .join(" · ");
    exaltedHtml = `
      <div class="sub-block">
        <div class="sub-block-title">⚔️ 显赫武器：${esc(ew.name || "")}${ew.name_en ? ` (${esc(ew.name_en)})` : ""}</div>
        ${ewMeta ? `<div style="font-size:12px;color:var(--text-muted)">${esc(ewMeta)}</div>` : ""}
        ${
          Array.isArray(ew.mods) && ew.mods.length
            ? `<div class="mod-grid">${ew.mods
                .map(
                  (m, i) =>
                    `<div class="mod-slot"><span class="mod-idx">${String(i + 1).padStart(2, "0")}</span><span>${esc(m)}</span></div>`
                )
                .join("")}</div>`
            : ""
        }
        ${ew.notes ? `<div style="font-size:12px;color:var(--text-secondary)">${esc(ew.notes)}</div>` : ""}
      </div>
    `;
  }

  // 机甲面板属性
  let panelHtml = "";
  if (r.panel_stats && typeof r.panel_stats === "object") {
    panelHtml = `<div class="tag-list">${Object.entries(r.panel_stats)
      .map(([k, v]) => `<span class="mini-tag mono">${esc(k)}: ${esc(v)}</span>`)
      .join("")}</div>`;
  }

  const mechHtml =
    Array.isArray(r.signature_mechanics) && r.signature_mechanics.length
      ? `<div class="tag-list">${r.signature_mechanics
          .map((s) => `<span class="mini-tag">✦ ${esc(s)}</span>`)
          .join("")}</div>`
      : "";

  return `
    <article class="build-card">
      <div class="build-head">
        <div>
          <div class="build-subject">${esc(item.subject)}</div>
          <h3 class="build-name">${esc(r.name || item.subject)}</h3>
        </div>
        <span class="badge badge-gold">${esc(BUILD_CAT_LABEL[item.cat] || item.subLabel)}</span>
      </div>

      <div class="build-meta">
        ${authorHtml}
        ${r.updated_at ? `<span class="mono">📅 ${esc(r.updated_at)}</span>` : ""}
      </div>

      ${
        kvRows.length
          ? `<div class="build-kv">${kvRows
              .map(
                ([k, v]) =>
                  `<div class="build-kv-row"><span class="build-kv-key">${esc(k)}</span><span class="build-kv-val">${esc(v)}</span></div>`
              )
              .join("")}</div>`
          : ""
      }

      ${panelHtml}
      ${modsHtml}
      ${operatorExtra}
      ${exaltedHtml}
      ${mechHtml}
      ${r.notes ? `<div class="build-notes">${esc(r.notes)}</div>` : ""}
    </article>
  `;
}

/* ==========================================================================
   3. 资料图鉴
   ========================================================================== */

async function ensureCodexSubLoaded(sub) {
  const listEl = document.getElementById("codexList");
  const needKey = sub === "warframes" || sub === "weapons" ? "gear" : sub;
  if (state.codexCache[needKey]) return;

  listEl.innerHTML = `<div class="empty-state">正在加载图鉴数据...</div>`;
  if (needKey === "resources") {
    state.codexCache.resources = await fetchRepoJson("data/resources_wiki.json");
  } else if (needKey === "mods") {
    const d = await fetchRepoJson("data/mod_drops_cache.json");
    state.codexCache.mods = d.mods || [];
  } else if (needKey === "gear") {
    const d = await fetchRepoJson("data/gear_drops_cache.json");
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
  const tags = new Set();

  for (const item of src) {
    if (state.codexSub === "resources" && item.category) tags.add(item.category);
    else if (state.codexSub === "mods" && item.tp) tags.add(item.tp);
    else if ((state.codexSub === "warframes" || state.codexSub === "weapons") && item.primary_source_zh) {
      tags.add(item.primary_source_zh);
    }
  }

  sel.innerHTML =
    `<option value="">全部分类 (${tags.size})</option>` +
    [...tags]
      .sort((a, b) => a.localeCompare(b, "zh-CN"))
      .map((t) => `<option value="${esc(t)}">${esc(t)}</option>`)
      .join("");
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
      if (tag && item.tp !== tag) return false;
      if (q) {
        const blob = [
          item.zh,
          item.en,
          item.tp,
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

  countEl.textContent = `${state.codexFiltered.length} 项`;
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
  return `
    <article class="codex-card">
      <div class="codex-head">
        <div>
          <h3 class="codex-name">${esc(item.name_zh || item.name_en)}</h3>
          <div class="codex-en">${esc(item.name_en || "")}</div>
        </div>
        <span class="badge badge-gold">${esc(item.category || "材料")}</span>
      </div>
      <div class="drop-list">
        ${methods
          .map(
            (m, i) => `
          <div class="drop-row">
            <div class="drop-row-top">
              <span class="drop-loc">#${m.rank || i + 1} ${esc(m.title || "")}</span>
            </div>
            ${m.location ? `<div class="drop-tip" style="color:var(--gold-bright)">📍 ${esc(m.location)}</div>` : ""}
            ${m.tips ? `<div class="drop-tip">${esc(m.tips)}</div>` : ""}
          </div>
        `
          )
          .join("")}
      </div>
      ${
        item.wiki_url
          ? `<div style="margin-top:auto;font-size:12px"><a href="${esc(item.wiki_url)}" target="_blank" rel="noopener noreferrer">🔗 Wiki 详情 ↗</a></div>`
          : ""
      }
    </article>
  `;
}

function renderModCard(item) {
  const sources = (item.sr || []).slice(0, 4);
  return `
    <article class="codex-card">
      <div class="codex-head">
        <div>
          <h3 class="codex-name">${esc(item.zh || item.en)}</h3>
          <div class="codex-en">${esc(item.en || "")}</div>
        </div>
        <span class="badge badge-gold">${esc(item.tp || "Mod")}</span>
      </div>
      <div class="tag-list">
        ${item.rar ? `<span class="mini-tag">稀有度：${esc(item.rar)}</span>` : ""}
        ${item.pol ? `<span class="mini-tag">极性：${esc(item.pol)}</span>` : ""}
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
          ? `<div style="margin-top:auto;font-size:12px"><a href="${esc(item.wu)}" target="_blank" rel="noopener noreferrer">🔗 Wiki 详情 ↗</a></div>`
          : ""
      }
    </article>
  `;
}

function renderGearCard(item) {
  const comps = (item.components || []).slice(0, 4);
  return `
    <article class="codex-card">
      <div class="codex-head">
        <div>
          <h3 class="codex-name">${esc(item.name_zh || item.name_en)}</h3>
          <div class="codex-en">${esc(item.name_en || "")}${item.mastery_req ? ` · MR ${item.mastery_req}` : ""}</div>
        </div>
        <span class="badge badge-gold">${esc(item.primary_source_zh || "获取途径")}</span>
      </div>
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
            : `<div class="drop-tip">核心途径：${esc(item.primary_source_zh || "商店 / 任务")}</div>`
        }
      </div>
      ${
        item.wiki_url
          ? `<div style="margin-top:auto;font-size:12px"><a href="${esc(item.wiki_url)}" target="_blank" rel="noopener noreferrer">🔗 Wiki 详情 ↗</a></div>`
          : ""
      }
    </article>
  `;
}

/* ==========================================================================
   4. 遗物速查（零 WM 查价，仅展示掉落、稀有度、杜卡德与 Radshare 喊话）
   ========================================================================== */

const RELIC_STATUS_META = {
  active: { label: "常规在池", cls: "st-active" },
  tau_legends: { label: "Tau 永久", cls: "st-tau_legends" },
  railjack: { label: "九重天", cls: "st-railjack" },
  resurgence: { label: "Prime 重生", cls: "st-resurgence" },
  baro: { label: "奸商限定", cls: "st-baro" },
  vaulted: { label: "已入库", cls: "st-vaulted" },
};

async function loadRelicsOnce() {
  if (state.relicsLoaded) return;
  const listEl = document.getElementById("relicsList");
  listEl.innerHTML = `<div class="empty-state">正在加载遗物目录...</div>`;

  try {
    const [catalog, overrides] = await Promise.all([
      fetchRepoJson("data/relic_catalog_cache.json"),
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
      <strong style="color:var(--gold-bright);font-size:13px">✨ 阿耶精华（Prime 重生兑换）高效率速刷点</strong>
      <span class="badge mono">来自 relic_overrides.json</span>
    </div>
    <div class="aya-grid">
      ${recs
        .map(
          (it) => `
        <div class="aya-item">
          <div style="font-weight:600;color:var(--text-primary)">${esc(it.node_zh || it.node_en)}</div>
          <div class="mono" style="color:var(--gold-bright);margin-top:2px">约 ${esc(it.avg_min)} 分钟 · ${esc(it.drop_chance)}%</div>
          <div style="color:var(--text-muted);margin-top:2px">${esc(it.note_zh || "")}</div>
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

  countEl.textContent = `${state.relicsFiltered.length} 枚`;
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
  const srcHint = topSrc
    ? `推荐刷点：${topSrc.pz || topSrc.pe || ""}-${topSrc.nz || topSrc.ne || ""} (${topSrc.mz || topSrc.me || ""}${topSrc.rot ? ` ${topSrc.rot}轮` : ""})`
    : stMeta.label;
  const radText = `H [${r.en}] Radshare 1/4`;

  return `
    <article class="relic-card">
      <div class="relic-head">
        <div>
          <h3 class="relic-title">${esc(r.zh || r.en)}</h3>
          <div class="relic-en">${esc(r.en || "")}</div>
        </div>
        <span class="status-badge ${stMeta.cls}">${stMeta.label}</span>
      </div>

      <div class="relic-drops">
        ${drops
          .map((d) => {
            const rar = d.rarity || "Common";
            const ducatStr = d.ducats ? `${d.ducats}D` : "";
            const chanceStr =
              d.intact !== undefined && d.radiant !== undefined
                ? `${d.intact}% / ${d.radiant}%`
                : "";
            return `
              <div class="relic-drop-row rar-${esc(rar)}">
                <span class="rar-text-${esc(rar)}">${esc(d.zh || d.en)}</span>
                <span class="relic-drop-meta">
                  ${chanceStr ? `<span title="完整 / 光辉概率">${esc(chanceStr)}</span>` : ""}
                  ${ducatStr ? `<span style="color:var(--gold-bright)">${esc(ducatStr)}</span>` : ""}
                </span>
              </div>
            `;
          })
          .join("")}
      </div>

      <div class="relic-foot">
        <span class="relic-src-note" title="${esc(srcHint)}">${esc(srcHint)}</span>
        <button type="button" class="btn btn-secondary btn-sm btn-radshare" data-rad="${esc(radText)}">
          复制 Radshare 喊话
        </button>
      </div>
    </article>
  `;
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
  }
}

function bindEvents() {
  window.addEventListener("hashchange", () => {
    setRoute(parseRouteFromHash());
  });

  // 1. 世界状态控件
  document.getElementById("btnRefreshWs")?.addEventListener("click", () => {
    loadWorldstate();
    showToast("已重新读取世界状态快照");
  });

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
      btn.textContent = "✓ 已复制";
      btn.classList.add("btn-copied");
      showToast(`已复制：${text}`);
      setTimeout(() => {
        btn.textContent = "复制 Radshare 喊话";
        btn.classList.remove("btn-copied");
      }, 2000);
    } else {
      showToast("复制失败，请检查浏览器剪贴板权限");
    }
  });
}

function init() {
  bindEvents();
  loadWorldstate();
  setRoute(parseRouteFromHash());
  tickCountdowns();
  setInterval(tickCountdowns, 1000);
}

init();
