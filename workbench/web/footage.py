"""素材库 and 定稿归档 pages: every clip any video uses, and every frozen final version.

素材库 gathers the footage of all video projects (plus clips imported straight into the library), with:
- what the model saw in each clip, second by second, when a video has already been made from it (the moments cache);
- tags: typed by a person, or suggested by the model (看素材画面) for clips that have none;
- how often a clip went into a 定稿 version, so a store can see which pictures it keeps reusing;
- 片段区间: a stretch of a clip cut out as its own clip (the old workbench's 片段区间), added to a video.

定稿归档 lists the frozen versions with their deliveries and the shots each one used.
"""

import json
import math
from pathlib import Path
import threading
import time

from .. import archive, moments, pipeline as p, segments, shot_labels
from . import studio

LOCK = threading.Lock()
LOOSE = "库里的素材"


def path():
    return p.STATE / "footage.json"


def load():
    with LOCK:
        if path().is_file():
            return json.loads(path().read_text(encoding="utf-8"))
        return {"clips": {}, "loose": []}


def change(work):
    with LOCK:
        data = json.loads(path().read_text(encoding="utf-8")) if path().is_file() else {"clips": {}, "loose": []}
        out = work(data)
        p.atomic_json(path(), data)
        return out


def usage():
    """Per original file: how many 定稿 versions used it."""
    counts = {}
    for record in archive.entries():
        for source in {shot["source"] for shot in record["shots"]}:
            counts[source] = counts.get(source, 0) + 1
    return counts


def seen(asset, samples):
    """What the model found in this clip when a video was made from it: [{start_ms, end_ms, phase, action, description}]."""
    try:
        source = segments.original(asset)
    except (OSError, ValueError):
        return []
    found = []
    # The cache is keyed by a digest of the clip and the sampling plan, so look it up the way moments does.
    origin = asset.get("origin")
    start, end = (origin["start_ms"], origin["end_ms"]) if origin else (0, segments.duration_ms(source))
    step = max(moments.MIN_STEP_MS, math.ceil((end - start) / samples / 100) * 100)
    key = p.digest([moments.VERSION, moments.SEGMENT_PROMPT, source["path"], source["revision"], start, end, step])
    cached = moments.cache_folder() / f"{key[:32]}.json"
    if cached.is_file():
        try:
            found = json.loads(cached.read_text(encoding="utf-8"))
        except ValueError:
            found = []
    return [{key: item[key] for key in ("start_ms", "end_ms", "phase", "action", "description") if key in item} for item in found]


def clips():
    """Every clip once, newest project first, with the videos it is in, its tags and its 定稿 count."""
    data = load()
    counts = usage()
    shelf = studio.library()
    found = {}
    order = sorted(shelf.entries.items(), key=lambda pair: pair[1].get("web_updated") or 0, reverse=True)
    for identifier, record in order:
        for asset in record.get("assets", []):
            if asset.get("quick_cut") or asset.get("source_only"):
                continue
            entry = found.setdefault(asset["path"], {"path": asset["path"], "name": asset["name"], "seconds": asset["seconds"],
                                                     "origin": asset.get("origin"), "videos": []})
            entry["videos"].append({"id": identifier, "title": record.get("title") or "短视频"})
    for loose in data["loose"]:
        found.setdefault(loose["path"], {**loose, "videos": []})
    out = []
    for entry in found.values():
        info = data["clips"].get(entry["path"], {})
        original = (entry.get("origin") or {}).get("path", entry["path"])
        out.append({**entry, "tags": info.get("tags", []), "description": info.get("description", ""),
                    "tagged_by": info.get("by", ""), "missing": not Path(entry["path"]).is_file(),
                    "finals": counts.get(original, 0)})
    return out


def detail(settings, clip_path):
    entry = next((item for item in clips() if item["path"] == clip_path), None)
    if not entry:
        raise ValueError("素材库里没有这段素材。")
    asset = {"path": entry["path"], "name": entry["name"], "seconds": entry["seconds"]}
    if entry.get("origin"):
        asset["origin"] = entry["origin"]
    # The sampling plan depends on a module setting; reading it here, not through options.applied, keeps this page
    # from waiting for a video that is being generated.
    samples = settings.module_values(settings.raw(), "understand")["max_samples"]
    entry["seen"] = seen(asset, samples) if not entry["missing"] else []
    return entry


def set_tags(clip_path, tags):
    tags = [" ".join(str(tag).split())[:12] for tag in (tags if isinstance(tags, list) else str(tags).replace("，", ",").split(","))]
    tags = list(dict.fromkeys(tag for tag in tags if tag))[:12]

    def work(data):
        info = data["clips"].setdefault(clip_path, {})
        info.update(tags=tags, by="人工")
    change(work)


