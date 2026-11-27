"""对标拆解 and 模板库: measuring cuts, tidying the model's sections, templates, the similarity check and how a template
reaches the shot list and the planner. The model is scripted; FFmpeg runs only when it is installed."""

import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen

os.environ.setdefault("VIDEO_WORKBENCH_HOME", tempfile.mkdtemp(prefix="vw-bench-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from workbench import benchmark as b, options, pipeline as p, quick_video, shot_labels, shot_list  # noqa: E402
from workbench.web import studio  # noqa: E402
from workbench.web.keystore import FileStore  # noqa: E402
from workbench.web.server import Console, make_server  # noqa: E402
from workbench.web.settings import Settings  # noqa: E402


def analysis_reply(**extra):
    reply = {
        "title": "头发少脸圆别剪寸头", "topic": "给脸圆的男生剪清爽短发",
        "sections": [
            {"role": "钩子", "from": 0, "to": 2.4, "says": "头发少、脸圆的男生，别再剪寸头了！", "shows": "顾客正脸特写",
             "framing": "特写", "techniques": ["点名人群", "反向提醒"], "what": "顾客正脸特写，画面出大字标题"},
            {"role": "过程", "from": 2.0, "to": 6.1, "says": "两侧推短，顶部留长。", "shows": "推剪和剪刀特写",
             "framing": "特写", "techniques": ["特写快切"], "what": "推剪两侧、剪刀修顶部的特写快切"},
            {"role": "结果", "from": 6.1, "to": 9.0, "says": "剪完精神多了。", "shows": "剪后正脸",
             "framing": "近景", "techniques": ["前后对比"], "what": "剪完后的正脸近景"},
            {"role": "引导", "from": 9.0, "to": 9.1, "says": "", "shows": "门头", "framing": "全景",
             "techniques": [], "what": "门头"},
        ],
        "narration_source": "画面字幕", "caption_style": "居中黄字", "music": "鼓点", "hook": "点名人群加反向提醒",
        "method": "【结构】钩子→过程→结果\n【旁白】每句 8 到 12 字", "template_name": "问题→做法→对比",
    }
    reply.update(extra)
    return reply


class Measure(unittest.TestCase):
    def test_flashes_are_not_shots(self):
        self.assertEqual(b.shots([1000, 1200, 3000, 9800], 10000), [(0, 1000), (1000, 3000), (3000, 10000)])
        self.assertEqual(b.shots([], 5000), [(0, 5000)])

    def test_cuts_are_judged_against_the_video_itself(self):
        # A padded vertical cut (blurred copy behind the picture): real cuts scored 0.25–0.28, everything else
        # at most 0.055; the old fixed 0.3 line found no cut and the model saw one frame of a 21-second video.
        scores = [(index / 30, 0.02) for index in range(600)]
        for second, score in ((3.1, 0.27), (7.633, 0.25), (11.5, 0.28)):
            scores[round(second * 30)] = (second, score)
        self.assertEqual(b.cuts_from_scores(scores), [3100, 7633, 11500])
        self.assertEqual(b.cuts_from_scores([(index / 30, 0.03) for index in range(90)]), [])
        self.assertEqual(len(b.frame_times([(0, 21000)])), 14)   # a one-take video still gets a frame every 1.5 s

    def test_pace_and_frames(self):
        pieces = b.shots([2000, 4000, 6000], 9000)
        self.assertEqual(b.pace(pieces, 9000, 36), {"seconds": 9.0, "shots": 4, "average_shot": 2.2, "first_shot": 2.0,
                                                    "chars": 36, "chars_per_second": 4.0})
        many = [(index * 300, index * 300 + 300) for index in range(90)]
        self.assertEqual(len(b.frame_times(many)), b.MAX_FRAMES)

    def test_sections_are_ordered_inside_the_video_without_overlap(self):
        sections = b.tidy_sections(analysis_reply()["sections"], 9000)
        self.assertEqual([(item["role"], item["from"], item["to"]) for item in sections],
                         [("钩子", 0.0, 2.4), ("过程", 2.4, 6.1), ("结果", 6.1, 9.0)])   # the 0.1 s 引导 is dropped

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_cuts_found_in_a_real_file(self):
        folder = Path(tempfile.mkdtemp())
        video = folder / "three.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=320x240:d=2",
                        "-f", "lavfi", "-i", "color=blue:s=320x240:d=2", "-f", "lavfi", "-i", "testsrc=s=320x240:d=2",
                        "-filter_complex", "[0][1][2]concat=n=3:v=1", "-r", "25", "-pix_fmt", "yuv420p", video], check=True)
        cuts = b.scene_cuts(video)
        self.assertEqual([round(cut / 1000) for cut in cuts], [2, 4])


