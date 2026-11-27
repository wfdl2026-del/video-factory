/* 对标拆解 and 模板库. Shares helpers and state with app.js and studio.js (loaded first). */
"use strict";

delete PLANNED.benchmark; delete PLANNED.templates;
const BV = { list: null, templates: null, id: "", data: null, tab: "structure", job: null, uploads: [], topic: "" };
const ROLEC = { 钩子: "--c-hook", 痛点: "--c-pain", 过程: "--c-proc", 结果: "--c-res", 对比: "--c-res", 引导: "--c-cta", 细节: "--muted" };
const ROLES = Object.keys(ROLEC), FRAMES = ["特写", "近景", "中景", "全景"];
const sec = s => `${(+s).toFixed(1)}s`;

async function loadBenchList() {
  try { const r = await api("GET", "benchmarks"); BV.list = r.benchmarks; BV.templates = r.templates;
    if (!BV.id && BV.list.length) BV.id = BV.list[0].id;
    if (BV.id) await loadBench(BV.id, true);
  } catch (e) { fail(e); BV.list = BV.list || []; }
  if (["benchmark", "templates"].includes(UI.route)) render();
}
async function loadBench(id, quiet) {
  BV.id = id;
  try { BV.data = await api("GET", "benchmarks/" + id); } catch (e) { BV.data = null; fail(e); }
  if (BV.data && BV.data.job && !BV.job) watchBench(BV.data.job, id);
  if (!quiet && UI.route === "benchmark") render();
}
function watchBench(jobId, id) {
  BV.job = { id: jobId, note: "准备中…", percent: 5, status: "running" };
  let since = 0;
  const tick = async () => {
    let j; try { j = await api("GET", `jobs/${jobId}?since=${since}`); } catch (e) { BV.job = null; return fail(e); }
    since = j.next; BV.job = j;
    if (UI.route === "benchmark") { const bar = $("#bench-job"); if (bar) bar.innerHTML = benchJobBar(); }
    if (j.status === "running") return setTimeout(tick, 1200);
    BV.job = null;
    if (j.status === "done") toast("对标拆解完成"); else toast(j.error || "对标拆解没有完成", "alert-triangle", true);
    BV.list = null; BV.id = (j.result && j.result.id) || id || BV.id; loadBenchList();
  };
  tick();
}
const benchJobBar = () => BV.job ? `<div class="meter"><span class="small" style="min-width:0;flex:1">${esc(BV.job.note || "")}</span><div class="bar" style="max-width:220px"><i style="width:${BV.job.percent || 5}%"></i></div><span class="small mono">${BV.job.percent || 5}%</span></div>` : "";

function readers() {
  const v = routeOk("video"), a = routeOk("asr");
  return `<p class="small muted">${v ? `用「${esc(routeName("video"))}」连声音一起看整条视频。` : `没有配「看整段视频」，会逐个镜头看画面（${esc(routeName("see"))}）。`}${v ? "" : a ? `旁白用「${esc(routeName("asr"))}」转文字。` : "旁白以画面字幕为准；配了「语音转文字」会更准。"}</p>`;
}

