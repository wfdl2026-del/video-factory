"""After the cut: 审片, 定稿, 剪映 fine-tuning and 飞书 delivery, one video or several at a time.

These used to live in the old Tk workbench (removed in the release round) (制作与审片, 交付归档, 剪映草稿, 飞书交付, 批量交付). Here they work on the
video the web pipeline made:

- 审片: a note per sentence (待补拍, 需修改, 已处理). The current version can be approved once no note is open;
  any regeneration clears the notes and the approval, because they were about another cut.
- 剪映: a three-track draft (picture, captions, voice) of exactly this cut, opened in 剪映 to fine-tune. The version
  exported from 剪映 (automatically on Windows, or picked by hand) can replace the workbench MP4 for delivery.
- 定稿: an approved version is frozen with its production list, the checked script and one use per shot.
- 飞书: the chosen MP4 (the frozen one after 定稿) goes to a Feishu folder; the receipt is reused when the same
  file already went to the same folder.
"""

from copy import deepcopy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import time

from .. import archive, delivery, feishu_more, gdrive, jianying_export, pipeline as p, quick_video
from . import copybook, environment, studio

ISSUES = {"": "未标记", "reshoot": "待补拍", "revise": "需修改", "resolved": "已处理"}
OPEN_ISSUES = {"reshoot", "revise"}


def current(identifier):
    record = studio.library().entries.get(identifier)
    if record is None:
        raise ValueError("没有这个视频项目。")
    result = quick_video.existing_result(record)
    if not result:
        raise ValueError("这条视频还没有生成过。")
    return record, result


def folder_of(result):
    return Path(result["video"]).parent


# ---------- 审片 ----------
def notes(record, result):
    """The per-sentence notes for this version, as a list aligned with the sentences."""
    saved = record.get("review_notes") or {}
    if saved.get("signature") != result["signature"]:
        saved = {}
    return [saved.get("items", {}).get(str(number), {"kind": "", "text": ""}) for number in range(1, len(result["plan"]) + 1)]


def open_issues(record, result):
    return [number for number, note in enumerate(notes(record, result), 1) if note["kind"] in OPEN_ISSUES]


def set_note(identifier, number, kind, text):
    if kind not in ISSUES:
        raise ValueError("审片标记只能是待补拍、需修改、已处理或不标记。")
    text = " ".join(str(text).split())[:200]

    def update(record):
        result = quick_video.existing_result(record)
        if not result:
            raise ValueError("这条视频还没有生成过。")
        if not 1 <= number <= len(result["plan"]):
            raise ValueError("没有这一句。")
        saved = record.get("review_notes") or {}
        if saved.get("signature") != result["signature"]:
            saved = {"signature": result["signature"], "items": {}}
        if kind or text:
            saved["items"][str(number)] = {"kind": kind, "text": text}
        else:
            saved["items"].pop(str(number), None)
        record["review_notes"] = saved
        # A new open note withdraws an earlier approval of this version.
        if kind in OPEN_ISSUES and (record.get("web_review") or {}).get("signature") == result["signature"]:
            record.pop("web_review", None)
    studio.change(identifier, update)


def approve(identifier):
    def update(record):
        result = quick_video.existing_result(record)
        if not result:
            raise ValueError("这条视频还没有生成过。")
        pending = open_issues(record, result)
        if pending:
            raise ValueError(f"第 {'、'.join(map(str, pending))} 句还标着待补拍或需修改。处理好（改完重新生成，或标成已处理）再通过。")
        record["web_review"] = {"signature": result["signature"], "approved_at": now(),
                                "notes": [{"line": number, **note} for number, note in enumerate(notes(record, result), 1) if note["kind"] or note["text"]]}
    studio.change(identifier, update)


def withdraw(identifier):
    def update(record):
        if (record.get("web_final") or {}).get("signature") == (record.get("quick_result") or {}).get("signature"):
            raise ValueError("这一版已经定稿，不能撤回审片通过。要改就重新生成新的一版。")
        record.pop("web_review", None)
    studio.change(identifier, update)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def review_state(record, result):
    approval = record.get("web_review") or {}
    final = record.get("web_final") or {}
    return {"approved": approval.get("signature") == result["signature"], "approved_at": approval.get("approved_at", ""),
            "final": final.get("signature") == result["signature"], "final_record": final.get("path", ""),
            "notes": notes(record, result), "open": open_issues(record, result)}


