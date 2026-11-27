/* 视频工作台 console. One state object from /api/state; every change goes to the API and re-renders from its reply. */
"use strict";

const TOKEN = document.querySelector('meta[name="wb-token"]').content;
/* The window title carries this console's port: a second start finds this window by it (workbench/web/__main__.py). */
if (location.port) document.title = `视频工作台 · ${location.port}`;
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const I = n => `<i data-lucide="${n}"></i>`;
let ST = null;
const UI = { route: (location.hash || "#overview").slice(1), modGroup: "全部", platform: 0, shop: 0, wordsDraft: null, platDraft: null, shopDraft: null };

async function api(method, path, body) {
  const res = await fetch("/api/" + path, { method, headers: { "X-WB-Token": TOKEN, ...(body ? { "Content-Type": "application/json" } : {}) }, body: body ? JSON.stringify(body) : undefined });
  let data = {};
  try { data = await res.json(); } catch (e) { /* empty */ }
  if (!res.ok) { const err = new Error(data.error || `请求失败（${res.status}）`); err.fix = data.fix; err.status = res.status; throw err; }
  return data;
}
/* Run an API change; on success keep the new state and re-render, on failure show the sentence. Returns the reply or null. */
async function act(fn, done) {
  try { const r = await fn(); if (r && r.providers) ST = r; if (done) toast(done); render(); return r || {}; }
  catch (e) { fail(e); return null; }
}
/* An error toast; when installing a component would fix it, the toast offers that. */
function fail(e) {
  if (e.fix) { const c = (ST.components || []).find(x => x.id === e.fix);
    return toast(e.message, "alert-triangle", true, c && c.installable ? { label: "一键安装" + c.name, run: () => installComponent(e.fix) } : { label: "去运行环境", run: () => go("environment") }); }
  toast(e.message, "alert-triangle", true);
}
function icons() { try { window.lucide && lucide.createIcons(); } catch (e) { /* icons are decoration */ } }
function toast(msg, ic = "check", bad = false, action = null) {
  $$(".toast").forEach(t => t.remove());
  const t = document.createElement("div"); t.className = "toast"; t.setAttribute("role", bad ? "alert" : "status");
  if (bad) t.style.background = "var(--bad)";
  t.innerHTML = `${I(ic)}<span>${esc(msg)}</span>${action ? `<button class="btn sm" data-toast-act>${esc(action.label)}</button>` : ""}`;
  document.body.append(t); icons();
  if (action) $("[data-toast-act]", t).onclick = () => { t.remove(); action.run(); };
  setTimeout(() => t.remove(), action ? 12000 : bad ? 6000 : 3000);
}
const badge = (k, t) => `<span class="badge ${k}"><span class="d"></span>${esc(t)}</span>`;
const sw = (attrs, on, label, disabled = false) => `<label class="switch" title="${esc(label)}"><input type="checkbox" ${attrs} ${on ? "checked" : ""} ${disabled ? "disabled" : ""} aria-label="${esc(label)}"><span></span></label>`;
const phead = (title, sub, actions = "") => `<div class="phead"><div><h1>${title}</h1>${sub ? `<p class="sub">${sub}</p>` : ""}</div><div class="actions">${actions}</div></div>`;
const capName = id => (ST.catalog.capabilities.find(c => c.id === id) || {}).name || id;
const kindOf = p => ST.catalog.kinds[p.kind];
const presetOf = p => ST.catalog.presets.find(x => x.id === p.preset) || null;
const logo = p => { const pr = presetOf(p) || ST.catalog.presets.find(x => x.id === p.id);
  const color = pr ? pr.color : { codex_cli: "#111827", claude_cli: "#c2410c", edge: "#0284c7", windows: "#475569" }[p.kind] || "#475569";
  const abbr = pr ? pr.abbr : { codex_cli: "CX", claude_cli: "CC", edge: "E", windows: "W" }[p.kind] || "AI";
  return `<span class="logo2" style="background:${color}">${esc(abbr)}</span>`; };
const NEEDS_COMPONENT = { edge: "edge_tts", codex_cli: "codex", claude_cli: "claude" };
const component = id => (ST.components || []).find(c => c.id === id);
function providerStatus(p) {
  if (!p.enabled) return ["", "已停用"];
  const c = component(NEEDS_COMPONENT[p.kind]);
  if (c && c.state === "missing") return ["bad", "缺" + c.name];
  if (kindOf(p).key && !p.has_key) return ["warn", "缺少 Key"];
  return ["ok", "已启用"];
}
const usable = p => p && p.enabled && (!kindOf(p).key || p.has_key) && !((c => c && c.state === "missing")(component(NEEDS_COMPONENT[p.kind])));
const byId = id => ST.providers.find(p => p.id === id);
function routeOk(cap) { const r = ST.routes[cap] || []; return usable(byId(r[0])) || usable(byId(r[1])); }

/* ---------- shell ---------- */
const NAV = [
  ["工作区", [["overview", "layout-dashboard", "总览"], ["projects", "clapperboard", "视频项目"], ["copy", "book-open-check", "文案库"], ["benchmark", "scan-search", "对标拆解"], ["templates", "layout-template", "模板库"], ["library", "film", "素材库"], ["finals", "archive", "定稿归档"], ["queue", "list-video", "任务队列"]]],
  ["配置中心", [["models", "cpu", "模型与服务"], ["modules", "blocks", "功能模块"], ["platforms", "smartphone", "发布平台"], ["brand", "store", "品牌与门店"], ["words", "shield-alert", "违规词库"], ["environment", "package-check", "运行环境"], ["system", "sliders-horizontal", "系统"]]],
];
function renderRail() {
  $("#rail").innerHTML = `<div class="logo"><span class="logo-mark">${I("clapperboard")}</span><div>视频工作台<small>门店短视频生产</small></div></div>` +
    NAV.map(([g, items]) => `<div class="group">${g}</div>` + items.map(([id, ic, label]) =>
      `<button class="nav" data-go="${id}" ${(UI.route === "project" ? "projects" : UI.route) === id ? 'aria-current="page"' : ""}>${I(ic)}<span>${label}</span>${PLANNED[id] ? `<span class="tag">第 ${PLANNED[id].step} 步</span>` : id === "environment" && missingCount() ? `<span class="badge">${missingCount()}</span>` : ""}</button>`).join("")).join("") +
    `<div class="rail-foot"><span class="live">本机服务运行中</span><span>${esc(ST.env.version)} · 设置只存在这台电脑上</span>` +
    `<button class="btn sm ghost quit" data-quit>${I("power")}退出工作台</button></div>`;
}
function missingCount() { return (ST.components || []).filter(c => c.state === "missing" && c.installable).length; }
function go(route) { UI.route = route; try { history.replaceState(null, "", "#" + route); } catch (e) { /* ignore */ } render(); window.scrollTo({ top: 0 }); }
function render() {
  if (!ST) return;
  renderRail();
  const page = PAGES[UI.route] || (PLANNED[UI.route] ? planned : PAGES.overview);
  $("#view").innerHTML = page(UI.route);
  icons(); (AFTER[UI.route] || (() => {}))();
}

