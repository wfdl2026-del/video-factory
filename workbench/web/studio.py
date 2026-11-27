"""Videos in the web console: project records, footage, the one-click pipeline and videos from a written script.

Projects live in .workbench/projects.json (the file the old Tk workbench used, so projects made there show up here too).
Every model call in a job goes through the routes chosen in 模型与服务 (ai.Router), and every number the modules
expose is applied for the job (options.Options). 剪映, 飞书, 审片 and 定稿 are in handoff.py.
"""

from copy import deepcopy
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time

from .. import ai, benchmark, minimax_voice, music, options, pipeline as p, projects, publish, quick_video, scripted, shot_list
from . import catalog, environment

UPLOADS = p.DATA_HOME / "素材"
EXPORTS = p.DATA_HOME / "发布包"
MAX_UPLOAD = 8 * 1024 ** 3


# ---------- settings -> pipeline ----------
def build_options(settings):
    data = settings.raw()
    module = lambda name: settings.module_values(data, name)  # noqa: E731
    shot, understand, subtitle, cover = module("shot_list"), module("understand"), module("subtitle"), module("cover")
    enabled = [item for item in data["platforms"] if item.get("enabled")] or data["platforms"][:1]
    shops = data.get("shops") or []
    shop = next((item for item in shops if item.get("default")), shops[0] if shops else None)
    disabled = set(data["wording"]["disabled"])
    rules = tuple((item["pattern"], item["reason"]) for item in catalog.BUILTIN_RULES if item["id"] not in disabled) + \
        tuple((item["pattern"], item["reason"]) for item in data["wording"]["custom"] if item.get("enabled", True))
    edge = next((item for item in data["providers"] if item["kind"] == "edge"), {})
    return options.Options(
        list_min=shot["min_items"], list_max=shot["max_items"], item_min_seconds=shot["min_seconds"],
        item_max_seconds=shot["max_seconds"], require_result=shot["require_result"],
        tips=tuple(line.strip() for line in shot["tips"].splitlines() if line.strip()) or options.DEFAULT.tips,
        max_samples=understand["max_samples"], max_shot_ms=int(understand["max_shot_seconds"] * 1000),
        opening_lead_ms=understand["opening_lead_ms"], target_seconds=understand["target_seconds"],
        max_seconds=understand["max_seconds"], coverage=data["modules"]["coverage"]["enabled"],
        caption_font=subtitle["font"] or options.DEFAULT.caption_font, caption_size=subtitle["size"],
        caption_outline=subtitle["outline"],
        # Captions must clear every enabled platform's buttons, so use the strictest safe zone.
        safe_side=max(item["side"] for item in enabled), safe_top=max(item["top"] for item in enabled),
        caption_bottom=max(item["bottom"] for item in enabled),
        cover_min=cover["min_chars"], cover_max=cover["max_chars"],
        unclear_in_reshoot=module("coverage")["unclear_in_reshoot"],
        export_pattern=module("export")["pattern"] or options.DEFAULT.export_pattern,
        voice_speed=float(module("voice")["speed"] or 1.0),
        bgm_folder=module("bgm")["folder"] if data["modules"]["bgm"]["enabled"] else "",
        bgm_volume=module("bgm")["duck"],
        platforms=tuple(options.Platform(item["name"], item.get("tone", ""), item["title_max"], item["tags_max"],
                                         item.get("body", False), item.get("cover", "9:16")) for item in enabled),
        shop={key: shop[key] for key in ("name", "industry", "address", "visit", "points", "voice", "avoid") if shop.get(key)}
        if shop and module("copy")["use_brand"] else {},
        wording_rules=rules if data["modules"]["wording"]["enabled"] else (),
        edge_voice=edge.get("voice") or options.DEFAULT.edge_voice,
        similarity_alert=module("benchmark")["similarity_alert"],
    )


