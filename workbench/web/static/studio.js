/* 视频项目: the four-step video workspace. Shares helpers and state with app.js (loaded first). */
"use strict";

const SV = { id: "", data: null, step: 0, beats: null, platform: "", job: null, uploads: [], editScript: false, music: null };
const STATUS = { draft: ["", "草稿"], planned: ["info", "清单已出，等素材"], footage: ["info", "素材已放好"], ready: ["ok", "可以发"], reshoot: ["warn", "建议补拍"],
  approved: ["ok", "审片通过"], exported: ["ok", "已导出"], final: ["ok", "已定稿"], delivered: ["ok", "已交付飞书"] };
const BATCH = { on: false, picked: new Set(), job: null, result: null };
let DRAFTS = null;
const ROLE_BADGE = { 开场: "acc", 结果: "ok" };
const tc = s => `${String(Math.floor(s / 60)).padStart(2, "0")}:${(s % 60).toFixed(1).padStart(4, "0")}`;
const spoken = t => t.replace(/[\s，。！？、；：“”‘’（）,.!?;:'"()-]/g, "").length;
delete PLANNED.projects; delete PLANNED.queue;

/* ---------- list ---------- */
let LIST = null;
PAGES.projects = () => {
  if (!LIST) { api("GET", "projects").then(r => { LIST = r.projects; render(); }).catch(fail); return phead("视频项目", "") + `<p class="muted">正在读取…</p>`; }
  if (DRAFTS === null) { DRAFTS = []; api("GET", "drafts").then(r => { DRAFTS = r.drafts; if (DRAFTS.length && UI.route === "projects") render(); }).catch(() => {}); }
  const cards = LIST.map(v => { const [k, t] = STATUS[v.status] || STATUS.draft, on = BATCH.picked.has(v.id);
    return `<button class="vcard" ${BATCH.on ? `data-sv-batchpick="${v.id}" aria-pressed="${on}" style="${on ? "outline:2px solid var(--accent);outline-offset:-2px" : ""}"` : `data-sv-open="${v.id}"`}><div class="pv">${BATCH.on ? `<span class="st" style="left:10px;right:auto">${on ? badge("acc", "✓ 已选") : badge("", "点选")}</span>` : ""}${v.cover ? `<img src="${esc(v.cover)}" alt="">` : `<div class="empty">${I("file-video")}<br>${v.clips ? v.clips + " 段素材" : "还没有画面"}</div>`}
      <span class="st">${v.busy ? badge("acc", "处理中") : badge(k, t)}</span>${v.duration ? `<span class="len">${v.duration.toFixed(1)}s</span>` : ""}</div>
      <div class="ct"><h3>${esc(v.title)}</h3><p class="small muted">${esc(v.topic || "还没写主题")}</p><div class="meta"><span>${v.clips} 段素材</span><span>${v.updated ? new Date(v.updated * 1000).toLocaleDateString() : ""}</span></div></div></button>`; }).join("");
  const head = phead("视频项目", "每条视频按四步做：拍什么、放素材、看成片、发出去。勾选多条可以一次导出或上传飞书。",
    `${DRAFTS && DRAFTS.length ? `<button class="btn" data-sv-drafts>${I("history")}恢复旧剪映草稿（${DRAFTS.length}）</button>` : ""}<button class="btn ${BATCH.on ? "primary" : ""}" data-sv-batch>${I("list-checks")}${BATCH.on ? "退出批量" : "批量交付"}</button><button class="btn primary" data-sv-new>${I("plus")}新建视频</button>`);
  return head + batchBar() + `<div class="vgrid"><button class="vcard" data-sv-new style="border-style:dashed;align-items:center;justify-content:center;min-height:260px;gap:10px;color:var(--muted)"><span class="ico acc">${I("plus")}</span><b>新建视频</b></button>${cards}</div>`;
};
function batchBar() {
  if (!BATCH.on && !BATCH.job && !BATCH.result) return "";
  const j = BATCH.job, r = BATCH.result;
  const folder = ST.modules.feishu.values.folder || "";
  const done = r ? `<div class="stack" style="gap:4px">${r.items.map(it => `<p class="small">${it.ok ? badge("ok", "完成") : badge("bad", "没成功")} <b>${esc(it.title || it.id)}</b> <span class="${it.ok ? "muted" : ""}" style="${it.ok ? "" : "color:var(--bad)"}">${esc(it.message)}</span></p>`).join("")}</div>` : "";
  return `<div class="card" style="border-color:var(--accent)"><div class="bd stack">
    ${BATCH.on ? `<div class="row between"><b>已选 ${BATCH.picked.size} 条</b><span class="small muted">只交付已经生成过的视频；审过定稿的交付定稿文件</span></div>
    <div class="row" style="gap:8px;flex-wrap:wrap"><input id="sv-blink" class="in mono" style="flex:1;min-width:240px" placeholder="飞书文件夹链接（不填就只导出）" value="${esc(folder)}" aria-label="飞书文件夹链接">
      ${ST.modules.gdrive.enabled ? `<input id="sv-bdrive" class="in mono" style="flex:1;min-width:240px" placeholder="Google Drive 文件夹链接（不填就不传）" value="${esc(ST.modules.gdrive.values.folder || "")}" aria-label="Google Drive 文件夹链接">` : ""}
      <label class="row small"><input type="checkbox" id="sv-bpack">同时导出发布包</label>
      <button class="btn primary" data-sv-batchgo ${BATCH.picked.size && !(j && j.status === "running") ? "" : "disabled"}>${I("send")}开始交付</button></div>` : ""}
    ${j && j.status === "running" ? `<div class="meter"><span class="small" style="flex:1">${esc(j.note || "")}</span><div class="bar" style="max-width:220px"><i style="width:${j.percent || 5}%"></i></div></div>` : ""}
    ${j && j.status === "failed" ? `<p class="small" style="color:var(--bad)">${esc(j.error)}</p>` : ""}${done}</div></div>`;
}
function watchBatch(jobId) {
  BATCH.job = { id: jobId, status: "running", note: "准备中…", percent: 5 }; BATCH.result = null;
  let since = 0;
  const tick = async () => {
    let j; try { j = await api("GET", `jobs/${jobId}?since=${since}`); } catch (e) { BATCH.job = null; return fail(e); }
    since = j.next; BATCH.job = j;
    if (j.status === "running") { if (UI.route === "projects") render(); return setTimeout(tick, 1000); }
    BATCH.result = j.result; LIST = null;
    toast(j.status === "done" ? (j.result.failed ? `交付完成，${j.result.failed} 条没成功` : "批量交付完成") : j.error, j.status === "done" ? "check" : "alert-triangle", j.status !== "done");
    if (UI.route === "projects") render();
  };
  tick();
}
function draftPicker() {
  const s = document.createElement("div"); s.className = "scrim"; const m = document.createElement("div"); m.className = "modal";
  m.innerHTML = `<div role="dialog" aria-modal="true" aria-label="恢复旧剪映草稿"><div class="hd"><div><h2>恢复旧剪映草稿</h2><p class="small muted">原来工作台做过的剪映草稿，恢复成视频项目后按原来的镜头重新生成，之后可以照常修改、审片和交付</p></div><button class="btn ghost sm" data-close aria-label="关闭">${I("x")}</button></div>
    <div class="bd stack">${DRAFTS.map(d => `<div class="qitem"><span class="ico">${I("scissors")}</span><div style="min-width:0"><b>${esc(d.name.split("｜")[0])}</b><p class="small muted mono">${esc(d.output)}${d.duration ? " · " + d.duration.toFixed(1) + "s" : ""}</p></div><button class="btn sm" data-restore="${esc(d.output)}">恢复</button></div>`).join("")}</div></div>`;
  document.body.append(s, m); icons();
  const h = async e => { if (e.target === s || e.target.closest("[data-close]")) return closeAll(); const b = e.target.closest("[data-restore]"); if (!b) return;
    try { const r = await api("POST", "drafts/restore", { output: b.dataset.restore }); closeAll(); DRAFTS = null; LIST = null; toast("已恢复，点「生成视频」按原来的镜头出片"); openProject(r.id, 2); } catch (er) { fail(er); } };
  s.onclick = h; m.onclick = h;
}

/* ---------- workspace ---------- */
async function openProject(id, step) {
  SV.id = id; SV.data = null; SV.beats = null; SV.step = step || 0;
  UI.route = "project"; try { history.replaceState(null, "", "#project-" + id); } catch (e) { /* ignore */ }
  render();
  await loadProject();
}
async function loadProject() {
  try { SV.data = await api("GET", "projects/" + SV.id); } catch (e) { return fail(e); }
  SV.music = ST.modules.bgm.enabled ? await api("GET", `projects/${SV.id}/music`).catch(() => null) : null;
  const d = SV.data;
  if (!SV.step) SV.step = d.result ? 3 : d.assets.length ? 2 : 1;
  SV.beats = d.result ? d.result.plan.map((b, i) => ({ shot: b.shot, line: b.line, o: b.line, os: b.shot, t: (d.result.timeline || [])[i] })) : null;
  if (d.jobs.length && !SV.job) watch(d.jobs[0].id);
  render();
}
PAGES.project = () => {
  const d = SV.data;
  if (!d) return phead("视频项目", "") + `<p class="muted">正在读取…</p>`;
  const r = d.result;
  const written = d.mode === "script", lines = (d.script && d.script.lines) || [];
  const states = [written ? (lines.length ? `${lines.length} 句旁白` : "写好旁白") : d.shot_list ? `清单 ${d.shot_list.items.length} 条` : d.topic ? "可以出清单" : "写一句主题", d.assets.length ? `${d.assets.length} 段素材` : "还没放素材",
    r ? `${r.duration.toFixed(1)} 秒 · ${r.review && r.review.approved ? "审片通过" : r.missing || r.unclear.length ? "建议补拍" : "待审片"}` : "还没生成",
    r ? (r.delivery && r.delivery.receipt && r.delivery.receipt.url ? "已交付飞书" : r.review && r.review.final ? "已定稿" : r.exported ? "已导出" : "还没交付") : "—"];
  const done = [written ? lines.length > 0 : !!d.shot_list || !!d.topic, d.assets.length > 0, !!r, !!(r && (r.exported || (r.delivery && r.delivery.receipt && r.delivery.receipt.url)))];
  const steps = ["拍什么", "放素材", "看成片", "发出去"].map((n, i) => `<button class="stp ${done[i] && SV.step !== i + 1 ? "done" : ""}" data-sv-step="${i + 1}" ${SV.step === i + 1 ? 'aria-current="step"' : ""}><span class="n">${done[i] && SV.step !== i + 1 ? "✓" : i + 1}</span><span class="nm">${n}</span><span class="sv">${esc(states[i])}</span></button>`).join("");
  return `<div class="phead"><div><div class="crumb"><a href="#projects" data-go="projects" style="color:inherit">视频项目</a>${I("chevron-right")}<span>${esc(d.title)}</span></div>
      <input id="sv-title" class="in" value="${esc(d.title)}" aria-label="视频标题" style="font-size:20px;font-weight:700;height:40px;border-color:transparent;padding:0;background:transparent;min-width:320px"></div>
    <div class="actions">${r && r.review ? (r.review.final ? badge("ok", "已定稿") : r.review.approved ? badge("ok", "审片通过") : r.review.open.length ? badge("warn", `${r.review.open.length} 句待处理`) : "") : ""}</div></div>
    <div id="jobbar">${jobBar()}</div>
    <div class="card"><nav class="stepper" aria-label="步骤">${steps}</nav></div>${[stepPlan, stepFootage, stepResult, stepPublish][SV.step - 1]()}`;
};
function jobBar() {
  const j = SV.job; if (!j) return "";
  const failed = j.status === "failed";
  return `<div class="card" style="border-color:${failed ? "var(--bad)" : "var(--accent)"}"><div class="bd stack">
    <div class="row between"><b class="row">${I(failed ? "alert-triangle" : j.status === "done" ? "check" : "loader")}${esc(j.title)}${failed ? "没有完成" : j.status === "done" ? "完成" : "进行中"}</b>${j.status === "running" ? `<span class="small muted">关掉窗口也会继续，回来就能看到结果</span>` : `<button class="btn ghost sm" data-sv-jobclose>${I("x")}</button>`}</div>
    ${j.status === "running" ? `<div class="bar"><i style="width:${j.percent || 5}%"></i></div>` : ""}
    <p class="small ${failed ? "" : "muted"}" style="${failed ? "color:var(--bad)" : ""}">${esc(failed ? j.error : j.note)}</p>
    ${(j.switches || []).length ? `<p class="small" style="color:var(--warn)">${I("shuffle")} ${j.switches.map(esc).join("；")}</p>` : ""}</div></div>`;
}
function watch(jobId) {
  SV.job = { id: jobId, status: "running", title: "", note: "准备中…", percent: 5, switches: [] };
  let since = 0;
  const tick = async () => {
    let j; try { j = await api("GET", `jobs/${jobId}?since=${since}`); } catch (e) { SV.job = null; return fail(e); }
    since = j.next;
    const switches = [...new Set((SV.job.switches || []).concat(j.lines.filter(l => l.includes("由备用") || l.includes("跳过")).map(l => l.replace(/^·\s*/, ""))))];
    SV.job = { ...j, switches };
    if (UI.route === "project") { const bar = $("#jobbar"); if (bar) { bar.innerHTML = jobBar(); icons(); } }
    if (j.status === "running") return setTimeout(tick, 1000);
    LIST = null;
    if (j.status === "done") { toast(j.title + "完成"); if (j.kind === "generate") SV.step = 3; if (j.kind === "jianying" && j.result && j.result.warning) toast(j.result.warning, "alert-triangle", true); }
    await loadProject();
  };
  tick();
}

/* step 1 */
function stepPlan() {
  const d = SV.data, items = d.shot_list ? d.shot_list.items : [], written = d.mode === "script";
  const list = items.length ? items.map(i => `<div class="shot"><span class="k">${String(i.number).padStart(2, "0")}</span><div class="row" style="gap:6px">${badge(ROLE_BADGE[i.role] || "", i.role)}<span class="badge">${esc(i.framing)}</span><span class="badge mono">≥ ${i.seconds}s</span></div><span></span><p class="w" style="grid-column:2/4">${esc(i.what)}</p><p class="h">${I("video")} ${esc(i.how)}</p></div>`).join("")
    : `<div class="bd"><p class="muted">${written ? "写好旁白后点「出拍摄清单」，清单按旁白的先后，给每句列出要拍的画面。" : "写好主题后点「出拍摄清单」。清单按成片顺序列出要拍的画面，每条写拍什么、景别、至少几秒、怎么拍。"}已经拍好了可以跳过这一步。</p></div>`;
  const busy = SV.job && SV.job.status === "running";
  const modes = `<div class="tabs" role="tablist" style="padding:0 10px">${[["ai", "AI 按画面写旁白"], ["script", "用写好的文案"]].map(([k, n]) => `<button class="tab" role="tab" data-sv-mode="${k}" aria-selected="${(written ? "script" : "ai") === k}">${n}</button>`).join("")}</div>`;
  const ask = written ? scriptCard(d) : `<div class="bd stack">
      <textarea id="sv-topic" class="ta" rows="3" placeholder="例如：我们理发店给男顾客剪一款清爽短发">${esc(d.topic)}</textarea>
      <span class="small muted">一句话写清在哪儿、给谁、做什么。模型看完素材再写旁白。门店资料在「品牌与门店」里，写文案时自动带上。</span></div>`;
  const canList = written ? ((d.script && d.script.lines) || []).length > 0 : true;
  return `<div class="split">
    <div class="card"><div class="hd"><div class="t"><h2>拍摄清单</h2>${items.length ? badge(d.list_applies ? "" : "warn", d.list_applies ? `${items.length} 条` : "主题改过了，生成时不会对照这份清单") : ""}</div>
      ${items.length ? `<button class="btn sm" data-sv-copylist>${I("smartphone")}复制，发到手机</button>` : ""}</div>${list}</div>
    <div class="stack"><div class="card"><div class="hd"><h2>${written ? "旁白" : "这条视频想讲什么？"}</h2></div>${modes}${ask}
      <div class="bd stack" style="padding-top:0"><button class="btn ${items.length ? "" : "primary"}" data-sv-makelist ${busy || !canList ? "disabled" : ""}>${I("sparkles")}${items.length ? "重出清单" : "出拍摄清单"}</button>
      <p class="small muted">用「${esc(routeName("write"))}」写清单${d.template ? `，按模板「${esc(d.template.name)}」的结构` : ""}。</p></div></div>
      ${!written && typeof templatePicker === "function" ? templatePicker() : ""}
      <button class="btn primary" data-sv-step="2">${items.length ? "拍好了，放素材" : "已经拍好了，放素材"} ${I("arrow-right")}</button></div></div>`;
}
function scriptCard(d) {
  const sc = d.script || { title: "", lines: [] }, lines = sc.lines || [];
  const checked = lines.filter(l => l.review).length;
  const from = lines.find(l => l.review);
  const editing = SV.editScript || !lines.length;
  const view = lines.map((l, i) => `<div class="cov"><span class="badge mono">${i + 1}</span><div><p>${esc(l.text)}</p>${l.review ? `<p class="why">${verdictBadge(l.review.verdict)} ${l.review.evidence.map(e => esc(e.id + " " + e.point)).join("、") || esc(l.review.reason || "")}</p>` : ""}</div></div>`).join("");
  return `<div class="bd stack">
    <div class="field"><label for="sv-stitle">标题</label><input id="sv-stitle" class="in" value="${esc(sc.title || "")}" placeholder="例如：当天的花"></div>
    ${editing ? `<textarea id="sv-script" class="ta" rows="7" placeholder="一行一句，例如：&#10;花材每天早上进货。&#10;剪刀斜着剪，花茎吸水更好。&#10;包好就能带走。">${esc(lines.map(l => l.text).join("\n"))}</textarea>
      <div class="row"><button class="btn primary sm" data-sv-savescript>${I("check")}保存旁白</button>${lines.length ? `<button class="btn sm" data-sv-editscript="0">取消</button>` : ""}</div>`
      : `<div>${view}</div><div class="row"><button class="btn sm" data-sv-editscript="1">${I("pencil")}改旁白</button></div>`}
    <div class="row" style="gap:8px;flex-wrap:wrap"><button class="btn sm" data-sv-fromcopy>${I("book-open-check")}从文案库选审核稿</button>${checked ? `<span class="small muted">${checked}/${lines.length} 句带依据${from ? `（「${esc(from.review.title)}」）` : ""}</span>` : ""}</div>
    <span class="small muted">旁白一个字都不改，模型只给每句挑画面。没有能配的画面的句子会列进补拍清单。改过字的句子不再带原来的依据，需要回文案库重新核对。</span></div>`;
}
const verdictBadge = v => v === "supported" ? badge("ok", "有依据") : v === "plain" ? badge("", "无承诺") : v === "unsupported" ? badge("bad", "缺依据") : "";
function copyPicker() {
  api("GET", "copybook/approved").then(r => {
    const s = document.createElement("div"); s.className = "scrim"; const m = document.createElement("div"); m.className = "modal";
    m.innerHTML = `<div role="dialog" aria-modal="true" aria-label="选审核稿"><div class="hd"><div><h2>从文案库选审核稿</h2><p class="small muted">只列出依据仍然有效的审核通过稿</p></div><button class="btn ghost sm" data-close aria-label="关闭">${I("x")}</button></div>
      <div class="bd stack">${r.scripts.length ? r.scripts.map(x => `<button class="qitem" data-usecopy="${esc(x.product)}|${esc(x.script)}" style="cursor:pointer;width:100%;text-align:left;border:1px solid var(--line);background:transparent"><span class="ico">${I("file-text")}</span><div style="min-width:0"><b>${esc(x.title)}</b> <span class="small muted">${esc(x.product_name)}</span><p class="small muted">${x.lines.map(esc).join(" / ")}</p></div></button>`).join("")
        : `<p class="muted">还没有审核通过的稿件。到「文案库」录入产品资料，写稿、核对依据后保存审核稿。</p><button class="btn" data-close data-go="copy">${I("book-open-check")}去文案库</button>`}</div></div>`;
    document.body.append(s, m); icons();
    const h = async e => { const g = e.target.closest("[data-go]"); if (e.target === s || e.target.closest("[data-close]")) { closeAll(); if (g) go("copy"); return; }
      const b = e.target.closest("[data-usecopy]"); if (!b) return; const [product, script] = b.dataset.usecopy.split("|");
      try { await api("POST", `copybook/${product}/use`, { script, project: SV.id }); closeAll(); SV.editScript = false; toast("已带入审核稿"); await loadProject(); } catch (er) { fail(er); } };
    s.onclick = h; m.onclick = h;
  }).catch(fail);
}
function routeName(cap) { const r = ST.routes[cap] || []; const pr = r.map(byId).filter(usable); return pr.length ? pr.map(p => p.name).join(" → ") : "未设置"; }

/* the footage was too thin for a complete short: what to film next, as a list */
function shortageCard() {
  const sh = SV.data.shortage; if (!sh) return "";
  const [head, rest = ""] = sh.note.split("建议补拍：");
  const items = rest.replace(/。$/, "").split(/[；;]|(?=\d+\s*[)）])/).map(t => t.trim().replace(/^\d+\s*[.、)）]\s*/, "")).filter(Boolean);
  return `<div class="card" style="border-color:var(--warn)"><div class="bd stack"><b class="row">${I("camera")}素材还不够做成一条完整的短片</b><p class="small">${esc(head)}</p>
    ${items.length ? `<p class="small"><b>建议补拍</b></p>${items.map((t, i) => `<p class="small">${i + 1}. ${esc(t)}</p>`).join("")}` : ""}
    <p class="small muted">补拍后放进来，再点「生成视频」。</p></div></div>`;
}