/* ---------- 总览 ---------- */
const PAGES = {}, AFTER = {};
PAGES.overview = () => {
  const ready = ST.providers.filter(usable).length;
  const mods = ST.catalog.modules, on = mods.filter(m => ST.modules[m.id].enabled);
  const blocked = on.filter(m => m.needs.some(c => !routeOk(c)));
  const routes = ST.catalog.capabilities.map(c => { const [a, b] = ST.routes[c.id] || ["", ""]; const pa = byId(a), pb = byId(b);
    return `<tr><td><b>${c.name}</b><p class="small muted">${c.use}</p></td><td>${pa ? badge(usable(pa) ? "ok" : "warn", pa.name + (usable(pa) ? "" : `（${providerStatus(pa)[1]}）`)) : badge("bad", "未设置")}</td><td class="muted">${pb ? esc(pb.name) : "—"}</td></tr>`; }).join("");
  const todo = [];
  (ST.components || []).filter(c => c.state === "missing" && (c.required || ST.providers.some(p => p.enabled && NEEDS_COMPONENT[p.kind] === c.id))).forEach(c => todo.push(["download", `缺少${c.name}（${c.for}）${c.installable ? "，可以一键安装" : ""}`, "environment"]));
  ST.providers.filter(p => p.enabled && kindOf(p).key && !p.has_key).forEach(p => todo.push(["key-round", `${p.name} 还没有填 API Key`, "models"]));
  blocked.forEach(m => todo.push(["link-2", `「${m.name}」需要${m.needs.filter(c => !routeOk(c)).map(capName).join("、")}，还没有可用的服务`, "models"]));
  if (!ST.shops.length) todo.push(["store", "还没有填门店资料，文案只能描述画面，讲不出卖点", "brand"]);
  if (!ST.modules.feishu.values.folder && ST.modules.feishu.enabled) todo.push(["send", "飞书交付开着，但还没填目标文件夹", "modules"]);
  return phead("总览", "做视频在「视频项目」里，按这里配好的服务和模块运行。审片在「看成片」，剪映精修、飞书交付和定稿在「发出去」。",
    `<button class="btn" data-go="models">${I("clipboard-paste")}粘贴 Key 添加服务</button><button class="btn primary" data-sv-new>${I("plus")}新建视频</button>`) + `
  <div class="grid g4">
    <div class="card kpi"><span class="l">${I("cpu")}可用服务</span><span class="v">${ready}</span><span class="s">共 ${ST.providers.length} 个，已停用 ${ST.providers.filter(p => !p.enabled).length} 个</span></div>
    <div class="card kpi"><span class="l">${I("blocks")}已开启模块</span><span class="v">${on.length}</span><span class="s">共 ${mods.length} 个${blocked.length ? `，<b style="color:var(--bad)">${blocked.length} 个缺服务</b>` : ""}</span></div>
    <div class="card kpi"><span class="l">${I("smartphone")}发布平台</span><span class="v">${ST.platforms.filter(p => p.enabled).length}</span><span class="s">${ST.platforms.filter(p => p.enabled).map(p => esc(p.name)).join("、")}</span></div>
    <div class="card kpi"><span class="l">${I("store")}门店</span><span class="v">${ST.shops.length}</span><span class="s">${ST.shops.length ? esc((ST.shops.find(s => s.default) || ST.shops[0]).name) + " 是默认门店" : "还没有填"}</span></div>
  </div>
  <div class="split">
    <div class="card"><div class="hd"><h2>各项能力用的服务</h2><button class="btn ghost sm" data-go="models">去配置 ${I("arrow-right")}</button></div><div class="tw"><table class="t"><thead><tr><th>能力</th><th>首选</th><th>备用</th></tr></thead><tbody>${routes}</tbody></table></div></div>
    <div class="card"><div class="hd"><div class="t"><h2>待处理</h2>${todo.length ? badge("acc", todo.length + " 项") : badge("ok", "都配好了")}</div></div>
      ${todo.length ? todo.map(([ic, t, r]) => `<div class="qitem" data-go="${r}" style="cursor:pointer"><span class="ico">${I(ic)}</span><div class="small">${esc(t)}</div><span>${I("chevron-right")}</span></div>`).join("") : `<div class="bd"><p class="muted">没有需要处理的配置。</p></div>`}</div>
  </div>`;
};

/* ---------- planned pages ---------- */
const PLANNED = {
  projects: { step: 2, title: "视频项目", ic: "clapperboard", text: "每条视频按「拍什么 → 放素材 → 看成片 → 发出去」四步做：拍摄清单、导入素材、生成、逐句修改、清单核对、各平台文案和导出交付。" },
  benchmark: { step: 3, title: "对标拆解", ic: "scan-search", text: "上传对标视频，拆出结构时间轴、旁白原文、镜头手法和节奏数据，逆推提示词，存成模板或直接生成拍摄清单。需要在「模型与服务」里给「看整段视频」配一个 Google Gemini。" },
  templates: { step: 3, title: "模板库", ic: "layout-template", text: "从对标拆解或手动建立视频结构模板，新视频选模板后按它写清单和旁白。" },
  library: { step: 4, title: "素材库", ic: "film", text: "所有导入过的实拍按门店和内容自动打标签，生成时直接挑。" },
  queue: { step: 4, title: "任务队列", ic: "list-video", text: "生成、拆解和交付排队运行，关掉窗口也继续，失败可重试，能看到每步用了哪家服务。" },
};
function planned(route) { const p = PLANNED[route];
  return phead(p.title, "") + `<div class="card"><div class="bd stack" style="align-items:flex-start;max-width:640px"><span class="ico acc">${I(p.ic)}</span><h2>第 ${p.step} 步开发</h2><p class="ink2">${esc(p.text)}</p>
    <p class="small muted">这里配好的服务和模块，做好后会直接生效。</p></div></div>`; }

/* ---------- 模型与服务 ---------- */
PAGES.models = () => {
  const rows = ST.catalog.capabilities.map(c => { const need = ST.catalog.route_needs[c.id] || c.id; const pair = ST.routes[c.id] || ["", ""];
    const opts = sel => `<option value="">不使用</option>` + ST.providers.filter(p => p.caps.includes(need)).map(p => `<option value="${esc(p.id)}" ${p.id === sel ? "selected" : ""}>${esc(p.name)}${usable(p) ? "" : `（${providerStatus(p)[1]}）`}</option>`).join("");
    return `<tr><td><b>${c.name}</b><p class="small muted">${c.use}</p></td><td><select class="sel" data-route="${c.id}" data-slot="0" aria-label="${c.name}首选">${opts(pair[0])}</select></td><td><select class="sel" data-route="${c.id}" data-slot="1" aria-label="${c.name}备用">${opts(pair[1])}</select></td><td>${routeOk(c.id) ? badge("ok", "可用") : badge("bad", "没有可用服务")}</td></tr>`; }).join("");
  const list = ST.providers.map(p => { const [k, t] = providerStatus(p);
    return `<div class="prov">${logo(p)}<div style="min-width:0"><div class="row" style="gap:8px"><b>${esc(p.name)}</b><span class="badge">${esc(kindOf(p).label)}</span>${badge(k, t)}${p.has_key ? `<span class="small mono muted">${esc(p.key_hint)}</span>` : ""}</div>
      <p class="small muted">${esc(p.note || (p.model ? "模型 " + p.model : ""))}${p.base && p.kind === "openai" ? ` · <span class="mono">${esc(p.base)}</span>` : ""}</p><div class="caps">${p.caps.map(c => `<span class="badge info">${capName(c)}</span>`).join("")}</div></div>
      <div class="actions">${(c => c && c.state === "missing" && c.installable ? `<button class="btn primary sm" data-install="${c.id}">${I("download")}一键安装</button>` : "")(component(NEEDS_COMPONENT[p.kind]))}<button class="btn sm" data-test="${esc(p.id)}">${I("plug-zap")}测试</button><button class="btn sm" data-prov="${esc(p.id)}">${I("settings-2")}配置</button></div></div>`; }).join("");
  return phead("模型与服务", "每项能力选一个首选服务和一个备用服务。粘贴 API Key 就能添加 DeepSeek、通义、Kimi、智谱、豆包、硅基流动、OpenAI、Gemini、Claude 等服务。",
    `<button class="btn primary" data-act="addprov">${I("clipboard-paste")}粘贴 Key 添加服务</button>`) + `
  <div class="card"><div class="hd"><div class="t"><h2>能力分配</h2><span class="small muted">只列出支持这项能力的服务，改了马上保存</span></div></div><div class="tw"><table class="t"><thead><tr><th style="width:30%">能力</th><th>首选</th><th>备用</th><th>状态</th></tr></thead><tbody>${rows}</tbody></table></div></div>
  <div class="card"><div class="hd"><div class="t"><h2>服务</h2>${badge("", ST.providers.length + " 个")}</div><span class="small muted">Key 存在 Windows 凭据管理器里，不进设置文件，也不会被导出</span></div>${list}</div>
  <p class="small muted">网页里生成视频时按这里的分配调用；首选失败会换备用，并在视频的「这次用到的服务」里写明原因。</p>`;
};
AFTER.models = () => {
  $$("[data-route]").forEach(el => el.onchange = () => { const cap = el.dataset.route, slot = +el.dataset.slot, pair = [...(ST.routes[cap] || ["", ""])];
    // Picking the other slot's service swaps the two instead of being refused.
    if (el.value && pair[1 - slot] === el.value) pair[1 - slot] = pair[slot];
    pair[slot] = el.value;
    act(() => api("PUT", "routes", { routes: { [cap]: pair } }), "已保存"); });
};

