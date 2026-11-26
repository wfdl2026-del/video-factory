/* 视频项目: the four-step video workspace. Shares helpers and state with app.js (loaded first). */
"use strict";

const SV = { id: "", data: null, step: 0, beats: null, platform: "", job: null, uploads: [] };
const STATUS = { draft: ["", "草稿"], planned: ["info", "清单已出，等素材"], footage: ["info", "素材已放好"], ready: ["ok", "可以发"], reshoot: ["warn", "建议补拍"], exported: ["ok", "已导出"] };
const ROLE_BADGE = { 开场: "acc", 结果: "ok" };
const tc = s => `${String(Math.floor(s / 60)).padStart(2, "0")}:${(s % 60).toFixed(1).padStart(4, "0")}`;
const spoken = t => t.replace(/[\s，。！？、；：“”‘’（）,.!?;:'"()-]/g, "").length;
delete PLANNED.projects; delete PLANNED.queue;

/* ---------- list ---------- */
let LIST = null;
PAGES.projects = () => {
  if (!LIST) { api("GET", "projects").then(r => { LIST = r.projects; render(); }).catch(fail); return phead("视频项目", "") + `<p class="muted">正在读取…</p>`; }
  const cards = LIST.map(v => { const [k, t] = STATUS[v.status] || STATUS.draft;
    return `<button class="vcard" data-sv-open="${v.id}"><div class="pv">${v.cover ? `<img src="${esc(v.cover)}" alt="">` : `<div class="empty">${I("file-video")}<br>${v.clips ? v.clips + " 段素材" : "还没有画面"}</div>`}
      <span class="st">${v.busy ? badge("acc", "处理中") : badge(k, t)}</span>${v.duration ? `<span class="len">${v.duration.toFixed(1)}s</span>` : ""}</div>
      <div class="ct"><h3>${esc(v.title)}</h3><p class="small muted">${esc(v.topic || "还没写主题")}</p><div class="meta"><span>${v.clips} 段素材</span><span>${v.updated ? new Date(v.updated * 1000).toLocaleDateString() : ""}</span></div></div></button>`; }).join("");
  return phead("视频项目", "每条视频按四步做：拍什么、放素材、看成片、发出去。和原工作台用的是同一份项目记录。", `<button class="btn primary" data-sv-new>${I("plus")}新建视频</button>`) +
    `<div class="vgrid"><button class="vcard" data-sv-new style="border-style:dashed;align-items:center;justify-content:center;min-height:260px;gap:10px;color:var(--muted)"><span class="ico acc">${I("plus")}</span><b>新建视频</b></button>${cards}</div>`;
};

/* ---------- workspace ---------- */
async function openProject(id, step) {
  SV.id = id; SV.data = null; SV.beats = null; SV.step = step || 0;
  UI.route = "project"; try { history.replaceState(null, "", "#project-" + id); } catch (e) { /* ignore */ }
  render();
  await loadProject();
}
async function loadProject() {
  try { SV.data = await api("GET", "projects/" + SV.id); } catch (e) { return fail(e); }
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
  const states = [d.shot_list ? `清单 ${d.shot_list.items.length} 条` : d.topic ? "可以出清单" : "写一句主题", d.assets.length ? `${d.assets.length} 段素材` : "还没放素材",
    r ? `${r.duration.toFixed(1)} 秒 · ${r.missing || r.unclear.length ? "建议补拍" : "可以发"}` : "还没生成", r ? (r.exported ? "已导出" : "还没导出") : "—"];
  const done = [!!d.shot_list || !!d.topic, d.assets.length > 0, !!r, !!(r && r.exported)];
  const steps = ["拍什么", "放素材", "看成片", "发出去"].map((n, i) => `<button class="stp ${done[i] && SV.step !== i + 1 ? "done" : ""}" data-sv-step="${i + 1}" ${SV.step === i + 1 ? 'aria-current="step"' : ""}><span class="n">${done[i] && SV.step !== i + 1 ? "✓" : i + 1}</span><span class="nm">${n}</span><span class="sv">${esc(states[i])}</span></button>`).join("");
  return `<div class="phead"><div><div class="crumb"><a href="#projects" data-go="projects" style="color:inherit">视频项目</a>${I("chevron-right")}<span>${esc(d.title)}</span></div>
      <input id="sv-title" class="in" value="${esc(d.title)}" aria-label="视频标题" style="font-size:20px;font-weight:700;height:40px;border-color:transparent;padding:0;background:transparent;min-width:320px"></div>
    <div class="actions"><button class="btn" data-sv-legacy>${I("scissors")}剪映精修 / 飞书交付</button></div></div>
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
    if (j.status === "done") { toast(j.title + "完成"); if (j.kind === "generate") SV.step = 3; }
    await loadProject();
  };
  tick();
}

/* step 1 */
function stepPlan() {
  const d = SV.data, items = d.shot_list ? d.shot_list.items : [];
  const list = items.length ? items.map(i => `<div class="shot"><span class="k">${String(i.number).padStart(2, "0")}</span><div class="row" style="gap:6px">${badge(ROLE_BADGE[i.role] || "", i.role)}<span class="badge">${esc(i.framing)}</span><span class="badge mono">≥ ${i.seconds}s</span></div><span></span><p class="w" style="grid-column:2/4">${esc(i.what)}</p><p class="h">${I("video")} ${esc(i.how)}</p></div>`).join("")
    : `<div class="bd"><p class="muted">写好主题后点「出拍摄清单」。清单按成片顺序列出要拍的画面，每条写拍什么、景别、至少几秒、怎么拍。已经拍好了可以跳过这一步。</p></div>`;
  return `<div class="split">
    <div class="card"><div class="hd"><div class="t"><h2>拍摄清单</h2>${items.length ? badge(d.list_applies ? "" : "warn", d.list_applies ? `${items.length} 条` : "主题改过了，生成时不会对照这份清单") : ""}</div>
      ${items.length ? `<button class="btn sm" data-sv-copylist>${I("smartphone")}复制，发到手机</button>` : ""}</div>${list}</div>
    <div class="stack"><div class="card"><div class="hd"><h2>这条视频想讲什么？</h2></div><div class="bd stack">
      <textarea id="sv-topic" class="ta" rows="3" placeholder="例如：我们理发店给男顾客剪一款清爽短发">${esc(d.topic)}</textarea>
      <span class="small muted">一句话写清在哪儿、给谁、做什么。门店资料在「品牌与门店」里，写文案时自动带上。</span>
      <button class="btn ${items.length ? "" : "primary"}" data-sv-makelist ${SV.job && SV.job.status === "running" ? "disabled" : ""}>${I("sparkles")}${items.length ? "按主题重出清单" : "出拍摄清单"}</button>
      <p class="small muted">用「${esc(routeName("write"))}」写清单${d.template ? `，按模板「${esc(d.template.name)}」的结构` : ""}。</p></div></div>
      ${typeof templatePicker === "function" ? templatePicker() : ""}
      <button class="btn primary" data-sv-step="2">${items.length ? "拍好了，放素材" : "已经拍好了，放素材"} ${I("arrow-right")}</button></div></div>`;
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
    <div class="row"><button class="btn sm" data-sv-pick>${I("folder-open")}从电脑里选（不复制，直接用原文件）</button></div>
    ${up}
    ${shortageCard()}
    ${d.result ? "" : selectionCard(d.selection, true)}
    ${d.assets.length ? `<div class="card"><div class="hd"><h2>已放入 ${d.assets.length} 段</h2><span class="small muted">共 ${Math.round(total)} 秒</span></div><div class="bd"><div class="clips">${d.assets.map(a => `<div class="clip"><div class="th"><img src="${esc(a.thumb)}" alt="" loading="lazy"></div><div class="mt"><span title="${esc(a.path)}">${esc(a.name)}</span><span class="mono muted">${a.seconds.toFixed(1)}s</span></div><button class="x" data-sv-rm="${esc(a.path)}" aria-label="移除">${I("x")}</button></div>`).join("")}</div></div></div>` : ""}
  </div>
  <div class="card"><div class="hd"><h2>生成</h2></div><div class="bd stack">
    <div class="facts"><div><b>${d.assets.length}</b><span>段素材</span></div><div><b>${Math.round(total)}s</b><span>总时长</span></div><div><b>${d.shot_list && d.list_applies ? d.shot_list.items.length : "—"}</b><span>条清单</span></div></div>
    <table class="t small"><tbody>${[["see", "看素材、写旁白"], ["write", "清单和发布文案"], ["voice", "配音"]].map(([c, n]) => `<tr><td class="muted">${n}</td><td>${esc(routeName(c))}</td></tr>`).join("")}</tbody></table>
    <p class="small muted">箭头后面是备用：首选不可用时自动换，并记下原因。在「模型与服务」里改。</p>
    <button class="btn primary lg" data-sv-generate ${d.assets.length && d.topic && !(SV.job && SV.job.status === "running") ? "" : "disabled"}>${I("wand-sparkles")}生成视频</button>
    ${d.topic ? "" : `<p class="small" style="color:var(--warn)">先在第一步写主题。</p>`}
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
  const beats = SV.beats.map((b, i) => { const c = cand[b.shot] || {}, len = spoken(b.line), budget = c.budget || 99;
    return `<div class="beat" data-beat="${i}"><button class="fr" data-sv-seek="${i}" aria-label="从第 ${i + 1} 句播放"><img src="${esc(c.image || "")}" alt="" loading="lazy"><span class="pl">${I("play")}</span></button>
      <div class="stack" style="gap:6px"><div class="tp"><b style="color:var(--ink)">第 ${i + 1} 句</b>${b.t ? `<span class="mono">${tc(b.t[0])}–${tc(b.t[1])}</span>` : ""}<span class="badge">${esc(c.action || b.shot)}</span><span class="cnt mono ${len > budget ? "over" : ""}" data-sv-cnt="${i}">${len}/${budget} 字</span></div>
        <textarea class="ta" rows="2" data-sv-line="${i}" aria-label="第 ${i + 1} 句旁白">${esc(b.line)}</textarea>
        <div class="row" style="gap:6px"><button class="btn sm" data-sv-swap="${i}">${I("replace")}换镜头</button><button class="btn sm" data-sv-up="${i}" ${i ? "" : "disabled"}>${I("arrow-up")}上移</button><button class="btn sm" data-sv-del="${i}">${I("trash-2")}删除</button></div></div></div>`; }).join("");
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
      <div class="card"><div class="hd"><div class="t"><h2>旁白和镜头</h2><span class="small muted">没改的句子沿用原来的配音和画面</span></div></div>${beats}</div>
      ${dirty ? `<div class="changed"><span>${I("pencil")} 有修改</span><div class="actions"><button class="btn sm" data-sv-undo>撤销</button><button class="btn primary sm" data-sv-remake>${I("refresh-cw")}按修改重新生成</button></div></div>`
        : `<div class="row" style="justify-content:flex-end"><button class="btn primary" data-sv-step="4">满意了，准备发布 ${I("arrow-right")}</button></div>`}
      ${selectionCard(r.selection, false)}
      ${services ? `<div class="card"><div class="hd"><h2>这次用到的服务</h2><button class="btn ghost sm" data-go="models">${I("settings-2")}模型与服务</button></div>${services}</div>` : ""}
    </div></div>`;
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
      <div class="card"><div class="hd"><h2>精修和交付</h2></div><div class="bd stack"><p class="small muted">剪映草稿精修、飞书交付还在原工作台里做。点下面会在原工作台打开这条视频。</p><button class="btn" data-sv-legacy>${I("scissors")}在原工作台打开</button></div></div></div></div>`;
}

/* ---------- events ---------- */
document.addEventListener("click", async e => {
  const t = e.target.closest("[data-sv-open],[data-sv-new],[data-sv-step],[data-sv-legacy],[data-sv-jobclose],[data-sv-copylist],[data-sv-makelist],[data-sv-pick],[data-sv-rm],[data-sv-generate],[data-sv-seek],[data-sv-swap],[data-sv-up],[data-sv-del],[data-sv-undo],[data-sv-remake],[data-sv-tab],[data-sv-copyp],[data-sv-export],[data-sv-openfolder]");
  if (!t || t.closest(".drawer, .modal")) return;
  const ds = t.dataset;
  try {
    if (ds.svOpen) return openProject(ds.svOpen);
    if (ds.svNew !== undefined) { const r = await api("POST", "projects", { title: "新视频" }); LIST = null; return openProject(r.id, 1); }
    if (ds.svStep) { SV.step = +ds.svStep; return render(); }
    if (ds.svLegacy !== undefined) { const r = await api("POST", `projects/${SV.id}/legacy`); return toast(r.message, "app-window"); }
    if (ds.svJobclose !== undefined) { SV.job = null; return render(); }
    if (ds.svCopylist !== undefined) { await navigator.clipboard.writeText(SV.data.shot_list_text); return toast("清单已复制，粘贴到微信发给拍摄的同事"); }
    if (ds.svMakelist !== undefined) { await saveTopic(); if (!SV.data.topic) return toast("先写一句这条视频想讲什么", "info"); const r = await api("POST", `projects/${SV.id}/shot-list`); return watch(r.job); }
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
document.addEventListener("change", e => { if (e.target.id === "sv-files") uploadFiles(e.target.files); });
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