/* per source clip, every segment found in it and why it was or was not used; the tries that were sent back */
const SEL_BADGE = { 用上: "ok", 选了: "info", 判为无关: "bad", 同一画面: "warn", 没用上: "", 没切出: "" };
function selectionCard(sel, open) {
  if (!sel || !sel.sources) return "";
  const sec = ms => (ms / 1000).toFixed(1);
  const src = sel.sources.map(s => `<div class="cov" style="align-items:flex-start"><span class="badge info" title="${esc(s.name)}" style="max-width:140px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(s.name)}</span><div class="stack" style="gap:4px">
    ${s.shots.length ? s.shots.map(x => `<p class="small">${badge(SEL_BADGE[x.status] || "", x.status)} <span class="mono muted">${sec(x.start_ms)}–${sec(x.end_ms)}s</span> ${esc(x.id ? x.id + "「" + x.action + "」" : x.action)} <span class="muted">· ${esc(x.phase)} · ${esc(x.subject)}</span><br><span class="why">${esc(x.why)}</span></p>`).join("")
      : `<p class="small" style="color:var(--warn)">这段原片没有切出能用的片段</p>`}</div></div>`).join("");
  const tries = (sel.attempts || []).map((a, i) => `<p class="small"><b>第 ${i + 1} 版</b> ${esc(a.shots.join(" → ") || "没有排镜头")}${a.problem ? `<br><span class="why">${esc(a.problem)}</span>` : `<span class="muted">（通过）</span>`}</p>`).join("");
  return `<details class="card" ${open ? "open" : ""}><summary class="hd" style="cursor:pointer"><h2>选片记录</h2><span class="small muted">每段素材切出了哪些片段、为什么用或没用</span></summary>${src}
    ${tries ? `<div class="bd stack" style="gap:6px">${tries}</div>` : ""}</details>`;
}