def build_router(settings, log):
    skipped = {}

    def skip(capability, reason):
        skipped.setdefault(capability, []).append(reason)
        log(f"· {reason}，这次跳过")

    def chain(capability):
        out = []
        everything = {item["id"]: item for item in settings.raw()["providers"]}
        for provider_id in settings.raw()["routes"].get(capability, []):
            if provider_id in everything and not everything[provider_id].get("enabled"):
                skip(capability, f"{everything[provider_id]['name']} 已停用")
        for provider in settings.route(capability):
            component = environment.FOR_PROVIDER.get(provider["kind"])
            if component and environment.check(environment.BY_ID[component])[0] == "missing":
                skip(capability, f"{provider['name']} 缺少{environment.BY_ID[component]['name']}")
                continue
            key = ""
            if catalog.KINDS[provider["kind"]]["key"]:
                try:
                    key = settings.keys.get(provider["id"])
                except ValueError:
                    key = ""
                if not key:
                    skip(capability, f"{provider['name']} 没有 API Key")
                    continue
            out.append((provider, key))
        return out
    return ai.Router({capability: chain(capability) for capability in ("see", "write", "voice", "video", "asr")},
                     log, skipped)


def running(settings, job):
    """Context for a job: options applied, model calls routed, MiniMax key available to the voice code."""
    router = build_router(settings, job.log)
    minimax_key = next((key for provider, key in router.routes.get("voice", []) if provider["kind"] == "minimax"), "")

    class Context:
        def __enter__(self):
            # The options lock serialises jobs, so the key is set only once this job holds it and cleared
            # before it lets go: a job waiting for the lock cannot have its key cleared by the one ahead.
            self.options = options.applied(build_options(settings))
            self.options.__enter__()
            self.key = minimax_voice.KEY_OVERRIDE.set(minimax_key or None)
            self.routed = ai.installed(router)
            self.routed.__enter__()
            return router

        def __exit__(self, *exc):
            try:
                self.routed.__exit__(*exc)
            finally:
                minimax_voice.KEY_OVERRIDE.reset(self.key)
                self.options.__exit__(*exc)
    return Context()


# ---------- projects ----------
def library():
    return projects.Projects()


def summary(identifier, record):
    result = quick_video.existing_result(record)
    status = "draft"
    if result:
        status = "reshoot" if quick_video.needs_reshoot(result) else "ready"
        if record.get("web_review", {}).get("signature") == result["signature"]:
            status = "approved"
        if record.get("web_exported"):
            status = "exported"
        if record.get("web_final", {}).get("signature") == result["signature"]:
            status = "final"
        if (record.get("quick_delivery") or {}).get("sha256"):
            status = "delivered"
    elif record.get("assets"):
        status = "footage"
    elif record.get("shot_list"):
        status = "planned"
    return {"id": identifier, "title": record.get("title") or "短视频项目", "topic": record.get("quick_topic", "") or
            (record.get("script") or {}).get("title", ""), "mode": mode(record),
            "status": status, "clips": len([item for item in record.get("assets", []) if not item.get("quick_cut")]),
            "duration": result["duration"] if result else None, "cover": cover_image(result) if result else "",
            "updated": record.get("web_updated") or 0}


def mode(record):
    """"ai": the model writes the narration from the footage; "script": a person's lines, the model picks pictures."""
    return "script" if record.get("mode") == "script" else "ai"


def cover_image(result):
    """A picture for the video card: the shot the copywriter chose for the cover, else the first frame."""
    folder = Path(result["video"]).parent
    plan, copy = result.get("plan") or [], result.get("publish") or {}
    beat = copy.get("cover_beat") or 0
    if 1 <= beat <= len(plan) and (folder / "候选镜头" / f"{plan[beat - 1]['shot']}.jpg").is_file():
        return str(folder / "候选镜头" / f"{plan[beat - 1]['shot']}.jpg")
    frame = folder / "frames" / "0001.jpg"
    return str(frame) if frame.is_file() else ""


