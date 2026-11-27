"""Console checks that run on any machine: python -m unittest discover -s tests"""

import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HOME = tempfile.mkdtemp(prefix="vw-console-test-")
os.environ["VIDEO_WORKBENCH_HOME"] = HOME
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from workbench.web import catalog, environment, providers  # noqa: E402
from workbench.web.keystore import FileStore, hint  # noqa: E402
from workbench.web.server import Console, make_server  # noqa: E402
from workbench.web.settings import Settings  # noqa: E402

GOOD_KEY = "sk-" + "a1" * 16


class FakeModels(BaseHTTPRequestHandler):
    """An OpenAI-compatible /models endpoint that accepts only GOOD_KEY and records who asked."""

    models = ("deepseek-chat", "qwen-vl-max", "text-embedding-v3")
    seen = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        type(self).seen.append(self.headers.get("Authorization", ""))
        if self.path.endswith("/echo/models"):
            body = json.dumps({"error": {"message": f"Incorrect API key provided: {self.headers.get('Authorization', '')[7:]}"}}).encode()
            self.send_response(400)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if not self.path.endswith("/models"):
            self.send_response(404)
            self.end_headers()
            return
        if self.headers.get("Authorization") != f"Bearer {GOOD_KEY}":
            self.send_response(401)
            self.end_headers()
            return
        body = json.dumps({"data": [{"id": model} for model in self.models]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Decoy(FakeModels):
    seen = []


def serve(handler):
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/v1"


class PasteDetection(unittest.TestCase):
    def test_key_formats_only_one_service_issues(self):
        cases = {
            "AIza" + "B" * 35: "gemini",
            "sk-ant-api03-" + "x" * 40: "anthropic",
            "sk-or-v1-" + "f" * 64: "openrouter",
            "sk-proj-" + "Q" * 40: "openai",
            "0123456789abcdef0123456789abcdef.AbCdEfGhIjKlMnOp": "zhipu",
            "3f2a9c1e-8b7d-4a6f-9e0c-1b2a3d4e5f60": "doubao",
            "sk-" + "q" * 48: "siliconflow",
        }
        for key, preset in cases.items():
            found = providers.detect(key)
            self.assertEqual(found["presets"][0], preset, key)
            self.assertEqual(found["key"], key)
            self.assertFalse(found["choose"])

    def test_a_deepseek_shaped_key_goes_to_deepseek_first(self):
        # sk- plus 32 hex digits: DeepSeek's form (通义千问 issues the same form, so it is named as the other one).
        found = providers.detect(GOOD_KEY)
        self.assertEqual((found["presets"], found["others"], found["choose"]), (["deepseek"], ["qwen"], False))
        self.assertIn("通义千问", found["by"])
        self.assertEqual(providers.detect("sk-" + "A1b2" * 5 + "T3BlbkFJ" + "C3d4" * 5)["presets"], ["openai"])
        kimi = providers.detect("sk-" + "aB3" * 16)
        self.assertEqual((kimi["presets"], kimi["others"]), (["kimi"], ["openai"]))
        self.assertEqual(providers.detect("sk-" + "q" * 48)["presets"], ["siliconflow"])     # exact forms still win

    def test_a_key_of_no_known_form_asks_which_service(self):
        found = providers.detect("sk-" + "Ab1x" * 6)
        self.assertTrue(found["choose"])
        self.assertEqual(found["presets"][:2], ["deepseek", "qwen"])

    def test_siliconflow_lists_its_speech_models_too(self):
        asked = []

        def fake(url, headers=None, data=None, timeout=0, secret=""):
            asked.append(url)
            if "type=audio" in url:
                return {"data": [{"id": "FunAudioLLM/SenseVoiceSmall"}, {"id": "TeleAI/TeleSpeechASR"}]}
            return {"data": [{"id": "deepseek-ai/DeepSeek-V3"}, {"id": "Qwen/Qwen2.5-VL-72B-Instruct"}]}

        with mock.patch.object(providers, "request", fake):
            models = providers.list_models("openai", "https://api.siliconflow.cn/v1", "sk-x")
            self.assertIn("FunAudioLLM/SenseVoiceSmall", models)
            self.assertEqual(providers.guess_caps("openai", "FunAudioLLM/SenseVoiceSmall"), ["asr"])
            self.assertEqual(asked, ["https://api.siliconflow.cn/v1/models", "https://api.siliconflow.cn/v1/models?type=audio&sub_type=speech-to-text"])
            asked.clear()
            providers.list_models("openai", "https://api.deepseek.com/v1", "sk-x")
            self.assertEqual(asked, ["https://api.deepseek.com/v1/models"])     # only 硅基流动 is asked twice

        def no_filter(url, **kwargs):
            if "type=audio" in url:
                raise ValueError("不认这个参数")
            return {"data": [{"id": "deepseek-ai/DeepSeek-V3"}]}

        with mock.patch.object(providers, "request", lambda url, *args, **kwargs: no_filter(url)):
            self.assertEqual(providers.list_models("openai", "https://api.siliconflow.cn/v1", "sk-x"), ["deepseek-ai/DeepSeek-V3"])

    def test_model_types_from_the_service_beat_the_name(self):
        def info(inputs, outputs=("text",)):
            return {"architecture": {"input_modalities": list(inputs), "output_modalities": list(outputs)}}
        self.assertEqual(providers.guess_caps("openai", "google/gemini-2.5-flash", info(["text", "image", "video", "audio"])),
                         ["write", "cover", "see", "video"])
        self.assertEqual(providers.guess_caps("openai", "deepseek/deepseek-chat", info(["text"])), ["write", "cover"])
        self.assertEqual(providers.guess_caps("openai", "openai/gpt-image-1", info(["text", "image"], ["image"])), [])
        # Without that, by name: video-capable OpenAI-compatible models.
        for model in ("qwen-vl-max", "qwen2.5-vl-72b-instruct", "qwen3-omni-flash", "glm-4.5v", "doubao-seed-1-6-250615"):
            self.assertIn("video", providers.guess_caps("openai", model), model)
        self.assertNotIn("video", providers.guess_caps("openai", "deepseek-chat"))

    def test_service_errors_never_repeat_the_key(self):
        message = providers.redact(f"Incorrect API key provided: {GOOD_KEY}", GOOD_KEY)
        self.assertNotIn(GOOD_KEY, message)
        self.assertNotIn(GOOD_KEY[:10], providers.redact(f"key {GOOD_KEY[:10]}***", GOOD_KEY))

    def test_address_or_name_wins_over_key_format(self):
        found = providers.detect(f"DEEPSEEK_API_KEY={GOOD_KEY}")
        self.assertEqual(found["presets"], ["deepseek"])
        curl = ('curl https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions -H "Authorization: Bearer '
                f'{GOOD_KEY}" -d \'{{"model": "qwen-plus"}}\'')
        found = providers.detect(curl)
        self.assertEqual(found["presets"], ["qwen"])
        self.assertEqual(found["base"], "https://dashscope.aliyuncs.com/compatible-mode/v1")
        self.assertEqual(found["model"], "qwen-plus")
        self.assertEqual(found["key"], GOOD_KEY)

    def test_unknown_address_is_a_custom_service(self):
        found = providers.detect("https://llm.example.com/v1 my-secret-key-1234567890")
        self.assertEqual(found["presets"], ["custom"])
        self.assertEqual(found["base"], "https://llm.example.com/v1")
        self.assertEqual(found["key"], "my-secret-key-1234567890")
        found = providers.detect("http://127.0.0.1:9601/v1 sk-bridge-0123456789abcdefghij")
        self.assertEqual(found["key"], "sk-bridge-0123456789abcdefghij")
        self.assertEqual((found["presets"], found["choose"]), (["custom"], False))
        found = providers.detect("API_BASE=https://llm.example.com/v1\nAPI_KEY=Abc123def456ghi789jkl")
        self.assertEqual((found["base"], found["key"]), ("https://llm.example.com/v1", "Abc123def456ghi789jkl"))

    def test_capability_guesses(self):
        self.assertEqual(providers.guess_caps("openai", "deepseek-chat"), ["write", "cover"])
        self.assertIn("see", providers.guess_caps("openai", "qwen-vl-max"))
        self.assertEqual(providers.guess_caps("openai", "text-embedding-v3"), [])
        self.assertIn("video", providers.guess_caps("gemini", "gemini-2.5-pro"))

    def test_key_hint_never_shows_the_key(self):
        self.assertEqual(hint(GOOD_KEY), "sk-a…a1a1")
        self.assertNotIn(GOOD_KEY[4:-4], hint(GOOD_KEY))


class SettingsRules(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=HOME))
        self.keys = FileStore(self.folder / "keys.json")
        self.settings = Settings(self.folder / "console.json", self.keys)

    def test_defaults_cover_every_module_and_capability(self):
        data = self.settings.public()
        self.assertEqual(set(data["modules"]), {item["id"] for item in catalog.MODULES})
        self.assertEqual(set(data["routes"]), set(catalog.CAPABILITY_IDS))
        self.assertEqual(data["modules"]["shot_list"]["values"]["max_items"], 7)

    def test_add_provider_keeps_key_out_of_settings_file(self):
        provider_id = self.settings.add_provider({"kind": "openai", "preset": "deepseek", "name": "DeepSeek",
                                                  "base": "https://api.deepseek.com/v1", "models": ["deepseek-chat"],
                                                  "caps": ["write", "cover"]}, GOOD_KEY)
        self.assertNotIn(GOOD_KEY, (self.folder / "console.json").read_text(encoding="utf-8"))
        self.assertEqual(self.keys.get(provider_id), GOOD_KEY)
        public = next(item for item in self.settings.public()["providers"] if item["id"] == provider_id)
        self.assertTrue(public["has_key"])
        self.assertNotIn(GOOD_KEY, json.dumps(self.settings.export()))
        self.settings.set_routes({"write": [provider_id, "codex"]})
        self.assertEqual(self.settings.route("write")[0]["id"], provider_id)
        with self.assertRaisesRegex(ValueError, "不能用这个服务"):
            self.settings.set_routes({"voice": [provider_id, ""]})
        self.settings.edit_provider(provider_id, {"enabled": False})
        self.assertEqual(self.settings.raw()["routes"]["write"][0], "")
        self.settings.delete_provider(provider_id)
        self.assertEqual(self.keys.get(provider_id), "")

    def test_new_model_list_and_default_model_save_together(self):
        provider_id = self.settings.add_provider({"kind": "openai", "preset": "kimi", "base": "https://api.moonshot.cn/v1",
                                                  "models": ["old-model"], "caps": ["write"]}, GOOD_KEY)
        self.settings.edit_provider(provider_id, {"models": ["old-model", "new-model"], "model": "new-model"})
        saved = next(item for item in self.settings.raw()["providers"] if item["id"] == provider_id)
        self.assertEqual(saved["model"], "new-model")

    def test_regex_rule_keeps_its_meaning_after_saving_again(self):
        self.settings.set_wording([], [{"source": "包.*过", "regex": True, "reason": "承诺"}])
        stored = self.settings.raw()["wording"]["custom"]
        self.settings.set_wording([], stored)
        self.settings.set_wording([], self.settings.raw()["wording"]["custom"])
        self.assertIn(("包.*过", "承诺"), self.settings.wording_rules())

    def test_builtin_services_cannot_be_deleted(self):
        with self.assertRaisesRegex(ValueError, "内置"):
            self.settings.delete_provider("codex")

    def test_module_values_are_checked(self):
        self.settings.set_module("shot_list", values={"max_items": 9})
        self.assertEqual(self.settings.module("shot_list")[1]["max_items"], 9)
        with self.assertRaisesRegex(ValueError, "最少值不能大于最多值"):
            self.settings.set_module("shot_list", values={"min_items": 10})
        with self.assertRaisesRegex(ValueError, "之间"):
            self.settings.set_module("subtitle", values={"size": 500})
        with self.assertRaisesRegex(ValueError, "不能关闭"):
            self.settings.set_module("understand", enabled=False)
        self.settings.set_module("feishu", enabled=False)
        self.assertFalse(self.settings.module("feishu")[0])

    def test_custom_words_are_escaped_and_used(self):
        self.settings.set_wording(["builtin-0"], [{"source": "秒杀、包过", "reason": "教培禁用"}])
        rules = self.settings.wording_rules()
        self.assertIn(("秒杀|包过", "教培禁用"), rules)
        self.assertNotIn(catalog.BUILTIN_RULES[0]["pattern"], [pattern for pattern, _ in rules])
        with self.assertRaisesRegex(ValueError, "写法不对"):
            self.settings.set_wording([], [{"source": "(", "regex": True}])

    def test_shops_and_platforms(self):
        self.settings.set_shops([{"name": "清爽理发", "points": "老师傅\n渐变推剪", "industry": "美发 / 理发"}])
        shop = self.settings.raw()["shops"][0]
        self.assertTrue(shop["default"])
        self.assertEqual(shop["points"], ["老师傅", "渐变推剪"])
        platforms = self.settings.raw()["platforms"]
        platforms[0]["bottom"] = 2000
        with self.assertRaisesRegex(ValueError, "之间"):
            self.settings.set_platforms(platforms)


class ConsoleApi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake, cls.fake_base = serve(FakeModels)
        cls.decoy, cls.decoy_base = serve(Decoy)
        folder = Path(tempfile.mkdtemp(dir=HOME))
        cls.console = Console(Settings(folder / "console.json", FileStore(folder / "keys.json")))
        cls.server = make_server(cls.console)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.console.port}"

    @classmethod
    def tearDownClass(cls):
        for server in (cls.server, cls.fake, cls.decoy):
            server.shutdown()
            server.server_close()

    def call(self, method, path, body=None, token=True, host=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-WB-Token"] = self.console.token
        if host:
            headers["Host"] = host
        request = Request(self.base + "/api/" + path, data=json.dumps(body).encode() if body is not None else None,
                          headers=headers, method=method)
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read())
        except HTTPError as error:
            return error.code, json.loads(error.read())

    def test_page_carries_token_and_api_needs_it(self):
        with urlopen(self.base + "/", timeout=10) as response:
            page = response.read().decode()
            self.assertIn("default-src 'self'", response.headers["Content-Security-Policy"])
        self.assertIn(self.console.token, page)
        self.assertEqual(self.call("GET", "state", token=False)[0], 403)
        self.assertEqual(self.call("GET", "state", host="evil.example:80")[0], 403)
        status, state = self.call("GET", "state")
        self.assertEqual(status, 200)
        self.assertIn("catalog", state)

    def test_static_files_stay_inside_folder(self):
        with urlopen(self.base + "/vendor/lucide.min.js", timeout=10) as response:
            self.assertEqual(response.status, 200)
        for path in ("/../server.py", "/%2e%2e/server.py"):
            with self.assertRaises(HTTPError):
                urlopen(self.base + path, timeout=10)

    def test_choosing_models_again_keeps_what_each_can_do(self):
        status, state = self.call("POST", "providers", {"key": GOOD_KEY, "entry": {
            "kind": "openai", "preset": "openrouter", "name": "OpenRouter", "base": self.fake_base, "models": ["a/one"],
            "caps": ["write"], "model_caps": {"a/one": ["write"]}}})
        added = state["id"]
        status, state = self.call("PATCH", f"providers/{added}", {"change": {
            "models": ["google/gemini-2.5-flash", "qwen/qwen-vl-max"], "caps": ["see", "video", "write"],
            "model_caps": {"google/gemini-2.5-flash": ["see", "video", "write"], "qwen/qwen-vl-max": ["see", "write", "voice"],
                           "not/chosen": ["see"]}}})
        self.assertEqual(status, 200)
        provider = next(item for item in state["providers"] if item["id"] == added)
        self.assertEqual(provider["models"], ["google/gemini-2.5-flash", "qwen/qwen-vl-max"])
        self.assertEqual(provider["model"], "google/gemini-2.5-flash")
        self.assertEqual(provider["model_caps"], {"google/gemini-2.5-flash": ["see", "video", "write"], "qwen/qwen-vl-max": ["see", "write"]})
        self.assertIn("video", provider["caps"])
        status, state = self.call("PUT", "routes", {"routes": {"video": [added, ""]}})
        self.assertEqual((status, state["routes"]["video"]), (200, [added, ""]))
        self.call("DELETE", f"providers/{added}")

    def test_paste_choose_models_and_add(self):
        original = {preset: catalog.PRESET_BY_ID[preset]["base"] for preset in catalog.SHARED_KEY_PRESETS}
        FakeModels.seen.clear()
        Decoy.seen.clear()
        try:
            for preset in catalog.SHARED_KEY_PRESETS:
                catalog.PRESET_BY_ID[preset]["base"] = self.decoy_base
            status, found = self.call("POST", "providers/detect", {"text": f"KEY={GOOD_KEY}"})
        finally:
            for preset, base in original.items():
                catalog.PRESET_BY_ID[preset]["base"] = base
        self.assertEqual(status, 200)
        self.assertEqual((found["presets"], found["others"], found["choose"]), (["deepseek"], ["qwen"], False))
        self.assertNotIn("key", found)
        self.assertNotIn(GOOD_KEY, json.dumps(found))
        self.assertTrue(found["key_found"])
        self.assertEqual(Decoy.seen, [], "detection must not send the key anywhere")
        # The person picked a service: the page sends the paste back, only that address is asked.
        status, reply = self.call("POST", "providers/models", {"kind": "openai", "base": self.fake_base, "paste": f"KEY={GOOD_KEY}"})
        self.assertEqual(FakeModels.seen, [f"Bearer {GOOD_KEY}"])
        self.assertEqual(Decoy.seen, [])
        self.assertEqual([item["id"] for item in reply["models"]], sorted(FakeModels.models))
        self.assertEqual(self.call("POST", "providers/models", {"kind": "openai", "base": self.fake_base, "key": "sk-wrong"})[1]["error"],
                         "服务拒绝了这个 Key（没有权限或已失效）。")
        status, state = self.call("POST", "providers", {"key": GOOD_KEY, "entry": {
            "kind": "openai", "preset": "qwen", "name": "通义", "base": self.fake_base, "models": ["qwen-vl-max"], "caps": ["see", "write"]}})
        self.assertEqual(status, 200)
        added = next(item for item in state["providers"] if item["id"] == state["id"])
        self.assertTrue(added["has_key"])
        self.assertNotIn(GOOD_KEY, json.dumps(state))
        status, tested = self.call("POST", f"providers/{state['id']}/test")
        self.assertEqual(status, 200, tested)
        self.assertIn("3 个模型", tested["message"])
        status, exported = self.call("GET", "export")
        self.assertNotIn(GOOD_KEY, json.dumps(exported))
        jobs_file = Path(self.console.settings.path).with_name("jobs.json")
        self.assertFalse(jobs_file.exists() and GOOD_KEY in jobs_file.read_text(encoding="utf-8"))

    def test_service_error_text_is_redacted(self):
        status, reply = self.call("POST", "providers/models", {"kind": "openai", "base": self.fake_base[:-3] + "/echo", "key": GOOD_KEY})
        self.assertEqual(status, 422)
        self.assertIn("Incorrect API key", reply["error"])
        self.assertNotIn(GOOD_KEY, reply["error"])

    def test_missing_component_offers_install_and_install_runs_as_job(self):
        demo = {"id": "demo_component", "name": "演示组件", "kind": "python", "module": "vw_demo_component", "package": "vw-demo", "for": "测试"}
        original_install = environment.install_python
        environment.COMPONENTS += (demo,)
        environment.BY_ID[demo["id"]] = demo
        environment.FOR_PROVIDER["edge"] = "demo_component"

        def fake_install(packages, job):
            environment.DEPS.mkdir(parents=True, exist_ok=True)
            job.run([sys.executable, "-c", f"open(r'{environment.DEPS / 'vw_demo_component.py'}', 'w').write('X = 1')"])

        environment.install_python = fake_install
        try:
            status, reply = self.call("POST", "providers/edge/test")
            self.assertEqual(status, 422)
            self.assertEqual(reply["fix"], "demo_component")
            status, started = self.call("POST", "environment/demo_component/install")
            self.assertEqual(status, 200)
            for _ in range(100):
                status, job = self.call("GET", f"jobs/{started['job']}")
                if job["status"] != "running":
                    break
                threading.Event().wait(0.05)
            self.assertEqual(job["status"], "done", job)
            states = {row["id"]: row["state"] for row in self.call("GET", "environment")[1]["components"]}
            self.assertEqual(states["demo_component"], "ok")
            self.assertEqual(self.call("POST", "providers/edge/test")[0], 200)
        finally:
            environment.install_python = original_install
            environment.COMPONENTS = environment.COMPONENTS[:-1]
            environment.BY_ID.pop(demo["id"])
            environment.FOR_PROVIDER["edge"] = "edge_tts"

    def test_errors_come_back_as_sentences(self):
        status, reply = self.call("PUT", "modules/shot_list", {"values": {"min_items": 11}})
        self.assertEqual(status, 422)
        self.assertIn("之间", reply["error"])
        self.assertEqual(self.call("GET", "nothing")[0], 404)

    def test_the_old_workbench_is_not_opened_from_here(self):
        # Everything it did is in the console now; the endpoint that launched it is gone.
        self.assertEqual(self.call("POST", "legacy")[0], 404)


if __name__ == "__main__":
    unittest.main()