/* step 2 */
function stepFootage() {
  const d = SV.data, total = d.assets.reduce((a, c) => a + c.seconds, 0);
  const up = SV.uploads.length ? `<div class="card"><div class="bd stack">${SV.uploads.map(u => `<div class="meter"><span class="small" style="width:220px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(u.name)}</span><div class="bar"><i style="width:${u.pct}%;${u.error ? "background:var(--bad)" : ""}"></i></div><span class="small mono">${u.error ? "失败" : u.pct + "%"}</span></div>`).join("")}</div></div>` : "";
  return `<div class="split"><div class="stack">
    <label class="drop" id="sv-drop" for="sv-files"><span class="ico acc">${I("upload")}</span><b>把拍好的视频拖到这里</b><span class="small muted">或点这里选择，可以多选。会复制一份到工作台的素材文件夹。</span><input id="sv-files" type="file" accept="video/*" multiple hidden></label>
    <div class="row" style="gap:8px;flex-wrap:wrap"><button class="btn sm" data-sv-pick>${I("folder-open")}从电脑里选（不复制，直接用原文件）</button><button class="btn sm" data-sv-lib>${I("film")}从素材库挑</button></div>
    ${up}
    ${shortageCard()}
    ${d.result ? "" : selectionCard(d.selection, true)}
    ${d.assets.length ? `<div class="card"><div class="hd"><h2>已放入 ${d.assets.length} 段</h2><span class="small muted">共 ${Math.round(total)} 秒</span></div><div class="bd"><div class="clips">${d.assets.map(a => `<div class="clip"><div class="th"><img src="${esc(a.thumb)}" alt="" loading="lazy"></div><div class="mt"><span title="${esc(a.path)}">${esc(a.name)}</span><span class="mono muted">${a.seconds.toFixed(1)}s</span></div><button class="x" data-sv-rm="${esc(a.path)}" aria-label="移除">${I("x")}</button></div>`).join("")}</div></div></div>` : ""}
  </div>
  <div class="card"><div class="hd"><h2>生成</h2></div><div class="bd stack">
    <div class="facts"><div><b>${d.assets.length}</b><span>段素材</span></div><div><b>${Math.round(total)}s</b><span>总时长</span></div><div><b>${d.shot_list && d.list_applies ? d.shot_list.items.length : "—"}</b><span>条清单</span></div></div>
    <table class="t small"><tbody>${[["see", d.mode === "script" ? "看素材、给每句挑画面" : "看素材、写旁白"], ["write", "清单和发布文案"], ["voice", "配音"]].map(([c, n]) => `<tr><td class="muted">${n}</td><td>${esc(routeName(c))}</td></tr>`).join("")}</tbody></table>
    <p class="small muted">箭头后面是备用：首选不可用时自动换，并记下原因。在「模型与服务」里改。</p>
    ${(() => { const ready = d.mode === "script" ? ((d.script && d.script.lines) || []).length > 0 : !!d.topic;
      return `<button class="btn primary lg" data-sv-generate ${d.assets.length && ready && !(SV.job && SV.job.status === "running") ? "" : "disabled"}>${I("wand-sparkles")}生成视频</button>
    ${ready ? "" : `<p class="small" style="color:var(--warn)">${d.mode === "script" ? "先在第一步写好旁白。" : "先在第一步写主题。"}</p>`}${d.restored && !d.result ? `<p class="small muted">从旧剪映草稿恢复的视频，第一次生成按原来每句的镜头出片。</p>` : ""}`; })()}
    <p class="small muted">大约 3 到 5 分钟。</p></div></div></div>`;
}
function uploadFiles(files) {
  const list = [...files]; if (!list.length) return;
  SV.uploads = list.map(f => ({ name: f.name, pct: 0 }));
  render();
  const next = i => {
    if (i >= list.length) { setTimeout(() => { SV.uploads = []; loadProject(); }, 400); return; }
    const x = new XMLHttpRequest();
    x.open("PUT", `/api/projects/${SV.id}/upload?name=${encodeURIComponent(list[i].name)}`);
    x.setRequestHeader("X-WB-Token", TOKEN);
    x.upload.onprogress = e => { if (e.lengthComputable) { SV.uploads[i].pct = Math.round(e.loaded * 100 / e.total); if (UI.route === "project" && SV.step === 2) render(); } };
    x.onload = () => { if (x.status !== 200) { SV.uploads[i].error = true; try { toast(JSON.parse(x.responseText).error, "alert-triangle", true); } catch (e) { toast("上传失败", "alert-triangle", true); } } else SV.uploads[i].pct = 100; next(i + 1); };
    x.onerror = () => { SV.uploads[i].error = true; next(i + 1); };
    x.send(list[i]);
  };
  next(0);
}