def detail(identifier, record):
    out = summary(identifier, record)
    out["shot_list"] = record.get("shot_list")
    out["shot_list_text"] = shot_list.text(record["shot_list"]) if record.get("shot_list") else ""
    out["list_applies"] = shot_list.applies(record.get("shot_list"), record.get("quick_topic", ""))
    out["assets"] = [{"path": item["path"], "name": item["name"], "seconds": item["seconds"]}
                     for item in record.get("assets", []) if not item.get("quick_cut")]
    out["shortage"] = record.get("quick_shortage")
    out["template"] = record.get("template")
    out["selection"] = record.get("quick_selection")
    out["script"] = record.get("script")
    out["restored"] = bool(record.get("restored"))
    result = quick_video.existing_result(record)
    if result:
        folder = Path(result["video"]).parent
        candidates = {}
        try:
            candidates, _ = quick_video.load_candidates(result)
        except (ValueError, OSError):   # a moved original, or a video the old workbench made without candidates
            pass
        out["result"] = {
            "video": result["video"], "title": result["title"], "duration": result["duration"], "voice": result["voice"],
            "missing": result["missing"], "plan": result.get("plan", []), "checklist": result.get("checklist", []),
            "selection": result.get("selection"), "similarity": result.get("similarity"), "scripted": bool(result.get("scripted")),
            "signature": result["signature"],
            "template": result.get("template", ""),
            "unclear": quick_video.reshoot_unclear(result), "summary": shot_list.summary(result.get("checklist") or []),
            "publish": result.get("publish"), "publish_error": result.get("publish_error", ""),
            "wording": result.get("wording", []), "services": result.get("services", []), "folder": str(folder),
            "timeline": timeline(folder), "exported": record.get("web_exported", ""),
            "candidates": [{"id": key, "phase": item["phase"], "action": item["action"], "description": item["description"],
                            "image": str(folder / "候选镜头" / f"{key}.jpg"), "budget": quick_video.shot_budget(candidates, key, False)}
                           for key, item in candidates.items()],
        }
    return out


def timeline(folder):
    """Start and end second of each sentence in the finished video, from its production list."""
    try:
        clips = json.loads((folder / "制作清单.json").read_text(encoding="utf-8"))["clips"]
    except (OSError, ValueError, KeyError):
        return []
    return [[round(clip["start_frame"] / p.FPS, 2), round(clip["end_frame"] / p.FPS, 2)] for clip in clips]


PROJECTS_LOCK = threading.RLock()


def change(identifier, update):
    """Apply update(record) to the latest saved projects file and save it. One change at a time, so two jobs that
    finish together (videos generated side by side) cannot overwrite each other's record."""
    with PROJECTS_LOCK:
        shelf = library()
        if identifier not in shelf.entries:
            raise ValueError("没有这个视频项目。")
        record = shelf.entries[identifier]
        result = update(record)
        record["web_updated"] = time.time()
        shelf.save()
        return result


def create(title):
    with PROJECTS_LOCK:
        shelf = library()
        previous = shelf.entries.get(shelf.active, {})
        record = projects.new_project(title.strip()[:40] or "新视频", previous)
        record["web_updated"] = time.time()
        return shelf.add(record)


def edit(identifier, values):
    def update(record):
        if "title" in values:
            title = " ".join(str(values["title"]).split())[:40]
            if not title:
                raise ValueError("标题不能为空。")
            record["title"] = title
        if "topic" in values:
            topic = " ".join(str(values["topic"]).split())
            if len(topic) > 240:
                raise ValueError("主题最多 240 字，用一句话说清楚就好。")
            record["quick_topic"] = topic
        if "bgm" in values:
            choice = str(values["bgm"] or music.AUTO)
            if choice not in (music.AUTO, music.NONE) and ("/" in choice or "\\" in choice or len(choice) > 200):
                raise ValueError("背景音乐只能从曲库里选。")
            record["bgm"] = choice
        if "mode" in values:
            record["mode"] = "script" if values["mode"] == "script" else "ai"
        if "script" in values:
            given = values["script"] or {}
            lines = given.get("lines") or []
            if isinstance(lines, str):
                lines = lines.splitlines()
            kept = record.get("script") or {}
            record["script"] = {"title": " ".join(str(given.get("title", kept.get("title", ""))).split())[:40],
                                "lines": script_lines(lines, kept), **({"source": kept["source"]} if kept.get("source") else {})}
            record["mode"] = "script"
        if "template" in values:
            chosen = str(values["template"] or "")
            if not chosen:
                record.pop("template", None)
            elif chosen != (record.get("template") or {}).get("id"):
                record["template"] = benchmark.snapshot(benchmark.template(chosen))
                benchmark.count_use(chosen)
    change(identifier, update)


def script_lines(lines, kept):
    """Typed lines; one retyped word for word keeps the evidence 文案库 checked it against (the page never sends any)."""
    checked = {item["text"]: item for item in kept.get("lines", [])}
    texts = [quick_video.tidy(str(item.get("text", "") if isinstance(item, dict) else item)) for item in lines]
    texts = [text for text in texts if text]
    return scripted.clean_lines([checked.get(text) or {"text": text} for text in texts]) if texts else []