def add_loose(paths):
    """Clips imported straight into the library, not into a video yet."""
    added, errors = 0, []
    infos = []
    for item in paths:
        try:
            infos.append(p.clip_info(item))
        except (ValueError, OSError) as error:
            errors.append(str(error).splitlines()[0])

    def work(data):
        nonlocal added
        known = {item["path"] for item in data["loose"]}
        for info in infos:
            if info["path"] not in known:
                data["loose"].append({"path": info["path"], "name": info["name"], "seconds": info["seconds"], "added": time.time()})
                added += 1
    change(work)
    return added, errors


def forget(clip_path):
    """Take a library-only clip off the list (the file stays where it is)."""
    change(lambda data: data.__setitem__("loose", [item for item in data["loose"] if item["path"] != clip_path]))


def label(settings, paths, job):
    """Suggested tags and a one-line description for clips nobody tagged, four clips per picture."""
    data = load()
    pending = [item for item in clips() if item["path"] in set(paths) and not item["missing"]
               and data["clips"].get(item["path"], {}).get("by") != "人工"]
    if not pending:
        raise ValueError("选中的素材都已经有人工标签了，或文件不在了。")
    with studio.running(settings, job) as router:
        done = 0
        for start in range(0, len(pending), shot_labels.BATCH_SIZE):
            chunk = [{"path": item["path"], "name": item["name"], "seconds": item["seconds"]}
                     for item in pending[start:start + shot_labels.BATCH_SIZE]]
            job.progress(f"正在看第 {start + 1}–{start + len(chunk)} 段，共 {len(pending)} 段…", 10 + start * 80 // len(pending))
            suggestions = shot_labels.label(router, chunk)
            by_path = {path: value for path, value in suggestions.items()} if isinstance(suggestions, dict) else {}

            def work(data, chunk=chunk, by_path=by_path):
                for clip in chunk:
                    found = by_path.get(clip["path"])
                    if found:
                        data["clips"][clip["path"]] = {"tags": found.get("tags", [])[:12], "description": found.get("description", "")[:120],
                                                       "by": "模型"}
            change(work)
            done += len(chunk)
        services = router.summary()
    return {"labelled": done, "services": services}


def cut(clip_path, start_ms, end_ms, project_id=""):
    """A stretch of a clip as its own clip; added to a video when one is given, else kept in the library."""
    entry = next((item for item in clips() if item["path"] == clip_path), None)
    if not entry:
        raise ValueError("素材库里没有这段素材。")
    asset = {"path": entry["path"], "name": entry["name"], "seconds": entry["seconds"], "tags": ""}
    if entry.get("origin"):
        asset["origin"] = entry["origin"]
    source = segments.original(asset)
    base = asset["origin"]["start_ms"] if asset.get("origin") else 0
    start_ms, end_ms = int(start_ms) + base, int(end_ms) + base
    if end_ms - start_ms < 500:
        raise ValueError("片段至少要 0.5 秒。")
    clip = segments.cut(source, start_ms, end_ms)
    if project_id:
        studio.change(project_id, lambda record: record["assets"].append({**clip, "tags": ""})
                      if clip["path"] not in {item["path"] for item in record["assets"]} else None)
    else:
        def work(data):
            if clip["path"] not in {item["path"] for item in data["loose"]}:
                data["loose"].append({"path": clip["path"], "name": clip["name"], "seconds": clip["seconds"],
                                      "origin": clip["origin"], "added": time.time()})
        change(work)
    return clip


# ---------- 定稿归档 ----------
def finals(query=""):
    records = list(archive.entries())
    counts = archive.usage_counts(records)
    out = []
    for record in archive.search(records, query):
        deliveries = list(record["deliveries"].values())
        out.append({"version": record["version"], "title": record["draft"]["name"], "at": record["finalized_at"],
                    "video": record["export_path"], "exists": Path(record["export_path"]).is_file(),
                    "deliveries": [{"name": item.get("name", ""), "url": item.get("url", "")} for item in deliveries],
                    "lines": [{"line": line["line"], "text": line["text"],
                               "verdict": (line.get("review") or {}).get("verdict", "")} for line in record["copy"]["lines"]],
                    "scripts": [item.get("title", "") for item in record["copy"]["records"]],
                    "shots": [{"source": Path(shot["source"]).name, "from": segments.timecode(shot["start_ms"]),
                               "to": segments.timecode(shot["end_ms"]), "lines": [use["line"] for use in shot["uses"]],
                               "total": counts.get(shot["id"], 1)} for shot in record["shots"]],
                    "notes": record["approval"].get("notes", [])})
    return out


def known_files():
    """Files the page may show although they sit outside the workbench folders: footage people imported from
    anywhere on this computer, and 剪映 exports they picked."""
    out = set()
    for record in studio.library().entries.values():
        out.update(item["path"] for item in record.get("assets", []))
        if (record.get("web_jianying") or {}).get("video"):
            out.add(record["web_jianying"]["video"])
    out.update(item["path"] for item in load()["loose"])
    return out
