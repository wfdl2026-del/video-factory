/* 文案库, 素材库 and 定稿归档. Shares helpers and state with app.js, studio.js and bench.js (loaded first). */
"use strict";

delete PLANNED.library;

/* ---------- 文案库 ---------- */
const DK = { list: null, id: "", data: null, tab: "facts", script: "", report: null, reportText: "", job: null, fact: null, draft: null };
/* What is typed in the script editor survives re-renders (a check finishing, the list refreshing) until saved or left. */
const dkDraft = () => DK.draft && DK.draft.for === DK.script ? DK.draft : null;
const STATE_BADGE = { candidate: "", returned: "warn", approved: "ok" };

async function loadCopyList() {
  try { DK.list = (await api("GET", "copybook")).products; if (!DK.id && DK.list.length) DK.id = DK.list[0].id; if (DK.id) await loadCopy(DK.id, true); }
  catch (e) { DK.list = DK.list || []; fail(e); }
  if (UI.route === "copy") render();
}
async function loadCopy(id, quiet) {
  DK.id = id;
  try { DK.data = await api("GET", "copybook/" + id); } catch (e) { DK.data = null; return fail(e); }
  if (DK.data.jobs && DK.data.jobs.length && !DK.job) watchCopy(DK.data.jobs[0].id);
  if (!quiet && UI.route === "copy") render();
}
function watchCopy(jobId) {
  DK.job = { id: jobId, status: "running", note: "准备中…", percent: 5 };
  let since = 0;
  const tick = async () => {
    let j; try { j = await api("GET", `jobs/${jobId}?since=${since}`); } catch (e) { DK.job = null; return fail(e); }
    since = j.next; DK.job = j;
    if (j.status === "running") { const bar = $("#dk-job"); if (bar) bar.innerHTML = copyJobBar(); return setTimeout(tick, 1000); }
    DK.job = null;
    if (j.status === "done") {
      if (j.result && j.result.report) { DK.report = j.result.report; DK.reportText = ($("#dk-text") || {}).value || DK.reportText; toast(j.result.unsupported ? `${j.result.unsupported} 句缺依据，改好再核对` : "逐句核对完成，可以保存审核稿"); }
      else { DK.script = ""; toast(`写好了 ${j.result.count} 份候选稿`); }
    } else toast(j.error || "没有完成", "alert-triangle", true);
    await loadCopyList();
  };
  tick();
}
const copyJobBar = () => DK.job ? `<div class="meter"><span class="small" style="flex:1">${esc(DK.job.note || "")}</span><div class="bar" style="max-width:220px"><i style="width:${DK.job.percent || 5}%"></i></div></div>` : "";