/* add service: paste → detect → models → add */
const AP = {};
function addProvider() {
  Object.assign(AP, { text: "", preset: "", base: "", key: "", keyHint: "", keyFound: false, name: "", by: "", choose: [], others: [], refused: "", models: null, picked: new Set(), caps: {}, q: "", filter: "all", busy: "" });
  openModal("apmodal", "添加服务"); drawAP();
}
function presetById(id) { return ST.catalog.presets.find(x => x.id === id); }
function drawAP() {
  const box = $("#apmodal .bd"); if (!box) return;
  const pr = presetById(AP.preset);
  const glow = x => (AP.choose.includes(x.id) && !AP.preset) || (AP.refused && AP.others.includes(x.id));
  const chips = ST.catalog.presets.map(x => `<button class="btn sm ${AP.preset === x.id ? "dark" : ""}" ${glow(x) ? 'style="border-color:var(--accent);box-shadow:0 0 0 2px var(--accent-soft)"' : ""} data-preset="${x.id}"><span class="logo2" style="background:${x.color};width:18px;height:18px;border-radius:5px;font-size:9px">${esc(x.abbr)}</span>${esc(x.name)}</button>`).join("");
  let models = "";
  if (AP.models) models = AP.models.length ? `<div id="apmodels">${pickerHtml(AP)}</div>`
    : `<div class="stack" id="apmodels"><p class="small" style="color:var(--warn)">这个 Key 下没有读到模型，可以在下面手动填一个模型名。</p><div class="field"><label for="apmodel">模型名</label><input id="apmodel" class="in mono" placeholder="例如 deepseek-chat"></div></div>`;
  box.innerHTML = `
    <div class="field"><div class="row between"><label for="aptext">粘贴</label><button class="btn sm" data-appaste>${I("clipboard-paste")}从剪贴板粘贴</button></div>
      <textarea id="aptext" class="ta mono" rows="3" placeholder="粘贴 API Key；也可以粘贴“接口地址 + Key”、环境变量或一整段 curl 命令">${esc(AP.text)}</textarea>
      <span class="hint">只在这台电脑上用：Key 保存在 Windows 凭据管理器里，不会写进设置文件或日志。</span></div>
    ${AP.choose.length && !AP.preset ? `<p class="small" style="color:var(--warn)">${I("info")} ${esc(AP.by)}。选好后只会把 Key 发给你选的那一家。</p>` : ""}
    ${AP.refused ? `<p class="small" style="color:var(--warn)">${I("info")} ${esc(AP.refused)}</p>` : ""}
    <div class="field"><label>${AP.preset ? "识别结果，不对可以换" : AP.choose.length ? "这个 Key 是哪家的？" : "或者直接选"}</label><div class="row" style="gap:6px">${chips}</div></div>
    ${AP.busy ? `<p class="row small">${I("loader")}${esc(AP.busy)}</p>` : ""}
    ${pr ? `<div class="card" style="box-shadow:none;background:var(--sunken)"><div class="bd stack">
      <div class="row">${`<span class="logo2" style="background:${pr.color}">${esc(pr.abbr)}</span>`}<div style="flex:1;min-width:0"><b>${esc(pr.name)}</b><p class="small muted">${AP.by ? "依据：" + esc(AP.by) : "手动选择"}</p></div></div>
      <div class="form"><div class="field"><label for="apname">名称</label><input id="apname" class="in" value="${esc(AP.name || pr.name)}"></div>
        <div class="field"><label for="apkey">API Key</label><input id="apkey" class="in mono" type="password" value="${esc(AP.key)}" placeholder="${AP.keyFound ? "已从粘贴内容取到 " + esc(AP.keyHint) + "，不用再填" : "粘贴 Key"}" autocomplete="off"></div>
        ${pr.kind === "openai" ? `<div class="field full"><label for="apbase">接口地址</label><input id="apbase" class="in mono" value="${esc(AP.base || pr.base)}" placeholder="https://…/v1"></div>` : ""}</div></div></div>` : ""}
    ${models}`;
  drawFoot();
  if (AP.models && AP.models.length) bindPicker(AP, kindCaps(pr), drawFoot);
  const ta = $("#aptext"); ta.oninput = debounce(() => { AP.text = ta.value; detectPaste(); }, 450);
  ["apname", "apkey", "apbase"].forEach(id => { const el = $("#" + id); if (el) el.oninput = () => { AP[{ apname: "name", apkey: "key", apbase: "base" }[id]] = el.value;
    if (id !== "apname" && AP.models) { AP.models = null; AP.picked = new Set(); const list = $("#apmodels"); if (list) list.remove(); drawFoot(); } }; });
}
/* The buttons depend on whether models were read for the current key and address; redraw them alone so typing keeps focus. */
function drawFoot() {
  const pr = presetById(AP.preset), foot = $("#apmodal .ft"); if (!foot) return;
  const canSave = pr && AP.models && (AP.picked.size || !AP.models.length) && !AP.busy;
  foot.innerHTML = `<button class="btn" data-close>取消</button>${pr && !AP.models ? `<button class="btn" data-apmodels ${AP.busy ? "disabled" : ""}>${I("list")}读取可用模型</button>` : ""}
    <button class="btn primary" data-apsave ${canSave ? "" : "disabled"}>${I("plus")}添加</button>`;
  icons();
}
const kindCaps = pr => pr ? ST.catalog.kinds[pr.kind].caps : [];
function debounce(fn, ms) { let t; return () => { clearTimeout(t); t = setTimeout(fn, ms); }; }
async function detectPaste() {
  if (!AP.text.trim()) return;
  AP.busy = "正在识别…"; drawAP(); $("#aptext").focus();
  try {
    const r = await api("POST", "providers/detect", { text: AP.text });
    AP.keyFound = r.key_found; AP.keyHint = r.key_hint; AP.base = r.base || ""; AP.by = r.by; AP.name = ""; AP.models = null; AP.others = r.others || []; AP.refused = "";
    AP.choose = r.choose ? r.presets : []; AP.preset = r.choose ? "" : (r.presets[0] || "");
    AP.busy = ""; drawAP();
    if (AP.preset && (AP.keyFound || AP.key)) loadModels();
  } catch (e) { AP.busy = ""; drawAP(); fail(e); }
}
async function loadModels() {
  const pr = presetById(AP.preset); if (!pr) return;
  if (!AP.key && !AP.keyFound && pr.kind !== "minimax") return toast("先填 API Key", "info");
  AP.busy = "正在向 " + pr.name + " 读取可用模型…"; drawAP();
  try {
    const r = await api("POST", "providers/models", { kind: pr.kind, base: pr.kind === "openai" ? (AP.base || pr.base) : "", key: AP.key, paste: AP.text });
    AP.models = r.models; AP.caps = Object.fromEntries(r.models.map(m => [m.id, m.caps])); AP.q = ""; AP.filter = "all"; AP.refused = "";
    const first = r.models.find(m => m.caps.length);
    AP.picked = new Set(first ? [first.id] : []);
  } catch (e) {
    const others = AP.others.filter(x => x !== AP.preset).map(x => presetById(x)).filter(Boolean);
    // A key in a shared format that the likely service refused: say which other service issues that format.
    if (others.length && /拒绝/.test(e.message)) AP.refused = `${pr.name} 不认这个 Key。${others.map(x => x.name).join("、")}的 Key 也是这种格式，点下面的「${others[0].name}」再试，只会发给你点的那一家。`;
    else fail(e);
  }
  AP.busy = ""; drawAP();
}
async function saveProvider() {
  const pr = presetById(AP.preset);
  if (!pr || !AP.models) return toast("先读取可用模型", "info");
  let models = [...AP.picked];
  if (!AP.models.length) { const m = ($("#apmodel") || {}).value || ""; models = m.trim() ? [m.trim()] : []; AP.caps[m.trim()] = kindCaps(pr).filter(c => c !== "video" && c !== "asr"); }
  const caps = [...new Set(models.flatMap(m => AP.caps[m] || []))];
  const entry = { kind: pr.kind, preset: pr.id, name: ($("#apname") || {}).value || pr.name, base: pr.kind === "openai" ? (AP.base || pr.base) : "", models, caps, model_caps: Object.fromEntries(models.map(m => [m, AP.caps[m] || []])) };
  if (await act(() => api("POST", "providers", { entry, key: AP.key, paste: AP.text }), `已添加 ${entry.name}，可以在能力分配里选它`)) closeAll();
}

/* ---------- model picker ----------
   A service like OpenRouter offers hundreds of models: search by name, filter by what they can do, and redraw only the
   rows so typing keeps focus and ticking keeps the list where it was. st: {models, picked, caps, q, filter}. */