/* ---------- 对标拆解 ---------- */
PAGES.benchmark = () => {
  if (!BV.list) { loadBenchList(); return phead("对标拆解", "") + `<p class="muted">正在读取…</p>`; }
  const on = ST.modules.benchmark.enabled;
  const head = phead("对标拆解", "上传一条拍得好的同行视频，拆出它的结构、文案、镜头和节奏，存成模板或直接生成你的拍摄清单。只借结构和手法，不搬原话和画面。",
    `<button class="btn" data-bv-pick ${on ? "" : "disabled"}>${I("folder-open")}从电脑里选</button><label class="btn primary" for="bv-file" ${on ? "" : 'aria-disabled="true"'}>${I("upload")}上传对标视频<input id="bv-file" type="file" accept="video/*" hidden ${on ? "" : "disabled"}></label>`);
  const link = on && ST.modules.benchmark.values.link_parse ? `<div class="card"><div class="bd row" style="gap:8px;flex-wrap:wrap"><input id="bv-link" class="in" style="flex:1;min-width:220px" placeholder="粘贴抖音、快手等平台的分享链接（整段分享文字也行）" aria-label="对标视频链接"><button class="btn" data-bv-link ${BV.job ? "disabled" : ""}>${I("link")}下载并拆解</button></div></div>` : "";
  const off = on ? link : `<div class="card" style="border-color:var(--warn)"><div class="bd row between"><span>${I("power")} 「对标拆解」模块已关闭。</span><button class="btn sm" data-go="modules">去功能模块打开</button></div></div>`;
  const up = BV.uploads.length ? `<div class="card"><div class="bd stack">${BV.uploads.map(u => `<div class="meter"><span class="small" style="width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(u.name)}</span><div class="bar"><i style="width:${u.pct}%"></i></div><span class="small mono">${u.error ? "失败" : u.pct + "%"}</span></div>`).join("")}</div></div>` : "";
  const list = BV.list.map(b => { const st = b.status === "done" ? badge("ok", `${b.sections} 段`) : b.status === "failed" ? badge("bad", "失败") : badge("info", "拆解中");
    return `<button class="qitem" data-bv-open="${b.id}" style="cursor:pointer;width:100%;text-align:left;border:0;background:${b.id === BV.id ? "var(--accent-soft)" : "transparent"}"><span class="ico">${b.cover ? `<img src="${esc(b.cover)}" alt="" style="width:100%;height:100%;object-fit:cover;border-radius:6px">` : I("film")}</span><div style="min-width:0"><b style="display:block;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(b.name)}</b><p class="small muted">${b.seconds ? b.seconds + "s · " : ""}${new Date(b.created * 1000).toLocaleDateString()}</p></div>${st}</button>`; }).join("");
  const side = `<div class="stack"><div class="card"><div class="hd"><h2>拆过的对标</h2>${badge("", BV.list.length + " 条")}</div>${list || `<div class="bd"><p class="small muted">还没有。</p></div>`}</div>
    <div class="card"><div class="bd stack">${readers()}<p class="small muted">原片保留 ${ST.modules.benchmark.values.keep_days} 天后自动删除，拆解结果留着。在「功能模块 → 对标拆解」里改。</p></div></div></div>`;
  const empty = `<label class="drop" id="bv-drop" for="bv-file2"><span class="ico acc">${I("scan-search")}</span><b>把对标视频拖到这里</b><span class="small muted">mp4、mov 都可以，一次一条。拆解大约 1 到 3 分钟。</span><input id="bv-file2" type="file" accept="video/*" hidden></label>`;
  return head + off + `<div class="split"><div class="stack">${up}${BV.data ? benchDetail(BV.data) : empty}</div>${side}</div>`;
};