def add_assets(identifier, paths):
    added, errors = 0, []
    infos = []
    for path in paths:
        try:
            infos.append(p.clip_info(path))
        except (ValueError, OSError) as error:
            errors.append(str(error).splitlines()[0])

    def update(record):
        nonlocal added
        known = {item["path"] for item in record["assets"]}
        for info in infos:
            if info["path"] not in known:
                record["assets"].append(info)
                known.add(info["path"])
                added += 1
    change(identifier, update)
    return added, errors


def remove_asset(identifier, path):
    change(identifier, lambda record: record.__setitem__("assets", [item for item in record["assets"] if item["path"] != path]))


def upload_target(identifier, name):
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(name).name).strip(" .") or "素材.mp4"
    if Path(clean).suffix.lower() not in p.VIDEO_TYPES:
        raise ValueError(f"请选择常见的视频文件：{clean}")
    folder = UPLOADS / identifier
    folder.mkdir(parents=True, exist_ok=True)
    target, number = folder / clean, 2
    while target.exists():
        target = folder / f"{Path(clean).stem}-{number}{Path(clean).suffix}"
        number += 1
    return target


def pick_files():
    """A native file dialog on this computer (the page cannot see file paths). Runs in its own process."""
    script = ("import json, tkinter as tk; from tkinter import filedialog; root = tk.Tk(); root.withdraw(); "
              "root.attributes('-topmost', True); "
              f"print(json.dumps(list(filedialog.askopenfilenames(title='选择实拍视频', filetypes=[('视频', '{' '.join('*' + s for s in sorted(p.VIDEO_TYPES))}'), ('全部文件', '*.*')]))))")
    try:
        output = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True, timeout=900).stdout
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f"打不开选择文件的窗口：{error}") from None
    try:
        return json.loads(output.strip().splitlines()[-1]) if output.strip() else []
    except ValueError:
        raise ValueError("选择文件的窗口没有返回结果。") from None


# ---------- jobs ----------
def topic_of(record):
    """What the video is about: the sentence typed in step 1, else a written script's title."""
    return (record.get("quick_topic", "") or (record.get("script") or {}).get("title", "")).strip()


def make_shot_list(settings, identifier, job):
    record = library().entries.get(identifier) or {}
    topic = topic_of(record)
    lines = [item["text"] for item in (record.get("script") or {}).get("lines", [])] if mode(record) == "script" else None
    if mode(record) == "script" and not lines:
        raise ValueError("先写好旁白，一行一句。")
    if not topic and lines:
        topic = lines[0]
    if not topic:
        raise ValueError("先写一句这条视频想讲什么。")
    with running(settings, job) as router:
        job.progress("正在写拍摄清单…", 20)
        listing = shot_list.make(router, topic, record.get("template"), script=lines)
    change(identifier, lambda record: record.__setitem__("shot_list", listing))
    return {"items": len(listing["items"]), "services": router.summary()}


def generate(settings, identifier, job):
    record = library().entries.get(identifier)
    if record is None:
        raise ValueError("没有这个视频项目。")
    topic = topic_of(record)
    written = mode(record) == "script"
    if written and not (record.get("script") or {}).get("lines"):
        raise ValueError("先在第一步写好旁白，一行一句。")
    if not written and not topic:
        raise ValueError("先在第一步写一句这条视频想讲什么。")
    if not [item for item in record["assets"] if not item.get("quick_cut")]:
        raise ValueError("先在第二步放入拍好的视频。")
    environment.require("ffmpeg")
    project = deepcopy(record)
    steps = ("读取", "逐秒看素材", "对照拍摄清单", "写旁白", "切出", "合成第", "对齐", "准备镜头", "合成 MP4", "写各平台")
    with running(settings, job) as router:
        def progress(note):
            done = next((index for index, word in enumerate(steps) if word in note), None)
            job.progress(note, 5 + (done or 0) * 9)
        try:
            if written and record.get("restored") and record.get("rows") and not quick_video.existing_result(record):
                result, _ = scripted.from_rows(project, progress)
            elif written:
                result, _ = scripted.make(project, record["script"], progress)
            else:
                result, _ = quick_video.make(project, topic, progress)
        except quick_video.PlanError as error:
            # Kept on the project so the footage step shows what to film next and why each clip was or was not
            # used, not only the job bar.
            short = isinstance(error, quick_video.Shortage)

            def keep(record):
                record["quick_selection"] = error.selection
                if short:
                    record["quick_shortage"] = {"note": str(error), "at": time.time()}
            change(identifier, keep)
            if short:
                raise ValueError("素材还不够做成一条完整的短片，要补拍的画面和每段素材的选片情况已列在「放素材」里。") from error
            raise
    return finish(identifier, project, result, router)