const PICK_SHOW = 200;
function pickerHtml(st) {
  return `<div class="stack" id="pk"><div class="row between"><b>这个 Key 可用的模型（${st.models.length}）</b><span class="small muted">勾选要用的；能力按服务给的说明或模型名推断，点一下可以改</span></div>
    <div class="row" style="gap:6px;flex-wrap:wrap"><input id="pkq" class="in" style="flex:1;min-width:180px" placeholder="搜索模型，例如 qwen vl、gemini、claude" value="${esc(st.q)}" aria-label="搜索模型" autocomplete="off"><div class="row" id="pkf" style="gap:4px;flex-wrap:wrap"></div></div>
    <div class="card tw" id="pkbox" style="box-shadow:none;max-height:340px;overflow:auto"><table class="t"><thead><tr><th style="width:36px"></th><th>模型</th><th>能力</th></tr></thead><tbody id="pkrows"></tbody></table></div>
    <p class="small muted" id="pknote"></p>
    <div class="row" style="gap:6px"><input id="pkadd" class="in mono" style="flex:1;min-width:180px" placeholder="列表里没有的模型，填模型名，例如 FunAudioLLM/SenseVoiceSmall" aria-label="手动添加模型名" autocomplete="off"><button class="btn sm" data-pkadd>${I("plus")}加入</button></div></div>`;
}
/* What a model typed by hand can probably do, by its name (the server guesses the same way for listed models). */
const typedCaps = (id, caps) => (/whisper|transcribe|asr|paraformer|sensevoice/i.test(id) ? ["asr"] : ["write", "cover"]).filter(c => caps.includes(c));
function pickerShown(st) {
  const words = st.q.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return st.models.filter(m => words.every(w => m.id.toLowerCase().includes(w)) &&
    (st.filter === "all" || (st.filter === "picked" ? st.picked.has(m.id) : (st.caps[m.id] || []).includes(st.filter))));
}
function drawPicker(st, caps) {
  const box = $("#pkbox"); if (!box) return;
  const top = box.scrollTop, shown = pickerShown(st);
  const filters = [["all", "全部", st.models.length], ["picked", "已勾选", st.picked.size],
    ...caps.filter(c => ["see", "video", "asr"].includes(c)).map(c => [c, capName(c), st.models.filter(m => (st.caps[m.id] || []).includes(c)).length])];
  $("#pkf").innerHTML = filters.map(([id, label, n]) => `<button class="btn sm ${st.filter === id ? "dark" : ""}" data-pkf="${id}">${esc(label)} ${n}</button>`).join("");
  $("#pkrows").innerHTML = shown.slice(0, PICK_SHOW).map(m => `<tr><td><input type="checkbox" data-pm="${esc(m.id)}" ${st.picked.has(m.id) ? "checked" : ""} aria-label="${esc(m.id)}"></td><td class="mono small">${esc(m.id)}</td>
    <td><div class="caps">${caps.map(c => `<button class="badge ${(st.caps[m.id] || []).includes(c) ? "info" : ""}" data-pc="${esc(m.id)}|${c}" style="cursor:pointer">${capName(c)}</button>`).join("")}</div></td></tr>`).join("");
  $("#pknote").textContent = !shown.length ? "没有符合的模型，换个关键字试试" : shown.length > PICK_SHOW ? `符合的有 ${shown.length} 个，只列出前 ${PICK_SHOW} 个，输入关键字缩小范围` : `列出 ${shown.length} 个，已勾选 ${st.picked.size} 个`;
  box.scrollTop = top;
}
function bindPicker(st, caps, changed) {
  const root = $("#pk"); if (!root) return;
  drawPicker(st, caps);
  $("#pkq").oninput = debounce(() => { st.q = $("#pkq").value; drawPicker(st, caps); }, 120);
  root.addEventListener("click", e => {
    if (e.target.closest("[data-pkadd]")) {
      const id = $("#pkadd").value.trim(); if (!id) return $("#pkadd").focus();
      if (!st.models.some(m => m.id === id)) { st.models.push({ id, caps: typedCaps(id, caps) }); st.caps[id] = typedCaps(id, caps); }
      st.picked.add(id); st.q = id; st.filter = "all"; $("#pkq").value = id; $("#pkadd").value = "";
      drawPicker(st, caps); if (changed) changed(); return;
    }
    const t = e.target.closest("[data-pkf], [data-pm], [data-pc]"); if (!t) return;
    if (t.dataset.pkf) { st.filter = t.dataset.pkf; $("#pkbox").scrollTop = 0; }
    else if (t.dataset.pm) { t.checked ? st.picked.add(t.dataset.pm) : st.picked.delete(t.dataset.pm); }
    else { const [mid, cap] = t.dataset.pc.split("|"); const c = st.caps[mid] || []; st.caps[mid] = c.includes(cap) ? c.filter(x => x !== cap) : [...c, cap]; }
    drawPicker(st, caps); if (changed) changed();
  });
}
/* Re-read a saved service's models and choose which to keep, with the same picker. */
const MP = {};
async function chooseModels(id) {
  const p = byId(id); toast("正在读取可用模型…", "loader");
  let r; try { r = await api("POST", "providers/models", { provider: id }); } catch (e) { return fail(e); }
  $$(".toast").forEach(t => t.remove());
  const saved = p.model_caps || {};
  Object.assign(MP, { id, models: r.models, picked: new Set((p.models || []).filter(m => r.models.some(x => x.id === m))), q: "", filter: "all",
    caps: Object.fromEntries(r.models.map(m => [m.id, saved[m.id] || m.caps])) });
  openModal("mpmodal", "选择模型：" + p.name, "勾选这个服务要用的模型。能力分配里按每项能力选能做这件事的那个模型。");
  $("#mpmodal .bd").innerHTML = pickerHtml(MP);
  const foot = () => { $("#mpmodal .ft").innerHTML = `<button class="btn" data-close>取消</button><button class="btn primary" data-mpsave ${MP.picked.size ? "" : "disabled"}>保存（${MP.picked.size} 个模型）</button>`; };
  foot(); bindPicker(MP, kindOf(p).caps, foot);
  $("#mpmodal").addEventListener("click", async e => {
    if (!e.target.closest("[data-mpsave]")) return;
    const models = [...MP.picked], model_caps = Object.fromEntries(models.map(m => [m, MP.caps[m] || []]));
    const union = [...new Set(models.flatMap(m => model_caps[m]))];
    const change = { models, model_caps, ...(union.length ? { caps: union } : {}) };
    if (await act(() => api("PATCH", "providers/" + encodeURIComponent(id), { change }), `已保存 ${models.length} 个模型`)) closeAll();
  });
}

/* provider drawer */
function providerDrawer(id) {
  const p = byId(id), k = kindOf(p), builtin = ["codex", "claude", "minimax", "edge", "windows"].includes(p.id);
  openDrawer(p.name, `${k.label} · ${k.name}`, "cpu", `
    <div class="row between"><b>启用</b>${sw('id="pv-enabled"', p.enabled, "启用")}</div>
    <div class="field"><label for="pv-name">名称</label><input id="pv-name" class="in" value="${esc(p.name)}"></div>
    ${p.kind === "openai" ? `<div class="field"><label for="pv-base">接口地址</label><input id="pv-base" class="in mono" value="${esc(p.base)}"></div>` : ""}
    ${k.key ? `<div class="field"><label for="pv-key">API Key</label><input id="pv-key" class="in mono" type="password" autocomplete="off" placeholder="${p.has_key ? "已保存 " + esc(p.key_hint) + "，留空不改" : "粘贴 Key"}"></div>` : ""}
    ${(p.models || []).length ? `<div class="field"><label for="pv-model">默认模型</label><div class="inwrap"><select id="pv-model" class="sel">${p.models.map(m => `<option ${m === p.model ? "selected" : ""}>${esc(m)}</option>`).join("")}</select>${p.kind !== "minimax" ? `<button class="btn" data-pvreload>${I("list-checks")}选模型</button>` : ""}</div><span class="hint" id="pv-models-note">已选 ${p.models.length} 个模型</span></div>` : ""}
    ${["edge", "minimax"].includes(p.kind) ? `<div class="field"><label for="pv-voice">音色</label><input id="pv-voice" class="in mono" value="${esc(p.voice || "")}"><span class="hint">${p.kind === "edge" ? "例如 zh-CN-YunyangNeural、zh-CN-XiaoxiaoNeural" : "MiniMax 的 voice_id"}</span></div>` : ""}
    <div class="field"><label>能做的事</label><div class="row" style="gap:6px">${k.caps.map(c => `<label class="badge ${p.caps.includes(c) ? "info" : ""}" style="cursor:pointer"><input type="checkbox" data-pvcap="${c}" ${p.caps.includes(c) ? "checked" : ""} style="margin:0 4px 0 0">${capName(c)}</label>`).join("")}</div><span class="hint">取消勾选后，能力分配里不会再出现它。</span></div>
    <p class="small muted">${esc(p.note || "")}</p>`,
    `${builtin ? "" : `<button class="btn" data-pvdel style="margin-right:auto;color:var(--bad)">${I("trash-2")}删除</button>`}<button class="btn" data-pvtest>${I("plug-zap")}测试</button><button class="btn" data-close>取消</button><button class="btn primary" data-pvsave>保存</button>`);
  const d = $(".drawer");
  d.addEventListener("click", async e => {
    if (e.target.closest("[data-pvtest]")) return testProvider(id);
    if (e.target.closest("[data-pvdel]")) { if (!d.dataset.confirm) { d.dataset.confirm = 1; return toast("再点一次「删除」确认，Key 也会一起删掉", "info"); } if (await act(() => api("DELETE", "providers/" + encodeURIComponent(id)), "已删除")) closeAll(); return; }
    if (e.target.closest("[data-pvreload]")) return chooseModels(id);
    if (e.target.closest("[data-pvsave]")) {
      const change = { enabled: $("#pv-enabled").checked, name: $("#pv-name").value, caps: $$("[data-pvcap]", d).filter(x => x.checked).map(x => x.dataset.pvcap) };
      if ($("#pv-base")) change.base = $("#pv-base").value;
      if ($("#pv-model")) change.model = $("#pv-model").value;
      if ($("#pv-voice")) change.voice = $("#pv-voice").value;
      const key = ($("#pv-key") || {}).value || "";
      if (await act(() => api("PATCH", "providers/" + encodeURIComponent(id), { change, key }), "已保存")) closeAll();
    }
  });
}
async function testProvider(id) { toast("正在测试…", "loader"); try { const r = await api("POST", `providers/${encodeURIComponent(id)}/test`); toast(r.message, "plug-zap"); } catch (e) { fail(e); } }

