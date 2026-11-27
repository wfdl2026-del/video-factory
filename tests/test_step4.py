"""Step 4: everything the old workbench did, in the console. Videos from a written script (lines word for word,
the model only picks pictures), 文案库 with evidence, 审片 and 定稿, 剪映 drafts, 飞书 delivery one by one or in a
batch, 素材库 and 定稿归档. Models, 飞书 and 剪映 are scripted; FFmpeg runs only where the test needs a real file."""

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

HOME = os.environ.setdefault("VIDEO_WORKBENCH_HOME", tempfile.mkdtemp(prefix="vw-step4-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from workbench import archive, copy_pool, delivery, moments, pipeline as p, quick_video as q, scripted, shot_labels  # noqa: E402
from workbench.web import copybook, footage, handoff, studio  # noqa: E402
from workbench.web.keystore import FileStore  # noqa: E402
from workbench.web.server import Console, make_server  # noqa: E402
from workbench.web.settings import Settings  # noqa: E402


def segment(source, start, end, phase, action, subject="花束"):
    return {"phase": phase, "action": action, "subject": subject, "description": f"{subject}，{action}",
            "start_ms": start, "end_ms": end, "key_ms": start + 500,
            "source": {"path": f"/footage/{source}", "name": source, "revision": "1"},
            "range_start_ms": 0, "range_end_ms": 60000, "next_start_ms": end}


def florist():
    return {"C01": segment("A.mp4", 0, 4000, "动作", "剪花茎", "剪刀和花茎"),
            "C02": segment("A.mp4", 4000, 9000, "动作", "插花"),
            "C03": segment("B.mp4", 0, 5000, "结果", "包好的花束"),
            "C04": segment("C.mp4", 0, 5000, "细节", "店门口", "门店")}


CHECKED = {"id": "s1", "title": "花束卖点", "verdict": "supported", "reason": "有出处",
           "evidence": [{"id": "E01", "point": "当天花材", "fact": "每天早上进货", "source": "进货单", "locator": "第 2 页"}]}


class Script(unittest.TestCase):
    """scripted.make against scripted replies; rendering is replaced so only the planning is tested."""

    def plan(self, lines, replies, footage=None):
        prompts, rendered = [], {}

        def ask(binary, folder, schema, prompt, picture=None):
            prompts.append(prompt)
            return json.dumps(replies[len(prompts) - 1], ensure_ascii=False)

        def render(project, topic, title, beats, missing, candidates, progress, **kwargs):
            rendered.update(topic=topic, title=title, beats=beats, missing=missing, **kwargs)
            raise StopIteration
        footage = footage or florist()
        with mock.patch.object(moments, "find", return_value=(footage, "fake")), \
                mock.patch.object(moments, "sources", return_value=[]), \
                mock.patch.object(moments, "candidate_sheet", return_value=None), \
                mock.patch.object(q, "look_alikes", return_value={key: [] for key in footage}), \
                mock.patch.object(shot_labels, "ask", side_effect=ask), \
                mock.patch.object(q, "render", side_effect=render):
            try:
                scripted.make({"title": "新视频", "assets": []}, {"title": "当天的花", "lines": lines}, lambda note: None)
            except StopIteration:
                return rendered, prompts, None
            except ValueError as error:
                return rendered, prompts, error
        return rendered, prompts, None

    @staticmethod
    def beat(line, shot, fit="strong"):
        return {"line": line, "shot": shot, "fit": fit, "fallback": "", "shows": "画面", "evidence": "画面里看得到"}

    def test_lines_stay_word_for_word_and_keep_their_evidence(self):
        lines = [{"text": "花材每天早上进货。", "review": CHECKED}, {"text": "剪刀斜着剪，花茎吸水更好"},
                 {"text": "包好就能带走。"}]
        reply = {"title": "当天的花", "missing": "", "beats": [self.beat(1, "C02"), self.beat(2, "C01"), self.beat(3, "C03")]}
        rendered, prompts, error = self.plan(lines, [reply])
        self.assertIsNone(error)
        self.assertEqual([item["line"] for item in rendered["beats"]], ["花材每天早上进货。", "剪刀斜着剪，花茎吸水更好", "包好就能带走。"])
        self.assertEqual(rendered["beats"][0]["review"]["evidence"][0]["source"], "进货单")
        self.assertNotIn("review", rendered["beats"][1])
        # A person's lines are never rewritten and never sped up or slowed down to hit a length.
        self.assertEqual((rendered["rewrite"], rendered["bounds"]), (False, q.FREE_LENGTH))
        self.assertIn("旁白一个字也不能改", prompts[0])

    def test_one_unfilmable_line_goes_over_a_flagged_stand_in(self):
        lines = [{"text": "先把花茎剪短。"}, {"text": "花材每天早上进货。"}, {"text": "包好就能带走。"}]
        reply = {"title": "t", "missing": "第 2 句：清晨到货拆箱，中景 4 秒",
                 "beats": [self.beat(1, "C01"), {**self.beat(2, "", "none"), "fallback": "C04"}, self.beat(3, "C03")]}
        rendered, prompts, error = self.plan(lines, [reply])
        self.assertIsNone(error)
        self.assertEqual([(item["shot"], item["fit"]) for item in rendered["beats"]], [("C01", "strong"), ("C04", "none"), ("C03", "strong")])
        self.assertIn("第 2 句「花材每天早上进货。」没有能配的画面", rendered["missing"])
        self.assertIn("清晨到货拆箱", rendered["missing"])

    def test_a_sentence_without_a_picture_is_a_reshoot_item_not_padding(self):
        lines = [{"text": "花材每天早上进货。"}, {"text": "老板二十年插花经验。"}]
        reply = {"title": "t", "missing": "第 2 句：老板插花的中景，4 秒",
                 "beats": [self.beat(1, "C02"), {**self.beat(2, "", "none"), "fallback": "C04"}]}
        rendered, prompts, error = self.plan(lines, [reply])
        self.assertIsInstance(error, q.Shortage)
        self.assertIn("第 2 句「老板二十年插花经验。」没有能配的画面", str(error))
        self.assertIn("老板插花的中景，4 秒", str(error))
        self.assertFalse(rendered)

    def test_the_same_picture_twice_in_a_row_is_sent_back_once(self):
        lines = [{"text": "先把花茎剪短。"}, {"text": "再剪一刀更整齐。"}, {"text": "包好就能带走。"}]
        first = {"title": "t", "missing": "", "beats": [self.beat(1, "C01"), self.beat(2, "C01"), self.beat(3, "C03")]}
        second = {"title": "t", "missing": "", "beats": [self.beat(1, "C01"), self.beat(2, "C02", "weak"), self.beat(3, "C03")]}
        rendered, prompts, error = self.plan(lines, [first, second])
        self.assertIsNone(error)
        self.assertEqual(len(prompts), 2)
        self.assertIn("同一个画面", prompts[1])
        self.assertEqual([item["shot"] for item in rendered["beats"]], ["C01", "C02", "C03"])

    def test_every_line_needs_an_answer(self):
        lines = [{"text": "第一句话。"}, {"text": "第二句话。"}]
        reply = {"title": "t", "missing": "", "beats": [self.beat(1, "C01")]}
        rendered, prompts, error = self.plan(lines, [reply, reply])
        self.assertIsInstance(error, q.PlanError)
        self.assertIn("第 2 句没有返回", str(error))

    def test_typed_lines_are_checked(self):
        with self.assertRaises(ValueError):
            scripted.clean_lines(["好"])
        self.assertEqual([item["text"] for item in scripted.clean_lines(["  花材 每天进货 ", "", "包好带走"])],
                         ["花材 每天进货", "包好带走"])


class RestoredDraft(unittest.TestCase):
    def test_each_sentence_keeps_the_shot_its_draft_had(self):
        folder = Path(tempfile.mkdtemp(dir=HOME))
        clip = folder / "a.mp4"
        clip.write_bytes(b"x")
        info = {"path": str(clip), "name": "a.mp4", "seconds": 8.0}
        cut = {"path": str(folder / "seg.mp4"), "name": "seg", "seconds": 3.0,
               "origin": {"path": str(clip), "start_ms": 2000, "end_ms": 5000, "revision": p.file_revision(clip)}}
        (folder / "seg.mp4").write_bytes(b"y")
        project = {"assets": [info, cut], "rows": [{"line": "第一句", "asset": cut["path"]}, {"line": "第二句", "asset": str(clip)},
                                                  {"line": "第三句", "asset": cut["path"]}]}
        with mock.patch.object(p, "clip_info", side_effect=lambda path, tags="": {**info, "path": str(path)}):
            candidates, shots = scripted.candidates_from_rows(project)
        self.assertEqual(shots, ["C01", "C02", "C01"])
        self.assertEqual((candidates["C01"]["start_ms"], candidates["C01"]["end_ms"]), (2000, 5000))
        self.assertEqual((candidates["C02"]["start_ms"], candidates["C02"]["end_ms"]), (0, 8000))


def fake_result(identifier, folder_name, lines=("花材每天早上进货。", "包好就能带走。"), reviews=(CHECKED, None)):
    """A generated video on disk, the way finish() leaves it, without running the pipeline."""
    folder = p.OUTPUT / folder_name
    (folder / "frames").mkdir(parents=True, exist_ok=True)
    (folder / "frames" / "0001.jpg").write_bytes(b"jpg")
    video = folder / "成片.mp4"
    video.write_bytes(b"mp4 " + folder_name.encode())
    source = folder / "原片.mp4"
    source.write_bytes(b"source")
    (folder / "候选镜头").mkdir(exist_ok=True)
    p.write_json(folder / "候选镜头" / "candidates.json", {})
    signature = "sig-" + folder_name
    clips = [{"text": line, "source": str(source), "source_start": 0, "start_frame": i * 60, "end_frame": i * 60 + 60,
              "hold_frames": 0, "caption": line, "caption_start_frame": i * 60, "caption_end_frame": i * 60 + 60,
              "origin": {"path": str(source), "start_ms": i * 2000, "end_ms": i * 2000 + 2000, "revision": [6, 1]},
              **({"copy_review": review} if review else {})} for i, (line, review) in enumerate(zip(lines, reviews))]
    p.write_json(folder / "制作清单.json", {"project": "花店", "fps": 30, "duration": 4, "clips": clips,
                                         "production": {"signature": signature}})
    result = {"video": str(video), "title": "当天的花", "duration": 4.0, "signature": signature, "voice": "Edge",
              "missing": "", "plan": [{"shot": "C01", "line": line, **({"review": review} if review else {})}
                                      for line, review in zip(lines, reviews)],
              "checklist": [], "publish": None, "wording": [], "scripted": True}

    def update(record):
        record.update(quick_result=result, mode="script",
                      script={"title": "当天的花", "lines": [{"text": line, **({"review": review} if review else {})}
                                                         for line, review in zip(lines, reviews)]})
    studio.change(identifier, update)
    return result


class Served(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = Path(tempfile.mkdtemp(dir=HOME))
        cls.console = Console(Settings(folder / "console.json", FileStore(folder / "keys.json")))
        cls.server = make_server(cls.console)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.console.port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def call(self, method, path, body=None):
        request = Request(self.base + "/api/" + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                          headers={"X-WB-Token": self.console.token, "Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=20) as response:
                return response.status, json.loads(response.read() or b"{}")
        except HTTPError as error:
            return error.code, json.loads(error.read() or b"{}")

    def wait(self, job):
        for _ in range(200):
            status, view = self.call("GET", f"jobs/{job}")
            if view["status"] != "running":
                return view
            time.sleep(0.05)
        self.fail("job did not finish")



class Api(Served):
    def new_video(self, name):
        identifier = self.call("POST", "projects", {"title": "花店"})[1]["id"]
        fake_result(identifier, name)
        return identifier

    def test_copybook_from_facts_to_a_video_with_evidence(self):
        status, made = self.call("POST", "copybook", {"name": "鲜花"})
        product = made["id"]
        self.call("PATCH", f"copybook/{product}", {"product": "花店鲜花，当天花材", "concerns": "花放不久"})
        status, view = self.call("POST", f"copybook/{product}/facts", {"point": "当天花材", "fact": "每天早上进货", "source": "进货单",
                                                                       "locator": "第 2 页"})
        self.assertEqual(view["evidence"][0]["id"], "E01")
        text = "花材每天早上进货。 [E01]\n包好就能带走。"
        # Saving as approved needs a check of these exact lines first.
        status, reply = self.call("POST", f"copybook/{product}/scripts", {"title": "当天的花", "text": text, "status": "approved"})
        self.assertEqual(status, 422)
        self.assertIn("先核对", reply["error"])

        def review(binary, business, lines):
            return {"key": copy_pool.check_key(business, lines),
                    "results": [{"verdict": "supported", "reason": "进货单支持"}, {"verdict": "plain", "reason": "邀请"}]}
        with mock.patch.object(copy_pool, "review", side_effect=review):
            status, started = self.call("POST", f"copybook/{product}/review", {"text": text})
            self.assertEqual(self.wait(started["job"])["status"], "done")
        status, view = self.call("POST", f"copybook/{product}/scripts", {"title": "当天的花", "text": text, "status": "approved"})
        self.assertEqual(status, 200, view)
        script = view["scripts"][0]
        self.assertEqual((script["status"], script["current"]), ("approved", True))

        status, made = self.call("POST", f"copybook/{product}/use", {"script": script["id"]})
        status, project = self.call("GET", f"projects/{made['id']}")
        self.assertEqual(project["mode"], "script")
        self.assertEqual([line["text"] for line in project["script"]["lines"]], ["花材每天早上进货。", "包好就能带走。"])
        self.assertEqual(project["script"]["lines"][0]["review"]["evidence"][0]["fact"], "每天早上进货")

        # Retyping the same line keeps its evidence; a changed line has to be checked again.
        self.call("PATCH", f"projects/{made['id']}", {"script": {"lines": "花材每天早上进货。\n包好立刻带走。"}})
        status, project = self.call("GET", f"projects/{made['id']}")
        self.assertIn("review", project["script"]["lines"][0])
        self.assertNotIn("review", project["script"]["lines"][1])

        # Changing a fact withdraws the approval.
        self.call("POST", f"copybook/{product}/facts", {"id": "E01", "point": "当天花材", "fact": "每天下午进货", "source": "进货单"})
        status, view = self.call("GET", f"copybook/{product}")
        self.assertFalse(view["scripts"][0]["current"])
        status, reply = self.call("POST", f"copybook/{product}/use", {"script": script["id"]})
        self.assertEqual(status, 422)

    def test_review_approve_finalize_and_the_archive(self):
        identifier = self.new_video("20261126-100000-aaaaa")
        status, view = self.call("POST", f"projects/{identifier}/note", {"number": 2, "kind": "revise", "text": "语气太硬"})
        self.assertEqual(view["result"]["review"]["open"], [2])
        status, reply = self.call("POST", f"projects/{identifier}/approve")
        self.assertEqual(status, 422)
        self.assertIn("第 2 句", reply["error"])
        status, reply = self.call("POST", f"projects/{identifier}/finalize")
        self.assertEqual(status, 422)
        self.call("POST", f"projects/{identifier}/note", {"number": 2, "kind": "resolved", "text": "语气太硬"})
        status, view = self.call("POST", f"projects/{identifier}/approve")
        self.assertTrue(view["result"]["review"]["approved"])
        self.assertEqual(view["status"], "approved")
        status, view = self.call("POST", f"projects/{identifier}/finalize")
        self.assertEqual(status, 200, view)
        self.assertTrue(view["result"]["review"]["final"])
        self.assertEqual(view["result"]["delivery"]["version"], "定稿")
        frozen = Path(view["video"])
        self.assertEqual(frozen.read_bytes(), b"mp4 20261126-100000-aaaaa")
        # Finalising again is the same record; the approval of a frozen version cannot be withdrawn.
        self.assertEqual(self.call("POST", f"projects/{identifier}/finalize")[0], 200)
        self.assertEqual(self.call("POST", f"projects/{identifier}/withdraw")[0], 422)

        status, listing = self.call("GET", "finals")
        record = next(item for item in listing["finals"] if item["version"] == "20261126-100000-aaaaa")
        self.assertEqual(record["lines"][0]["verdict"], "supported")
        self.assertEqual([shot["lines"] for shot in record["shots"]], [[1], [2]])
        self.assertTrue(record["video_url"].startswith("/media?"))
        status, listing = self.call("GET", "finals?q=" + quote("没有这个"))
        self.assertNotIn("20261126-100000-aaaaa", [item["version"] for item in listing["finals"]])

    def test_feishu_reuses_a_receipt_and_records_it_on_the_final(self):
        identifier = self.new_video("20261126-110000-bbbbb")
        self.call("POST", f"projects/{identifier}/approve")
        self.call("POST", f"projects/{identifier}/finalize")
        status, reply = self.call("POST", f"projects/{identifier}/feishu", {"link": "不是链接"})
        self.assertEqual(status, 422)
        sent = []

        def deliver(path, target, stop, progress, *, draft=None, title=None):
            sent.append((path.name, target))
            receipt = {"file_token": "boxcn123456", "url": "https://x.feishu.cn/file/boxcn123456", "folder_token": target,
                       "name": f"{title}-abc.mp4", "source": str(path), "sha256": p.file_hash(path), "bytes": 1}
            p.atomic_json(path.with_name(delivery.RECEIPT), receipt)
            return receipt
        link = "https://abc.feishu.cn/drive/folder/fldcnAbCdEfGhIj1234"
        with mock.patch.object(delivery, "deliver", side_effect=deliver), mock.patch("workbench.web.environment.require"):
            for _ in range(2):
                status, started = self.call("POST", f"projects/{identifier}/feishu", {"link": link})
                self.assertEqual(self.wait(started["job"])["status"], "done")
        self.assertEqual(len(sent), 1)            # the second time the receipt for the same file and folder is reused
        self.assertTrue(sent[0][0].startswith("当天的花-"))   # the frozen copy went out, not the working MP4
        status, view = self.call("GET", f"projects/{identifier}")
        self.assertEqual(view["result"]["delivery"]["receipt"]["url"], "https://x.feishu.cn/file/boxcn123456")
        self.assertEqual(view["status"], "delivered")
        record = archive.read_path(Path(studio.library().entries[identifier]["web_final"]["path"]))
        self.assertIn("fldcnAbCdEfGhIj1234", record["deliveries"])

    def test_a_missing_feishu_tool_offers_the_install_and_keeps_the_link(self):
        identifier = self.new_video("20261126-115000-fffff")
        link = "https://abc.feishu.cn/drive/folder/fldcnAbCdEfGhIj1234"
        with mock.patch("workbench.web.environment.check", return_value=("missing", "")):
            status, reply = self.call("POST", f"projects/{identifier}/feishu", {"link": link})
        self.assertEqual((status, reply["fix"]), (422, "lark"))
        status, view = self.call("GET", f"projects/{identifier}")
        self.assertEqual(view["result"]["delivery"]["folder"], link)

    def test_batch_delivery_goes_on_after_a_failure(self):
        good, bad = self.new_video("20261126-120000-ccccc"), self.call("POST", "projects", {"title": "没生成"})[1]["id"]
        link = "https://abc.feishu.cn/drive/folder/fldcnAbCdEfGhIj1234"

        def deliver(path, target, stop, progress, *, draft=None, title=None):
            return {"file_token": "boxcn999", "url": "https://x.feishu.cn/file/boxcn999", "folder_token": target,
                    "name": "x.mp4", "source": str(path), "sha256": "0", "bytes": 1}
        with mock.patch.object(delivery, "deliver", side_effect=deliver), mock.patch("workbench.web.environment.require"):
            status, started = self.call("POST", "batch", {"ids": [bad, good], "link": link})
            done = self.wait(started["job"])
        self.assertEqual(done["status"], "done", done)
        items = done["result"]["items"]
        self.assertEqual([item["ok"] for item in items], [False, True])
        self.assertIn("还没有生成过", items[0]["message"])

    def test_jianying_draft_needs_the_component_and_a_folder(self):
        identifier = self.new_video("20261126-130000-ddddd")
        # A folder that cannot exist, so the answer does not depend on 剪映 being installed on this computer
        # (on Windows the default draft folder is used when the setting is empty).
        missing = Path(tempfile.mkdtemp(dir=HOME)) / "没有这个草稿目录"
        self.call("PUT", "modules/jianying", {"enabled": True, "values": {"draft_root": str(missing)}})
        self.addCleanup(self.call, "PUT", "modules/jianying", {"enabled": True, "values": {"draft_root": ""}})
        status, started = self.call("POST", f"projects/{identifier}/draft")
        if status == 422:     # no pyJianYingDraft here: said straight away, with the install offered
            self.assertEqual(started["fix"], "jianying_draft")
            return
        state = self.wait(started["job"])
        self.assertEqual(state["status"], "failed")
        self.assertIn("草稿目录", state["error"])

    def test_a_jianying_export_can_be_chosen_for_delivery(self):
        identifier = self.new_video("20261126-140000-eeeee")
        edited = Path(HOME) / "剪映导出.mp4"
        edited.write_bytes(b"edited")
        record, result = handoff.current(identifier)
        with mock.patch.object(p, "clip_info", return_value={}):
            handoff.keep_edited(identifier, result, edited)
        status, view = self.call("GET", f"projects/{identifier}")
        self.assertEqual(view["result"]["delivery"]["version"], "剪映精修版")
        self.call("PUT", f"projects/{identifier}/edited", {"use": False})
        status, view = self.call("GET", f"projects/{identifier}")
        self.assertEqual(view["result"]["delivery"]["version"], "工作台成片")
        # The picked file can be played on the page although it sits outside the workbench folders.
        url = view["result"]["delivery"]["edited"]["video_url"]
        with urlopen(Request(self.base + url), timeout=10) as response:
            self.assertEqual(response.read(), b"edited")

    def test_no_route_opens_the_old_workbench(self):
        identifier = self.call("POST", "projects", {"title": "x"})[1]["id"]
        self.assertEqual(self.call("POST", f"projects/{identifier}/legacy")[0], 404)


@unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
class Library(Served):
    """素材库: every clip of every video, tags, a stretch cut out as its own clip, and adding clips to a video."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.clip = Path(HOME) / "库里的花.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25", "-t", "4",
                        "-pix_fmt", "yuv420p", str(cls.clip)], check=True)

    def test_library_tags_cut_and_add(self):
        first = self.call("POST", "projects", {"title": "花店一"})[1]["id"]
        second = self.call("POST", "projects", {"title": "花店二"})[1]["id"]
        studio.add_assets(first, [self.clip])
        status, listing = self.call("GET", "footage")
        entry = next(item for item in listing["clips"] if item["path"] == str(self.clip.resolve()))
        self.assertEqual([video["title"] for video in entry["videos"]], ["花店一"])
        self.call("PUT", "footage/tags", {"path": entry["path"], "tags": "剪花茎，包花, 剪花茎"})
        status, listing = self.call("GET", "footage")
        entry = next(item for item in listing["clips"] if item["path"] == entry["path"])
        self.assertEqual((entry["tags"], entry["tagged_by"]), (["剪花茎", "包花"], "人工"))
        status, clip = self.call("GET", f"footage/clip?path={quote(entry['path'])}")
        self.assertTrue(clip["video_url"].startswith("/media?"))

        status, cut = self.call("POST", "footage/cut", {"path": entry["path"], "start_ms": 1000, "end_ms": 2500, "project": second})
        self.assertEqual(status, 200, cut)
        status, project = self.call("GET", f"projects/{second}")
        self.assertEqual(len(project["assets"]), 1)
        self.assertAlmostEqual(project["assets"][0]["seconds"], 1.5, delta=0.2)
        status, reply = self.call("POST", "footage/cut", {"path": entry["path"], "start_ms": 0, "end_ms": 100})
        self.assertEqual(status, 422)

        status, view = self.call("POST", f"projects/{second}/library", {"paths": [entry["path"], "/etc/passwd"]})
        self.assertEqual(view["added"], 1)        # a path that is not in the library is ignored
        self.assertEqual(len(view["assets"]), 2)

        def label(binary, clips):
            return {item["path"]: {"tags": ["花束"], "description": "店员包花", "revision": [1, 1]} for item in clips}
        footage.set_tags(entry["path"], [])
        footage.change(lambda data: data["clips"].pop(entry["path"], None))
        with mock.patch.object(shot_labels, "label", side_effect=label), \
                mock.patch.object(studio, "running", return_value=mock.MagicMock(
                    __enter__=lambda self: mock.Mock(summary=lambda: []), __exit__=lambda self, *exc: False)):
            status, started = self.call("POST", "footage/label", {"paths": [entry["path"]]})
            self.assertEqual(status, 200, started)
            self.assertEqual(self.wait(started["job"])["status"], "done")
        status, listing = self.call("GET", "footage")
        entry = next(item for item in listing["clips"] if item["path"] == entry["path"])
        self.assertEqual((entry["tags"], entry["description"], entry["tagged_by"]), (["花束"], "店员包花", "模型"))


class JianyingWindows(unittest.TestCase):
    """The window checks that failed on a cold start of 剪映 (error 1400 on the first 「在剪映打开」)."""

    class Gui:
        class error(Exception):
            def __init__(self, winerror):
                super().__init__(winerror)
                self.winerror = winerror

        def __init__(self, alive):
            self.alive = alive

        def WindowFromPoint(self, point):
            return 7

        def GetAncestor(self, handle, flag):
            if handle not in self.alive:
                raise self.error(1400)
            return 100

        def GetClassName(self, handle):
            if handle not in self.alive:
                raise self.error(1400)
            return "Qt"

        def GetWindowText(self, handle):
            return "剪映专业版"

    def test_a_window_destroyed_between_the_two_calls_is_not_ready_not_a_crash(self):
        from workbench import jianying_export as jy
        self.assertEqual(jy.root_at(self.Gui(alive={7}), (5, 5)), 100)
        self.assertEqual(jy.root_at(self.Gui(alive=set()), (5, 5)), 0)
        self.assertEqual(jy.describe(self.Gui(alive=set()), 7), "已失效的窗口 #7")
        self.assertIn("正在切换", jy.describe(self.Gui(alive=set()), 0))

    def test_launch_waits_for_the_window_that_stays(self):
        from workbench import jianying_export as jy
        # The splash handle 11 is replaced by the home window 22, which then stays.
        seen = iter([(), (11,), (11,), (22,), (22,), (22,), (22,)])
        self.assertEqual(jy.settle(lambda: next(seen), lambda: False, seconds=5), (22,))
        stopped = iter([(11,)] * 10)
        with self.assertRaises(InterruptedError):
            jy.settle(lambda: next(stopped), lambda: True, seconds=5)


class Batches(unittest.TestCase):
    def test_upload_lock_works_off_windows(self):
        folder = Path(tempfile.mkdtemp(dir=HOME))
        with delivery.upload_lock(folder):
            pass
        with delivery.upload_lock(folder):
            pass


class CopybookMigration(unittest.TestCase):
    def test_the_old_per_project_copy_pool_moves_in_once(self):
        shelf = studio.library()
        identifier = shelf.add({"title": "旧项目", "assets": [], "rows": [],
                                "business": {"product": "旧产品", "concerns": "贵", "evidence": [
                                    {"id": "E01", "point": "耐用", "fact": "质保三年", "source": "保修卡", "locator": ""}],
                                    "next_source": 2},
                                "copy_pool": [{"id": "old1", "title": "旧稿", "status": "candidate",
                                               "lines": [{"text": "质保三年。", "refs": ["E01"]}], "evidence": {}, "review": None}]})
        copybook.path().unlink(missing_ok=True)
        products = copybook.listing()
        moved = next(item for item in products if item["name"] == "旧项目")
        self.assertEqual((moved["facts"], moved["scripts"]), (1, 1))
        studio.library().entries.pop(identifier, None)


if __name__ == "__main__":
    unittest.main()