# ---------- which file goes out ----------
def deliverable(record, result):
    """The MP4 that is delivered: the frozen copy after 定稿, else 剪映's export when chosen, else the workbench cut."""
    final = record.get("web_final") or {}
    if final.get("signature") == result["signature"]:
        frozen = archive.read_path(Path(final["path"]))
        if frozen and Path(frozen["export_path"]).is_file():
            return Path(frozen["export_path"]), "定稿"
    edited = record.get("web_jianying") or {}
    if edited.get("signature") == result["signature"] and edited.get("use") and Path(edited["video"]).is_file():
        return Path(edited["video"]), "剪映精修版"
    return Path(result["video"]), "工作台成片"


def choose_version(identifier, use_jianying):
    def update(record):
        result = quick_video.existing_result(record)
        edited = record.get("web_jianying") or {}
        if use_jianying and not (result and edited.get("signature") == result["signature"] and Path(edited.get("video", "")).is_file()):
            raise ValueError("还没有这一版的剪映精修成片。")
        if (record.get("web_final") or {}).get("signature") == (result or {}).get("signature"):
            raise ValueError("这一版已经定稿，交付的是定稿时的那个文件。")
        if edited:
            edited["use"] = bool(use_jianying)
    studio.change(identifier, update)


# ---------- 定稿 ----------
def finalize(identifier):
    record, result = current(identifier)
    state = review_state(record, result)
    if not state["approved"]:
        raise ValueError("先在「看成片」里审片通过，再定稿。")
    video, _ = deliverable(record, result)
    scripts = copybook.records_for(record)
    frozen = archive.finalize_result(folder_of(result), result["title"], video, record["web_review"], scripts,
                                     result["signature"])
    path, _ = archive.result_paths(folder_of(result), result["title"])

    def update(record):
        record["web_final"] = {"signature": result["signature"], "path": str(path), "at": frozen["finalized_at"]}
    studio.change(identifier, update)
    return {"shots": len(frozen["shots"]), "video": frozen["export_path"]}


# ---------- 剪映 ----------
def draft_root(settings):
    values = settings.module_values(settings.raw(), "jianying")
    if values.get("draft_root"):
        return Path(values["draft_root"])
    if os.name == "nt":
        return p.default_draft_root()
    return None


def prepared(record, result):
    """The production of this exact cut, for 剪映. The title may have been renamed since; the cut has not."""
    project = deepcopy(record)
    manifest = json.loads((folder_of(result) / "制作清单.json").read_text(encoding="utf-8"))
    project["title"] = manifest.get("project", project["title"])
    return project, quick_video.prepared_result(project, result)


def make_draft(settings, identifier, job):
    enabled, _ = settings.module("jianying")
    if not enabled:
        raise ValueError("「剪映草稿」模块已关闭，请在「功能模块」里打开。")
    environment.require("jianying_draft")
    root = draft_root(settings)
    if not root or not root.is_dir():
        raise ValueError("找不到剪映的草稿目录。先打开一次剪映，或在「功能模块 → 剪映草稿」里填草稿目录。")
    record, result = current(identifier)
    with studio.running(settings, job):
        project, ready = prepared(record, result)
        job.progress("正在准备剪映草稿…", 10)
        draft = p.export_draft(project, ready, root, lambda note: job.progress(note), music=result.get("music"))
    if os.name != "nt":
        # Registering in 剪映's draft list needs 剪映 on Windows; the folder itself is complete.
        draft["warning"] = "这台电脑不是 Windows，草稿没有登记进剪映的草稿列表；把这个文件夹拷到装了剪映的电脑的草稿目录里就能打开。"
    draft = {**draft, "signature": result["signature"]}
    studio.change(identifier, lambda record: record.__setitem__("web_draft", draft))
    return {"draft": draft["name"], "warning": draft.get("warning", "")}


def current_draft(record, result):
    draft = record.get("web_draft") or {}
    if draft.get("signature") == result["signature"] and (Path(draft.get("draft", "")) / "draft_info.json").is_file():
        return draft
    return None


def editor():
    if os.name != "nt":
        raise ValueError("剪映只在 Windows 上能打开。")
    path = p.known_editor()
    if not path:
        raise environment.MissingComponent("jianying", "没有找到剪映专业版。装好剪映后再试，或在「运行环境」里查看。")
    return path


def open_in_editor(identifier, job):
    record, result = current(identifier)
    draft = current_draft(record, result)
    if not draft:
        raise ValueError("先生成这一版的剪映草稿。")
    path = editor()
    job.progress("正在打开剪映并定位到这份草稿…", 20)
    jianying_export.open_draft(draft, path, job.cancelled, lambda note: job.progress(note))
    return {"draft": draft["name"]}