function benchDetail(b) {
  const a = b.analysis;
  const status = b.running || BV.job ? `<div id="bench-job">${benchJobBar()}</div>` : b.status === "failed"
    ? `<p class="small" style="color:var(--bad)">${esc(b.error)}</p><button class="btn sm" data-bv-retry>${I("refresh-cw")}重新拆解</button>` : "";
  const top = `<div class="card"><div class="hd"><div class="t"><span class="ico acc">${I("scan-search")}</span><div><h2>${esc(b.name)}</h2><p class="small muted">${a ? `${esc(a.read_by)}看的 · 旁白来自${esc(a.narration_source)}` : "还没拆完"}${b.expired ? " · 原片已过保留期删除" : ""}</p></div></div>
    <div class="actions">${a ? `<button class="btn sm" data-bv-tpl>${I("bookmark-plus")}存为模板</button>` : ""}<button class="btn ghost sm" data-bv-del aria-label="删除这条对标">${I("trash-2")}</button></div></div>
    <div class="bd stack">${status}${a ? timelineOf(a) : ""}</div></div>`;
  if (!a) return top;
  const tabs = [["structure", "结构"], ["script", "文案"], ["method", "逆推写法"], ["use", "用它做视频"]];
  let tab = "";
  if (BV.tab === "structure") tab = a.sections.map(s => `<div class="seg-row"><span class="sw" style="background:var(${ROLEC[s.role]})"></span><div><b>${esc(s.role)}</b><p class="small mono muted">${sec(s.from)}–${sec(s.to)}</p><span class="badge">${esc(s.framing)}</span></div>
      <div>${s.says ? `<p class="say">${esc(s.says)}</p>` : `<p class="small muted">没有旁白</p>`}</div><div><p class="small ink2">${I("eye")} ${esc(s.shows)}</p><p class="small muted">换成你的：${esc(s.what)}</p><div class="tech">${s.techniques.map(t => `<span class="badge">${esc(t)}</span>`).join("")}</div></div></div>`).join("");
  if (BV.tab === "script") tab = `<div class="bd stack"><div class="field"><label>标题或封面大字</label><p>${esc(a.title)}</p></div><div class="field"><label>讲什么</label><p>${esc(a.topic)}</p></div>
      <div class="field"><label>旁白全文（${esc(a.narration_source)}）</label><p class="prompt" style="font-family:var(--sans)">${esc(a.narration || "没有旁白")}</p></div><div class="field"><label>开头为什么抓人</label><p>${esc(a.hook)}</p></div></div>`;
  if (BV.tab === "method") tab = `<div class="bd stack"><p class="small muted">从这条视频逆推出来的写法和拍法，只有方法，没有它的原话。存成模板后，新视频选这个模板，清单和旁白就按它来写。</p><p class="prompt">${esc(a.method)}</p>
      <div class="row"><button class="btn" data-bv-copy>${I("copy")}复制</button><button class="btn primary" data-bv-tpl>${I("bookmark-plus")}存为模板</button></div></div>`;
  if (BV.tab === "use") tab = `<div class="bd stack"><div class="field"><label for="bv-topic">你这条视频拍什么？</label><input id="bv-topic" class="in" value="${esc(BV.topic)}" placeholder="例如：我们理发店给男顾客剪一款清爽短发"></div>
      <p class="small muted">按这条对标的 ${a.sections.length} 段结构给你写拍摄清单，镜头和旁白都按你的主题重新写。生成视频时旁白和对标原话的相似度超过 ${ST.modules.benchmark.values.similarity_alert}% 会退回重写。</p>
      <button class="btn primary" data-bv-video>${I("list-checks")}生成拍摄清单并新建视频</button></div>`;
  const p = a.pace;
  const frames = (b.frames || []).map(f => `<figure style="margin:0;flex:0 0 92px"><img src="${esc(f.image)}" alt="" loading="lazy" style="width:92px;height:120px;object-fit:cover;border-radius:6px;background:#0d1119"><figcaption class="small mono muted">${esc(f.at)}</figcaption></figure>`).join("");
  return top + `<div class="card"><div class="tabs" role="tablist" style="padding:0 10px">${tabs.map(([id, t]) => `<button class="tab" role="tab" data-bv-tab="${id}" aria-selected="${BV.tab === id}">${t}</button>`).join("")}</div>${tab}</div>
    <div class="card"><div class="hd"><h2>节奏数据</h2><span class="small muted">镜头切换由 FFmpeg 量出，不靠模型估</span></div><div class="bd stack">
      <div class="facts"><div><b>${p.seconds}s</b><span>时长</span></div><div><b>${p.shots}</b><span>镜头</span></div><div><b>${p.average_shot}s</b><span>平均每镜</span></div><div><b>${p.first_shot}s</b><span>第一个镜头</span></div><div><b>${p.chars}</b><span>旁白字数</span></div><div><b>${p.chars_per_second}</b><span>字/秒</span></div></div>
      ${a.caption_style ? `<p class="small"><b>字幕</b> <span class="muted">${esc(a.caption_style)}</span></p>` : ""}${a.music ? `<p class="small"><b>音乐</b> <span class="muted">${esc(a.music)}</span></p>` : ""}
      ${frames ? `<div style="display:flex;gap:8px;overflow-x:auto;padding-bottom:4px">${frames}</div>` : ""}
      ${b.video_url ? `<video controls preload="metadata" src="${esc(b.video_url)}" style="max-width:100%;max-height:420px;border-radius:8px;background:#000"></video>` : ""}</div></div>`;
}
function timelineOf(a) {
  const total = a.pace.seconds || a.sections[a.sections.length - 1].to;
  return `<div class="timeline">${a.sections.map(s => `<div style="flex:${Math.max(0.3, s.to - s.from)};background:var(${ROLEC[s.role]})" title="${esc(s.role)} ${sec(s.from)}–${sec(s.to)}">${esc(s.role)}</div>`).join("")}</div>
    <div class="ticks">${[0, 0.25, 0.5, 0.75, 1].map(f => `<span>${(total * f).toFixed(f ? 1 : 0)}s</span>`).join("")}</div>`;
}