PAGES.copy = () => {
  if (!DK.list) { loadCopyList(); return phead("文案库", "") + `<p class="muted">正在读取…</p>`; }
  const head = phead("文案库", "按产品录入卖点和出处，写稿、逐句核对依据，审核通过的稿件直接做成视频。旁白里的每个说法都能查到出处。",
    `<button class="btn primary" data-dk-new>${I("plus")}新建产品资料</button>`);
  const side = `<div class="card"><div class="hd"><h2>产品</h2>${badge("", DK.list.length + " 个")}</div>${DK.list.map(x => `<button class="qitem" data-dk-open="${x.id}" style="cursor:pointer;width:100%;text-align:left;border:0;background:${x.id === DK.id ? "var(--accent-soft)" : "transparent"}"><span class="ico">${I("package")}</span><div style="min-width:0"><b>${esc(x.name)}</b><p class="small muted">${x.facts} 条依据 · ${x.scripts} 份稿${x.approved ? ` · ${x.approved} 份可用` : ""}</p></div></button>`).join("") || `<div class="bd"><p class="small muted">还没有。先新建一个产品，填卖点和出处。</p></div>`}</div>`;
  if (!DK.data) return head + `<div class="split"><div class="card"><div class="bd stack" style="align-items:flex-start"><span class="ico acc">${I("book-open-check")}</span><h2>还没有产品资料</h2><p class="muted">每个产品写一次：它是什么、客户担心什么、每个卖点由哪条事实支持、事实出自哪里。之后每条视频的旁白都从这里写、按这里核对。</p><button class="btn primary" data-dk-new>${I("plus")}新建产品资料</button></div></div>${side}</div>`;
  const d = DK.data;
  const tabs = `<div class="tabs" role="tablist" style="padding:0 10px">${[["facts", `资料与依据（${d.evidence.length}）`], ["scripts", `稿件（${d.scripts.length}）`]].map(([k, n]) => `<button class="tab" role="tab" data-dk-tab="${k}" aria-selected="${DK.tab === k}">${n}</button>`).join("")}</div>`;
  return head + `<div class="split"><div class="stack"><div class="card"><div class="hd"><input id="dk-name" class="in" value="${esc(d.name)}" aria-label="产品名称" style="flex:1;min-width:0;font-weight:700;font-size:16px;border-color:transparent;padding:0;background:transparent"><button class="btn ghost sm" data-dk-del style="color:var(--bad)">${I("trash-2")}删除</button></div>${tabs}
    <div id="dk-job" style="padding:0 18px">${copyJobBar()}</div>${DK.tab === "facts" ? factsTab(d) : scriptsTab(d)}</div></div>${side}</div>`;
};
function factsTab(d) {
  const f = DK.fact;
  const rows = d.evidence.map(e => `<tr><td class="mono">${esc(e.id)}</td><td><b>${esc(e.point)}</b></td><td>${esc(e.fact)}</td><td class="small">${/^https?:\/\//.test(e.source) ? `<a href="#" data-dk-link="${esc(e.source)}">${esc(e.source.slice(0, 40))}</a>` : esc(e.source)}${e.locator ? `<br><span class="muted">${esc(e.locator)}</span>` : ""}</td>
    <td><div class="row" style="gap:4px"><button class="btn ghost sm" data-dk-editfact="${esc(e.id)}" aria-label="编辑">${I("pencil")}</button><button class="btn ghost sm" data-dk-delfact="${esc(e.id)}" aria-label="删除">${I("trash-2")}</button></div></td></tr>`).join("");
  const form = f ? `<div class="card" style="margin:0 18px 14px"><div class="bd"><div class="form">
      <div class="field"><label for="dk-fpoint">卖点</label><input id="dk-fpoint" class="in" value="${esc(f.point || "")}" placeholder="例如：当天花材"></div>
      <div class="field"><label for="dk-ffact">资料直接支持的事实</label><input id="dk-ffact" class="in" value="${esc(f.fact || "")}" placeholder="例如：每天早上 7 点进货"></div>
      <div class="field"><label for="dk-fsource">出处（网页链接、文件名或记录编号）</label><input id="dk-fsource" class="in" value="${esc(f.source || "")}"></div>
      <div class="field"><label for="dk-floc">出处位置（章节、页码、表格栏）</label><input id="dk-floc" class="in" value="${esc(f.locator || "")}"></div></div>
      <div class="row" style="margin-top:10px"><button class="btn primary" data-dk-savefact>${I("check")}保存${f.id ? " " + esc(f.id) : ""}</button><button class="btn" data-dk-cancelfact>取消</button></div></div></div>` : "";
  return `<div class="bd stack">
      <div class="field"><label for="dk-product">产品信息（品牌、型号、适用场景）</label><textarea id="dk-product" class="ta" rows="2">${esc(d.product)}</textarea></div>
      <div class="field"><label for="dk-concerns">客户顾虑</label><textarea id="dk-concerns" class="ta" rows="2" placeholder="例如：花放不久、价格贵、不会养">${esc(d.concerns)}</textarea></div>
      <div class="row between"><b>卖点与依据</b><button class="btn sm" data-dk-addfact>${I("plus")}添加</button></div></div>
    ${form}<div class="tw"><table class="t"><thead><tr><th>编号</th><th>卖点</th><th>事实</th><th>出处</th><th></th></tr></thead><tbody>${rows || `<tr><td colspan="5" class="muted">还没有。每条写一个卖点、支持它的事实、事实出自哪里。没有出处的说法不会出现在审核稿里。</td></tr>`}</tbody></table></div>`;
}
function scriptsTab(d) {
  const cur = d.scripts.find(x => x.id === DK.script) || null;
  const list = d.scripts.map(x => `<button class="qitem" data-dk-script="${x.id}" style="cursor:pointer;width:100%;text-align:left;border:0;background:${x.id === DK.script ? "var(--accent-soft)" : "transparent"}"><span class="ico">${I("file-text")}</span><div style="min-width:0"><b>${esc(x.title)}</b><p class="small muted">${esc((x.saved_at || "").replace("T", " ").slice(0, 16))}</p></div>${badge(x.status === "approved" && !x.current ? "warn" : STATE_BADGE[x.status], x.state)}</button>`).join("");
  const draft = dkDraft(), text = draft ? draft.text : cur ? cur.text : "", title = draft ? draft.title : cur ? cur.title : "";
  const report = DK.report && text === DK.reportText ? DK.report : !draft && cur && cur.current && cur.review ? cur.review : null;
  const rep = report ? `<div class="tw"><table class="t small"><thead><tr><th>句</th><th>核对</th><th>说明</th></tr></thead><tbody>${report.results.map((r, i) => `<tr><td class="mono">${i + 1}</td><td>${verdictBadge(r.verdict)}</td><td>${esc(r.reason)}</td></tr>`).join("")}</tbody></table></div>` : "";
  const busy = !!DK.job;
  const canUse = cur && cur.status === "approved" && cur.current;
  const editor = DK.script ? `<div class="bd stack" style="padding:16px 18px;min-width:0">
      <div class="field"><label for="dk-title">标题</label><input id="dk-title" class="in" value="${esc(title)}" placeholder="例如：当天的花"></div>
      <div class="field"><label for="dk-text">旁白（一行一句，行尾写依据编号，例如 [E01]）</label><textarea id="dk-text" class="ta mono" rows="7">${esc(text)}</textarea>
        <div class="row" style="gap:6px;margin-top:6px"><select id="dk-ref" class="sel" style="width:auto" aria-label="选一条依据">${d.evidence.map(e => `<option value="${esc(e.id)}">${esc(e.id)} · ${esc(e.point)}</option>`).join("")}</select><button class="btn sm" data-dk-ref ${d.evidence.length ? "" : "disabled"}>${I("link")}引用到光标所在的句子</button></div></div>
      ${rep}
      <div class="row" style="gap:8px;flex-wrap:wrap"><button class="btn" data-dk-review ${busy ? "disabled" : ""}>${I("search-check")}核对依据</button>
        <button class="btn" data-dk-save="candidate">存为候选</button><button class="btn" data-dk-save="returned">退回修改</button><button class="btn primary" data-dk-save="approved">${I("badge-check")}保存审核稿</button>
        ${cur ? `<button class="btn ghost sm" data-dk-delscript style="color:var(--bad);margin-left:auto">${I("trash-2")}删除这份</button>` : ""}</div>
      <p class="small muted">核对用「${esc(routeName("write"))}」，只按每句绑定的依据判断。有一句缺依据就不能保存审核稿。保存会存成新的一版，旧版留着。</p>
      ${canUse ? `<div class="row" style="gap:8px"><button class="btn primary" data-dk-use>${I("clapperboard")}用这份稿做视频</button><span class="small muted">旁白一字不改，依据跟着每句进审片和定稿</span></div>` : cur && cur.status === "approved" ? `<p class="small" style="color:var(--warn)">资料改过了，这份稿的依据需要重新核对后再保存审核稿。</p>` : ""}</div>`
    : `<div class="bd" style="padding:16px 18px"><p class="muted">选一份稿件，或新写一份。也可以让模型按资料写两份不同角度的候选稿。</p></div>`;
  return `<div class="bd row" style="gap:8px;flex-wrap:wrap;padding-bottom:0"><button class="btn" data-dk-newscript>${I("pencil")}自己写一份</button><button class="btn primary" data-dk-generate ${busy || !d.evidence.length ? "disabled" : ""}>${I("sparkles")}按资料写候选稿</button>${d.evidence.length ? "" : `<span class="small muted">先在「资料与依据」里添加卖点和出处</span>`}</div>
    <div class="grid dk-grid" style="grid-template-columns:minmax(200px,260px) minmax(0,1fr);gap:0;align-items:start;margin-top:12px;border-top:1px solid var(--line2)"><div style="border-right:1px solid var(--line2)">${list || `<div class="bd"><p class="small muted">还没有稿件。</p></div>`}</div>${editor}</div>`;
}
document.addEventListener("click", async e => {
  const t = e.target.closest("[data-dk-new],[data-dk-open],[data-dk-tab],[data-dk-del],[data-dk-addfact],[data-dk-editfact],[data-dk-delfact],[data-dk-savefact],[data-dk-cancelfact],[data-dk-link],[data-dk-script],[data-dk-newscript],[data-dk-generate],[data-dk-review],[data-dk-save],[data-dk-delscript],[data-dk-ref],[data-dk-use]");
  if (!t || t.closest(".drawer, .modal")) return;
  const ds = t.dataset;
  try {
    if (ds.dkNew !== undefined) { const r = await api("POST", "copybook", { name: "新产品" }); DK.id = r.id; DK.tab = "facts"; DK.fact = {}; return loadCopyList(); }
    if (ds.dkOpen) { DK.tab = "facts"; DK.script = ""; DK.report = null; DK.fact = null; return loadCopy(ds.dkOpen); }
    if (ds.dkTab) { DK.tab = ds.dkTab; return render(); }
    if (ds.dkDel !== undefined) { if (!confirm(`删除「${DK.data.name}」的资料和全部稿件？已经做成的视频不受影响。`)) return; await api("DELETE", "copybook/" + DK.id); DK.id = ""; DK.data = null; return loadCopyList(); }
    if (ds.dkAddfact !== undefined) { DK.fact = {}; return render(); }
    if (ds.dkEditfact) { DK.fact = { ...DK.data.evidence.find(x => x.id === ds.dkEditfact) }; return render(); }
    if (ds.dkCancelfact !== undefined) { DK.fact = null; return render(); }
    if (ds.dkSavefact !== undefined) { DK.data = await api("POST", `copybook/${DK.id}/facts`, { id: DK.fact.id || "", point: $("#dk-fpoint").value, fact: $("#dk-ffact").value, source: $("#dk-fsource").value, locator: $("#dk-floc").value }); DK.fact = null; DK.list = null; loadCopyList(); return toast("已保存依据"); }
    if (ds.dkDelfact) { DK.data = await api("DELETE", `copybook/${DK.id}/facts`, { id: ds.dkDelfact }); return render(); }
    if (ds.dkLink) { e.preventDefault(); const r = await api("POST", "open-link", { url: ds.dkLink }); return toast(r.message, "external-link"); }
    if (ds.dkScript) { DK.script = ds.dkScript; DK.report = null; DK.draft = null; return render(); }
    if (ds.dkNewscript !== undefined) { DK.script = "new"; DK.report = null; DK.reportText = ""; DK.draft = { for: "new", title: "", text: "" }; return render(); }
    if (ds.dkGenerate !== undefined) { const r = await api("POST", `copybook/${DK.id}/generate`); watchCopy(r.job); return render(); }
    if (ds.dkReview !== undefined) { if (!$("#dk-text").value.trim()) return toast("先写旁白，一行一句", "info"); DK.reportText = $("#dk-text").value; const r = await api("POST", `copybook/${DK.id}/review`, { text: DK.reportText }); watchCopy(r.job); return render(); }
    if (ds.dkSave) { const cur = DK.data.scripts.find(x => x.id === DK.script);
      DK.data = await api("POST", `copybook/${DK.id}/scripts`, { title: $("#dk-title").value, text: $("#dk-text").value, status: ds.dkSave, parent: cur ? cur.id : "" });
      DK.script = DK.data.scripts[0].id; DK.report = null; DK.draft = null; DK.list = null; loadCopyList(); return toast(ds.dkSave === "approved" ? "已保存审核稿" : "已保存"); }
    if (ds.dkDelscript !== undefined) { DK.data = await api("DELETE", `copybook/${DK.id}/scripts`, { id: DK.script }); DK.script = ""; return render(); }
    if (ds.dkRef !== undefined) { const ta = $("#dk-text"), id = $("#dk-ref").value, v = ta.value, pos = ta.selectionStart;
      const start = v.lastIndexOf("\n", pos - 1) + 1, endAt = v.indexOf("\n", pos), end = endAt < 0 ? v.length : endAt; let line = v.slice(start, end);
      if (!line.trim()) return toast("先把光标放在一句话里", "info");
      const m = line.match(/\s*\[([Ee]\d+(?:\s*[,，、]\s*[Ee]\d+)*)\]\s*$/); const refs = m ? m[1].split(/\s*[,，、]\s*/).map(x => x.toUpperCase()) : [];
      if (!refs.includes(id)) refs.push(id); line = (m ? line.slice(0, m.index) : line).replace(/\s+$/, "") + " [" + refs.join(", ") + "]";
      ta.value = v.slice(0, start) + line + v.slice(end); ta.focus(); keepDraft(); return; }
    if (ds.dkUse !== undefined) { const r = await api("POST", `copybook/${DK.id}/use`, { script: DK.script }); LIST = null; toast("已新建视频，旁白用这份审核稿"); return openProject(r.id, 1); }
  } catch (er) { fail(er); }
});
document.addEventListener("focusout", async e => {
  if (!DK.data || UI.route !== "copy") return;
  const field = { "dk-name": "name", "dk-product": "product", "dk-concerns": "concerns" }[e.target.id];
  if (!field || e.target.value === DK.data[field]) return;
  try { DK.data = await api("PATCH", "copybook/" + DK.id, { [field]: e.target.value }); if (field === "name") { DK.list = null; loadCopyList(); } } catch (er) { fail(er); }
});