/* step 3 */
function stepResult() {
  const d = SV.data, r = d.result;
  if (!r) return (shortageCard() + selectionCard(d.selection, false)) || `<div class="card"><div class="bd"><p class="muted">还没生成。先在「放素材」里点「生成视频」。</p></div></div>`;
  const cand = Object.fromEntries(r.candidates.map(c => [c.id, c]));
  const dirty = SV.beats.length !== r.plan.length || SV.beats.some((b, i) => b.line !== b.o || b.shot !== b.os || (r.plan[i] && r.plan[i].shot !== b.shot));
  const cov = r.checklist.map(i => { const k = i.status === "拍到" ? "ok" : i.status === "没拍到" ? "bad" : "warn";
    return `<div class="cov">${badge(k, i.status || (i.shot ? "拍到" : "没拍到"))}<div><p>${String(i.number).padStart(2, "0")} · ${esc(i.what)}</p>${i.note ? `<p class="why">${esc(i.note)}</p>` : ""}</div></div>`; }).join("");
  const services = (r.services || []).map(s => `<div class="cov"><span class="badge info">${esc(s.name)}</span><div><p>${Object.entries(s.used).map(([n, c]) => `${esc(n)}（${c} 次）`).join("、") || "—"}</p>${s.failures.length ? `<p class="why" style="color:var(--warn)">换过服务：${s.failures.map(esc).join("；")}</p>` : ""}</div></div>`).join("");
  const rv = r.review || { notes: [], open: [], approved: false, final: false };
  const beats = SV.beats.map((b, i) => { const c = cand[b.shot] || {}, len = spoken(b.line), budget = c.budget || 99;
    const orig = !dirty && r.plan[i] ? r.plan[i] : null, note = (orig && rv.notes[i]) || { kind: "", text: "" };
    const ev = orig && orig.review ? `<p class="small">${verdictBadge(orig.review.verdict)} ${orig.review.evidence.length ? orig.review.evidence.map(e => `<span title="${esc(e.source + (e.locator ? " · " + e.locator : ""))}">${esc(e.id)} ${esc(e.fact)}</span>`).join("；") : esc(orig.review.reason || "")}</p>` : "";
    const weak = orig && orig.fit === "weak" ? `<span class="badge warn" title="${esc(orig.evidence || "")}">画面只沾边</span>` : orig && orig.fit === "none" ? `<span class="badge bad" title="${esc(orig.evidence || "")}">画面不对应，建议补拍</span>` : "";
    const review = orig ? `<div class="row" style="gap:6px;flex-wrap:wrap"><select class="sel" style="width:auto" data-sv-note="${i}" aria-label="第 ${i + 1} 句审片标记" ${rv.final ? "disabled" : ""}>${Object.entries({ "": "审片：未标记", reshoot: "待补拍", revise: "需修改", resolved: "已处理" }).map(([k, t]) => `<option value="${k}" ${note.kind === k ? "selected" : ""}>${t}</option>`).join("")}</select>
      <input class="in" style="flex:1;min-width:160px" data-sv-notetext="${i}" value="${esc(note.text)}" placeholder="审片意见（可不填）" aria-label="第 ${i + 1} 句审片意见" ${rv.final ? "disabled" : ""}></div>` : "";
    return `<div class="beat" data-beat="${i}"><button class="fr" data-sv-seek="${i}" aria-label="从第 ${i + 1} 句播放"><img src="${esc(c.image || "")}" alt="" loading="lazy"><span class="pl">${I("play")}</span></button>
      <div class="stack" style="gap:6px"><div class="tp"><b style="color:var(--ink)">第 ${i + 1} 句</b>${b.t ? `<span class="mono">${tc(b.t[0])}–${tc(b.t[1])}</span>` : ""}<span class="badge">${esc(c.action || b.shot)}</span><span class="cnt mono ${len > budget ? "over" : ""}" data-sv-cnt="${i}">${len}/${budget} 字</span>${weak}${note.kind === "reshoot" || note.kind === "revise" ? badge("warn", note.kind === "reshoot" ? "待补拍" : "需修改") : ""}</div>
        <textarea class="ta" rows="2" data-sv-line="${i}" aria-label="第 ${i + 1} 句旁白">${esc(b.line)}</textarea>
        <div class="row" style="gap:6px"><button class="btn sm" data-sv-swap="${i}">${I("replace")}换镜头</button><button class="btn sm" data-sv-up="${i}" ${i ? "" : "disabled"}>${I("arrow-up")}上移</button><button class="btn sm" data-sv-del="${i}">${I("trash-2")}删除</button></div>${ev}${review}</div></div>`; }).join("");
  const reviewCard = `<div class="card"><div class="hd"><div class="t"><h2>审片</h2>${rv.final ? badge("ok", "已定稿") : rv.approved ? badge("ok", "已通过") : rv.open.length ? badge("warn", `${rv.open.length} 句待处理`) : badge("", "待审")}</div></div><div class="bd stack">
    <p class="small muted">逐句看画面、旁白${r.plan.some(x => x.review) ? "和依据" : ""}，有问题在句子下面标「待补拍」或「需修改」。改完重新生成，或标成「已处理」，然后点通过。重新生成后审片要重来。</p>
    ${rv.final ? `<p class="small">这一版已定稿，交付用定稿时的文件。</p>` : rv.approved ? `<div class="row"><span class="small" style="color:var(--ok)">${I("check")} 已通过 ${esc((rv.approved_at || "").replace("T", " ").slice(0, 16))}</span><button class="btn sm" data-sv-withdraw>撤回</button><button class="btn primary sm" data-sv-step="4">去定稿和交付 ${I("arrow-right")}</button></div>`
      : `<div class="row"><button class="btn primary" data-sv-approve ${rv.open.length || dirty ? "disabled" : ""}>${I("badge-check")}审片通过</button>${rv.open.length ? `<span class="small" style="color:var(--warn)">第 ${rv.open.join("、")} 句还没处理</span>` : ""}</div>`}</div></div>`;
  return `<div class="result">
    <div class="player"><div class="phone"><video id="sv-video" controls playsinline preload="metadata" src="${esc(r.video_url)}"></video></div>
      <div class="facts"><div><b>${r.duration.toFixed(1)}s</b><span>时长</span></div><div><b>${r.plan.length}</b><span>句旁白</span></div><div><b>9:16</b><span>1080×1920</span></div></div>
      <p class="small muted">${esc(r.voice)}。点句子左边的画面，从那一句开始播放。</p></div>
    <div class="stack">
      ${r.missing || r.unclear.length ? `<div class="card" style="border-color:var(--warn)"><div class="bd stack"><b class="row">${I("camera")}建议补拍</b>${r.missing ? `<p class="small">${esc(r.missing)}</p>` : ""}${r.unclear.map(u => `<p class="small muted">· ${esc(u)}</p>`).join("")}</div></div>` : ""}
      ${r.similarity != null ? `<div class="card"><div class="hd"><h2>原创度</h2>${badge(r.similarity >= ST.modules.benchmark.values.similarity_alert ? "warn" : "ok", r.similarity >= ST.modules.benchmark.values.similarity_alert ? "偏像" : "通过")}</div><div class="bd stack">
        <div class="meter"><span class="small">和对标原话相似度</span><div class="bar"><i style="width:${r.similarity}%;background:var(${r.similarity >= ST.modules.benchmark.values.similarity_alert ? "--warn" : "--ok"})"></i></div><b class="num">${r.similarity}%</b></div>
        <p class="small muted">套用的模板「${esc(r.template)}」来自对标拆解。超过 ${ST.modules.benchmark.values.similarity_alert}% 会退回重写；三次都没降下来时保留最后一版，请在下面逐句改。</p></div></div>` : ""}
      ${cov ? `<div class="card"><div class="hd"><h2>拍摄清单核对</h2><span class="small muted">${esc(r.summary)}</span></div>${cov}</div>` : ""}
      ${reviewCard}
      ${musicCard(r)}
      <div class="card"><div class="hd"><div class="t"><h2>旁白和镜头</h2><span class="small muted">没改的句子沿用原来的配音和画面</span></div></div>${beats}</div>
      ${dirty ? `<div class="changed"><span>${I("pencil")} 有修改</span><div class="actions"><button class="btn sm" data-sv-undo>撤销</button><button class="btn primary sm" data-sv-remake>${I("refresh-cw")}按修改重新生成</button></div></div>`
        : `<div class="row" style="justify-content:flex-end"><button class="btn primary" data-sv-step="4">满意了，准备发布 ${I("arrow-right")}</button></div>`}
      ${selectionCard(r.selection, false)}
      ${services ? `<div class="card"><div class="hd"><h2>这次用到的服务</h2><button class="btn ghost sm" data-go="models">${I("settings-2")}模型与服务</button></div>${services}</div>` : ""}
    </div></div>`;
}
function musicCard(r) {
  const m = SV.music; if (!m) return "";
  const now = r.music ? r.music.name : "";
  const options = [["auto", "按主题自动选一首"], ["none", "不加音乐"], ...m.tracks.map(t => [t, t])];
  // Does this cut already have what is picked? "auto" is satisfied by any track the folder chose.
  const changed = m.choice === "none" ? !!r.music : m.choice === "auto" ? !r.music : !r.music || r.music.name !== m.choice;
  return `<div class="card"><div class="hd"><div class="t"><h2>背景音乐</h2>${now ? badge("info", now) : badge("", "没加")}</div></div><div class="bd stack">
    ${m.tracks.length ? `<div class="row" style="gap:8px;flex-wrap:wrap"><select id="sv-music" class="sel" style="width:auto;max-width:100%" aria-label="背景音乐">${options.map(([k, t]) => `<option value="${esc(k)}" ${m.choice === k ? "selected" : ""}>${esc(t)}</option>`).join("")}</select>
      ${changed ? `<button class="btn primary sm" data-sv-remusic ${SV.job && SV.job.status === "running" ? "disabled" : ""}>${I("refresh-cw")}换上这首重新合成</button>` : ""}</div>
      <span class="small muted">音量 ${ST.modules.bgm.values.duck}%，压在旁白下，开头淡入、结尾淡出。重新合成沿用原来的配音和画面，很快。</span>`
      : `<p class="small muted">曲库文件夹里还没有音乐${m.folder ? `（<span class="mono">${esc(m.folder)}</span>）` : ""}。在「功能模块 → 背景音乐」里设文件夹，放进 mp3、m4a 或 wav。</p>`}</div></div>`;
}
function swapShot(i) {
  const r = SV.data.result, used = new Set(SV.beats.map(b => b.shot));
  const s = document.createElement("div"); s.className = "scrim"; const m = document.createElement("div"); m.className = "modal";
  m.innerHTML = `<div role="dialog" aria-modal="true" aria-label="换镜头"><div class="hd"><div><h2>第 ${i + 1} 句换一个镜头</h2><p class="small muted">从素材里找到的 ${r.candidates.length} 个片段</p></div><button class="btn ghost sm" data-close aria-label="关闭">${I("x")}</button></div>
    <div class="bd"><div class="pick">${r.candidates.map(c => `<button data-pick="${c.id}" class="${c.id === SV.beats[i].shot ? "cur" : ""}"><img src="${esc(c.image)}" alt="" loading="lazy"><span class="cp"><b>${esc(c.phase)} · ${esc(c.action)}${used.has(c.id) && c.id !== SV.beats[i].shot ? " · 已用" : ""}</b><span class="muted">${esc(c.description)}</span><span class="mono muted">够读 ${c.budget} 字</span></span></button>`).join("")}</div></div></div>`;
  document.body.append(s, m); icons();
  const h = e => { if (e.target === s || e.target.closest("[data-close]")) return closeAll(); const p = e.target.closest("[data-pick]"); if (!p) return; SV.beats[i].shot = p.dataset.pick; closeAll(); render(); };
  s.onclick = h; m.onclick = h;
}

