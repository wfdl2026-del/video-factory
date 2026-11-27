"""Step 2 checks: model routing with fallback, settings reaching the pipeline, and the video project API."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
import unittest.mock
from copy import deepcopy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

HOME = os.environ.setdefault("VIDEO_WORKBENCH_HOME", tempfile.mkdtemp(prefix="vw-studio-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from workbench import ai, options, pipeline as p, publish, quick_video, shot_labels, shot_list, wording  # noqa: E402
from workbench.web import studio  # noqa: E402
from workbench.web.keystore import FileStore  # noqa: E402
from workbench.web.server import Console, make_server  # noqa: E402
from workbench.web.settings import Settings  # noqa: E402

LIST_REPLY = {"items": [{"role": role, "what": f"手把陶泥放在转盘中间，第{index}步", "framing": "近景", "seconds": 20, "how": "镜头放低"}
                        for index, role in enumerate(["开场", "过程", "过程", "过程", "结果", "细节", "过程", "过程", "过程"], 1)]}


class ChatServer(BaseHTTPRequestHandler):
    """OpenAI-compatible chat endpoint. mode: fail (HTTP 500), bad (not the asked JSON, then right on retry), ok."""

    mode = "ok"
    calls = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).calls.append(body)
        if self.mode == "fail":
            self.send_response(500)
            self.end_headers()
            self.wfile.write(b'{"error": "overloaded"}')
            return
        text = json.dumps(LIST_REPLY, ensure_ascii=False)
        if self.mode == "bad" and len(type(self).calls) == 1:
            text = '{"items": "not a list"}'
        reply = json.dumps({"choices": [{"message": {"content": "```json\n" + text + "\n```"}}]}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(reply)))
        self.end_headers()
        self.wfile.write(reply)


def chat(mode):
    handler = type(f"Chat{mode}", (ChatServer,), {"mode": mode, "calls": []})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, handler, f"http://127.0.0.1:{server.server_address[1]}/v1"


def provider(name, base):
    return {"id": name, "name": name, "kind": "openai", "base": base, "model": "m"}


class Routing(unittest.TestCase):
    def setUp(self):
        self.servers = []

    def tearDown(self):
        for server in self.servers:
            server.shutdown()
            server.server_close()

    def start(self, mode):
        server, handler, base = chat(mode)
        self.servers.append(server)
        return handler, base

    def test_primary_answers(self):
        handler, base = self.start("ok")
        router = ai.Router({"write": [(provider("首选", base), "k1")]})
        with ai.installed(router), tempfile.TemporaryDirectory() as folder:
            listing = shot_list.make(shot_labels.executable(), "陶艺工作室拉坯")
        self.assertEqual(len(handler.calls), 1)
        self.assertEqual(handler.calls[0]["model"], "m")
        self.assertIn("只输出一个 JSON 对象", handler.calls[0]["messages"][0]["content"])
        self.assertEqual(router.summary()[0]["used"], {"首选": 1})
        self.assertEqual(len(listing["items"]), options.DEFAULT.list_max)   # the reply had 9; the setting caps it
        del folder

    def test_backup_takes_over_and_reason_is_kept(self):
        failing, bad_base = self.start("fail")
        working, good_base = self.start("ok")
        lines = []
        router = ai.Router({"write": [(provider("首选", bad_base), "k1"), (provider("备用", good_base), "k2")]}, lines.append)
        with ai.installed(router):
            shot_list.make(shot_labels.executable(), "陶艺工作室拉坯")
        self.assertEqual((len(failing.calls), len(working.calls)), (1, 1))
        row = router.summary()[0]
        self.assertEqual(row["used"], {"备用": 1})
        self.assertIn("首选：服务返回错误 500", row["failures"][0])
        self.assertTrue(any("由备用 备用 完成" in line for line in lines))

    def test_reply_that_does_not_fit_is_asked_again(self):
        handler, base = self.start("bad")
        router = ai.Router({"write": [(provider("首选", base), "k1")]})
        with ai.installed(router):
            shot_list.make(shot_labels.executable(), "陶艺工作室拉坯")
        self.assertEqual(len(handler.calls), 2)
        self.assertIn("上一次的回复不合格", handler.calls[1]["messages"][0]["content"])

    def test_pictures_go_to_the_see_route_only(self):
        handler, base = self.start("ok")
        router = ai.Router({"write": [(provider("写", base), "k")], "see": []})
        with tempfile.TemporaryDirectory() as folder:
            image = Path(folder) / "a.jpg"
            image.write_bytes(b"\xff\xd8\xff\xe0")
            with self.assertRaisesRegex(ValueError, "看素材画面"):
                router.ask(Path(folder), {"type": "object"}, "看图", image)
        self.assertEqual(handler.calls, [])

    def test_conform(self):
        schema = {"type": "object", "properties": {"n": {"type": "integer"}, "e": {"type": "string", "enum": ["a", ""]}},
                  "required": ["n", "e"], "additionalProperties": False}
        self.assertEqual(ai.conform(schema, {"n": "3", "e": "a", "extra": 1}), {"n": 3, "e": "a"})
        with self.assertRaises(ai.Unfit):
            ai.conform(schema, {"n": 1, "e": "b"})
        self.assertEqual(ai.parse_json('好的：\n{"n": 1, "e": ""}'), {"n": 1, "e": ""})

    def test_voice_fallback(self):
        calls = []
        router = ai.Router({"voice": [({"id": "w", "name": "Windows 语音", "kind": "windows"}, ""),
                                      ({"id": "e", "name": "Edge 在线语音", "kind": "edge"}, "")]})
        original = p.prepare

        def fake(project, progress, previous_folder=None, *, duration_bounds=None):
            calls.append(project["voice_provider"])
            if project["voice_provider"] == "windows":
                raise p.VoiceError("Windows 本机语音只能在 Windows 上用。")
            return {"voice": project["voice_provider"]}

        p.prepare = fake
        try:
            with ai.installed(router):
                prepared = quick_video.prepare_voiced({}, print, None, (20, 30))
        finally:
            p.prepare = original
        self.assertEqual(calls, ["windows", "edge"])
        self.assertEqual(prepared["voice"], "edge")
        voice = router.summary()[0]
        self.assertEqual(voice["used"], {"Edge 在线语音": 1})
        self.assertIn("只能在 Windows", voice["failures"][0])


class JobIsolation(unittest.TestCase):
    """Review findings on step 2: one job must not clear another's MiniMax key, footage changed during a run
    is kept, and a routed job with no usable voice stops instead of using an unassigned one."""

    class Job:
        @staticmethod
        def log(note):
            pass

    def test_jobs_side_by_side_keep_their_own_key_options_and_services(self):
        """「同时生成」: two jobs in two threads at once; each sees only its own MiniMax key, options and router."""
        from workbench import minimax_voice

        def router_for(key):
            return ai.Router({"voice": [({"id": "minimax", "name": "MiniMax", "kind": "minimax"}, key)]})

        seen, both_inside = {}, threading.Barrier(2, timeout=5)
        builds = {"one": options.replace(options.DEFAULT, target_seconds=12), "two": options.replace(options.DEFAULT, target_seconds=25)}
        with unittest.mock.patch.object(studio, "build_options", side_effect=lambda settings: builds[settings]), \
                unittest.mock.patch.object(studio, "build_router", side_effect=lambda settings, log: router_for("key-" + settings)):
            def job(name):
                with studio.running(name, self.Job) as router:
                    both_inside.wait()       # both jobs are running at this moment
                    seen[name] = (minimax_voice.KEY_OVERRIDE.get(), options.get().target_seconds,
                                  shot_labels.ROUTER is router, shot_labels.executable() is router)
                    both_inside.wait()
            threads = [threading.Thread(target=job, args=(name,)) for name in ("one", "two")]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(10)
        self.assertEqual(seen, {"one": ("key-one", 12, True, True), "two": ("key-two", 25, True, True)})
        # Outside a job nothing is left behind.
        self.assertIsNone(minimax_voice.KEY_OVERRIDE.get())
        self.assertIsNone(shot_labels.ROUTER)
        self.assertEqual(options.get(), options.DEFAULT)

    def test_footage_changed_during_generation_is_kept(self):
        identifier = studio.create("素材改动")
        studio.change(identifier, lambda record: record.__setitem__("assets", [{"path": "/old.mp4", "name": "old.mp4"}]))
        snapshot = deepcopy(studio.library().entries[identifier])
        # While the job runs the person removes old.mp4 and adds new.mp4.
        studio.change(identifier, lambda record: record.__setitem__("assets", [{"path": "/new.mp4", "name": "new.mp4"}]))
        snapshot["assets"].append({"path": "/cut-1.mp4", "name": "cut-1.mp4", "quick_cut": True})
        snapshot["rows"] = [{"line": "一句", "asset": "/cut-1.mp4"}]
        router = unittest.mock.Mock(summary=lambda: [])
        studio.finish(identifier, snapshot, {"video": str(Path(HOME) / "none" / "成片.mp4"), "duration": 1}, router)
        saved = studio.library().entries[identifier]
        self.assertEqual([item["path"] for item in saved["assets"]], ["/new.mp4", "/cut-1.mp4"])
        self.assertEqual(saved["rows"], snapshot["rows"])

    def test_disabled_service_is_named_when_nothing_is_left(self):
        folder = Path(tempfile.mkdtemp(dir=HOME))
        settings = Settings(folder / "console.json", FileStore(folder / "keys.json"))
        settings.set_routes({"see": ["claude", ""]})   # Claude Code is off by default
        router = studio.build_router(settings, lambda line: None)
        with self.assertRaisesRegex(ValueError, "看素材画面.*Claude Code 已停用"):
            router.ask(folder, {"type": "object"}, "看图", image=folder / "x.jpg")

    def test_routed_job_without_voice_service_stops(self):
        called = []
        with unittest.mock.patch.object(p, "prepare", side_effect=lambda *a, **k: called.append(1)):
            with ai.installed(ai.Router({"voice": []})):
                with self.assertRaisesRegex(ValueError, "配音没有可用的服务"):
                    quick_video.prepare_voiced({"voice_provider": "minimax"}, print, None, (20, 30))
            quick_video.prepare_voiced({}, print, None, (20, 30))   # the Tk workbench (no router) is unchanged
        self.assertEqual(called, [1])


class SettingsReachPipeline(unittest.TestCase):
    def setUp(self):
        folder = Path(tempfile.mkdtemp(dir=HOME))
        self.settings = Settings(folder / "console.json", FileStore(folder / "keys.json"))

    def test_options_from_settings(self):
        s = self.settings
        s.set_module("shot_list", values={"max_items": 6, "tips": "竖着拍\n拍满 5 秒"})
        s.set_module("understand", values={"target_seconds": 15, "max_seconds": 25, "max_shot_seconds": 4.5})
        s.set_module("subtitle", values={"size": 64})
        platforms = s.raw()["platforms"]
        platforms[1]["enabled"] = False             # 快手 off
        platforms[3]["bottom"] = 500                # 小红书 needs more room at the bottom
        s.set_platforms(platforms)
        s.set_shops([{"name": "泥巴陶艺", "points": "可以带走自己做的杯子", "visit": "提前一天预约"}])
        s.set_wording([], [{"source": "包教包会", "reason": "承诺"}])
        o = studio.build_options(s)
        self.assertEqual((o.list_max, o.tips), (6, ("竖着拍", "拍满 5 秒")))
        self.assertEqual((o.target_seconds, o.max_seconds, o.max_shot_ms), (15, 25, 4500))
        self.assertEqual((o.caption_size, o.caption_bottom), (64, 500))
        self.assertNotIn("快手", o.platform_names())
        self.assertEqual(o.shop["name"], "泥巴陶艺")
        with options.applied(o):
            self.assertIn(("包教包会", "承诺"), wording.check("三小时包教包会"))
            self.assertEqual(quick_video.placement({"phase": "动作", "start_ms": 0, "end_ms": 20000, "key_ms": 5000,
                                                    "range_start_ms": 0, "range_end_ms": 20000, "next_start_ms": 20000}, True)[1] -
                             quick_video.placement({"phase": "动作", "start_ms": 0, "end_ms": 20000, "key_ms": 5000,
                                                    "range_start_ms": 0, "range_end_ms": 20000, "next_start_ms": 20000}, True)[0], 4500)
            schema = publish.copy_schema(o.platform_names())
            self.assertNotIn("快手", schema["properties"]["platforms"]["required"])
            with tempfile.TemporaryDirectory() as folder:
                ass = publish.safe_caption_ass([], Path(folder) / "a.ass").read_text(encoding="utf-8")
            self.assertIn(",64,", ass)
            self.assertIn(",500,1", ass)
        self.assertIs(options.get(), options.DEFAULT)   # applied only inside the block


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class ProjectApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(tempfile.mkdtemp(dir=HOME))
        cls.console = Console(Settings(folder / "console.json", FileStore(folder / "keys.json")))
        cls.server = make_server(cls.console)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.console.port}"
        cls.clip = folder / "clip.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25", "-t", "2",
                        "-pix_fmt", "yuv420p", str(cls.clip)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, method, path, body=None, raw=None, headers=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        request = Request(self.base + path, data=data, method=method,
                          headers={"X-WB-Token": self.console.token, "Content-Type": "application/json", **(headers or {})})
        try:
            with urlopen(request, timeout=20) as response:
                return response.status, response.read(), response.headers
        except HTTPError as error:
            return error.code, error.read(), error.headers

    def test_create_upload_and_media(self):
        status, body, _ = self.call("POST", "/api/projects", {"title": "陶艺体验"})
        identifier = json.loads(body)["id"]
        self.call("PATCH", f"/api/projects/{identifier}", {"topic": "我们陶艺工作室带顾客拉坯做一个小陶罐"})
        status, body, _ = self.call("PUT", f"/api/projects/{identifier}/upload?name={quote('拉坯.mp4')}", raw=self.clip.read_bytes(),
                                    headers={"Content-Type": "application/octet-stream"})
        self.assertEqual(status, 200, body)
        status, body, _ = self.call("PUT", f"/api/projects/{identifier}/upload?name=../../evil.exe", raw=b"x" * 10)
        self.assertEqual(status, 422)
        status, body, _ = self.call("GET", f"/api/projects/{identifier}")
        view = json.loads(body)
        self.assertEqual(view["topic"], "我们陶艺工作室带顾客拉坯做一个小陶罐")
        self.assertEqual([asset["name"] for asset in view["assets"]], ["拉坯.mp4"])
        self.assertTrue(Path(view["assets"][0]["path"]).is_relative_to(studio.UPLOADS.resolve()))
        status, image, headers = self.call("GET", view["assets"][0]["thumb"])
        self.assertEqual((status, headers["Content-Type"]), (200, "image/png"))
        # Ranged reads of a file in the uploads folder (how the video player seeks), and nothing outside it.
        media = f"/media?path={quote(view['assets'][0]['path'])}&t={self.console.token}"
        status, part, headers = self.call("GET", media, headers={"Range": "bytes=10-19"})
        self.assertEqual((status, len(part)), (206, 10))
        self.assertEqual(part, self.clip.read_bytes()[10:20])
        # Encoded like the page encodes it: a checkout path with spaces must reach the server and still be refused.
        outside = quote(str(Path(__file__).resolve()))
        self.assertEqual(self.call("GET", f"/media?path={outside}&t={self.console.token}")[0], 404)
        self.assertEqual(self.call("GET", media.replace(self.console.token, "wrong"))[0], 403)
        status, body, _ = self.call("GET", "/api/projects")
        self.assertIn(identifier, [row["id"] for row in json.loads(body)["projects"]])

    def test_generate_needs_topic_and_footage(self):
        identifier = json.loads(self.call("POST", "/api/projects", {"title": "空的"})[1])["id"]
        job = json.loads(self.call("POST", f"/api/projects/{identifier}/generate")[1])["job"]
        for _ in range(100):
            state = json.loads(self.call("GET", f"/api/jobs/{job}")[1])
            if state["status"] != "running":
                break
            threading.Event().wait(0.05)
        self.assertEqual(state["status"], "failed")
        self.assertIn("写一句这条视频想讲什么", state["error"])


if __name__ == "__main__":
    unittest.main()