/* ---------- 素材库 ---------- */
const LB = { clips: null, projects: [], q: "", filter: "all", picked: new Set(), job: null };
async function loadLibrary() {
  try { const r = await api("GET", "footage"); LB.clips = r.clips; LB.projects = r.projects; } catch (e) { LB.clips = LB.clips || []; fail(e); }
  if (UI.route === "library") render();
}
PAGES.library = () => {
  if (!LB.clips) { loadLibrary(); return phead("素材库", "") + `<p class="muted">正在读取…</p>`; }
  const q = LB.q.toLowerCase();
  const shown = LB.clips.filter(c => (LB.filter === "all" || (LB.filter === "untagged" && !c.tags.length) || (LB.filter === "unused" && !c.finals))
    && (!q || [c.name, c.description, ...c.tags, ...c.videos.map(v => v.title)].join(" ").toLowerCase().includes(q)));
  const head = phead("素材库", "所有视频里放过的实拍都在这里：按标签和画面找，切一段出来，放进别的视频。看得到每段素材进过几次定稿，避免老用同一个画面。",
    `<button class="btn" data-lb-import>${I("folder-open")}从电脑导入</button><button class="btn primary" data-lb-label ${LB.job ? "disabled" : ""}>${I("scan-eye")}${LB.picked.size ? `识别选中的 ${LB.picked.size} 段` : "识别没有标签的"}</button>`);
  const chips = [["all", "全部"], ["untagged", "没有标签"], ["unused", "没进过定稿"]].map(([k, n]) => `<button class="tab" data-lb-filter="${k}" aria-selected="${LB.filter === k}">${n}</button>`).join("");
  const cards = shown.map(c => `<div class="vcard" style="cursor:default"><button class="pv" data-lb-open="${esc(c.path)}" style="border:0;padding:0;cursor:pointer" aria-label="打开 ${esc(c.name)}">${c.thumb ? `<img src="${esc(c.thumb)}" alt="" loading="lazy">` : `<div class="empty">${I("file-x")}<br>文件不在了</div>`}<span class="len">${c.seconds.toFixed(1)}s</span>${c.finals ? `<span class="st">${badge("acc", `定稿 ${c.finals} 次`)}</span>` : ""}</button>
    <div class="ct"><label class="row small" style="gap:6px"><input type="checkbox" data-lb-pick="${esc(c.path)}" ${LB.picked.has(c.path) ? "checked" : ""}><b style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap">${esc(c.name)}</b></label>
      <p class="small muted" style="min-height:2.6em">${esc(c.tags.join("、") || c.description || "没有标签")}</p>
      <div class="meta"><span>${c.videos.length ? esc(c.videos.map(v => v.title).join("、")) : c.origin ? "库里的片段" : "只在素材库"}</span>${c.tagged_by ? `<span>${esc(c.tagged_by)}标</span>` : ""}</div></div></div>`).join("");
  return head + `<div class="card"><div class="bd row" style="gap:8px;flex-wrap:wrap"><input id="lb-q" class="in" style="flex:1;min-width:220px" placeholder="按名字、标签、画面描述或视频标题找" value="${esc(LB.q)}" aria-label="搜索素材"><div class="tabs" role="tablist">${chips}</div><span class="small muted">${shown.length} / ${LB.clips.length} 段</span></div>
    ${LB.job ? `<div class="bd" style="padding-top:0"><div class="meter"><span class="small" style="flex:1">${esc(LB.job.note || "")}</span><div class="bar" style="max-width:220px"><i style="width:${LB.job.percent || 5}%"></i></div></div></div>` : ""}</div>
    ${LB.clips.length ? `<div class="vgrid">${cards}</div>` : `<div class="card"><div class="bd"><p class="muted">还没有素材。视频里放过的实拍会自动出现在这里，也可以直接从电脑导入。</p></div></div>`}`;
};
async function openClip(path) {
  let c; try { c = await api("GET", "footage/clip?path=" + encodeURIComponent(path)); } catch (e) { return fail(e); }
  const projects = LB.projects.map(p => `<option value="${esc(p.id)}">${esc(p.title)}</option>`).join("");
  const seen = (c.seen || []).map(x => `<button class="cov" data-clip-seek="${x.start_ms}" style="width:100%;text-align:left;border:0;background:transparent;cursor:pointer"><span class="badge mono">${(x.start_ms / 1000).toFixed(1)}–${(x.end_ms / 1000).toFixed(1)}s</span><div><p class="small"><b>${esc(x.phase)}</b> · ${esc(x.action)}</p><p class="why">${esc(x.description)}</p></div></button>`).join("");
  const body = `${c.video_url ? `<video id="clip-v" controls playsinline preload="metadata" src="${esc(c.video_url)}" style="width:100%;max-height:320px;background:#000;border-radius:8px"></video>` : `<p style="color:var(--bad)">文件不在了：<span class="mono">${esc(c.path)}</span></p>`}
    <div class="field"><label for="clip-tags">标签（用逗号隔开）</label><input id="clip-tags" class="in" value="${esc(c.tags.join("，"))}"><span class="hint">${c.description ? "画面：" + esc(c.description) : ""}</span></div>
    ${c.video_url ? `<div class="stack" style="gap:8px"><b class="small">切一段出来</b><div class="row" style="gap:6px;flex-wrap:wrap">
      <button class="btn sm" data-clip-mark="from">${I("arrow-down-to-line")}当前位置设为开始</button><button class="btn sm" data-clip-mark="to">${I("arrow-up-to-line")}设为结束</button><button class="btn sm" data-clip-preview>${I("play")}试看这段</button>
      <span class="small mono" id="clip-range">0.0–${c.seconds.toFixed(1)}s</span></div>
      <div class="row" style="gap:6px;flex-wrap:wrap"><select id="clip-to" class="sel" style="width:auto" aria-label="放到哪里"><option value="">留在素材库</option>${projects}</select><button class="btn primary sm" data-clip-cut>${I("scissors")}切出这一段</button><button class="btn sm" data-clip-add>${I("plus")}整段放进所选视频</button></div></div>` : ""}
    ${seen ? `<div class="stack" style="gap:2px"><b class="small">模型看到的画面（做视频时逐秒看出来的）</b>${seen}</div>` : ""}
    <p class="small muted">${c.videos.length ? "用在：" + c.videos.map(v => esc(v.title)).join("、") : "还没放进视频"}${c.finals ? ` · 进过 ${c.finals} 次定稿` : ""}</p>`;
  const foot = `${!c.videos.length ? `<button class="btn" data-clip-forget style="margin-right:auto;color:var(--bad)">${I("trash-2")}从素材库移除</button>` : ""}<button class="btn primary" data-clip-save>${I("check")}保存标签</button>`;
  openDrawer(c.name, `${c.seconds.toFixed(1)} 秒${c.origin ? " · 片段" : ""}`, "film", body, foot);
  const d = $(".drawer"), range = { from: 0, to: c.seconds };
  const v = $("#clip-v", d), show = () => { const el = $("#clip-range", d); if (el) el.textContent = `${range.from.toFixed(1)}–${range.to.toFixed(1)}s`; };
  d.addEventListener("click", async e => {
    const b = e.target.closest("[data-clip-seek],[data-clip-mark],[data-clip-preview],[data-clip-cut],[data-clip-add],[data-clip-save],[data-clip-forget]"); if (!b) return;
    const x = b.dataset;
    try {
      if (x.clipSeek && v) { v.currentTime = +x.clipSeek / 1000 + 0.05; v.play().catch(() => {}); return; }
      if (x.clipMark && v) { range[x.clipMark] = v.currentTime; if (range.to <= range.from) range[x.clipMark === "from" ? "to" : "from"] = x.clipMark === "from" ? Math.min(c.seconds, range.from + 2) : Math.max(0, range.to - 2); return show(); }
      if (x.clipPreview !== undefined && v) { v.currentTime = range.from; v.play().catch(() => {}); const stop = () => { if (v.currentTime >= range.to) { v.pause(); v.removeEventListener("timeupdate", stop); } }; v.addEventListener("timeupdate", stop); return; }
      if (x.clipCut !== undefined) { const to = $("#clip-to", d).value; await api("POST", "footage/cut", { path: c.path, start_ms: Math.round(range.from * 1000), end_ms: Math.round(range.to * 1000), project: to }); toast(to ? "已切出并放进视频" : "已切出，留在素材库"); closeAll(); LB.clips = null; return render(); }
      if (x.clipAdd !== undefined) { const to = $("#clip-to", d).value; if (!to) return toast("先选一条视频", "info"); const r = await api("POST", `projects/${to}/library`, { paths: [c.path] }); toast(r.added ? "已放进视频" : "这条视频里已经有了"); closeAll(); LB.clips = null; return render(); }
      if (x.clipSave !== undefined) { await api("PUT", "footage/tags", { path: c.path, tags: $("#clip-tags", d).value }); toast("已保存标签"); closeAll(); LB.clips = null; return render(); }
      if (x.clipForget !== undefined) { await api("POST", "footage/forget", { path: c.path }); closeAll(); LB.clips = null; return render(); }
    } catch (er) { fail(er); }
  });
}
function watchLabel(jobId) {
  LB.job = { id: jobId, note: "准备中…", percent: 5 };
  let since = 0;
  const tick = async () => {
    let j; try { j = await api("GET", `jobs/${jobId}?since=${since}`); } catch (e) { LB.job = null; return fail(e); }
    since = j.next; LB.job = j;
    if (j.status === "running") { if (UI.route === "library") render(); return setTimeout(tick, 1200); }
    LB.job = null; LB.picked.clear(); LB.clips = null;
    toast(j.status === "done" ? `识别了 ${j.result.labelled} 段` : j.error, j.status === "done" ? "check" : "alert-triangle", j.status !== "done");
    if (UI.route === "library") render();
  };
  tick();
}
document.addEventListener("click", async e => {
  const t = e.target.closest("[data-lb-import],[data-lb-label],[data-lb-filter],[data-lb-open]");
  if (!t || t.closest(".drawer, .modal")) return;
  const ds = t.dataset;
  try {
    if (ds.lbImport !== undefined) { toast("在弹出的窗口里选视频…", "folder-open"); const r = await api("POST", "footage/pick"); if (r.errors.length) toast(r.errors[0], "alert-triangle", true); else if (r.added) toast(`导入了 ${r.added} 段`); LB.clips = null; return render(); }
    if (ds.lbLabel !== undefined) { const paths = LB.picked.size ? [...LB.picked] : LB.clips.filter(c => !c.tags.length && !c.missing).map(c => c.path);
      if (!paths.length) return toast("没有需要识别的素材", "info"); const r = await api("POST", "footage/label", { paths: paths.slice(0, 40) }); return watchLabel(r.job); }
    if (ds.lbFilter) { LB.filter = ds.lbFilter; return render(); }
    if (ds.lbOpen) return openClip(ds.lbOpen);
  } catch (er) { fail(er); }
});
document.addEventListener("change", e => { const p = e.target.dataset && e.target.dataset.lbPick; if (p === undefined) return; e.target.checked ? LB.picked.add(p) : LB.picked.delete(p); render(); });
document.addEventListener("input", e => { if (e.target.id !== "lb-q") return; LB.q = e.target.value; const pos = e.target.selectionStart; render(); const x = $("#lb-q"); x.focus(); x.setSelectionRange(pos, pos); });