/* step 4 */
function stepPublish() {
  const d = SV.data, r = d.result;
  if (!r) return `<div class="card"><div class="bd"><p class="muted">生成视频后，这里会准备好封面和各平台文案。</p></div></div>`;
  const copy = r.publish;
  const names = copy ? Object.keys(copy.platforms) : [];
  if (!names.includes(SV.platform)) SV.platform = names[0] || "";
  const item = copy ? copy.platforms[SV.platform] : null;
  const text = item ? [item.title, item.body, item.tags.map(t => "#" + t).join(" ")].filter(Boolean).join("\n\n") : "";
  const exportDefault = ST.modules.export.values.folder || (ST.env.data_home + (ST.env.windows ? "\\发布包" : "/发布包"));
  return `<div class="split">
    <div class="card"><div class="hd"><h2>各平台文案</h2>${copy ? badge("", "封面标题：" + copy.cover_title) : ""}</div>
      ${copy ? `<div class="tabs" role="tablist" style="padding:0 10px">${names.map(n => `<button class="tab" role="tab" data-sv-tab="${esc(n)}" aria-selected="${n === SV.platform}">${esc(n)}</button>`).join("")}</div>
      <div class="bd stack"><textarea id="sv-copy" class="ta" rows="10" aria-label="${esc(SV.platform)}文案">${esc(text)}</textarea>
        <div class="row"><button class="btn primary" data-sv-copyp>${I("copy")}复制${esc(SV.platform)}文案</button><span class="small muted">打开手机上的${esc(SV.platform)}，上传视频后粘贴。</span></div>
        ${r.wording.length ? `<p class="small" style="color:var(--bad)">疑似违规说法：${r.wording.map(esc).join("；")}</p>` : `<p class="small" style="color:var(--ok)">没有发现疑似违规说法。只是提醒，不代替法律审核。</p>`}</div>`
      : `<div class="bd"><p style="color:var(--warn)">${esc(r.publish_error || "没有生成各平台文案。")}</p></div>`}</div>
    <div class="stack"><div class="card"><div class="hd"><h2>导出</h2></div><div class="bd stack">
      <p class="small ink2">导出一个文件夹：1080×1920 的 MP4（各平台共用）、两张封面、发布文案和补拍建议。</p>
      <div class="field"><label for="sv-folder">保存到</label><input id="sv-folder" class="in mono" value="${esc(exportDefault)}"></div>
      <button class="btn primary lg" data-sv-export>${I("package-check")}导出发布包</button>
      ${r.exported ? `<p class="small" style="color:var(--ok)">${I("check")} 已导出到 <span class="mono">${esc(r.exported)}</span></p><button class="btn sm" data-sv-openfolder>${I("folder-open")}打开文件夹</button>` : ""}</div></div>
      ${handoffCards(r)}</div></div>`;
}
function handoffCards(r) {
  const dv = r.delivery || {}, rv = r.review || {}, busy = SV.job && SV.job.status === "running", win = ST.env.windows;
  const jy = ST.modules.jianying, fs = ST.modules.feishu;
  const draft = dv.draft, edited = dv.edited;
  const jianying = jy.enabled ? `<div class="card"><div class="hd"><h2>剪映精修</h2>${draft ? badge("ok", "草稿已生成") : ""}</div><div class="bd stack">
      <p class="small ink2">把这一版生成剪映三轨草稿（画面、字幕、旁白），在剪映里调字幕、加音乐、换转场。${win ? "" : "剪映只在 Windows 上能打开，这台电脑只能生成草稿文件。"}</p>
      ${draft ? `<p class="small mono muted" style="word-break:break-all">${esc(draft.path)}</p>${draft.warning ? `<p class="small" style="color:var(--warn)">${esc(draft.warning)}</p>` : ""}` : ""}
      <div class="row" style="gap:8px;flex-wrap:wrap"><button class="btn ${draft ? "" : "primary"}" data-sv-draft ${busy ? "disabled" : ""}>${I("scissors")}${draft ? "重新生成草稿" : "生成剪映草稿"}</button>
        ${draft && win ? `<button class="btn" data-sv-editor ${busy ? "disabled" : ""}>${I("external-link")}在剪映打开</button><button class="btn" data-sv-editorexport ${busy ? "disabled" : ""}>${I("download")}让剪映导出精修版</button>` : ""}
        <button class="btn" data-sv-pickedited>${I("folder-open")}选剪映导出的文件</button></div>
      ${edited ? `<div class="stack" style="gap:6px"><b class="small">交付哪一版</b>
        <label class="row small"><input type="radio" name="sv-ver" data-sv-ver="0" ${edited.use ? "" : "checked"} ${rv.final ? "disabled" : ""}>工作台成片</label>
        <label class="row small"><input type="radio" name="sv-ver" data-sv-ver="1" ${edited.use ? "checked" : ""} ${rv.final ? "disabled" : ""}>剪映精修版 <span class="mono muted" style="word-break:break-all">${esc(edited.video)}</span></label>
        <video controls playsinline preload="metadata" src="${esc(edited.video_url)}" style="max-width:220px;border-radius:8px;background:#000"></video></div>` : ""}</div></div>` : "";
  const final = `<div class="card"><div class="hd"><h2>定稿</h2>${rv.final ? badge("ok", "已定稿") : ""}</div><div class="bd stack">
      ${rv.final ? `<p class="small">已定稿。成片、制作清单和逐句依据另存了一份不会再变的归档，每个镜头的使用次数也记下了。</p><button class="btn sm" data-go="finals">${I("archive")}看定稿归档</button>`
        : rv.approved ? `<p class="small ink2">把要交付的这一版（现在是「${esc(dv.version || "工作台成片")}」）连同制作清单和依据存成定稿，之后交付都用这个文件。</p><button class="btn primary" data-sv-finalize ${busy ? "disabled" : ""}>${I("lock")}定稿</button>`
        : `<p class="small muted">先在「看成片」里逐句审片并点「审片通过」，才能定稿。不定稿也可以直接导出或上传飞书。</p><button class="btn sm" data-sv-step="3">去审片</button>`}</div></div>`;
  const link = (dv.folder || fs.values.folder || "");
  const receipt = dv.receipt || {};
  const feishu = fs.enabled ? `<div class="card"><div class="hd"><h2>飞书交付</h2>${receipt.url ? badge("ok", "已上传") : ""}</div><div class="bd stack">
      <p class="small ink2">把「${esc(dv.version || "工作台成片")}」上传到飞书云空间文件夹。同一个文件传过同一个文件夹就不再重复上传。</p>
      <div class="field"><label for="sv-flink">飞书文件夹链接</label><input id="sv-flink" class="in mono" value="${esc(link)}" placeholder="https://xxx.feishu.cn/drive/folder/…"></div>
      <div class="row" style="gap:8px"><button class="btn primary" data-sv-feishu ${busy ? "disabled" : ""}>${I("send")}上传飞书</button>${receipt.url ? `<button class="btn" data-sv-openlink="${esc(receipt.url)}">${I("external-link")}打开飞书成片</button>` : ""}</div>
      ${receipt.name ? `<p class="small muted">${esc(receipt.name)}${receipt.version ? " · " + esc(receipt.version) : ""}</p>` : ""}
      ${(receipt.notes || []).map(n => `<p class="small" style="color:${/没|不/.test(n.slice(0, 6)) ? "var(--warn)" : "var(--ok)"}">${esc(n)}</p>`).join("")}</div></div>` : "";
  const gd = ST.modules.gdrive, drive = dv.drive || {};
  const google = gd.enabled ? `<div class="card"><div class="hd"><h2>Google Drive</h2>${drive.url ? badge("ok", "已上传") : ""}</div><div class="bd stack">
      <p class="small ink2">把「${esc(dv.version || "工作台成片")}」上传到 Google Drive 文件夹，不改文件夹的共享设置。</p>
      <div class="field"><label for="sv-dlink">文件夹链接</label><input id="sv-dlink" class="in mono" value="${esc(dv.drive_folder || gd.values.folder || "")}" placeholder="https://drive.google.com/drive/folders/…"></div>
      <div class="row" style="gap:8px"><button class="btn primary" data-sv-drive ${busy ? "disabled" : ""}>${I("cloud-upload")}上传 Google Drive</button>${drive.url ? `<button class="btn" data-sv-openlink="${esc(drive.url)}">${I("external-link")}打开</button>` : ""}</div>
      ${drive.name ? `<p class="small muted">${esc(drive.name)}${drive.version ? " · " + esc(drive.version) : ""}</p>` : ""}</div></div>` : "";
  return jianying + final + feishu + google;
}
function libraryPicker() {
  api("GET", "footage").then(r => {
    const have = new Set(SV.data.assets.map(a => a.path)), picked = new Set();
    const clips = r.clips.filter(c => !c.missing && !have.has(c.path));
    const s = document.createElement("div"); s.className = "scrim"; const m = document.createElement("div"); m.className = "modal";
    const draw = q => { const list = clips.filter(c => !q || [c.name, c.description, ...c.tags, ...c.videos.map(v => v.title)].join(" ").toLowerCase().includes(q.toLowerCase()));
      $("#lp-list", m).innerHTML = list.length ? list.map(c => `<button data-lp="${esc(c.path)}" class="${picked.has(c.path) ? "cur" : ""}"><img src="${esc(c.thumb)}" alt="" loading="lazy"><span class="cp"><b>${esc(c.name)}</b><span class="muted">${esc(c.tags.join("、") || c.description || "没有标签")}</span><span class="mono muted">${c.seconds.toFixed(1)}s${c.videos.length ? " · 用在 " + c.videos.map(v => esc(v.title)).join("、") : ""}${c.finals ? ` · 进过 ${c.finals} 次定稿` : ""}</span></span></button>`).join("") : `<p class="muted">没有找到。</p>`;
      $("#lp-n", m).textContent = picked.size; };
    m.innerHTML = `<div role="dialog" aria-modal="true" aria-label="从素材库挑"><div class="hd"><div><h2>从素材库挑</h2><p class="small muted">其他视频用过的实拍和库里的片段，可以多选</p></div><button class="btn ghost sm" data-close aria-label="关闭">${I("x")}</button></div>
      <div class="bd stack"><input id="lp-q" class="in" placeholder="按名字、标签、画面描述或视频标题找" aria-label="搜索素材"><div class="pick" id="lp-list"></div></div>
      <div class="ft"><button class="btn primary" data-lp-add>${I("plus")}放入已选的 <span id="lp-n">0</span> 段</button></div></div>`;
    document.body.append(s, m); draw(""); icons();
    $("#lp-q", m).oninput = e => draw(e.target.value.trim());
    const h = async e => { if (e.target === s || e.target.closest("[data-close]")) return closeAll();
      const b = e.target.closest("[data-lp]"); if (b) { picked.has(b.dataset.lp) ? picked.delete(b.dataset.lp) : picked.add(b.dataset.lp); return draw($("#lp-q", m).value.trim()); }
      if (e.target.closest("[data-lp-add]")) { if (!picked.size) return toast("先点选素材", "info"); try { SV.data = await api("POST", `projects/${SV.id}/library`, { paths: [...picked] }); closeAll(); render(); toast(`放入了 ${SV.data.added} 段`); } catch (er) { fail(er); } } };
    s.onclick = h; m.onclick = h;
  }).catch(fail);
}