function uploadBench(file) {
  if (!file) return;
  BV.uploads = [{ name: file.name, pct: 0 }]; render();
  const x = new XMLHttpRequest();
  x.open("PUT", `/api/benchmarks/upload?name=${encodeURIComponent(file.name)}`);
  x.setRequestHeader("X-WB-Token", TOKEN);
  x.upload.onprogress = e => { if (e.lengthComputable) { BV.uploads[0].pct = Math.round(e.loaded * 100 / e.total); if (UI.route === "benchmark") render(); } };
  x.onload = () => { let r = {}; try { r = JSON.parse(x.responseText); } catch (e) { /* empty */ }
    BV.uploads = [];
    if (x.status !== 200) { render(); return toast(r.error || "上传失败", "alert-triangle", true); }
    BV.tab = "structure"; BV.id = r.id; watchBench(r.job, r.id); loadBenchList(); };
  x.onerror = () => { BV.uploads = []; render(); toast("上传失败", "alert-triangle", true); };
  x.send(file);
}

/* ---------- 模板库 ---------- */
PAGES.templates = () => {
  if (!BV.templates) { loadBenchList(); return phead("模板库", "") + `<p class="muted">正在读取…</p>`; }
  const cards = BV.templates.map(t => `<div class="card"><div class="bd stack"><div class="row between"><h2>${esc(t.name)}</h2><span class="small muted">用过 ${t.used || 0} 次</span></div>
    <div class="timeline" style="height:26px">${t.sections.map(s => `<div style="flex:${s.share};background:var(${ROLEC[s.role]})" title="${esc(s.role)}：${esc(s.what)}">${esc(s.role)}</div>`).join("")}</div>
    <div class="stack" style="gap:2px">${t.sections.map(s => `<p class="small"><b>${esc(s.role)}</b> <span class="muted">${esc(s.framing)} · ${s.share}%</span> ${esc(s.what)}</p>`).join("")}</div>
    <p class="small muted">${I("git-branch")} ${esc(t.source || "手动新建")}</p></div>
    <div class="ft"><button class="btn sm" data-tp-edit="${t.id}">编辑</button><button class="btn ghost sm" data-tp-del="${t.id}" aria-label="删除模板">${I("trash-2")}</button><button class="btn primary sm" data-tp-use="${t.id}">用它新建</button></div></div>`).join("");
  return phead("模板库", "模板是一种视频结构：分几段、每段讲什么、怎么拍。新视频选模板后，拍摄清单和旁白都按它来写。",
    `<button class="btn" data-go="benchmark">${I("scan-search")}从对标生成</button><button class="btn primary" data-tp-new>${I("plus")}新建模板</button>`) +
    (cards ? `<div class="grid g3">${cards}</div>` : `<div class="card"><div class="bd stack" style="align-items:flex-start"><span class="ico acc">${I("layout-template")}</span><h2>还没有模板</h2><p class="muted">拆一条对标视频后点「存为模板」，或者自己新建一个。</p></div></div>`);
};