class Analyze(unittest.TestCase):
    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_without_a_video_service_frames_and_captions_are_read(self):
        folder = Path(tempfile.mkdtemp())
        video = folder / "peer.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=360x640:d=9", "-r", "25",
                        "-pix_fmt", "yuv420p", video], check=True)
        prompts = []

        def ask(binary, folder, schema, prompt, picture=None):
            prompts.append((prompt, picture))
            return json.dumps(analysis_reply(), ensure_ascii=False)

        with mock.patch.object(shot_labels, "ask", side_effect=ask):
            analysis, thumbs = b.analyze("fake", video, lambda note: None)
        self.assertEqual(len(prompts), 1)
        self.assertIsNotNone(prompts[0][1])                      # the contact sheet went along
        self.assertIn("旁白以画面里的字幕为准", prompts[0][0])
        self.assertEqual(analysis["read_by"], "逐镜头画面")
        self.assertEqual(analysis["narration"], "头发少、脸圆的男生，别再剪寸头了！两侧推短，顶部留长。剪完精神多了。")
        self.assertEqual(analysis["music"], "")                  # nobody heard it
        self.assertEqual(analysis["pace"]["seconds"], 9.0)
        self.assertTrue(thumbs)

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_a_video_service_gets_the_whole_file(self):
        folder = Path(tempfile.mkdtemp())
        video = folder / "peer.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=s=360x640:d=6", "-r", "25",
                        "-pix_fmt", "yuv420p", video], check=True)
        router = mock.Mock(routes={"video": [({"id": "g"}, "k")]})
        router.ask_media.return_value = json.dumps(analysis_reply(narration_source="语音"), ensure_ascii=False)
        with mock.patch.object(shot_labels, "ROUTER", router), mock.patch.object(shot_labels, "ask") as ask:
            analysis, _ = b.analyze("fake", video, lambda note: None)
        ask.assert_not_called()
        capability, _, _, prompt, path, mime = router.ask_media.call_args.args
        self.assertEqual((capability, Path(path), mime), ("video", video, "video/mp4"))
        self.assertIn("整条视频（含声音）", prompt)
        self.assertEqual((analysis["read_by"], analysis["narration_source"], analysis["music"]), ("整段视频", "语音", "鼓点"))


