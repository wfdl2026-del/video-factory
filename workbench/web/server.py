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
import subprocess
import sys
from urllib.parse import parse_qsl, unquote, urlparse

from .. import pipeline as p
from . import catalog, environment, providers
from .jobs import Jobs
from .keystore import default_store, hint
from .settings import Settings

STATIC = Path(__file__).with_name("static")
MAX_BODY = 2_000_000
VERSION = "0.1"


class Console:
    """Everything a request handler needs; one per running server."""

    def __init__(self, settings, *, legacy=None, jobs=None):
        self.settings = settings
        self.jobs = jobs or Jobs()
        self.token = secrets.token_urlsafe(24)
        self.legacy = legacy or open_legacy
        self.port = 0

    def state(self):
        data = self.settings.public()
        data["env"] = {"version": VERSION, "windows": os.name == "nt", "data_home": str(p.DATA_HOME)}
        data["components"] = environment.status()
        data["installing"] = {job.result_hint: job.id for job in self.jobs.running("install") if getattr(job, "result_hint", "")}
        return data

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
            models = providers.list_models(kind, base, key)
            return {"models": [{"id": model, "caps": providers.guess_caps(kind, model)} for model in models]}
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
        if route == ("POST", "legacy"):
            self.legacy()
            return {"message": "原工作台正在打开。"}
        raise LookupError

    def provider(self, provider_id):
        for item in self.settings.raw()["providers"]:
            if item["id"] == provider_id:
                return item
        raise ValueError("没有找到这个服务。")


def open_legacy():
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    python = Path(sys.executable)
    windowed = python.with_name("pythonw.exe")
    subprocess.Popen([str(windowed if windowed.is_file() else python), "-m", "workbench"],
                     cwd=str(Path(__file__).resolve().parents[2]), creationflags=flags)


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
        if not self.allowed_host():
            return self.send_json(HTTPStatus.FORBIDDEN, {"error": "只接受本机访问。"})
        url = urlparse(self.path)
        path = url.path
        if path.startswith("/api/"):
            return self.api(method, path, dict(parse_qsl(url.query)))
        if method != "GET":
            return self.send_json(HTTPStatus.METHOD_NOT_ALLOWED, {"error": "不支持这个操作。"})
        if path in ("/", "/index.html"):
            page = (STATIC / "index.html").read_text(encoding="utf-8").replace("__TOKEN__", self.console.token)
            return self.send(HTTPStatus.OK, page.encode("utf-8"), "text/html; charset=utf-8", {
                "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                                           "script-src 'self'; connect-src 'self'; frame-ancestors 'none'"})
        target = (STATIC / path.lstrip("/")).resolve()
        if not target.is_relative_to(STATIC.resolve()) or not target.is_file():
            return self.send_json(HTTPStatus.NOT_FOUND, {"error": "没有这个文件。"})
        kind = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if kind.startswith("text/") or kind.endswith("javascript"):
            kind += "; charset=utf-8"
        self.send(HTTPStatus.OK, target.read_bytes(), kind)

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


def make_server(console, port=0):
    handler = type("ConsoleHandler", (Handler,), {"console": console})
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
    except OSError:
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    console.port = server.server_address[1]
    return server


def default_console():
    environment.use_installed()
    return Console(Settings(p.STATE / "console.json", default_store(p.STATE)), jobs=Jobs(p.STATE / "jobs.json"))
