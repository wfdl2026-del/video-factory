"""Freeze an approved production version, with one use per shot and delivery per folder."""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil

from . import delivery, pipeline as p, segments


RECORD = "定稿归档.json"
LOCK = ".final-record.lock"


def paths(draft):
    base = delivery.export_file(draft)
    directory = base.parent / "成片" / "定稿"
    return directory / RECORD, directory / base.name


def read(draft):
    path, _ = paths(draft)
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return None


def shot_usage(manifest):
    shots = {}
    for number, clip in enumerate(manifest["clips"], 1):
        if origin := clip.get("origin"):
            source = Path(origin["path"])
            start, end = origin["start_ms"], origin["end_ms"]
            revision = origin["revision"]
        else:
            source = Path(clip["source"])
            start = round(clip.get("source_start", 0) * 1000)
            end = segments.duration_ms(p.clip_info(source))
            revision = p.file_revision(source)
        used_frames = clip["end_frame"] - clip["start_frame"] - clip.get("hold_frames", 0)
        used_end = clip.get("original_used_end_ms", min(end, start + round(used_frames * 1000 / manifest["fps"])))
        key = p.digest([os.path.normcase(str(source.resolve())), revision, start, end])
        shot = shots.setdefault(key, {"id": key, "source": str(source), "start_ms": start, "end_ms": end, "uses": []})
        shot["uses"].append({"line": number, "used_start_ms": start, "used_end_ms": used_end})
    return list(shots.values())


def finalize(draft, approval, copy_records):
    path, video = paths(draft)
    path.parent.mkdir(parents=True, exist_ok=True)
    signature = draft.get("production_signature")
    manifest_path = Path(draft["output"]) / "制作清单.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    if (not signature or approval.get("signature") != signature
            or manifest.get("production", {}).get("signature") != signature):
        raise ValueError("只有核对过当前制作清单的审片通过版才能定稿。")
    with delivery.upload_lock(path.parent, LOCK):
        existing = read(draft)
        if existing:
            if existing["approval"]["signature"] != signature:
                raise ValueError("该编号已有其他内容的定稿。请生成新版本。")
            return existing
        lines = [{"line": i, "text": clip["text"], **({"review": clip["copy_review"]} if "copy_review" in clip else {})}
                 for i, clip in enumerate(manifest["clips"], 1)]
        ids = {line["review"]["id"] for line in lines if "review" in line}
        script = {"records": [item for item in copy_records if item["id"] in ids], "lines": lines}
        record = {
            "version": Path(draft["output"]).name,
            "finalized_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "draft": draft, "approval": approval, "export_path": str(video),
            "copy": script, "manifest": manifest, "shots": shot_usage(manifest),
            "render_submitted": False, "export": None, "deliveries": {},
        }
        p.atomic_json(path.parent / "审核稿.json", script)
        p.atomic_json(path.parent / "制作清单.json", manifest)
        p.atomic_json(path, record)
        return record


def result_paths(folder, title):
    """Where a web-made video's final record and its frozen MP4 go: inside its own run folder."""
    directory = Path(folder) / "成片" / "定稿"
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip(" .")[:55] or "短视频"
    return directory / RECORD, directory / f"{safe}-{Path(folder).name.rsplit('-', 1)[-1]}.mp4"