class Templates(unittest.TestCase):
    def setUp(self):
        p.STATE.mkdir(parents=True, exist_ok=True)
        b.template_file().unlink(missing_ok=True)

    def test_save_edit_delete(self):
        made = b.save_template({"name": "成品先行", "sections": [{"role": "结果", "what": "成品近景", "framing": "近景", "share": 20},
                                                              {"role": "过程", "what": "做的过程", "framing": "特写", "share": 80}]})
        self.assertEqual(made["source"], "手动新建")
        with self.assertRaisesRegex(ValueError, "2 到 8 段"):
            b.save_template({"name": "一段", "sections": [{"role": "结果", "what": "成品"}]})
        edited = b.save_template({"name": "成品先行 2", "sections": made["sections"], "method": "先给成品"}, made["id"])
        self.assertEqual((edited["id"], edited["name"], edited["method"]), (made["id"], "成品先行 2", "先给成品"))
        b.delete_template(made["id"])
        self.assertEqual(b.templates(), [])

    def test_from_benchmark_keeps_the_structure_and_the_original_words_for_the_check(self):
        source = Path(tempfile.mkdtemp()) / "peer.mp4"
        source.write_bytes(b"x")
        record = b.new_benchmark(source, "男士发型")
        analysis = {"title": "t", "sections": b.tidy_sections(analysis_reply()["sections"], 9000), "method": "【结构】…",
                    "narration": "头发少、脸圆的男生，别再剪寸头了！", "template_name": "问题→做法→对比"}
        b.finish_benchmark(record["id"], analysis, {"1.0s": b"jpg"}, [])
        made = b.template_from_benchmark(record["id"])
        self.assertEqual([item["share"] for item in made["sections"]], [27, 41, 32])
        self.assertEqual(made["source"], "对标拆解 · 男士发型")
        self.assertEqual(b.template_from_benchmark(record["id"])["id"], made["id"])   # once per benchmark
        guide = b.guide(made, seconds=20)
        self.assertIn("1. 钩子（约 5 秒，特写）：顾客正脸特写", guide)
        self.assertNotIn("寸头", guide)                       # the benchmark's own words stay out of the guide
        b.delete_benchmark(record["id"])
        self.assertFalse((b.benchmark_root() / record["id"]).exists())

    def test_old_copies_expire_but_the_analysis_stays(self):
        source = Path(tempfile.mkdtemp()) / "peer.mp4"
        source.write_bytes(b"x")
        record = b.new_benchmark(source)
        record["created"] -= 40 * 86400
        b.save_benchmark(record)
        self.assertEqual(b.expire_videos(30), 1)
        self.assertFalse(Path(record["video"]).exists())
        self.assertTrue(b.benchmark(record["id"])["expired"])


class Similarity(unittest.TestCase):
    def test_copied_lines_score_high_and_own_words_low(self):
        theirs = "头发少、脸圆的男生，千万别再剪寸头了！两边鼓起来，脸显得更大。"
        self.assertGreater(b.similarity("头发少脸圆的男生千万别再剪寸头了", theirs), 0.9)
        self.assertLess(b.similarity("推子先把两侧推短，顶上留出层次", theirs), 0.2)
        self.assertEqual(b.similarity("", theirs), 0.0)


class UsingATemplate(unittest.TestCase):
    def test_shot_list_follows_the_template(self):
        chosen = {"name": "问题→做法→对比", "sections": [{"role": "钩子", "what": "顾客正脸特写", "framing": "特写", "share": 20},
                                                       {"role": "过程", "what": "推剪特写快切", "framing": "特写", "share": 50},
                                                       {"role": "结果", "what": "剪后正脸", "framing": "近景", "share": 30}],
                  "method": "【镜头】过程段特写快切"}
        sent = []

        def ask(binary, folder, schema, prompt, picture=None):
            sent.append(prompt)
            return json.dumps({"items": [
                {"role": "开场", "what": "顾客正脸特写，头发两侧鼓起", "framing": "特写", "seconds": 3, "how": "正对脸"},
                {"role": "过程", "what": "推子把两侧推短", "framing": "特写", "seconds": 4, "how": "贴近推子"},
                {"role": "过程", "what": "剪刀修顶部层次", "framing": "特写", "seconds": 4, "how": "从上往下拍"},
                {"role": "结果", "what": "剪完后的正脸", "framing": "近景", "seconds": 3, "how": "固定机位"},
                {"role": "细节", "what": "发尾层次近景", "framing": "特写", "seconds": 3, "how": "侧光"}]}, ensure_ascii=False)

        with mock.patch.object(shot_labels, "ask", side_effect=ask):
            listing = shot_list.make("fake", "给男顾客剪清爽短发", chosen)
        self.assertIn("模板「问题→做法→对比」的分段", sent[0])
        self.assertIn("钩子（约 5 秒，特写）：顾客正脸特写", sent[0])
        self.assertEqual(listing["template"], "问题→做法→对比")