def export_from_editor(identifier, job):
    """Let 剪映 export the fine-tuned draft (Windows: drives 剪映's export dialog, as the old workbench did)."""
    record, result = current(identifier)
    draft = current_draft(record, result)
    if not draft:
        raise ValueError("先生成这一版的剪映草稿，在剪映里改好并保存。")
    editor()
    job.progress("正在让剪映导出精修版，导出期间请不要操作剪映窗口…", 10)
    rendered, _, _ = delivery.render_video(draft, job.cancelled, lambda note: job.progress(note),
                                           on_render_started=lambda pid: job.progress("剪映开始导出，正在等待成片…"))
    keep_edited(identifier, result, rendered)
    return {"video": str(rendered)}


def keep_edited(identifier, result, video):
    video = Path(video).resolve()
    p.clip_info(video)
    edited = {"signature": result["signature"], "video": str(video), "sha256": p.file_hash(video), "at": time.time(), "use": True}
    studio.change(identifier, lambda record: record.__setitem__("web_jianying", edited))


def pick_edited(identifier):
    """A 剪映 export the person saved themselves, picked in a file dialog."""
    _, result = current(identifier)
    chosen = studio.pick_files()
    if not chosen:
        return None
    keep_edited(identifier, result, chosen[0])
    return chosen[0]


# ---------- 飞书 ----------
def feishu_target(settings, record, link):
    enabled, values = settings.module("feishu")
    if not enabled:
        raise ValueError("「飞书交付」模块已关闭，请在「功能模块」里打开。")
    link = str(link or record.get("feishu_folder") or values.get("folder") or "").strip()
    if not link:
        raise ValueError("填一个飞书云空间文件夹链接（在「功能模块 → 飞书交付」里可以设默认文件夹）。")
    return link, delivery.folder_token(link)


def send(settings, identifier, link, job):
    record, result = current(identifier)
    studio.blocked_wording(settings, result)
    link, token = feishu_target(settings, record, link)
    environment.require("lark")
    video, which = deliverable(record, result)
    job.progress(f"正在上传{which}到飞书…", 10)
    receipt = delivery.receipt_for(video)
    reused = (receipt.get("folder_token") == token and receipt.get("file_token")
              and receipt.get("sha256") == p.file_hash(video))
    if not reused:
        receipt = delivery.deliver(video, token, job.cancelled, lambda note: job.progress(note),
                                   title=Path(quick_video.save_name(result)).stem)
    values = settings.module_values(settings.raw(), "feishu")
    shops = settings.raw().get("shops") or []
    shop = next((item for item in shops if item.get("default")), shops[0] if shops else {})
    info = {"title": result["title"], "duration": result["duration"], "lines": [item["line"] for item in result.get("plan", [])],
            "version": which, "missing": result.get("missing", ""), "shop": shop.get("name", "")}
    if values.get("bitable_url") or values.get("notify_chat"):
        job.progress("正在写多维表格、通知群…", 90)
    receipt, notes = feishu_more.after_upload(video.parent, receipt, info, bitable=values.get("bitable_url", ""),
                                              chat=values.get("notify_chat", ""))
    if notes:
        p.atomic_json(video.with_name(delivery.RECEIPT), receipt)
        for note in notes:
            job.log("· " + note)
    final = record.get("web_final") or {}
    if final.get("signature") == result["signature"]:
        archive.add_delivery(Path(final["path"]), token, receipt)

    def update(record):
        record["feishu_folder"] = link
        record["quick_delivery"] = {**receipt, "version": which, "signature": result["signature"], "notes": notes}
    studio.change(identifier, update)
    return {"url": receipt.get("url", ""), "name": receipt["name"], "reused": bool(reused), "notes": notes}


def send_drive(settings, identifier, link, job):
    """The deliverable to a Google Drive folder through rclone; reused when the same file is already there."""
    record, result = current(identifier)
    studio.blocked_wording(settings, result)
    link = drive_target(settings, record, link)
    environment.require("rclone")
    video, which = deliverable(record, result)
    job.progress(f"正在上传{which}到 Google Drive…", 10)
    receipt = gdrive.upload(video, link, Path(quick_video.save_name(result)).stem, lambda note: job.progress(note))

    def update(record):
        record["gdrive_folder"] = link
        record["gdrive_delivery"] = {**receipt, "version": which, "signature": result["signature"]}
    studio.change(identifier, update)
    return {"url": receipt["url"], "name": receipt["name"], "reused": receipt["reused"]}