def finalize_result(folder, title, video, approval, copy_records, signature):
    """Freeze an approved web video: a copy of the MP4 that will be delivered, its production list, the checked
    script with its evidence, and one use per shot for the footage counts. Idempotent for the same version."""
    path, frozen = result_paths(folder, title)
    path.parent.mkdir(parents=True, exist_ok=True)
    manifest = json.loads((Path(folder) / "制作清单.json").read_text(encoding="utf-8-sig"))
    if approval.get("signature") != signature or manifest.get("production", {}).get("signature") != signature:
        raise ValueError("只有审片通过的这一版才能定稿。")
    with delivery.upload_lock(path.parent, LOCK):
        existing = read_path(path)
        if existing:
            if existing["approval"]["signature"] != signature:
                raise ValueError("这一版已有其他内容的定稿，请重新生成后再定稿。")
            return existing
        shutil.copyfile(video, frozen)
        lines = [{"line": i, "text": clip["text"], **({"review": clip["copy_review"]} if "copy_review" in clip else {})}
                 for i, clip in enumerate(manifest["clips"], 1)]
        ids = {line["review"].get("id") for line in lines if "review" in line}
        script = {"records": [item for item in copy_records if item.get("id") in ids], "lines": lines}
        record = {
            "version": Path(folder).name,
            "finalized_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "draft": {"name": title, "output": str(folder)}, "approval": approval, "export_path": str(frozen),
            "source_video": str(video), "copy": script, "manifest": manifest, "shots": shot_usage(manifest),
            "render_submitted": False, "export": {"sha256": p.file_hash(frozen), "bytes": frozen.stat().st_size},
            "deliveries": {},
        }
        p.atomic_json(path.parent / "审核稿.json", script)
        p.atomic_json(path.parent / "制作清单.json", manifest)
        p.atomic_json(path, record)
        return record


def read_path(path):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


def add_delivery(record_path, token, receipt):
    with delivery.upload_lock(record_path.parent, LOCK):
        record = read_path(record_path)
        record["deliveries"][token] = receipt
        p.atomic_json(record_path, record)
        return record


def deliver(draft, token, stop, progress, *, render=None):
    path, video = paths(draft)
    with delivery.upload_lock(path.parent, LOCK):
        record = read(draft)
        if not record:
            raise ValueError("请先完成定稿。")
        receipt = record["deliveries"].get(token)
        if receipt:
            progress("本版已交付到该文件夹，沿用原来的飞书回执。")
            return receipt, (), True

        promotions = ()
        exported = record["export"]
        if not exported:
            alternates = delivery.export_alternates(video)
            if record["render_submitted"] or video.exists() or any(item.exists() for item in alternates):
                delivery.complete_render(video, stop, progress, alternates=alternates)
            elif render:
                def submitted():
                    record["render_submitted"] = True
                    p.atomic_json(path, record)
                promotions = render(video, submitted)
            else:
                raise ValueError("定稿成片尚未导出。请点「导出并上传飞书」。")
            exported = record["export"] = {"sha256": p.file_hash(video), "bytes": video.stat().st_size}
            p.atomic_json(path, record)
        if not video.is_file() or p.file_hash(video) != exported["sha256"]:
            raise ValueError("定稿成片已移动或发生变化，请恢复归档中的原成片。")
        receipt = delivery.receipt_for(video)
        reusing = (receipt.get("folder_token") == token and receipt.get("sha256") == exported["sha256"]
                   and receipt.get("draft_run_id") == record["version"] and bool(receipt.get("file_token")))
        if not reusing:
            receipt = delivery.deliver(video, token, stop, progress, draft=draft)
        record["deliveries"][token] = receipt
        p.atomic_json(path, record)
        return receipt, promotions, reusing


def entries():
    for path in sorted(p.OUTPUT.glob(f"*/成片/定稿/{RECORD}"), reverse=True):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
            if record["version"] == path.parents[2].name:
                yield record
        except (OSError, ValueError, KeyError):
            continue


def search(records, query):
    query = query.strip().replace("\\", "/").casefold()
    for record in records:
        candidates = [record["version"], record["draft"]["name"], record["export_path"]]
        for receipt in record["deliveries"].values():
            candidates.extend(receipt[key] for key in ("name", "url", "file_token"))
        if not query or any(query in value.replace("\\", "/").casefold() for value in candidates):
            yield record


def usage_counts(records):
    counts = {}
    for record in records:
        for key in {shot["id"] for shot in record["shots"]}:
            counts[key] = counts.get(key, 0) + 1
    return counts