class PlannerUsesTheTemplate(unittest.TestCase):
    def test_copied_narration_is_sent_back(self):
        from test_plan_rules import Choose, beat, egg_footage
        chosen = {"name": "问题→做法→对比", "sections": [{"role": "过程", "what": "打蛋", "framing": "近景", "share": 50},
                                                       {"role": "结果", "what": "蛋液", "framing": "近景", "share": 50}],
                  "method": "", "narration": "鸡蛋在碗边轻轻一磕，蛋液就滑进碗里。打蛋器贴着碗底快速搅，蛋液越搅越细，颜色也慢慢变浅。"}
        copied = Choose.reply([beat("C02", 2, "敲蛋", "鸡蛋在碗边轻轻一磕，蛋液就滑进碗里"),
                               beat("C03", 3, "搅打", "打蛋器贴着碗底快速搅，蛋液越搅越细，颜色也慢慢变浅")],
                              unrelated=["C01", "C04", "C05", "C06"])
        own = Choose.reply([beat("C02", 2, "敲蛋", "蛋壳一碰碗沿就裂开，蛋黄稳稳落下"),
                            beat("C03", 3, "搅打", "手腕带着打蛋器转圈，黄白很快融成一片，起了细泡")],
                           unrelated=["C01", "C04", "C05", "C06"])
        prompts = []

        def ask(binary, folder, schema, prompt, picture):
            prompts.append(prompt)
            return json.dumps([copied, own][len(prompts) - 1], ensure_ascii=False)

        footage = egg_footage()
        with mock.patch.object(quick_video.moments, "find", return_value=(footage, "fake")), \
                mock.patch.object(quick_video.moments, "candidate_sheet", return_value=None), \
                mock.patch.object(quick_video, "look_alikes", return_value={key: [] for key in footage}), \
                mock.patch.object(quick_video, "repeated_pictures", return_value=iter(())), \
                mock.patch.object(shot_labels, "ask", side_effect=ask):
            result = quick_video.choose({"assets": [], "template": chosen}, "在家打两个鸡蛋做蛋液", lambda note: None)
        self.assertIn('"template": "模板「问题→做法→对比」的分段', prompts[0])
        self.assertIn("旁白和对标视频的原话太像（相似度 100%，提醒线 40%）", prompts[1])
        self.assertEqual(result[1][0]["line"], "蛋壳一碰碗沿就裂开，蛋黄稳稳落下")
        self.assertLess(quick_video.copied_share(result[1], chosen), 40)


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class Api(unittest.TestCase):
    """The pages' calls: upload a benchmark, its analysis job, save a template, start a video from it."""

    @classmethod
    def setUpClass(cls):
        folder = Path(tempfile.mkdtemp(dir=os.environ["VIDEO_WORKBENCH_HOME"]))
        cls.console = Console(Settings(folder / "console.json", FileStore(folder / "keys.json")))
        cls.server = make_server(cls.console)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.console.port}"
        cls.clip = folder / "peer.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25", "-t", "3",
                        "-pix_fmt", "yuv420p", str(cls.clip)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, method, path, body=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        request = Request(self.base + path, data=data, method=method,
                          headers={"X-WB-Token": self.console.token, "Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read() or b"{}")
        except HTTPError as error:
            return error.code, json.loads(error.read() or b"{}")

    def wait(self, job):
        for _ in range(200):
            status, view = self.call("GET", f"/api/jobs/{job}")
            if view["status"] != "running":
                return view
            time.sleep(0.05)
        self.fail("job did not finish")

    def test_benchmark_to_template_to_video(self):
        analysis = {"title": "头发少脸圆别剪寸头", "topic": "剪短发", "sections": b.tidy_sections(analysis_reply()["sections"], 9000),
                    "narration": "头发少、脸圆的男生，别再剪寸头了！", "narration_source": "画面字幕", "caption_style": "",
                    "music": "", "hook": "点名人群", "method": "【结构】…", "template_name": "问题→做法→对比",
                    "pace": b.pace([(0, 3000)], 3000, 16), "cuts": [], "read_by": "逐镜头画面"}
        with mock.patch.object(b, "analyze", return_value=(analysis, {"1.5s": b"\xff\xd8jpg"})) as analyze:
            status, reply = self.call("PUT", f"/api/benchmarks/upload?name={quote('同行理发.mp4')}", raw=self.clip.read_bytes())
            self.assertEqual(status, 200, reply)
            self.assertEqual(self.wait(reply["job"])["status"], "done")
        identifier = reply["id"]
        self.assertTrue(Path(analyze.call_args.args[1]).is_relative_to(b.benchmark_root()))
        status, reply = self.call("PUT", "/api/benchmarks/upload?name=evil.exe", raw=b"x")
        self.assertEqual(status, 422)
        status, view = self.call("GET", f"/api/benchmarks/{identifier}")
        self.assertEqual((view["name"], view["status"], len(view["analysis"]["sections"])), ("同行理发", "done", 3))
        self.assertTrue(view["video_url"].startswith("/media?"))
        with urlopen(Request(self.base + view["frames"][0]["image"]), timeout=10) as response:
            self.assertEqual(response.status, 200)
        status, listing = self.call("GET", "/api/benchmarks")
        self.assertEqual(listing["benchmarks"][0]["id"], identifier)

        made = []

        def make(binary, topic, template=None, script=None):
            made.append((topic, template))
            return {"topic": topic, "items": [], "created": "", "template": template["name"]}

        with mock.patch.object(shot_list, "make", side_effect=make):
            status, started = self.call("POST", f"/api/benchmarks/{identifier}/video", {"topic": "给男顾客剪清爽短发"})
            self.assertEqual(status, 200, started)
            self.assertEqual(self.wait(started["job"])["status"], "done")
        self.assertEqual(made[0][0], "给男顾客剪清爽短发")
        self.assertEqual(made[0][1]["name"], "问题→做法→对比")
        status, project = self.call("GET", f"/api/projects/{started['id']}")
        self.assertEqual((project["topic"], project["template"]["name"]), ("给男顾客剪清爽短发", "问题→做法→对比"))
        status, templates = self.call("GET", "/api/templates")
        template = next(item for item in templates["templates"] if item["benchmark"] == identifier)
        self.assertEqual(template["used"], 1)

        # Editing or deleting the template later leaves the project's own copy alone.
        status, edited = self.call("PUT", f"/api/templates/{template['id']}", {**template, "name": "改了名字"})
        self.assertEqual((status, edited["name"]), (200, "改了名字"))
        self.call("DELETE", f"/api/templates/{template['id']}")
        status, project = self.call("GET", f"/api/projects/{started['id']}")
        self.assertEqual(project["template"]["name"], "问题→做法→对比")
        self.call("PATCH", f"/api/projects/{started['id']}", {"template": ""})
        status, project = self.call("GET", f"/api/projects/{started['id']}")
        self.assertIsNone(project["template"])

        status, _ = self.call("DELETE", f"/api/benchmarks/{identifier}")
        self.assertEqual(status, 200)
        status, _ = self.call("GET", f"/api/benchmarks/{identifier}")
        self.assertEqual(status, 422)

    def test_a_pasted_share_link_is_downloaded_and_taken_apart(self):
        analysis = {"title": "链接里的视频", "topic": "t", "sections": b.tidy_sections(analysis_reply()["sections"], 9000),
                    "narration": "", "narration_source": "画面字幕", "caption_style": "", "music": "", "hook": "",
                    "method": "", "template_name": "", "pace": b.pace([(0, 3000)], 3000, 16), "cuts": [], "read_by": "逐镜头画面"}
        seen = []

        def fetch(url, folder, progress, limit=0, browser=""):
            seen.append(url)
            Path(folder).mkdir(parents=True, exist_ok=True)
            target = Path(folder) / "7300.mp4"
            shutil.copyfile(self.clip, target)
            return target, "同行的爆款"
        text = "3.84 复制打开抖音，看看【某某理发店的作品】头发少脸圆别剪寸头 https://v.douyin.com/iAbC123x/ Ylp:/ 12/31"
        with mock.patch.object(b, "download", side_effect=fetch), \
                mock.patch("workbench.web.environment.require"), \
                mock.patch.object(b, "analyze", return_value=(analysis, {})):
            status, reply = self.call("POST", "/api/benchmarks/link", {"text": text})
            self.assertEqual(status, 200, reply)
            done = self.wait(reply["job"])
        self.assertEqual(done["status"], "done", done)
        self.assertEqual(seen, ["https://v.douyin.com/iAbC123x/"])
        status, view = self.call("GET", f"/api/benchmarks/{done['result']['id']}")
        self.assertEqual((view["source_url"], view["status"]), ("https://v.douyin.com/iAbC123x/", "done"))
        status, reply = self.call("POST", "/api/benchmarks/link", {"text": "没有链接的文字"})
        self.assertEqual(status, 422)
        self.assertIn("没有找到链接", reply["error"])

    def test_a_failed_analysis_says_why_on_the_record(self):
        with mock.patch.object(b, "analyze", side_effect=ValueError("「看素材画面」没有可用的服务")):
            status, reply = self.call("PUT", "/api/benchmarks/upload?name=peer.mp4", raw=self.clip.read_bytes())
            self.assertEqual(self.wait(reply["job"])["status"], "failed")
        status, view = self.call("GET", f"/api/benchmarks/{reply['id']}")
        self.assertEqual((view["status"], view["error"]), ("failed", "「看素材画面」没有可用的服务"))

    def test_manual_template_and_a_video_from_it(self):
        status, made = self.call("POST", "/api/templates", {"name": "成品先行", "sections": [
            {"role": "结果", "what": "成品近景", "framing": "近景", "share": 20},
            {"role": "过程", "what": "做的过程", "framing": "特写", "share": 80}]})
        self.assertEqual(status, 200, made)
        with mock.patch.object(shot_list, "make", return_value={"topic": "t", "items": [], "created": "", "template": "成品先行"}):
            status, started = self.call("POST", f"/api/templates/{made['id']}/video", {"topic": ""})
            self.assertEqual((status, started["error"]), (422, "先写一句这条视频要拍什么。"))
            status, started = self.call("POST", f"/api/templates/{made['id']}/video", {"topic": "做一杯拿铁"})
            self.wait(started["job"])
        status, project = self.call("GET", f"/api/projects/{started['id']}")
        self.assertEqual(project["template"]["name"], "成品先行")


class Links(unittest.TestCase):
    def test_the_link_inside_a_share_text(self):
        self.assertEqual(b.link_in("7.92 复制打开快手 https://v.kuaishou.com/2F3abc 看看这个"), "https://v.kuaishou.com/2F3abc")
        self.assertEqual(b.link_in("https://www.douyin.com/video/7301234567890123456）"), "https://www.douyin.com/video/7301234567890123456")
        with self.assertRaises(ValueError):
            b.link_in("复制打开抖音")

    def test_a_login_wall_says_to_upload_the_file(self):
        class DownloadError(Exception):
            pass

        class Loader:
            def __init__(self, settings):
                self.settings = settings

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def extract_info(self, url, download):
                raise DownloadError("ERROR: [Douyin] 7301: Fresh cookies (not necessarily logged in) are needed")
        fake = mock.Mock(YoutubeDL=Loader)
        fake.utils.DownloadError = DownloadError
        with mock.patch.dict(sys.modules, {"yt_dlp": fake}), tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(ValueError) as caught:
                b.download("https://v.douyin.com/x/", folder, lambda note: None)
        self.assertIn("平台要求登录", str(caught.exception))

    def test_a_downloaded_file_comes_back_with_its_title(self):
        class Loader:
            def __init__(self, settings):
                self.folder = Path(settings["outtmpl"]).parent

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def extract_info(self, url, download):
                (self.folder / "123.mp4").write_bytes(b"video")
                return {"id": "123", "ext": "mp4", "title": "头发少脸圆别剪寸头 #理发"}

            def prepare_filename(self, info):
                return str(self.folder / "123.mp4")
        fake = mock.Mock(YoutubeDL=Loader)
        with mock.patch.dict(sys.modules, {"yt_dlp": fake}), tempfile.TemporaryDirectory() as folder:
            path, title = b.download("https://v.douyin.com/x/", folder, lambda note: None)
            self.assertEqual((path.name, title), ("123.mp4", "头发少脸圆别剪寸头 #理发"))


class Transcribe(unittest.TestCase):
    """语音转文字 through an OpenAI-compatible transcription endpoint (硅基流动 SenseVoice, Whisper)."""

    def test_audio_goes_up_as_a_file_and_the_text_comes_back(self):
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from workbench import ai
        got = {}

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                got["path"] = self.path
                got["auth"] = self.headers["Authorization"]
                got["body"] = self.rfile.read(int(self.headers["Content-Length"]))
                data = json.dumps({"text": "头发少、脸圆的男生，别再剪寸头了！"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass
        server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.handle_request, daemon=True).start()
        provider = {"id": "sf", "name": "硅基流动", "kind": "openai", "base": f"http://127.0.0.1:{server.server_port}/v1",
                    "model": "FunAudioLLM/SenseVoiceSmall"}
        router = ai.Router({"asr": [(provider, "sk-test")]})
        with tempfile.TemporaryDirectory() as folder:
            audio = Path(folder) / "audio.mp3"
            audio.write_bytes(b"ID3fake-audio")
            reply = json.loads(router.ask_media("asr", Path(folder), b.ASR_SCHEMA, b.ASR_PROMPT, audio, "audio/mp3"))
        server.server_close()
        self.assertEqual(reply["text"], "头发少、脸圆的男生，别再剪寸头了！")
        self.assertEqual((got["path"], got["auth"]), ("/v1/audio/transcriptions", "Bearer sk-test"))
        self.assertIn(b'name="model"\r\n\r\nFunAudioLLM/SenseVoiceSmall', got["body"])
        self.assertIn(b"ID3fake-audio", got["body"])
        self.assertEqual(router.summary()[0]["used"], {"硅基流动": 1})

    def test_a_service_kind_without_video_cannot_watch_a_whole_video(self):
        from workbench import ai
        router = ai.Router({"video": [({"id": "cl", "name": "Claude API", "kind": "anthropic", "base": "x", "model": "m"}, "k")]})
        with self.assertRaises(ValueError) as caught:
            router.ask_media("video", Path("."), b.ASR_SCHEMA, "", Path("x.mp4"), "video/mp4")
        self.assertIn("不能直接看整段视频", str(caught.exception))

    def test_an_openai_compatible_service_gets_the_whole_video(self):
        from workbench import ai
        clip = Path(tempfile.mkdtemp()) / "clip.mp4"
        clip.write_bytes(b"\x00\x00\x00\x18ftypmp42video")
        sent = []

        def post(url, payload, headers, key, timeout=0):
            sent.append((url, payload, headers, timeout))
            return {"choices": [{"message": {"content": json.dumps({"text": "看到了"})}}]}

        provider = {"id": "qw", "name": "通义千问", "kind": "openai", "base": "https://dashscope.example/v1/", "model": "qwen-vl-max"}
        with mock.patch.object(ai, "post", post):
            reply = ai.Router({"video": [(provider, "sk-k")]}).ask_media("video", clip.parent, b.ASR_SCHEMA, "看这条视频", clip, "video/mp4")
        self.assertEqual(json.loads(reply), {"text": "看到了"})
        url, payload, headers, timeout = sent[0]
        self.assertEqual((url, headers, timeout), ("https://dashscope.example/v1/chat/completions", {"Authorization": "Bearer sk-k"}, 600))
        video, text = payload["messages"][0]["content"]
        self.assertEqual(video["type"], "video_url")
        self.assertEqual(video["video_url"]["url"], "data:video/mp4;base64," + base64.b64encode(clip.read_bytes()).decode())
        self.assertTrue(text["text"].startswith("看这条视频"))
        self.assertEqual(payload["model"], "qwen-vl-max")

    def test_each_capability_uses_a_model_that_can_do_it(self):
        from workbench.web.settings import for_capability
        provider = {"id": "sf", "kind": "openai", "model": "Qwen/Qwen2.5-VL-72B-Instruct",
                    "models": ["Qwen/Qwen2.5-VL-72B-Instruct", "FunAudioLLM/SenseVoiceSmall"],
                    "model_caps": {"Qwen/Qwen2.5-VL-72B-Instruct": ["see", "write"], "FunAudioLLM/SenseVoiceSmall": ["asr"]}}
        self.assertEqual(for_capability(provider, "asr")["model"], "FunAudioLLM/SenseVoiceSmall")
        self.assertEqual(for_capability(provider, "see")["model"], "Qwen/Qwen2.5-VL-72B-Instruct")
        self.assertIs(for_capability({"model": "m"}, "asr")["model"], "m")


if __name__ == "__main__":
    unittest.main()