/* ---------- 定稿归档 ---------- */
const FN = { list: null, q: "", open: "" };
async function loadFinals() {
  try { FN.list = (await api("GET", "finals?q=" + encodeURIComponent(FN.q))).finals; } catch (e) { FN.list = FN.list || []; fail(e); }
  if (UI.route === "finals") render();
}
PAGES.finals = () => {
  if (!FN.list) { loadFinals(); return phead("定稿归档", "") + `<p class="muted">正在读取…</p>`; }
  const head = phead("定稿归档", "审片通过并定稿的每一版：交付的文件、逐句旁白和依据、每个镜头出自哪段原片、在所有定稿里用过几次。可以按飞书链接、文件路径或版本号找。");
  const cards = FN.list.map(f => { const open = FN.open === f.version;
    return `<div class="card"><button class="hd" data-fn-open="${esc(f.version)}" style="width:100%;border:0;background:transparent;cursor:pointer;text-align:left"><div class="t"><h2>${esc(f.title)}</h2><span class="small muted mono">${esc(f.version)}</span></div>
      <div class="row" style="gap:6px">${f.deliveries.length ? badge("ok", `已交付 ${f.deliveries.length} 处`) : badge("", "未交付")}${badge("", `${f.shots.length} 个镜头`)}<span class="small muted">${esc(f.at.replace("T", " ").slice(0, 16))}</span>${I(open ? "chevron-up" : "chevron-down")}</div></button>
      ${open ? `<div class="bd"><div class="grid" style="grid-template-columns:minmax(160px,220px) 1fr;gap:16px;align-items:start">
        <div class="stack">${f.video_url ? `<video controls playsinline preload="metadata" src="${esc(f.video_url)}" style="width:100%;border-radius:8px;background:#000"></video>` : `<p class="small" style="color:var(--bad)">定稿文件不在了</p>`}
          <p class="small mono muted" style="word-break:break-all">${esc(f.video)}</p>
          ${f.deliveries.map(x => x.url ? `<button class="btn sm" data-fn-link="${esc(x.url)}">${I("external-link")}${esc(x.name || "飞书成片")}</button>` : "").join("")}</div>
        <div class="stack"><b class="small">旁白</b>${f.lines.map(l => `<p class="small">${l.line}. ${esc(l.text)} ${verdictBadge(l.verdict)}</p>`).join("")}
          ${f.scripts.length ? `<p class="small muted">审核稿：${f.scripts.map(esc).join("、")}</p>` : ""}
          ${f.notes.length ? `<b class="small">审片记录</b>${f.notes.map(n => `<p class="small">第 ${n.line} 句 ${esc({ reshoot: "待补拍", revise: "需修改", resolved: "已处理" }[n.kind] || "")} ${esc(n.text || "")}</p>`).join("")}` : ""}
          <b class="small">镜头</b><div class="tw"><table class="t small"><thead><tr><th>原片</th><th>区间</th><th>用在</th><th>所有定稿里</th></tr></thead><tbody>${f.shots.map(s => `<tr><td>${esc(s.source)}</td><td class="mono">${esc(s.from.slice(3))}–${esc(s.to.slice(3))}</td><td>第 ${s.lines.join("、")} 句</td><td>${s.total > 1 ? badge("warn", s.total + " 次") : "1 次"}</td></tr>`).join("")}</tbody></table></div></div></div></div>` : ""}</div>`; }).join("");
  return head + `<div class="card"><div class="bd row" style="gap:8px"><input id="fn-q" class="in" style="flex:1" placeholder="飞书链接、成片路径或版本号" value="${esc(FN.q)}" aria-label="查找定稿"><button class="btn" data-fn-search>${I("search")}查找</button></div></div>
    ${cards || `<div class="card"><div class="bd"><p class="muted">${FN.q ? "没有找到对应的定稿。" : "还没有定稿。在视频的「看成片」里审片通过，再到「发出去」里点「定稿」。"}</p></div></div>`}`;
};
document.addEventListener("click", async e => {
  const t = e.target.closest("[data-fn-open],[data-fn-search],[data-fn-link]");
  if (!t || t.closest(".drawer, .modal")) return;
  const ds = t.dataset;
  try {
    if (ds.fnOpen) { FN.open = FN.open === ds.fnOpen ? "" : ds.fnOpen; return render(); }
    if (ds.fnSearch !== undefined) { FN.q = $("#fn-q").value.trim(); FN.list = null; return render(); }
    if (ds.fnLink) { const r = await api("POST", "open-link", { url: ds.fnLink }); return toast(r.message, "external-link"); }
  } catch (er) { fail(er); }
});
document.addEventListener("keydown", e => { if (e.target.id === "fn-q" && e.key === "Enter") { FN.q = e.target.value.trim(); FN.list = null; render(); } });

const goDesk = go;
go = route => { if (route === "copy") DK.list = null; if (route === "library") LB.clips = null; if (route === "finals") FN.list = null; goDesk(route); };

function keepDraft() { const t = $("#dk-title"), x = $("#dk-text"); if (t && x) DK.draft = { for: DK.script, title: t.value, text: x.value }; }
document.addEventListener("input", e => { if (e.target.id === "dk-title" || e.target.id === "dk-text") keepDraft(); });
