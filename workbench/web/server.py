"""Local HTTP server for the console: static page plus a small JSON API over settings.py.

Only listens on 127.0.0.1. Every API call must carry the token written into the page at start-up and a Host header
naming this server, so another website open in the same browser cannot change settings or read key hints.
"""

from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
import os
from pathlib import Path
import re
import secrets
import threading
from urllib.parse import parse_qsl, quote, unquote, urlparse

from .. import music, pipeline as p, quick_video
from . import benchmarks, catalog, copybook, environment, footage, handoff, instance, providers, studio
from .. import benchmark
from .jobs import Jobs
from .keystore import default_store, hint
from .settings import Settings

STATIC = Path(__file__).with_name("static")
MAX_BODY = 2_000_000


class Console:
    """Everything a request handler needs; one per running server."""

    def __init__(self, settings, *, jobs=None):
        self.settings = settings
        self.jobs = jobs or Jobs()
        self.token = secrets.token_urlsafe(24)
        self.port = 0
        self.watch = instance.Watch()
        self.stop = None     # set by make_server

    def state(self):
        data = self.settings.public()
        data["env"] = {"version": instance.release(), "windows": os.name == "nt", "data_home": str(p.DATA_HOME)}
        data["components"] = environment.status()
        data["installing"] = {job.result_hint: job.id for job in self.jobs.running("install") if getattr(job, "result_hint", "")}
        return data

    def shutdown(self, force=False):
        """Stop the server after this reply; refused while a task is in progress unless forced (uninstall)."""
        running = self.jobs.running()
        if running and not force:
            raise ValueError(f"还有 {len(running)} 个任务在进行（{running[0].title}），等它完成后再退出。")
        if not self.stop:
            raise ValueError("这个工作台不能从页面退出。")
        threading.Timer(0.3, self.stop).start()
        return {"stopping": True}

    def pasted_key(self, body):
        """The key for an add-service request: typed into the key box, else taken from the pasted text again.

        The browser never gets the key back from the server; it sends the paste it already has."""
        key = str(body.get("key") or "").strip()
        return key or providers.parse(body.get("paste", ""))[0]

    # ---------- API ----------
    def handle(self, method, path, body):
        parts = [unquote(part) for part in path.strip("/").split("/")[1:]]
        route = (method, *parts)
        s = self.settings
        if route == ("GET", "state"):
            return self.state()
        if route == ("GET", "ping"):
            return {"ok": True}
        if route == ("POST", "shutdown"):
            return self.shutdown(bool(body.get("force")))
        if route == ("PUT", "routes"):
            s.set_routes(body.get("routes") or {})
            return self.state()
        if route == ("POST", "providers", "detect"):
            found = providers.detect(body.get("text", ""))
            key = found.pop("key")
            found["key_found"], found["key_hint"] = bool(key), hint(key)
            return found
        if route == ("POST", "providers", "models"):
            kind, base, key = body.get("kind"), body.get("base", ""), self.pasted_key(body)
            if body.get("provider"):
                provider = self.provider(body["provider"])
                kind, base = provider["kind"], base or provider.get("base", "")
                key = key or s.keys.get(provider["id"])
            if kind not in catalog.KINDS:
                raise ValueError("不认识这类服务。")
            models = providers.read_models(kind, base, key)
            return {"models": [{"id": model, "caps": providers.guess_caps(kind, model, info)} for model, info in models]}
        if route == ("POST", "providers"):
            provider_id = s.add_provider(body.get("entry") or {}, self.pasted_key(body))
            return {"id": provider_id, **self.state()}
        if len(parts) == 2 and parts[0] == "providers" and method in ("PATCH", "DELETE"):
            if method == "PATCH":
                s.edit_provider(parts[1], body.get("change") or {}, body.get("key") or None)
            else:
                s.delete_provider(parts[1])
            return self.state()
        if len(parts) == 3 and parts[0] == "providers" and parts[2] == "test" and method == "POST":
            provider = self.provider(parts[1])
            key = s.keys.get(provider["id"]) if catalog.KINDS[provider["kind"]]["key"] else ""
            return {"message": providers.test(provider, key)}
        if len(parts) == 2 and parts[0] == "modules" and method == "PUT":
            s.set_module(parts[1], body.get("enabled"), body.get("values"))
            return self.state()
        if route == ("PUT", "platforms"):
            s.set_platforms(body.get("platforms") or [])
            return self.state()
        if route == ("PUT", "shops"):
            s.set_shops(body.get("shops") or [])
            return self.state()
        if route == ("PUT", "wording"):
            s.set_wording(body.get("disabled") or [], body.get("custom") or [])
            return self.state()
        if route == ("POST", "wording", "test"):
            text = str(body.get("text", ""))[:5000]
            hits = []
            for pattern, reason in s.wording_rules():
                hits += [{"phrase": match.group(0), "reason": reason} for match in re.finditer(pattern, text)]
            return {"hits": hits}
        if route == ("PUT", "system"):
            s.set_system(body.get("values") or {})
            return self.state()
        if route == ("GET", "export"):
            return s.export()
        if route == ("POST", "import"):
            s.import_(body.get("data"))
            return self.state()
        if route == ("GET", "environment"):
            return {"components": environment.status()}
        if len(parts) == 3 and parts[0] == "environment" and method == "POST" and parts[2] in ("install", "login"):
            component = parts[1]
            if component not in environment.BY_ID:
                raise ValueError("没有这个组件。")
            if parts[2] == "login":
                return {"message": environment.open_login(component)}
            running = [job for job in self.jobs.running("install") if job.result_hint == component]
            if running:
                return {"job": running[0].id}
            job = self.jobs.start("install", "安装" + environment.BY_ID[component]["name"],
                                  lambda job: environment.install(component, job))
            job.result_hint = component
            return {"job": job.id}
        if route == ("GET", "jobs"):
            return {"jobs": self.jobs.recent()}
        if len(parts) == 2 and parts[0] == "jobs" and method == "GET":
            return self.jobs.get(parts[1]).view(int(body.get("since", 0)))
        if len(parts) == 3 and parts[0] == "jobs" and parts[2] == "cancel" and method == "POST":
            self.jobs.get(parts[1]).cancelled.set()
            return {"message": "已请求取消。"}
        if parts[:1] == ["copybook"]:
            return self.copybook(method, parts[1:], body)
        if parts[:1] == ["footage"]:
            return self.footage(method, parts[1:], body)
        if route == ("GET", "finals"):
            return {"finals": [dict(item, video_url=self.media(item["video"]) if item["exists"] else "")
                               for item in footage.finals(str(body.get("q", "")))]}
        if route == ("GET", "drafts"):
            return {"drafts": handoff.old_drafts()}
        if route == ("POST", "drafts", "restore"):
            return {"id": handoff.restore(str(body.get("output", "")))}
        if route == ("POST", "batch"):
            ids = [str(item) for item in body.get("ids") or []][:50]
            link, package, folder = str(body.get("link", "")).strip(), bool(body.get("package")), str(body.get("folder", "")).strip()
            drive = str(body.get("drive", "")).strip()
            if link:
                handoff.feishu_target(s, {}, link)   # a wrong link fails now, not after the first video
                environment.require("lark")
            if drive:
                handoff.drive_target(s, {}, drive)
                environment.require("rclone")
            job = self.jobs.start("batch", f"批量交付 {len(ids)} 条",
                                  lambda job: handoff.batch(s, ids, link, package, folder, job, drive=drive))
            return {"job": job.id}
        if route == ("POST", "open-link"):
            return {"message": handoff.open_link(body.get("url", ""))}
        if parts[:1] == ["projects"]:
            return self.projects(method, parts[1:], body)
        if parts[:1] == ["benchmarks"]:
            return self.benchmarks(method, parts[1:], body)
        if parts[:1] == ["templates"]:
            return self.templates(method, parts[1:], body)
        raise LookupError

    # ---------- 对标拆解 and 模板库 ----------
    def bench_job(self, identifier):
        return next((job for job in self.jobs.running() if getattr(job, "project", "") == "bench:" + identifier), None)

    def benchmarks(self, method, parts, body):
        s = self.settings
        if not parts:
            if method == "GET":
                benchmarks.expire(s)
                return {"benchmarks": [benchmarks.summary(item, self.media, bool(self.bench_job(item["id"])))
                                       for item in benchmark.benchmarks()],
                        "templates": benchmark.templates()}
        if parts == ["link"] and method == "POST":
            text = str(body.get("text", ""))[:2000]
            benchmark.link_in(text)   # a clear error now, before a job starts
            job = self.jobs.start("benchmark", "下载并拆解对标", lambda job: benchmarks.from_link(s, text, job))
            return {"job": job.id}
        if parts == ["pick"] and method == "POST":
            chosen = studio.pick_files()
            if not chosen:
                return {"id": ""}
            identifier = benchmarks.add(chosen[0])
            return {"id": identifier, "job": self.analyze(identifier)}
        identifier, rest = parts[0], parts[1:]
        if not rest:
            if method == "GET":
                job = self.bench_job(identifier)
                out = benchmarks.view(benchmark.benchmark(identifier), self.media, bool(job))
                out["job"] = job.id if job else ""
                return out
            if method == "DELETE":
                if self.bench_job(identifier):
                    raise ValueError("这条正在拆解，等它完成再删除。")
                benchmark.delete_benchmark(identifier)
                return {"ok": True}
            if method == "PATCH":
                record = benchmark.benchmark(identifier)
                name = " ".join(str(body.get("name", "")).split())[:40]
                if not name:
                    raise ValueError("名字不能为空。")
                record["name"] = name
                benchmark.save_benchmark(record)
                return {"ok": True}
        action = rest[0]
        if action == "analyze" and method == "POST":
            return {"job": self.analyze(identifier)}
        if action == "template" and method == "POST":
            return benchmark.template_from_benchmark(identifier)
        if action == "video" and method == "POST":
            chosen = benchmark.template_from_benchmark(identifier)
            return self.video_from(chosen, body)
        raise LookupError

    def analyze(self, identifier):
        benchmark.benchmark(identifier)
        running = self.bench_job(identifier)
        if running:
            return running.id
        job = self.jobs.start("benchmark", "对标拆解", lambda job: benchmarks.analyze(self.settings, identifier, job))
        job.project = "bench:" + identifier
        return job.id

    def video_from(self, chosen, body):
        identifier = benchmarks.new_video(self.settings, chosen, body.get("topic", ""), body.get("title", ""))
        started = self.start(identifier, "shot_list", "出拍摄清单",
                             lambda job: studio.make_shot_list(self.settings, identifier, job))
        return {"id": identifier, **started}

    def templates(self, method, parts, body):
        if not parts:
            if method == "GET":
                return {"templates": benchmark.templates()}
            if method == "POST":
                return benchmark.save_template(body)
        identifier, rest = parts[0], parts[1:]
        if not rest:
            if method == "PUT":
                return benchmark.save_template(body, identifier)
            if method == "DELETE":
                benchmark.delete_template(identifier)
                return {"ok": True}
        if rest == ["video"] and method == "POST":
            return self.video_from(benchmark.template(identifier), body)
        raise LookupError

    # ---------- videos ----------
    def media(self, path):
        """URL the page uses for a file under the workbench's own folders (videos, frames, thumbnails)."""
        return f"/media?path={quote(str(path))}&t={self.token}" if path else ""

    def project_view(self, identifier):
        shelf = studio.library()
        if identifier not in shelf.entries:
            raise ValueError("没有这个视频项目。")
        out = studio.detail(identifier, shelf.entries[identifier])
        out["cover"] = self.media(out["cover"])
        for asset in out["assets"]:
            asset["thumb"] = f"/thumb?path={quote(asset['path'])}&t={self.token}"
        if out.get("result"):
            result = out["result"]
            result["video_url"] = self.media(result["video"])
            for item in result["candidates"]:
                item["image"] = self.media(item["image"])
            record = shelf.entries[identifier]
            fresh = quick_video.existing_result(record)
            result["review"] = handoff.review_state(record, fresh)
            result["delivery"] = handoff.delivery_state(record, fresh)
            edited = result["delivery"].get("edited")
            if edited:
                edited["video_url"] = self.media(edited["video"])
        out["jobs"] = [job.view(len(job.lines)) | {"lines": job.lines[-6:]} for job in self.jobs.running()
                       if getattr(job, "project", "") == identifier]
        return out

    def start(self, identifier, kind, title, work):
        busy = [job for job in self.jobs.running() if getattr(job, "project", "") == identifier]
        if busy:
            return {"job": busy[0].id}
        limit = self.settings.raw()["system"].get("concurrency", 1)
        if kind == "generate" and len(self.jobs.running("generate")) >= limit:
            raise ValueError(f"已经有 {limit} 条视频在生成，等其中一条完成再开始（同时生成的条数在「系统」里设置）。")
        job = self.jobs.start(kind, title, work)
        job.project = identifier
        return {"job": job.id}

    def projects(self, method, parts, body):
        s = self.settings
        if not parts:
            if method == "GET":
                shelf = studio.library()
                rows = [studio.summary(key, record) for key, record in shelf.entries.items()]
                for row in rows:
                    row["cover"] = self.media(row["cover"])
                    row["busy"] = any(getattr(job, "project", "") == row["id"] for job in self.jobs.running())
                return {"projects": sorted(rows, key=lambda row: row["updated"], reverse=True)}
            if method == "POST":
                return {"id": studio.create(str(body.get("title", "")))}
        identifier, rest = parts[0], parts[1:]
        if not rest:
            if method == "GET":
                return self.project_view(identifier)
            if method == "PATCH":
                studio.edit(identifier, body)
                return self.project_view(identifier)
        action = rest[0]
        if action == "assets" and method == "DELETE":
            studio.remove_asset(identifier, body.get("path", ""))
            return self.project_view(identifier)
        if action == "pick" and method == "POST":
            added, errors = studio.add_assets(identifier, studio.pick_files())
            return {"added": added, "errors": errors, **self.project_view(identifier)}
        if action == "shot-list" and method == "POST":
            return self.start(identifier, "shot_list", "出拍摄清单", lambda job: studio.make_shot_list(s, identifier, job))
        if action == "generate" and method == "POST":
            return self.start(identifier, "generate", "生成视频", lambda job: studio.generate(s, identifier, job))
        if action == "remake" and method == "POST":
            edits = body.get("edits") or []
            return self.start(identifier, "generate", "按修改重新生成", lambda job: studio.remake(s, identifier, edits, job))
        if action == "export" and method == "POST":
            return {"folder": studio.export(s, identifier, body.get("folder", ""))}
        if action == "open" and method == "POST":
            return {"message": studio.open_folder(body.get("path", ""))}
        if action == "library" and method == "POST":
            chosen = [str(item) for item in body.get("paths") or []]
            known = {item["path"] for item in footage.clips()}
            added, errors = studio.add_assets(identifier, [item for item in chosen if item in known])
            return {"added": added, "errors": errors, **self.project_view(identifier)}
        if action == "note" and method == "POST":
            handoff.set_note(identifier, int(body.get("number", 0)), str(body.get("kind", "")), body.get("text", ""))
            return self.project_view(identifier)
        if action == "approve" and method == "POST":
            handoff.approve(identifier)
            return self.project_view(identifier)
        if action == "withdraw" and method == "POST":
            handoff.withdraw(identifier)
            return self.project_view(identifier)
        if action == "finalize" and method == "POST":
            done = handoff.finalize(identifier)
            return {**done, **self.project_view(identifier)}
        if action == "draft" and method == "POST":
            environment.require("jianying_draft")   # the toast offers the install, not a failed job
            return self.start(identifier, "jianying", "生成剪映草稿", lambda job: handoff.make_draft(s, identifier, job))
        if action == "editor" and method == "POST":
            return self.start(identifier, "jianying", "在剪映打开", lambda job: handoff.open_in_editor(identifier, job))
        if action == "editor-export" and method == "POST":
            return self.start(identifier, "jianying", "剪映导出精修版", lambda job: handoff.export_from_editor(identifier, job))
        if action == "edited" and method == "POST":
            picked = handoff.pick_edited(identifier)
            return {"picked": picked or "", **self.project_view(identifier)}
        if action == "edited" and method == "PUT":
            handoff.choose_version(identifier, bool(body.get("use")))
            return self.project_view(identifier)
        if action == "feishu" and method == "POST":
            record = studio.library().entries.get(identifier) or {}
            link, _ = handoff.feishu_target(s, record, body.get("link", ""))
            studio.change(identifier, lambda record: record.__setitem__("feishu_folder", link))
            environment.require("lark")
            return self.start(identifier, "feishu", "上传飞书", lambda job: handoff.send(s, identifier, body.get("link", ""), job))
        if action == "drive" and method == "POST":
            record = studio.library().entries.get(identifier) or {}
            link = handoff.drive_target(s, record, body.get("link", ""))
            studio.change(identifier, lambda record: record.__setitem__("gdrive_folder", link))
            environment.require("rclone")
            return self.start(identifier, "gdrive", "上传 Google Drive", lambda job: handoff.send_drive(s, identifier, link, job))
        if action == "music" and method == "GET":
            folder = s.module_values(s.raw(), "bgm")["folder"]
            return {"enabled": s.raw()["modules"]["bgm"]["enabled"], "folder": folder,
                    "tracks": [item.name for item in music.tracks(folder)],
                    "choice": (studio.library().entries.get(identifier) or {}).get("bgm") or music.AUTO}
        raise LookupError

    # ---------- 文案库 ----------
    def copybook(self, method, parts, body):
        s = self.settings
        if parts == ["approved"] and method == "GET":
            return {"scripts": copybook.approved()}
        if not parts:
            if method == "GET":
                return {"products": copybook.listing()}
            if method == "POST":
                return {"id": copybook.create(body.get("name", ""))}
        identifier, rest = parts[0], parts[1:]
        if not rest:
            if method == "GET":
                out = copybook.view(identifier)
                out["jobs"] = [job.view(len(job.lines)) for job in self.jobs.running() if getattr(job, "project", "") == "copy:" + identifier]
                return out
            if method == "PATCH":
                copybook.edit(identifier, body)
                return copybook.view(identifier)
            if method == "DELETE":
                copybook.delete(identifier)
                return {"ok": True}
        action = rest[0]
        if action == "facts" and method == "POST":
            copybook.save_fact(identifier, str(body.get("id", "")), body)
            return copybook.view(identifier)
        if action == "facts" and method == "DELETE":
            copybook.delete_fact(identifier, str(body.get("id", "")))
            return copybook.view(identifier)
        if action in ("generate", "review") and method == "POST":
            busy = [job for job in self.jobs.running() if getattr(job, "project", "") == "copy:" + identifier]
            if busy:
                return {"job": busy[0].id}
            if action == "generate":
                job = self.jobs.start("copy", "写候选稿", lambda job: copybook.generate(s, identifier, job))
            else:
                text = str(body.get("text", ""))
                job = self.jobs.start("copy", "核对依据", lambda job: copybook.review(s, identifier, text, job))
            job.project = "copy:" + identifier
            return {"job": job.id}
        if action == "scripts" and method == "POST":
            copybook.save_script(identifier, str(body.get("title", "")), str(body.get("text", "")), str(body.get("status", "")),
                                 str(body.get("parent", "")))
            return copybook.view(identifier)
        if action == "scripts" and method == "DELETE":
            copybook.delete_script(identifier, str(body.get("id", "")))
            return copybook.view(identifier)
        if action == "use" and method == "POST":
            return {"id": copybook.use(identifier, str(body.get("script", "")), str(body.get("project", "")))}
        raise LookupError

    # ---------- 素材库 ----------
    def footage(self, method, parts, body):
        s = self.settings
        if not parts and method == "GET":
            rows = footage.clips()
            for row in rows:
                row["thumb"] = f"/thumb?path={quote(row['path'])}&t={self.token}" if not row["missing"] else ""
            return {"clips": rows, "projects": [{"id": key, "title": record.get("title") or "短视频"}
                                                for key, record in sorted(studio.library().entries.items(),
                                                                          key=lambda pair: pair[1].get("web_updated") or 0, reverse=True)]}
        if parts == ["clip"] and method == "GET":
            out = footage.detail(s, str(body.get("path", "")))
            out["video_url"] = self.media(out["path"]) if not out["missing"] else ""
            return out
        if parts == ["tags"] and method == "PUT":
            footage.set_tags(str(body.get("path", "")), body.get("tags", []))
            return {"ok": True}
        if parts == ["label"] and method == "POST":
            paths = [str(item) for item in body.get("paths") or []][:40]
            job = self.jobs.start("label", f"识别 {len(paths)} 段素材", lambda job: footage.label(s, paths, job))
            return {"job": job.id}
        if parts == ["cut"] and method == "POST":
            clip = footage.cut(str(body.get("path", "")), body.get("start_ms", 0), body.get("end_ms", 0), str(body.get("project", "")))
            return {"path": clip["path"], "name": clip["name"]}
        if parts == ["pick"] and method == "POST":
            added, errors = footage.add_loose(studio.pick_files())
            return {"added": added, "errors": errors}
        if parts == ["forget"] and method == "POST":
            footage.forget(str(body.get("path", "")))
            return {"ok": True}
        raise LookupError

    def provider(self, provider_id):
        for item in self.settings.raw()["providers"]:
            if item["id"] == provider_id:
                return item
        raise ValueError("没有找到这个服务。")