function templateEditor(t) {
  const draft = t ? JSON.parse(JSON.stringify(t)) : { name: "", method: "", sections: [{ role: "钩子", what: "", framing: "特写", share: 15 }, { role: "过程", what: "", framing: "近景", share: 60 }, { role: "结果", what: "", framing: "近景", share: 25 }] };
  const s = document.createElement("div"); s.className = "scrim"; const m = document.createElement("div"); m.className = "modal";
  const rows = () => draft.sections.map((x, i) => `<div class="row" style="gap:6px;align-items:center"><select class="sel" data-ts="${i}" data-k="role" aria-label="第 ${i + 1} 段">${ROLES.map(r => `<option ${r === x.role ? "selected" : ""}>${r}</option>`).join("")}</select>
      <input class="in" style="flex:1" data-ts="${i}" data-k="what" value="${esc(x.what)}" placeholder="拍什么，例如：成品近景，转一圈" aria-label="第 ${i + 1} 段拍什么">
      <select class="sel" data-ts="${i}" data-k="framing" aria-label="景别">${FRAMES.map(r => `<option ${r === x.framing ? "selected" : ""}>${r}</option>`).join("")}</select>
      <input class="in mono" type="number" min="1" max="100" style="width:72px" data-ts="${i}" data-k="share" value="${x.share}" aria-label="占比"><span class="small muted">%</span>
      <button class="btn ghost sm" data-tdel="${i}" aria-label="删除这一段">${I("x")}</button></div>`).join("");
  const draw = () => { m.innerHTML = `<div role="dialog" aria-modal="true" aria-label="编辑模板"><div class="hd"><h2>${t ? "编辑模板" : "新建模板"}</h2><button class="btn ghost sm" data-close aria-label="关闭">${I("x")}</button></div>
    <div class="bd stack"><div class="field"><label for="tp-name">名字</label><input id="tp-name" class="in" value="${esc(draft.name)}" placeholder="例如：成品先行"></div>
      <div class="field"><label>分段（按先后，占比是这一段大约占全片的百分比）</label><div class="stack" style="gap:6px">${rows()}</div><div><button class="btn sm" data-tadd ${draft.sections.length >= 8 ? "disabled" : ""}>${I("plus")}加一段</button></div></div>
      <div class="field"><label for="tp-method">写法和拍法（可选）</label><textarea id="tp-method" class="ta" rows="6" placeholder="【开场】… 【旁白】每句 8 到 12 字 …">${esc(draft.method || "")}</textarea></div>
      <div class="row" style="justify-content:flex-end"><button class="btn" data-close>取消</button><button class="btn primary" data-tsave>保存</button></div></div></div>`; icons(); };
  document.body.append(s, m); draw();
  m.oninput = e => { const el = e.target; if (el.dataset.ts !== undefined) draft.sections[+el.dataset.ts][el.dataset.k] = el.dataset.k === "share" ? +el.value : el.value;
    if (el.id === "tp-name") draft.name = el.value; if (el.id === "tp-method") draft.method = el.value; };
  m.onchange = m.oninput;
  m.onclick = async e => {
    if (e.target.closest("[data-close]")) return closeAll();
    if (e.target.closest("[data-tadd]")) { draft.sections.push({ role: "过程", what: "", framing: "近景", share: 15 }); return draw(); }
    const d = e.target.closest("[data-tdel]"); if (d) { draft.sections.splice(+d.dataset.tdel, 1); return draw(); }
    if (e.target.closest("[data-tsave]")) { try { await api(t ? "PUT" : "POST", "templates" + (t ? "/" + t.id : ""), draft); closeAll(); toast("模板已保存"); BV.templates = null; BV.list = null; loadBenchList(); } catch (er) { fail(er); } }
  };
  s.onclick = closeAll;
}

/* topic for a new video from a template */
function useTemplate(t) {
  const s = document.createElement("div"); s.className = "scrim"; const m = document.createElement("div"); m.className = "modal";
  m.innerHTML = `<div role="dialog" aria-modal="true" aria-label="用模板新建视频" style="width:min(560px,100%)"><div class="hd"><h2>用「${esc(t.name)}」新建视频</h2><button class="btn ghost sm" data-close aria-label="关闭">${I("x")}</button></div>
    <div class="bd stack"><div class="field"><label for="tu-topic">这条视频拍什么？</label><input id="tu-topic" class="in" placeholder="例如：我们花店给顾客包一束生日花束"></div>
    <p class="small muted">会新建一条视频，按这个模板的 ${t.sections.length} 段结构写拍摄清单。</p><div class="row" style="justify-content:flex-end"><button class="btn" data-close>取消</button><button class="btn primary" data-tgo>${I("list-checks")}新建并出清单</button></div></div></div>`;
  document.body.append(s, m); icons(); $("#tu-topic").focus();
  m.onclick = async e => { if (e.target.closest("[data-close]")) return closeAll();
    if (e.target.closest("[data-tgo]")) { try { const r = await api("POST", `templates/${t.id}/video`, { topic: $("#tu-topic").value }); closeAll(); LIST = null; BV.templates = null; await openProject(r.id, 1); if (r.job) watch(r.job); } catch (er) { fail(er); } } };
  s.onclick = closeAll;
}

/* the template picker on step 1 of a video */
function templatePicker() {
  if (!BV.templates) { api("GET", "templates").then(r => { BV.templates = r.templates; if (UI.route === "project" && SV.step === 1) render(); }).catch(() => { BV.templates = []; }); return ""; }
  const cur = SV.data.template;
  const opts = `<option value="">不用模板（按主题直接写）</option>` + BV.templates.map(t => `<option value="${t.id}" ${cur && cur.id === t.id ? "selected" : ""}>${esc(t.name)}</option>`).join("") +
    (cur && !BV.templates.some(t => t.id === cur.id) ? `<option value="${cur.id}" selected>${esc(cur.name)}（模板已删除，这条视频保留一份）</option>` : "");
  return `<div class="card"><div class="hd"><h2>套用模板</h2><button class="btn ghost sm" data-go="templates">模板库 ${I("arrow-right")}</button></div><div class="bd stack">
    <select id="sv-template" class="sel" aria-label="套用模板">${opts}</select>
    ${cur ? `<div class="timeline" style="height:22px">${cur.sections.map(s => `<div style="flex:${s.share};background:var(${ROLEC[s.role]})" title="${esc(s.what)}">${esc(s.role)}</div>`).join("")}</div><p class="small muted">出清单和写旁白时按这个结构来。${cur.narration ? "旁白和对标原话太像会退回重写。" : ""}</p>` : `<p class="small muted">选了模板，拍摄清单和旁白会按它的分段和写法来写。</p>`}</div></div>`;
}