/* ---------- events ---------- */
document.addEventListener("click", async e => {
  const t = e.target.closest("[data-sv-open],[data-sv-new],[data-sv-step],[data-sv-jobclose],[data-sv-batch],[data-sv-batchpick],[data-sv-batchgo],[data-sv-drafts],[data-sv-mode],[data-sv-savescript],[data-sv-editscript],[data-sv-fromcopy],[data-sv-lib],[data-sv-approve],[data-sv-withdraw],[data-sv-finalize],[data-sv-draft],[data-sv-editor],[data-sv-editorexport],[data-sv-pickedited],[data-sv-feishu],[data-sv-drive],[data-sv-remusic],[data-sv-openlink],[data-sv-copylist],[data-sv-makelist],[data-sv-pick],[data-sv-rm],[data-sv-generate],[data-sv-seek],[data-sv-swap],[data-sv-up],[data-sv-del],[data-sv-undo],[data-sv-remake],[data-sv-tab],[data-sv-copyp],[data-sv-export],[data-sv-openfolder]");
  if (!t || t.closest(".drawer, .modal")) return;
  const ds = t.dataset;
  try {
    if (ds.svOpen) return openProject(ds.svOpen);
    if (ds.svNew !== undefined) { const r = await api("POST", "projects", { title: "新视频" }); LIST = null; return openProject(r.id, 1); }
    if (ds.svStep) { SV.step = +ds.svStep; return render(); }
    if (ds.svBatch !== undefined) { BATCH.on = !BATCH.on; BATCH.picked.clear(); if (!BATCH.on && !(BATCH.job && BATCH.job.status === "running")) { BATCH.job = null; BATCH.result = null; } return render(); }
    if (ds.svBatchpick) { BATCH.picked.has(ds.svBatchpick) ? BATCH.picked.delete(ds.svBatchpick) : BATCH.picked.add(ds.svBatchpick); return render(); }
    if (ds.svBatchgo !== undefined) { const link = $("#sv-blink").value.trim(), pack = $("#sv-bpack").checked, drive = (($("#sv-bdrive") || {}).value || "").trim();
      if (!link && !pack && !drive) return toast("填飞书或 Google Drive 文件夹链接，或勾选导出发布包", "info");
      const r = await api("POST", "batch", { ids: [...BATCH.picked], link, package: pack, drive }); return watchBatch(r.job); }
    if (ds.svDrafts !== undefined) return draftPicker();
    if (ds.svMode) { if ((SV.data.mode === "script" ? "script" : "ai") === ds.svMode) return; SV.data = await api("PATCH", "projects/" + SV.id, { mode: ds.svMode }); return render(); }
    if (ds.svEditscript) { SV.editScript = ds.svEditscript === "1"; return render(); }
    if (ds.svSavescript !== undefined) { SV.data = await api("PATCH", "projects/" + SV.id, { script: { title: $("#sv-stitle").value, lines: $("#sv-script").value } }); SV.editScript = false; LIST = null; toast(`已保存 ${SV.data.script.lines.length} 句`); return render(); }
    if (ds.svFromcopy !== undefined) return copyPicker();
    if (ds.svLib !== undefined) return libraryPicker();
    if (ds.svApprove !== undefined) { SV.data = await api("POST", `projects/${SV.id}/approve`); await loadProject(); return toast("审片通过"); }
    if (ds.svWithdraw !== undefined) { await api("POST", `projects/${SV.id}/withdraw`); return loadProject(); }
    if (ds.svFinalize !== undefined) { const r = await api("POST", `projects/${SV.id}/finalize`); toast(`已定稿，${r.shots} 个镜头各记一次使用`); return loadProject(); }
    if (ds.svDraft !== undefined) { const r = await api("POST", `projects/${SV.id}/draft`); watch(r.job); return render(); }
    if (ds.svEditor !== undefined) { const r = await api("POST", `projects/${SV.id}/editor`); watch(r.job); return render(); }
    if (ds.svEditorexport !== undefined) { const r = await api("POST", `projects/${SV.id}/editor-export`); watch(r.job); return render(); }
    if (ds.svPickedited !== undefined) { toast("在弹出的窗口里选剪映导出的 MP4…", "folder-open"); const r = await api("POST", `projects/${SV.id}/edited`); if (r.picked) toast("已选剪映精修版，交付时用它"); return loadProject(); }
    if (ds.svFeishu !== undefined) { const r = await api("POST", `projects/${SV.id}/feishu`, { link: $("#sv-flink").value.trim() }); watch(r.job); return render(); }
    if (ds.svDrive !== undefined) { const r = await api("POST", `projects/${SV.id}/drive`, { link: $("#sv-dlink").value.trim() }); watch(r.job); return render(); }
    if (ds.svRemusic !== undefined) { const r = await api("POST", `projects/${SV.id}/remake`, { edits: SV.data.result.plan.map(b => ({ shot: b.shot, line: b.line })) }); watch(r.job); return render(); }
    if (ds.svOpenlink) { const r = await api("POST", "open-link", { url: ds.svOpenlink }); return toast(r.message, "external-link"); }
    if (ds.svJobclose !== undefined) { SV.job = null; return render(); }
    if (ds.svCopylist !== undefined) { await navigator.clipboard.writeText(SV.data.shot_list_text); return toast("清单已复制，粘贴到微信发给拍摄的同事"); }
    if (ds.svMakelist !== undefined) { await saveTopic(); if (SV.data.mode !== "script" && !SV.data.topic) return toast("先写一句这条视频想讲什么", "info"); const r = await api("POST", `projects/${SV.id}/shot-list`); return watch(r.job); }
    if (ds.svPick !== undefined) { toast("在弹出的窗口里选视频…", "folder-open"); const r = await api("POST", `projects/${SV.id}/pick`); SV.data = r; render(); if (r.errors.length) toast(r.errors[0], "alert-triangle", true); else if (r.added) toast(`放入了 ${r.added} 段`); return; }
    if (ds.svRm) { SV.data = await api("DELETE", `projects/${SV.id}/assets`, { path: ds.svRm }); return render(); }
    if (ds.svGenerate !== undefined) { const r = await api("POST", `projects/${SV.id}/generate`); watch(r.job); return render(); }
    if (ds.svSeek) { const v = $("#sv-video"), b = SV.beats[+ds.svSeek]; if (v && b.t) { v.currentTime = b.t[0] + 0.05; v.play().catch(() => {}); } return; }
    if (ds.svSwap) return swapShot(+ds.svSwap);
    if (ds.svUp) { const i = +ds.svUp; [SV.beats[i - 1], SV.beats[i]] = [SV.beats[i], SV.beats[i - 1]]; return render(); }
    if (ds.svDel) { if (SV.beats.length === 1) return toast("至少留一句", "info"); SV.beats.splice(+ds.svDel, 1); return render(); }
    if (ds.svUndo !== undefined) return loadProject();
    if (ds.svRemake !== undefined) { const r = await api("POST", `projects/${SV.id}/remake`, { edits: SV.beats.map(b => ({ shot: b.shot, line: b.line })) }); watch(r.job); return render(); }
    if (ds.svTab) { SV.platform = ds.svTab; return render(); }
    if (ds.svCopyp !== undefined) { await navigator.clipboard.writeText($("#sv-copy").value); return toast(SV.platform + "文案已复制"); }
    if (ds.svExport !== undefined) { toast("正在导出…", "loader"); const r = await api("POST", `projects/${SV.id}/export`, { folder: $("#sv-folder").value.trim() }); toast("已导出到 " + r.folder); return loadProject(); }
    if (ds.svOpenfolder !== undefined) { const r = await api("POST", `projects/${SV.id}/open`, { path: SV.data.result.exported }); return toast(r.message, "folder-open"); }
  } catch (er) { fail(er); }
});
async function saveTopic() {
  const el = $("#sv-topic"); if (!el || el.value.trim() === SV.data.topic) return;
  try { SV.data = await api("PATCH", "projects/" + SV.id, { topic: el.value }); } catch (e) { fail(e); }
}
document.addEventListener("focusout", async e => {
  if (e.target.id === "sv-topic") { await saveTopic(); render(); }
  if (e.target.id === "sv-title" && e.target.value.trim() && e.target.value.trim() !== SV.data.title) { try { SV.data = await api("PATCH", "projects/" + SV.id, { title: e.target.value }); LIST = null; } catch (er) { fail(er); } }
});
document.addEventListener("input", e => {
  const i = e.target.dataset ? e.target.dataset.svLine : undefined; if (i === undefined) return;
  SV.beats[+i].line = e.target.value;
  const cnt = $(`[data-sv-cnt="${i}"]`); if (cnt) { const budget = +cnt.textContent.split("/")[1].replace(/\D/g, ""); const len = spoken(e.target.value); cnt.textContent = `${len}/${budget} 字`; cnt.classList.toggle("over", len > budget); }
  if (!$(".changed")) { const pos = e.target.selectionStart; render(); const x = $(`[data-sv-line="${i}"]`); x.focus(); x.setSelectionRange(pos, pos); }
});
document.addEventListener("change", async e => {
  if (e.target.id === "sv-files") return uploadFiles(e.target.files);
  const ds = e.target.dataset || {};
  try {
    if (ds.svNote !== undefined) { const i = +ds.svNote, text = ($(`[data-sv-notetext="${i}"]`) || {}).value || ""; SV.data = await api("POST", `projects/${SV.id}/note`, { number: i + 1, kind: e.target.value, text }); return render(); }
    if (ds.svNotetext !== undefined) { const i = +ds.svNotetext, kind = ($(`[data-sv-note="${i}"]`) || {}).value || ""; SV.data = await api("POST", `projects/${SV.id}/note`, { number: i + 1, kind, text: e.target.value }); return; }
    if (e.target.id === "sv-music") { SV.data = await api("PATCH", "projects/" + SV.id, { bgm: e.target.value }); SV.music.choice = e.target.value; return render(); }
    if (ds.svVer !== undefined) { SV.data = await api("PUT", `projects/${SV.id}/edited`, { use: ds.svVer === "1" }); return render(); }
  } catch (er) { fail(er); }
});
document.addEventListener("dragover", e => { const d = e.target.closest && e.target.closest("#sv-drop"); if (d) { e.preventDefault(); d.classList.add("over"); } });
document.addEventListener("dragleave", e => { const d = e.target.closest && e.target.closest("#sv-drop"); if (d) d.classList.remove("over"); });
document.addEventListener("drop", e => { const d = e.target.closest && e.target.closest("#sv-drop"); if (d) { e.preventDefault(); d.classList.remove("over"); uploadFiles(e.dataTransfer.files); } });
AFTER.project = () => {
  const v = $("#sv-video"); if (!v || !SV.beats) return;
  v.ontimeupdate = () => $$(".beat").forEach((el, i) => { const b = SV.beats[i]; el.classList.toggle("playing", !!(b && b.t && !v.paused && v.currentTime >= b.t[0] && v.currentTime < b.t[1])); });
};

