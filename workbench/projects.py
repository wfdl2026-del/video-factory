import json
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

from . import delivery, pipeline as p, segments


class Projects:
    def __init__(self):
        self.path = p.STATE / "projects.json"
        if self.path.is_file():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            identifier = uuid4().hex
            self.data = {"active": identifier, "projects": {identifier: p.load_session()}}
            self.save()

    @property
    def entries(self):
        return self.data["projects"]

    @property
    def active(self):
        return self.data["active"]

    def save(self):
        p.atomic_json(self.path, self.data)

    def activate(self, identifier):
        project = self.entries[identifier]
        previous = self.active
        self.data["active"] = identifier
        try:
            self.save()
        except OSError:
            self.data["active"] = previous
            raise
        return project

    def add(self, project):
        identifier = uuid4().hex
        self.entries[identifier] = project
        try:
            self.save()
        except OSError:
            del self.entries[identifier]
            raise
        return identifier


def new_project(title, previous):
    return {"title": title, "assets": [], "rows": [],
            "draft_root": previous.get("draft_root", ""), "feishu_folder": ""}


def draft_run(project):
    draft = project.get("last_draft")
    return Path(draft["output"]).name if draft else None


def draft_exists(project):
    draft = project.get("last_draft")
    return bool(draft and (Path(draft["draft"]) / "draft_info.json").is_file())


def latest_receipt(draft):
    if not draft:
        return {}
    output = Path(draft["output"])
    paths = sorted(output.glob(f"成片/*/{delivery.RECEIPT}"), reverse=True)
    paths.append(output / delivery.RECEIPT)
    for path in paths:
        try:
            receipt = json.loads(path.read_text(encoding="utf-8"))
            url = urlsplit(receipt.get("url", ""))
            if (receipt.get("draft_run_id") == output.name and receipt.get("file_token")
                    and url.scheme == "https" and (url.hostname or "").endswith((".feishu.cn", ".larksuite.com"))
                    and url.path.rstrip("/").endswith(f"/file/{receipt['file_token']}")
                    and Path(receipt["source"]).parent.resolve() == path.parent.resolve()):
                return receipt
        except (OSError, KeyError, TypeError, ValueError):
            continue
    return {}


def restore_project(draft, previous):
    output = Path(draft["output"])
    manifest = json.loads((output / "制作清单.json").read_text(encoding="utf-8-sig"))
    assets, rows = {}, []
    for cut in manifest["clips"]:
        source = cut["source"]
        if source not in assets:
            if origin := cut.get("origin"):
                original = origin["path"]
                if original not in assets and Path(original).is_file():
                    assets[original] = {**p.clip_info(original), "source_only": True}
                if Path(source).is_file():
                    assets[source] = {**p.clip_info(source), "origin": origin,
                                      "name": cut.get("clip_name") or segments.name_for(origin)}
                else:
                    if original not in assets or p.file_revision(original) != origin["revision"]:
                        raise ValueError(f"缺少镜头片段，原片不可用于重建：{original}")
                    assets[source] = segments.cut(assets[original], origin["start_ms"], origin["end_ms"])
            else:
                assets[source] = p.clip_info(source)
        row = {"line": cut["text"], "caption": cut.get("caption") or p.format_caption(cut["text"]),
               "asset": assets[source]["path"]}
        if "copy_review" in cut:
            row["copy_review"] = cut["copy_review"]
        rows.append(row)
    receipt = latest_receipt(draft)
    return {
        "title": manifest["project"], "assets": list(assets.values()), "rows": rows,
        "voice_provider": p.voice_provider(manifest), "draft_root": str(Path(draft["draft"]).parent),
        "feishu_folder": receipt.get("folder_token") or previous.get("feishu_folder", ""),
        "last_draft": draft, "last_export": receipt.get("source", ""),
    }