/* ---------- 功能模块 ---------- */
PAGES.modules = () => {
  const groups = ["全部", ...ST.catalog.groups];
  const list = ST.catalog.modules.filter(m => UI.modGroup === "全部" || m.group === UI.modGroup);
  const card = m => { const st = ST.modules[m.id], missing = m.needs.filter(c => !routeOk(c));
    return `<div class="card mod"><div class="top2"><span class="ico ${st.enabled ? "acc" : ""}">${I(m.icon)}</span><div style="min-width:0;flex:1"><div class="row between"><b>${esc(m.name)}</b>${m.locked ? `<span class="small muted" title="一键成片必需">${I("lock")}</span>` : sw(`data-mod-sw="${m.id}"`, st.enabled, m.name)}</div><span class="small muted">${m.group}</span></div></div>
      <p class="small ink2">${esc(m.desc)}</p>
      ${m.needs.length ? `<div class="dep">${I("link-2")}需要：${m.needs.map(c => `<span class="badge ${routeOk(c) ? "info" : "bad"}">${capName(c)}${routeOk(c) ? "" : " · 未配置"}</span>`).join("")}</div>` : ""}
      <div class="foot"><span class="small muted">${st.enabled ? (missing.length && st.enabled ? `<span style="color:var(--bad)">缺服务，开着也用不了</span>` : `${m.fields.length} 项设置`) : "已关闭"}</span>${m.fields.length ? `<button class="btn sm" data-mod="${m.id}">${I("settings-2")}配置</button>` : ""}</div></div>`; };
  const enabled = ST.catalog.modules.filter(m => ST.modules[m.id].enabled).length;
  return phead("功能模块", "每个功能是一个模块，可以单独开关和配置。默认值是建议，按门店情况改。带锁的是一键成片必需的模块。") + `
  <div class="row between"><div class="seg">${groups.map(g => `<button data-mg="${g}" aria-pressed="${UI.modGroup === g}">${g}</button>`).join("")}</div><span class="small muted">已开启 ${enabled}/${ST.catalog.modules.length}</span></div>
  <div class="mods">${list.map(card).join("")}</div>`;
};
function fieldInput(f, v, prefix) {
  const id = prefix + f.key, dis = f.planned ? "disabled" : "", tag = f.planned ? ` <span class="badge">规划中</span>` : "";
  const note = (f.note ? `<span class="hint">${esc(f.note)}</span>` : "") + (f.planned ? `<span class="hint">这项先记下，功能做好后生效。</span>` : "");
  if (f.type === "bool") return `<div class="row between"><span>${esc(f.label)}${tag}</span>${sw(`id="${id}" data-f="${f.key}" data-t="bool"`, v, f.label, !!f.planned)}</div>${note}`;
  if (f.type === "select") return `<div class="field"><label for="${id}">${esc(f.label)}${tag}</label><select id="${id}" class="sel" data-f="${f.key}" data-t="select" ${dis}>${f.options.map(([k, t]) => `<option value="${esc(k)}" ${k === v ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>${note}</div>`;
  if (f.type === "textarea") return `<div class="field"><label for="${id}">${esc(f.label)}${tag}</label><textarea id="${id}" class="ta" rows="4" data-f="${f.key}" data-t="text" ${dis}>${esc(v)}</textarea>${note}</div>`;
  const num = f.type === "int" || f.type === "number";
  return `<div class="field"><label for="${id}">${esc(f.label)}${tag}${num ? ` <span class="muted small">${f.min}–${f.max}${f.unit ? " " + f.unit : ""}</span>` : ""}</label><input id="${id}" class="in ${f.type === "path" || f.type === "link" ? "mono" : ""}" ${num ? `type="number" step="${f.type === "int" ? 1 : 0.1}" min="${f.min}" max="${f.max}"` : ""} data-f="${f.key}" data-t="${f.type}" value="${esc(v)}" placeholder="${esc(f.placeholder || (f.type === "path" ? "留空用默认位置" : ""))}" ${dis}>${note}</div>`;
}
function readFields(root) {
  const out = {};
  $$("[data-f]", root).forEach(el => { if (el.disabled) return; const t = el.dataset.t; out[el.dataset.f] = t === "bool" ? el.checked : t === "int" ? parseInt(el.value, 10) : t === "number" ? parseFloat(el.value) : el.value; });
  return out;
}
function moduleDrawer(id) {
  const m = ST.catalog.modules.find(x => x.id === id), st = ST.modules[id];
  openDrawer(m.name, `${m.group} · ${m.desc}`, m.icon, `
    <div class="row between"><b>启用这个模块</b>${m.locked ? `<span class="small muted">${I("lock")} 必需</span>` : sw('id="md-enabled"', st.enabled, "启用")}</div>
    ${m.needs.length ? `<div class="field"><label>用到的能力</label><div class="row">${m.needs.map(c => { const r = ST.routes[c] || []; const p = byId(r[0]); return `<span class="badge ${routeOk(c) ? "info" : "bad"}">${capName(c)} · ${p ? esc(p.name) : "未设置"}</span>`; }).join("")}<button class="btn ghost sm" data-gomodels>去改 ${I("arrow-right")}</button></div></div>` : ""}
    ${m.fields.map(f => fieldInput(f, st.values[f.key], "md-")).join("")}`,
    `<button class="btn" data-mdreset style="margin-right:auto">恢复默认</button><button class="btn" data-close>取消</button><button class="btn primary" data-mdsave>保存</button>`);
  const d = $(".drawer");
  d.addEventListener("click", async e => {
    if (e.target.closest("[data-gomodels]")) { closeAll(); return go("models"); }
    if (e.target.closest("[data-mdreset]")) { m.fields.forEach(f => { const el = $("#md-" + f.key); if (!el || el.disabled) return; if (f.type === "bool") el.checked = f.default; else el.value = f.default; }); return toast("已填回默认值，点保存生效", "info"); }
    if (e.target.closest("[data-mdsave]")) { const body = { values: readFields(d) }; if ($("#md-enabled")) body.enabled = $("#md-enabled").checked;
      if (await act(() => api("PUT", "modules/" + id, body), "已保存")) closeAll(); }
  });
}

/* ---------- 发布平台 ---------- */
PAGES.platforms = () => {
  const list = UI.platDraft || (UI.platDraft = JSON.parse(JSON.stringify(ST.platforms)));
  UI.platform = Math.min(UI.platform, list.length - 1); const p = list[UI.platform], sc = 180 / 1080;
  const dirty = JSON.stringify(list) !== JSON.stringify(ST.platforms);
  return phead("发布平台", "每个平台的封面比例、标题字数、话题数和字幕安全区都能改。默认值来自公开资料和现在的文案规则，平台改版后在这里更新。",
    `<button class="btn" data-act="addplat">${I("plus")}添加平台</button><button class="btn primary" data-act="saveplat" ${dirty ? "" : "disabled"}>保存</button>`) + `
  <div class="split"><div class="card tw"><table class="t"><thead><tr><th>平台</th><th>启用</th><th>封面</th><th>标题上限</th><th>话题</th><th>正文</th></tr></thead><tbody>
    ${list.map((x, i) => `<tr class="click" data-pi="${i}" ${i === UI.platform ? 'style="background:var(--sunken)"' : ""}><td><b>${esc(x.name)}</b></td><td>${sw(`data-pen="${i}"`, x.enabled, x.name)}</td><td>${x.cover}</td><td class="num">${x.title_max} 字</td><td class="num">${x.tags_max} 个</td><td>${x.body ? "有" : "—"}</td></tr>`).join("")}</tbody></table></div>
  <div class="card"><div class="hd"><h2>${esc(p.name)}</h2>${list.length > 1 ? `<button class="btn ghost sm" data-act="delplat" style="color:var(--bad)">${I("trash-2")}删除</button>` : ""}</div><div class="bd stack">
    <div class="row" style="align-items:flex-start;gap:16px;flex-wrap:nowrap">
      <div class="safe" aria-label="安全区示意"><div class="zone" id="zone" style="top:${p.top * sc}px;left:${p.side * sc}px;right:${p.side * sc}px;bottom:${p.bottom * sc}px"></div>
        <div class="ui" style="right:6px;top:${1920 * sc * .42}px;width:16px;height:${1920 * sc * .3}px"></div><div class="ui" style="left:8px;right:40px;bottom:10px;height:30px"></div><div class="cap" id="capdemo" style="bottom:${p.bottom * sc + 4}px">字幕在这里</div></div>
      <div class="stack" style="flex:1;min-width:0">
        ${[["top", "上边距"], ["side", "左右边距"], ["bottom", "字幕离底"]].map(([k, t]) => `<div class="field"><label for="pf-${k}">${t} <span class="muted small">像素</span></label><input id="pf-${k}" class="in" type="number" data-pf="${k}" value="${p[k]}"></div>`).join("")}</div></div>
    <div class="form">
      <div class="field"><label for="pf-name">名称</label><input id="pf-name" class="in" data-pf="name" value="${esc(p.name)}"></div>
      <div class="field"><label for="pf-cover">封面比例</label><select id="pf-cover" class="sel" data-pf="cover">${["9:16", "3:4"].map(c => `<option ${c === p.cover ? "selected" : ""}>${c}</option>`).join("")}</select></div>
      <div class="field"><label for="pf-title">标题最多字数</label><input id="pf-title" class="in" type="number" data-pf="title_max" value="${p.title_max}"></div>
      <div class="field"><label for="pf-tags">话题最多</label><input id="pf-tags" class="in" type="number" data-pf="tags_max" value="${p.tags_max}"></div>
      <div class="field full"><label for="pf-tone">文案要求</label><textarea id="pf-tone" class="ta" rows="2" data-pf="tone">${esc(p.tone)}</textarea></div>
      <div class="row between full"><span>需要正文或简介</span>${sw('data-pf="body"', p.body, "正文")}</div></div>
    <p class="small muted">按 1080×1920 画布计算，绿框内不会被平台按钮、头像和标题挡住。字幕按启用平台里最严格的安全区放。</p></div></div></div>`;
};
AFTER.platforms = () => {
  $$("[data-pf]").forEach(el => el.oninput = el.onchange = () => { const p = UI.platDraft[UI.platform], k = el.dataset.pf;
    p[k] = el.type === "checkbox" ? el.checked : el.type === "number" ? parseInt(el.value || "0", 10) : el.value;
    if (["top", "side", "bottom"].includes(k)) { const sc = 180 / 1080, z = $("#zone"); z.style.top = p.top * sc + "px"; z.style.left = z.style.right = p.side * sc + "px"; z.style.bottom = p.bottom * sc + "px"; $("#capdemo").style.bottom = p.bottom * sc + 4 + "px"; }
    $('[data-act="saveplat"]').disabled = false; });
  $$("[data-pen]").forEach(el => el.onchange = () => { UI.platDraft[+el.dataset.pen].enabled = el.checked; $('[data-act="saveplat"]').disabled = false; });
};

/* ---------- 品牌与门店 ---------- */
PAGES.brand = () => {
  const list = UI.shopDraft || (UI.shopDraft = JSON.parse(JSON.stringify(ST.shops)));
  if (!list.length) return phead("品牌与门店", "写文案时会带上这些信息：门店名称、卖点、口吻、到店方式。没有这些，文案只能描述画面。", `<button class="btn primary" data-act="addshop">${I("plus")}添加门店</button>`) +
    `<div class="card"><div class="bd stack" style="align-items:flex-start"><span class="ico acc">${I("store")}</span><h2>还没有门店资料</h2><p class="muted">先添加一家门店，填名称、行业和几条卖点就够用。</p><button class="btn primary" data-act="addshop">${I("plus")}添加门店</button></div></div>`;
  UI.shop = Math.min(UI.shop, list.length - 1); const s = list[UI.shop];
  return phead("品牌与门店", "写文案时会带上这些信息：门店名称、卖点、口吻、到店方式。卖点只写能在画面里看到或能证明的。", `<button class="btn" data-act="addshop">${I("plus")}添加门店</button><button class="btn primary" data-act="saveshops">保存</button>`) + `
  <div class="split"><div class="card"><div class="hd"><div class="t"><span class="ico acc">${I("store")}</span><h2>${esc(s.name || "新门店")}</h2></div>${s.default ? badge("ok", "默认门店") : `<button class="btn sm" data-act="defshop">设为默认</button>`}</div><div class="bd"><div class="form">
    <div class="field"><label for="sh-name">门店名称</label><input id="sh-name" class="in" data-sh="name" value="${esc(s.name)}"></div>
    <div class="field"><label for="sh-ind">行业</label><select id="sh-ind" class="sel" data-sh="industry">${ST.catalog.industries.map(x => `<option ${x === s.industry ? "selected" : ""}>${esc(x)}</option>`).join("")}</select></div>
    <div class="field"><label for="sh-addr">城市和地址</label><input id="sh-addr" class="in" data-sh="address" value="${esc(s.address)}"></div>
    <div class="field"><label for="sh-visit">到店方式</label><input id="sh-visit" class="in" data-sh="visit" value="${esc(s.visit)}" placeholder="例如：到店报“清爽”免排队"></div>
    <div class="field full"><label for="sh-points">卖点（每行一条）</label><textarea id="sh-points" class="ta" rows="4" data-sh="points">${esc((s.points || []).join("\n"))}</textarea></div>
    <div class="field"><label for="sh-voice">口吻</label><select id="sh-voice" class="sel" data-sh="voice">${ST.catalog.voices.map(([k, t]) => `<option value="${k}" ${k === s.voice ? "selected" : ""}>${esc(t)}</option>`).join("")}</select></div>
    <div class="field"><label for="sh-avoid">不要出现的词</label><input id="sh-avoid" class="in" data-sh="avoid" value="${esc(s.avoid)}" placeholder="用顿号隔开"></div>
  </div></div><div class="ft"><button class="btn" data-act="delshop" style="margin-right:auto;color:var(--bad)">${I("trash-2")}删除这家</button></div></div>
  <div class="card"><div class="hd"><h2>门店</h2></div>${list.map((x, i) => `<div class="qitem" data-si="${i}" style="cursor:pointer;${i === UI.shop ? "background:var(--sunken)" : ""}"><span class="ico">${I("store")}</span><div><b>${esc(x.name || "新门店")}</b><p class="small muted">${esc(x.industry || "")}</p></div>${x.default ? badge("ok", "默认") : "<span></span>"}</div>`).join("")}</div></div>
  <p class="small muted">网页里生成视频时，默认门店的资料会带进各平台文案（「功能模块 → 多平台文案」里可以关）。</p>`;
};
AFTER.brand = () => $$("[data-sh]").forEach(el => el.oninput = el.onchange = () => { const s = UI.shopDraft[UI.shop]; s[el.dataset.sh] = el.dataset.sh === "points" ? el.value.split("\n") : el.value; });

/* ---------- 违规词库 ---------- */
PAGES.words = () => {
  const W = UI.wordsDraft || (UI.wordsDraft = JSON.parse(JSON.stringify(ST.wording)));
  const builtin = ST.catalog.builtin_rules.map(r => `<tr><td>${sw(`data-wb="${r.id}"`, !W.disabled.includes(r.id), r.reason)}</td><td><b>${esc(r.reason)}</b></td><td class="mono small muted" style="max-width:460px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(r.pattern)}">${esc(r.pattern)}</td><td>${badge("", "内置")}</td></tr>`).join("");
  const custom = W.custom.map((r, i) => `<tr><td>${sw(`data-wc="${i}"`, r.enabled !== false, r.reason)}</td><td><b>${esc(r.reason)}</b></td><td class="small">${esc(r.source || r.pattern)}${r.regex ? ' <span class="badge">正则</span>' : ""}</td><td><button class="btn ghost sm" data-wdel="${i}" aria-label="删除">${I("trash-2")}</button></td></tr>`).join("");
  return phead("违规词库", "旁白、封面和各平台文案会对照这里的规则提醒。可以关掉不适用的内置规则，也可以加行业自己的词。只是提醒，不代替法律审核。", `<button class="btn primary" data-act="savewords">保存</button>`) + `
  <div class="split"><div class="stack">
    <div class="card tw"><div class="hd"><h2>自定义规则</h2></div><table class="t"><thead><tr><th>启用</th><th>说明</th><th>词</th><th></th></tr></thead><tbody>${custom || `<tr><td colspan="4" class="muted">还没有自定义规则。</td></tr>`}</tbody></table>
      <div class="bd"><div class="form"><div class="field"><label for="w-words">词（用顿号隔开）</label><input id="w-words" class="in" placeholder="例如：秒杀、包过"></div><div class="field"><label for="w-reason">说明</label><input id="w-reason" class="in" placeholder="例如：教培行业禁用"></div>
        <label class="row small full"><input type="checkbox" id="w-regex">按正则表达式匹配（高级）</label></div><div class="row" style="margin-top:10px"><button class="btn" data-act="addword">${I("plus")}添加</button></div></div></div>
    <div class="card tw"><div class="hd"><h2>内置规则</h2><span class="small muted">广告法常见用语</span></div><table class="t"><thead><tr><th>启用</th><th>说明</th><th>匹配</th><th></th></tr></thead><tbody>${builtin}</tbody></table></div></div>
  <div class="card"><div class="hd"><h2>试一段文字</h2></div><div class="bd stack"><textarea id="w-test" class="ta" rows="5" placeholder="粘贴一段旁白或文案">我们店是全市最好的理发店，100%满意，限时秒杀！</textarea><button class="btn" data-act="testwords">${I("flask-conical")}检查（按已保存的规则）</button><div id="w-hits" class="small"></div></div></div></div>`;
};
AFTER.words = () => {
  $$("[data-wb]").forEach(el => el.onchange = () => { const W = UI.wordsDraft, id = el.dataset.wb; W.disabled = el.checked ? W.disabled.filter(x => x !== id) : [...W.disabled, id]; });
  $$("[data-wc]").forEach(el => el.onchange = () => { UI.wordsDraft.custom[+el.dataset.wc].enabled = el.checked; });
};

/* ---------- 系统 ---------- */
PAGES.system = () => { const s = ST.system;
  return phead("系统", "存储、启动和设置备份。") + `
  <div class="grid g2"><div class="card"><div class="hd"><h2>运行</h2></div><div class="bd stack">
    <div class="field"><label>数据目录</label><p class="mono small">${esc(ST.env.data_home)}</p></div>
    <div class="field"><label for="sy-port">端口 <span class="muted small">下次启动生效</span></label><input id="sy-port" class="in" type="number" value="${s.port}"></div>
    <div class="row between"><span>启动时自动打开窗口</span>${sw('id="sy-open"', s.open_window, "自动打开窗口")}</div>
    <div class="field"><label for="sy-conc">同时生成</label><select id="sy-conc" class="sel">${[1, 2, 3, 4].map(n => `<option value="${n}" ${n === s.concurrency ? "selected" : ""}>${n} 条</option>`).join("")}</select><span class="hint">几条视频可以一起生成，每条用自己的设置和服务。合成视频很吃内存和处理器：8GB 内存建议 1 到 2 条，16GB 以上可以 3 到 4 条。用同一个命令行模型（Codex、Claude Code）时，多条一起会更容易碰到它的次数限制。</span></div>
  </div><div class="ft"><button class="btn primary" data-act="savesys">保存</button></div></div>
  <div class="card"><div class="hd"><h2>设置备份</h2></div><div class="bd stack">
    <p class="small ink2">导出的文件包含服务、能力分配、模块、平台、门店和违规词，<b>不包含 API Key</b>。可以拿到另一台电脑导入。</p>
    <div class="row"><button class="btn" data-act="export">${I("download")}导出设置</button><label class="btn">${I("upload")}导入设置<input type="file" id="sy-import" accept="application/json" hidden></label></div></div></div></div>`; };
AFTER.system = () => { const f = $("#sy-import"); if (f) f.onchange = async () => { let data; try { data = JSON.parse(await f.files[0].text()); } catch (e) { return toast("这个文件不是设置文件", "alert-triangle", true); } act(() => api("POST", "import", { data }), "已导入，API Key 需要重新填"); }; };

/* ---------- 运行环境 ---------- */
PAGES.environment = () => {
  const rows = (ST.components || []).map(c => {
    const st = c.state === "ok" ? badge("ok", "已就绪") : c.state === "unsupported" ? badge("", "这台电脑不需要") : badge(c.required ? "bad" : "warn", c.required ? "缺少（必需）" : "缺少");
    const running = ST.installing && ST.installing[c.id];
    const acts = [
      c.state === "missing" && c.installable ? `<button class="btn ${c.required ? "primary" : ""} sm" data-install="${c.id}" ${running ? "disabled" : ""}>${I(running ? "loader" : "download")}${running ? "安装中" : "一键安装"}</button>` : "",
      c.state === "missing" && !c.installable && c.url ? `<a class="btn sm" href="${esc(c.url)}" target="_blank" rel="noopener">${I("external-link")}去下载</a>` : "",
      c.state === "ok" && c.login ? `<button class="btn sm" data-login="${c.id}">${I("log-in")}登录</button>` : "",
    ].join("");
    return `<tr><td><b>${esc(c.name)}</b><p class="small muted">${esc(c.for)}</p></td><td>${st}</td><td class="mono small muted" style="max-width:320px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(c.detail)}">${esc(c.detail)}</td><td><div class="actions" style="justify-content:flex-end">${acts}</div></td></tr>`; }).join("");
  const missing = (ST.components || []).filter(c => c.state === "missing" && c.installable);
  return phead("运行环境", "做视频要用到的组件和工具。缺的可以一键安装：Python 组件装在工作台自己的文件夹里，命令行工具用 npm 安装（没有 Node.js 时先用 winget 装）。登录在弹出的窗口里由你自己完成。",
    `<button class="btn" data-recheck>${I("refresh-cw")}重新检查</button>${missing.length ? `<button class="btn primary" data-act="installall">${I("download")}一键安装全部缺少的（${missing.length}）</button>` : ""}`) + `
  <div class="card tw"><table class="t"><thead><tr><th>组件</th><th>状态</th><th>位置或版本</th><th></th></tr></thead><tbody>${rows}</tbody></table></div>
  <p class="small muted">剪映需要自己下载安装。命令行工具装好后第一次要登录：点「登录」会打开一个窗口，按提示操作。</p>`;
};
AFTER.environment = () => { if (ST.installing && Object.keys(ST.installing).length) setTimeout(() => { if (UI.route === "environment" && !$(".drawer")) refreshState(); }, 2000); };
async function refreshState() { try { ST = await api("GET", "state"); render(); } catch (e) { fail(e); } }
async function installComponent(id) {
  try { const r = await api("POST", `environment/${id}/install`); await refreshState(); watchJob(r.job); } catch (e) { fail(e); }
}
/* Follow a background job in a drawer: progress sentence plus the command output. */
function watchJob(jobId) {
  openDrawer("安装", "在后台运行，可以关掉这个窗口，装好后状态会自动更新。", "download",
    `<div class="stack"><p id="job-note" class="row">${I("loader")}<span>准备中…</span></p><div class="bar"><i id="job-bar" style="width:5%"></i></div>
     <pre id="job-log" class="prompt" style="max-height:360px;font-size:12px"></pre></div>`, `<button class="btn" data-close>关闭</button>`);
  let since = 0;
  const tick = async () => {
    let j; try { j = await api("GET", `jobs/${jobId}?since=${since}`); } catch (e) { return fail(e); }
    since = j.next;
    const log = $("#job-log"); if (log) { log.textContent += j.lines.join("\n") + (j.lines.length ? "\n" : ""); log.scrollTop = log.scrollHeight; }
    const note = $("#job-note"); if (note) note.innerHTML = `${I(j.status === "done" ? "check" : j.status === "failed" ? "x" : "loader")}<span>${esc(j.status === "failed" ? j.error : j.note)}</span>`;
    const bar = $("#job-bar"); if (bar) bar.style.width = (j.status === "done" ? 100 : j.percent || 10) + "%";
    icons();
    if (j.status === "running") return setTimeout(tick, 800);
    await refreshState();
    toast(j.status === "done" ? j.title + "完成" : j.error, j.status === "done" ? "check" : "alert-triangle", j.status !== "done");
  };
  tick();
}

/* ---------- drawers & modals ---------- */
function openDrawer(title, sub, ic, body, foot) {
  closeAll();
  const s = document.createElement("div"); s.className = "scrim"; const d = document.createElement("aside"); d.className = "drawer"; d.setAttribute("role", "dialog"); d.setAttribute("aria-modal", "true"); d.setAttribute("aria-label", title);
  d.innerHTML = `<div class="hd"><span class="ico acc">${I(ic)}</span><div style="flex:1;min-width:0"><h2>${esc(title)}</h2><p class="small muted">${esc(sub)}</p></div><button class="btn ghost sm" data-close aria-label="关闭">${I("x")}</button></div><div class="bd">${body}</div><div class="ft">${foot}</div>`;
  document.body.append(s, d); icons(); s.onclick = closeAll; d.addEventListener("click", e => { if (e.target.closest("[data-close]")) closeAll(); });
  const first = $("input, select, textarea", d); if (first) first.focus();
}
function openModal(id, title, sub = "粘贴 API Key 就行，也可以粘贴整段接口说明或 curl 命令。会自动识别是哪家、读取这个 Key 能用的模型。") {
  closeAll();
  const s = document.createElement("div"); s.className = "scrim"; const m = document.createElement("div"); m.className = "modal"; m.id = id;
  m.innerHTML = `<div role="dialog" aria-modal="true" aria-label="${esc(title)}"><div class="hd"><div><h2>${esc(title)}</h2><p class="small muted">${esc(sub)}</p></div><button class="btn ghost sm" data-close aria-label="关闭">${I("x")}</button></div><div class="bd stack"></div><div class="ft" style="padding:12px 20px;border-top:1px solid var(--line);display:flex;justify-content:flex-end;gap:8px"></div></div>`;
  document.body.append(s, m); s.onclick = closeAll;
  m.addEventListener("click", async e => {
    const b = e.target.closest("button, input[type=checkbox]"); if (!b) return;
    if (b.closest("[data-close]")) return closeAll();
    if (b.dataset.appaste !== undefined) { try { AP.text = await navigator.clipboard.readText(); drawAP(); detectPaste(); } catch (er) { $("#aptext").focus(); toast("没能读剪贴板，请按 Ctrl+V 粘贴", "info"); } return; }
    if (b.dataset.preset) { AP.preset = b.dataset.preset; AP.by = ""; AP.name = ""; AP.refused = ""; AP.base = presetById(AP.preset).base || AP.base; AP.models = null; drawAP(); if (AP.key || AP.keyFound) loadModels(); return; }
    if (b.dataset.apmodels !== undefined) return loadModels();
    if (b.dataset.apsave !== undefined) return saveProvider();
  });
}
function closeAll() { $$(".scrim, .drawer, .modal").forEach(x => x.remove()); }
document.addEventListener("keydown", e => {
  if (e.key === "Escape") closeAll();
  if (e.key === "/" && !/input|textarea|select/i.test(document.activeElement.tagName)) { e.preventDefault(); $("#q").focus(); }
});

/* ---------- search ---------- */
function searchIndex() {
  const idx = [];
  NAV.forEach(([, items]) => items.forEach(([id, , label]) => idx.push([label, id])));
  ST.providers.forEach(p => idx.push([p.name, "models"]));
  ST.catalog.presets.forEach(p => idx.push([p.name, "models"]));
  ST.catalog.modules.forEach(m => { idx.push([m.name, "modules", m.id]); m.fields.forEach(f => idx.push([f.label, "modules", m.id])); });
  ST.platforms.forEach(p => idx.push([p.name, "platforms"]));
  idx.push(["Key", "models"], ["密钥", "models"], ["安全区", "platforms"], ["卖点", "brand"], ["广告法", "words"], ["备份", "system"], ["端口", "system"]);
  return idx;
}
$("#q").addEventListener("keydown", e => {
  if (e.key !== "Enter") return;
  const q = e.target.value.trim().toLowerCase(); if (!q) return;
  const hit = searchIndex().find(([label]) => label.toLowerCase().includes(q));
  if (!hit) return toast("没有找到相关设置", "info");
  e.target.value = ""; go(hit[1]); if (hit[2]) setTimeout(() => moduleDrawer(hit[2]), 50);
});

/* ---------- the local service ---------- */
/* The page checks in every minute: that keeps a console started from the shortcut running while the window is open,
   and shows a notice when the console has stopped (it stops by itself a while after its window is closed). */
let GONE = false;
function serviceGone(text) {
  GONE = true;
  let b = $("#gone");
  if (!b) { b = document.createElement("div"); b.id = "gone"; b.className = "gone"; b.setAttribute("role", "alert"); document.body.append(b); }
  b.innerHTML = `${I("power")}<span>${esc(text)}</span>`; icons();
}
async function ping() {
  try { await api("GET", "ping"); if (GONE) location.reload(); }
  catch (e) {
    if (e.status === 403) return location.reload();     // restarted: the page needs the new token
    if (!e.status) serviceGone("工作台已经停止。从开始菜单打开「视频工作台」就能接着用，做好的视频和设置都还在。");
  }
}
setInterval(ping, 60000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) ping(); });
window.addEventListener("focus", ping);     // brought to the front by a second start: catch up with a restarted service
async function quit() {
  if (!confirm("退出后这个窗口里的页面就不能用了，要用时再从开始菜单打开「视频工作台」。确定退出？")) return;
  try { await api("POST", "shutdown", {}); serviceGone("工作台已退出，可以关掉这个窗口了。"); } catch (e) { fail(e); }
}

/* ---------- page actions ---------- */
document.addEventListener("click", async e => {
  const t = e.target.closest("button, [data-go], [data-pi], [data-si]"); if (!t || t.closest(".drawer, .modal")) return;
  if (t.dataset.go) return go(t.dataset.go);
  if (t.dataset.quit !== undefined) return quit();
  if (t.dataset.test) return testProvider(t.dataset.test);
  if (t.dataset.install) return installComponent(t.dataset.install);
  if (t.dataset.login) { try { const r = await api("POST", `environment/${t.dataset.login}/login`); toast(r.message, "log-in"); } catch (er) { fail(er); } return; }
  if (t.dataset.recheck !== undefined) { await refreshState(); return toast("已重新检查"); }
  if (t.dataset.prov) return providerDrawer(t.dataset.prov);
  if (t.dataset.mod) return moduleDrawer(t.dataset.mod);
  if (t.dataset.mg) { UI.modGroup = t.dataset.mg; return render(); }
  if (t.dataset.pi && !e.target.closest(".switch")) { UI.platform = +t.dataset.pi; return render(); }
  if (t.dataset.si) { UI.shop = +t.dataset.si; return render(); }
  if (t.dataset.wdel) { UI.wordsDraft.custom.splice(+t.dataset.wdel, 1); return render(); }
  const a = t.dataset.act; if (!a) return;
  try {
    if (a === "addprov") return addProvider();
    if (a === "installall") { for (const c of ST.components.filter(x => x.state === "missing" && x.installable)) { await api("POST", `environment/${c.id}/install`); } await refreshState(); return toast("已开始安装，可以在列表里看进度", "download"); }
    if (a === "addplat") { UI.platDraft.push({ name: "新平台", enabled: true, cover: "9:16", title_max: 30, tags_max: 5, body: false, tone: "", top: 320, side: 120, bottom: 420 }); UI.platform = UI.platDraft.length - 1; return render(); }
    if (a === "delplat") { UI.platDraft.splice(UI.platform, 1); UI.platform = 0; return render(); }
    if (a === "saveplat") { if (await act(() => api("PUT", "platforms", { platforms: UI.platDraft }), "已保存")) { UI.platDraft = null; render(); } return; }
    if (a === "addshop") { UI.shopDraft = UI.shopDraft || []; UI.shopDraft.push({ name: "", industry: ST.catalog.industries[0], address: "", visit: "", points: [], voice: "owner", avoid: "", default: !UI.shopDraft.length }); UI.shop = UI.shopDraft.length - 1; return render(); }
    if (a === "delshop") { UI.shopDraft.splice(UI.shop, 1); UI.shop = 0; return render(); }
    if (a === "defshop") { UI.shopDraft.forEach((s, i) => s.default = i === UI.shop); return render(); }
    if (a === "saveshops") { const shops = UI.shopDraft.map(s => ({ ...s, points: (s.points || []).join("\n") })); if (await act(() => api("PUT", "shops", { shops }), "已保存")) { UI.shopDraft = null; render(); } return; }
    if (a === "addword") { const words = $("#w-words").value.trim(); if (!words) return toast("先填要提醒的词", "info"); if (UI.wordsDraft.custom.some(r => r.source === words)) return toast("这些词已经在规则里了", "info"); UI.wordsDraft.custom.push({ source: words, reason: $("#w-reason").value.trim() || "自定义", regex: $("#w-regex").checked, enabled: true }); return render(); }
    if (a === "savewords") { if (await act(() => api("PUT", "wording", UI.wordsDraft), "已保存")) { UI.wordsDraft = null; render(); } return; }
    if (a === "testwords") { const r = await api("POST", "wording/test", { text: $("#w-test").value }); $("#w-hits").innerHTML = r.hits.length ? r.hits.map(h => `<p style="color:var(--bad)">“${esc(h.phrase)}” · ${esc(h.reason)}</p>`).join("") : `<p style="color:var(--ok)">没有发现疑似违规说法。</p>`; return; }
    if (a === "savesys") return act(() => api("PUT", "system", { values: { port: parseInt($("#sy-port").value, 10), open_window: $("#sy-open").checked, concurrency: parseInt($("#sy-conc").value, 10) } }), "已保存");
    if (a === "export") { const data = await api("GET", "export"); const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 1)], { type: "application/json" }));
      const link = document.createElement("a"); link.href = url; link.download = `视频工作台设置-${new Date().toISOString().slice(0, 10)}.json`; document.body.append(link); link.click(); link.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000); return toast("已导出，不含 API Key"); }
  } catch (er) { toast(er.message, "alert-triangle", true); }
});
document.addEventListener("change", e => {
  const el = e.target; if (!el.dataset.modSw) return;
  act(() => api("PUT", "modules/" + el.dataset.modSw, { enabled: el.checked }), `已${el.checked ? "开启" : "关闭"}`);
});
window.addEventListener("hashchange", () => { const r = location.hash.slice(1); if (r && r !== UI.route) { UI.route = r; render(); } });

api("GET", "state").then(s => { ST = s; render(); }).catch(e => { $("#view").innerHTML = `<div class="card"><div class="bd"><h2>读不到设置</h2><p class="muted">${esc(e.message)}</p></div></div>`; });