/* ---------- 任务队列 ---------- */
let QUEUE = null;
PAGES.queue = () => {
  if (!QUEUE) { api("GET", "jobs").then(r => { QUEUE = r.jobs; render(); setTimeout(() => { QUEUE = null; if (UI.route === "queue") render(); }, 3000); }).catch(fail); return phead("任务队列", "") + `<p class="muted">正在读取…</p>`; }
  const rows = QUEUE.map(j => `<tr><td><b>${esc(j.title)}</b></td><td>${j.status === "running" ? badge("info", "进行中") : j.status === "done" ? badge("ok", "完成") : badge("bad", "失败")}</td><td class="small ${j.status === "failed" ? "" : "muted"}" style="${j.status === "failed" ? "color:var(--bad)" : ""}">${esc(j.status === "failed" ? j.error : j.note)}</td><td class="muted mono small">${new Date(j.started * 1000).toLocaleTimeString()}</td></tr>`).join("");
  return phead("任务队列", "出清单、生成视频、安装组件都在后台运行，关掉窗口也会继续。这里列出这次启动以来的任务。") +
    `<div class="card tw"><table class="t"><thead><tr><th>任务</th><th>状态</th><th>进度</th><th>开始</th></tr></thead><tbody>${rows || `<tr><td colspan="4" class="muted">还没有任务。</td></tr>`}</tbody></table></div>`;
};

/* deep link: #project-<id> */
(function () {
  const m = (location.hash || "").match(/^#project-([0-9a-f]{8,})$/);
  if (m) { const wait = setInterval(() => { if (ST) { clearInterval(wait); openProject(m[1]); } }, 100); }
})();
const goBase = go;
go = route => { if (route === "projects") LIST = null; if (route === "queue") QUEUE = null; goBase(route); };