def drive_target(settings, record, link):
    enabled, values = settings.module("gdrive")
    if not enabled:
        raise ValueError("「Google Drive」模块没打开，请在「功能模块」里打开。")
    link = str(link or record.get("gdrive_folder") or values.get("folder") or "").strip()
    if not link:
        raise ValueError("填一个 Google Drive 文件夹链接（在「功能模块 → Google Drive」里可以设默认文件夹）。")
    gdrive.folder_id(link)
    return link


def delivery_state(record, result):
    receipt = record.get("quick_delivery") or {}
    video, which = deliverable(record, result)
    edited = record.get("web_jianying") or {}
    draft = current_draft(record, result)
    drive = record.get("gdrive_delivery") or {}
    return {"receipt": receipt if receipt.get("signature", result["signature"]) == result["signature"] else {},
            "drive": drive if drive.get("signature") == result["signature"] else {}, "drive_folder": record.get("gdrive_folder", ""),
            "folder": record.get("feishu_folder", ""), "version": which, "file": str(video),
            "draft": {"name": draft["name"], "path": draft["draft"], "warning": draft.get("warning", ""),
                      "registered": draft.get("registered", False)} if draft else None,
            "edited": {"video": edited["video"], "use": edited.get("use", False)}
            if edited.get("signature") == result["signature"] and Path(edited.get("video", "")).is_file() else None}


# ---------- several at once ----------
def batch(settings, identifiers, link, package, folder, job, drive=""):
    """批量交付: each chosen video to the same Feishu folder and/or exported as a publish package, in order.

    One failure does not stop the rest; the result lists what happened to each."""
    if not identifiers:
        raise ValueError("先勾选要交付的视频。")
    if not link and not package and not drive:
        raise ValueError("填飞书或 Google Drive 文件夹链接，或勾选导出发布包。")
    done = []
    for index, identifier in enumerate(identifiers, 1):
        if job.cancelled.is_set():
            done.append({"id": identifier, "ok": False, "message": "已停止"})
            continue
        record = studio.library().entries.get(identifier) or {}
        title = record.get("title", identifier)
        job.progress(f"第 {index}/{len(identifiers)} 条：{title}", int((index - 1) * 100 / len(identifiers)))
        try:
            notes = []
            if package:
                notes.append("已导出到 " + studio.export(settings, identifier, folder))
            if link:
                sent = send(settings, identifier, link, job)
                notes.append(("已在飞书（沿用回执）" if sent["reused"] else "已上传飞书") + "：" + sent["name"])
                notes.extend(sent.get("notes") or [])
            if drive:
                sent = send_drive(settings, identifier, drive, job)
                notes.append(("已在 Google Drive" if sent["reused"] else "已上传 Google Drive") + "：" + sent["name"])
            done.append({"id": identifier, "title": title, "ok": True, "message": "；".join(notes)})
        except (ValueError, OSError) as error:
            done.append({"id": identifier, "title": title, "ok": False, "message": str(error).splitlines()[0]})
            job.log(f"· {title}：{error}")
    failed = [item for item in done if not item["ok"]]
    if failed and len(failed) == len(done):
        raise ValueError("都没有交付成功：" + "；".join(f"{item.get('title', '')}：{item['message']}" for item in failed))
    return {"items": done, "failed": len(failed)}


# ---------- old drafts ----------
def old_drafts():
    """剪映 drafts the old workbench made that no project here points to yet."""
    known = {Path(record["last_draft"]["output"]).name for record in studio.library().entries.values()
             if record.get("last_draft")}
    out = []
    for draft in delivery.available_drafts():
        if Path(draft["output"]).name not in known:
            out.append({"name": draft["name"], "output": Path(draft["output"]).name,
                        "duration": draft.get("duration", 0)})
    return out


def restore(output_name):
    draft = next((item for item in delivery.available_drafts() if Path(item["output"]).name == output_name), None)
    if not draft:
        raise ValueError("没有找到这份草稿。")
    with studio.PROJECTS_LOCK:
        shelf = studio.library()
        project = studio.projects.restore_project(draft, shelf.entries.get(shelf.active, {}))
        lines = [{"text": row["line"], **({"review": row["copy_review"]} if row.get("copy_review") else {})} for row in project["rows"]]
        project.update(mode="script", restored=True, web_updated=time.time(), script={"title": project["title"], "lines": lines})
        return shelf.add(project)


def open_link(url):
    """A Feishu link in the default browser (the page cannot open file:// or external apps)."""
    if not str(url).startswith("https://"):
        raise ValueError("只能打开 https 链接。")
    if os.name == "nt":
        os.startfile(url)  # noqa: S606 - a Feishu link the workbench itself received
    elif environment.which("xdg-open"):
        subprocess.Popen(["xdg-open", url])
    return "已在浏览器里打开。"