/* ---------- events ---------- */
document.addEventListener("click", async e => {
  const t = e.target.closest("[data-bv-open],[data-bv-pick],[data-bv-link],[data-bv-tab],[data-bv-tpl],[data-bv-del],[data-bv-retry],[data-bv-copy],[data-bv-video],[data-tp-new],[data-tp-edit],[data-tp-del],[data-tp-use]");
  if (!t || t.closest(".drawer, .modal")) return;
  const ds = t.dataset;
  try {
    if (ds.bvOpen) { BV.tab = "structure"; return loadBench(ds.bvOpen); }
    if (ds.bvLink !== undefined) { const text = ($("#bv-link") || {}).value || ""; if (!text.trim()) return toast("先粘贴链接", "link", true);
      const r = await api("POST", "benchmarks/link", { text }); toast("开始下载，下载完自动拆解", "link"); watchBench(r.job, ""); return render(); }
    if (ds.bvPick !== undefined) { toast("在弹出的窗口里选视频…", "folder-open"); const r = await api("POST", "benchmarks/pick"); if (!r.id) return; BV.id = r.id; BV.tab = "structure"; watchBench(r.job, r.id); return loadBenchList(); }
    if (ds.bvTab) { const el = $("#bv-topic"); if (el) BV.topic = el.value; BV.tab = ds.bvTab; return render(); }
    if (ds.bvTpl !== undefined) { const r = await api("POST", `benchmarks/${BV.id}/template`); BV.templates = null; BV.list = null; loadBenchList(); return toast(`已存为模板「${r.name}」，模板库里可以看到`); }
    if (ds.bvDel !== undefined) { if (!confirm("删除这条对标的原片和拆解结果？存成的模板不受影响。")) return; await api("DELETE", "benchmarks/" + BV.id); BV.id = ""; BV.data = null; BV.list = null; return loadBenchList(); }
    if (ds.bvRetry !== undefined) { const r = await api("POST", `benchmarks/${BV.id}/analyze`); watchBench(r.job, BV.id); return render(); }
    if (ds.bvCopy !== undefined) { await navigator.clipboard.writeText(BV.data.analysis.method); return toast("已复制"); }
    if (ds.bvVideo !== undefined) { BV.topic = $("#bv-topic").value; const r = await api("POST", `benchmarks/${BV.id}/video`, { topic: BV.topic }); LIST = null; BV.templates = null; await openProject(r.id, 1); if (r.job) watch(r.job); return; }
    if (ds.tpNew !== undefined) return templateEditor(null);
    if (ds.tpEdit) return templateEditor(BV.templates.find(x => x.id === ds.tpEdit));
    if (ds.tpDel) { if (!confirm("删除这个模板？已经套用它的视频会保留一份，不受影响。")) return; await api("DELETE", "templates/" + ds.tpDel); BV.templates = null; return loadBenchList(); }
    if (ds.tpUse) return useTemplate(BV.templates.find(x => x.id === ds.tpUse));
  } catch (er) { fail(er); }
});
document.addEventListener("change", async e => {
  if (e.target.id === "bv-file" || e.target.id === "bv-file2") { uploadBench(e.target.files[0]); e.target.value = ""; }
  if (e.target.id === "sv-template") { try { SV.data = await api("PATCH", "projects/" + SV.id, { template: e.target.value }); BV.templates = null; render(); } catch (er) { fail(er); } }
});
document.addEventListener("dragover", e => { const d = e.target.closest && e.target.closest("#bv-drop"); if (d) { e.preventDefault(); d.classList.add("over"); } });
document.addEventListener("dragleave", e => { const d = e.target.closest && e.target.closest("#bv-drop"); if (d) d.classList.remove("over"); });
document.addEventListener("drop", e => { const d = e.target.closest && e.target.closest("#bv-drop"); if (d) { e.preventDefault(); d.classList.remove("over"); uploadBench(e.dataTransfer.files[0]); } });