class Handler(BaseHTTPRequestHandler):
    console = None
    server_version = "VideoWorkbench"

    def log_message(self, format, *args):
        pass

    def allowed_host(self):
        host = self.headers.get("Host", "")
        return host in (f"127.0.0.1:{self.console.port}", f"localhost:{self.console.port}")

    def send(self, status, payload=b"", content_type="application/json; charset=utf-8", extra=None):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for key, value in (extra or {}).items():
            self.send_header(key, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(payload)

    def send_json(self, status, data):
        self.send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def do_GET(self):
        self.route("GET")

    def do_POST(self):
        self.route("POST")

    def do_PUT(self):
        self.route("PUT")

    def do_PATCH(self):
        self.route("PATCH")

    def do_DELETE(self):
        self.route("DELETE")

    def route(self, method):
        self.console.watch.begin()
        try:
            return self.dispatch(method)
        finally:
            self.console.watch.end()

    def dispatch(self, method):
        if not self.allowed_host():
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "只接受本机访问。"})
        url = urlparse(self.path)
        path = url.path
        query = dict(parse_qsl(url.query))
        if path == "/alive" and method == "GET":
            # No token: a second start uses this to tell the workbench from another program on the port.
            return self.send_json(HTTPStatus.OK, {"app": instance.APP, "root": str(p.ROOT), "pid": os.getpid(),
                                                  "version": instance.release(), "busy": bool(self.console.jobs.running())})
        if path == "/api/benchmarks/upload" and method == "PUT":
            return self.upload_benchmark(query)
        if path.startswith("/api/") and method == "PUT" and path.endswith("/upload"):
            return self.upload(path, query)
        if path.startswith("/api/"):
            return self.api(method, path, query)
        if path in ("/media", "/thumb") and method == "GET":
            return self.media(path, query)
        if method != "GET":
            return self.send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "不支持这个操作。"})
        if path in ("/", "/index.html"):
            page = (STATIC / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", self.console.token)
            return self.send(HTTPStatus.OK, page.encode("utf-8"), "text/html; charset=utf-8", {
                "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; media-src 'self'; style-src 'self' 'unsafe-inline'; "
                                           "script-src 'self'; connect-src 'self'; frame-ancestors 'none'"})
        target = (STATIC / path.lstrip("/")).resolve()
        if not target.is_relative_to(STATIC.resolve()) or not target.is_file():
            return self.send_json(HTTPStatus.NOT_FOUND, {"error": "没有这个文件。"})
        kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if kind.startswith("text/") or kind.endswith("javascript"):
            kind += "; charset=utf-8"
        self.send(HTTPStatus.OK, target.read_bytes(), kind)

    def upload(self, path, query):
        """PUT /api/projects/<id>/upload?name=…: the file body is streamed to disk, then added as footage."""
        if not secrets.compare_digest(self.headers.get("X-WB-Token", ""), self.console.token):
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "页面已过期，请刷新。"})
        identifier = path.strip("/").split("/")[2]
        length = int(self.headers.get("Content-Length") or 0)
        try:
            if identifier not in studio.library().entries:
                raise ValueError("没有这个视频项目。")
            if not 0 < length <= studio.MAX_UPLOAD:
                raise ValueError("文件是空的或超过 8 GB。")
            target = studio.upload_target(identifier, query.get("name", ""))
        except ValueError as error:
            return self.send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(error)})
        partial = target.with_name(target.name + ".part")
        remaining = length
        with partial.open("wb") as stream:
            while remaining:
                chunk = self.rfile.read(min(1 << 20, remaining))
                if not chunk:
                    break
                stream.write(chunk)
                remaining -= len(chunk)
        if remaining:
            partial.unlink(missing_ok=True)
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "上传中断了，请重试。"})
        partial.replace(target)
        added, errors = studio.add_assets(identifier, [target])
        if errors:
            target.unlink(missing_ok=True)
            return self.send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": errors[0]})
        return self.send_json(HTTPStatus.OK, {"added": added, "name": target.name})

    def receive(self, target, length):
        """Stream the request body to target; False when the upload broke off."""
        partial = target.with_name(target.name + ".part")
        remaining = length
        with partial.open("wb") as stream:
            while remaining:
                chunk = self.rfile.read(min(1 << 20, remaining))
                if not chunk:
                    break
                stream.write(chunk)
                remaining -= len(chunk)
        if remaining:
            partial.unlink(missing_ok=True)
            return False
        partial.replace(target)
        return True

    def upload_benchmark(self, query):
        """PUT /api/benchmarks/upload?name=…: a benchmark video; its analysis starts right away."""
        if not secrets.compare_digest(self.headers.get("X-WB-Token", ""), self.console.token):
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "页面已过期，请刷新。"})
        length = int(self.headers.get("Content-Length") or 0)
        try:
            if not 0 < length <= benchmarks.UPLOAD_LIMIT:
                raise ValueError("文件是空的或超过 2 GB。")
            target = benchmarks.upload_target(query.get("name", ""))
        except ValueError as error:
            return self.send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(error)})
        if not self.receive(target, length):
            return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "上传中断了，请重试。"})
        try:
            identifier = benchmarks.add(target, move=True)
        except (ValueError, OSError) as error:
            target.unlink(missing_ok=True)
            return self.send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(error).splitlines()[0]})
        return self.send_json(HTTPStatus.OK, {"id": identifier, "job": self.console.analyze(identifier)})

    def media(self, path, query):
        """Files under the workbench's own folders, with Range support so the video player can seek."""
        if not secrets.compare_digest(query.get("t", ""), self.console.token):
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "页面已过期，请刷新。"})
        try:
            target = Path(query.get("path", "")).resolve()
            known = footage.known_files()
            if path == "/thumb":
                if str(target) not in known:
                    raise ValueError
                target = studio.asset_thumb(target)
            elif not (any(target.is_relative_to(root) for root in studio.media_roots()) or str(target) in known) \
                    or not target.is_file():
                raise ValueError
        except (ValueError, OSError):
            return self.send_json(HTTPStatus.NOT_FOUND, {"error": "没有这个文件。"})
        size = target.stat().st_size
        kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        start, end = 0, size - 1
        ranged = re.fullmatch(r"bytes=(\d*)-(\d*)", self.headers.get("Range", ""))
        if ranged and size:
            first, last = ranged.groups()
            if first:
                start, end = int(first), min(int(last) if last else size - 1, size - 1)
            elif last:
                start, end = max(0, size - int(last)), size - 1
            if start > end:
                self.send_response(HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
        self.send_response(HTTPStatus.PARTIAL_CONTENT if ranged else HTTPStatus.OK)
        self.send_header("Content-Type", kind)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        if ranged:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        with target.open("rb") as stream:
            stream.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                chunk = stream.read(min(1 << 20, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return
                remaining -= len(chunk)

    def api(self, method, path, query=None):
        if not secrets.compare_digest(self.headers.get("X-WB-Token", ""), self.console.token):
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "页面已过期，请刷新。"})
        body = dict(query or {})
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self.send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "内容太大。"})
        if length:
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8"))
            except (UnicodeError, ValueError):
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "请求内容不是 JSON。"})
            if not isinstance(body, dict):
                return self.send_json(HTTPStatus.BAD_REQUEST, {"error": "请求内容格式不对。"})
        try:
            return self.send_json(HTTPStatus.OK, self.console.handle(method, path, body))
        except LookupError:
            return self.send_json(HTTPStatus.NOT_FOUND, {"error": "没有这个接口。"})
        except environment.MissingComponent as error:
            return self.send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(error), "fix": error.component})
        except ValueError as error:
            return self.send_json(HTTPStatus.UNPROCESSABLE_ENTITY, {"error": str(error)})
        except Exception as error:  # noqa: BLE001 - the console shows a sentence instead of a dropped connection
            return self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": f"出错了：{type(error).__name__}: {error}"})


def make_server(console, port=0, fallback=True):
    """A server on 127.0.0.1:port; when the port is taken, any free port (or OSError when fallback is off)."""
    handler = type("ConsoleHandler", (Handler,), {"console": console})
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    except OSError:
        if not fallback:
            raise
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    console.port = server.server_address[1]
    console.stop = lambda: threading.Thread(target=server.shutdown, name="shutdown", daemon=True).start()
    return server


def default_console():
    environment.use_installed()
    return Console(Settings(p.STATE / "console.json", default_store(p.STATE)), jobs=Jobs(p.STATE / "jobs.json"))