def remake(settings, identifier, edits, job):
    record = library().entries.get(identifier)
    result = quick_video.existing_result(record or {})
    if not result:
        raise ValueError("这条视频还没有生成过。")
    candidates, _ = quick_video.load_candidates(result)
    for edit_ in edits:
        if edit_.get("shot") not in candidates:
            raise ValueError("有一句用的镜头已经不存在，请重新选择。")
    project = deepcopy(record)
    with running(settings, job) as router:
        fresh, _ = quick_video.remake(project, result, [{"shot": item["shot"], "line": str(item["line"])} for item in edits],
                                      lambda note: job.progress(note))
    return finish(identifier, project, fresh, router)


def finish(identifier, project, result, router):
    result["services"] = router.summary()
    record_file = Path(result["video"]).parent / "一键成片.json"
    try:
        saved = json.loads(record_file.read_text(encoding="utf-8"))
        saved["services"] = result["services"]
        p.write_json(record_file, saved)
    except (OSError, ValueError):
        pass

    def update(record):
        # Footage added or removed while the job ran stays as the person left it; only the cuts this run made
        # replace the earlier run's cuts.
        footage = [item for item in record["assets"] if not item.get("quick_cut")]
        cuts = [item for item in project["assets"] if item.get("quick_cut")]
        record["assets"] = footage + cuts
        record.update({key: project[key] for key in ("rows", "title", "voice_provider") if key in project})
        record.update(quick_result=result, quick_delivery={}, web_exported="")
        if result.get("scripted") and mode(record) == "script":
            # Lines changed on the result page are the script from now on.
            record.setdefault("script", {})["lines"] = [{"text": item["line"], **({"review": item["review"]} if item.get("review") else {})}
                                                        for item in result.get("plan", [])]
        # Everything about the previous MP4 goes: the music can change without the lines or shots changing.
        for key in ("quick_shortage", "quick_selection", "review_notes", "web_review", "web_draft", "web_jianying", "gdrive_delivery"):
            record.pop(key, None)
    change(identifier, update)
    return {"video": result["video"], "duration": result["duration"], "services": result["services"]}


def blocked_wording(settings, result):
    """违规词检查 set to 不改不让导出: the export and every upload stop while the cut still has flagged phrases."""
    if settings.module_values(settings.raw(), "wording")["mode"] != "block" or not settings.raw()["modules"]["wording"]["enabled"]:
        return
    found = result.get("wording") or []
    if found:
        raise ValueError(f"还有 {len(found)} 处疑似违规说法（{'；'.join(found[:3])}）。「违规词检查」设成了不改不让导出："
                         "在「看成片」里把这些句子改掉重新生成，或在「功能模块」里改成只提醒。")


def export(settings, identifier, folder=""):
    from . import handoff

    record = library().entries.get(identifier)
    result = quick_video.existing_result(record or {})
    if not result:
        raise ValueError("这条视频还没有生成过。")
    blocked_wording(settings, result)
    video, _ = handoff.deliverable(record, result)
    default = settings.module("export")[1]["folder"]
    parent = Path(folder or default or EXPORTS)
    parent.mkdir(parents=True, exist_ok=True)
    with options.applied(build_options(settings)):
        target = publish.export(result, parent, video)
    change(identifier, lambda record: record.__setitem__("web_exported", str(target)))
    return str(target)


def open_folder(path):
    path = Path(path)
    if not path.exists():
        raise ValueError("这个文件夹已经不在了。")
    if os.name == "nt":
        os.startfile(path)  # noqa: S606 - opening a folder the user just exported in Explorer
        return "已在资源管理器里打开。"
    opener = shutil.which("xdg-open")
    if opener:
        subprocess.Popen([opener, str(path)])
    return f"文件夹位置：{path}"


def media_roots():
    return [p.OUTPUT.resolve(), UPLOADS.resolve(), (p.STATE / "thumbs").resolve(), benchmark.benchmark_root().resolve(),
            (p.STATE / "segments").resolve()]


def asset_thumb(path):
    return p.thumbnail(p.clip_info(path))
