"""The settings that used to say 「规划中」, and three that looked configurable but were not read: voice speed,
background music, 多维表格 and group messages after a Feishu delivery, Google Drive, generating several videos at
once, the export folder name, 不改不让导出 and whether unclear shot-list items count as reshoots."""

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

HOME = os.environ.setdefault("VIDEO_WORKBENCH_HOME", tempfile.mkdtemp(prefix="vw-planned-test-"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from workbench import delivery, feishu_more, gdrive, minimax_voice, music, options, pipeline as p, publish, quick_video  # noqa: E402
from workbench.web import environment, studio  # noqa: E402
from workbench.web.keystore import FileStore  # noqa: E402
from workbench.web.server import Console  # noqa: E402
from workbench.web.settings import Settings  # noqa: E402


class FakeTool:
    """Stands in for subprocess.run of one command-line tool, in this process on every system.

    answer(args) gets the arguments after the program and returns what the tool prints; every call is kept
    in .calls (program, arguments, keyword arguments), so a test can check what the workbench actually ran."""

    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def __call__(self, command, **kwargs):
        program, *args = [str(part) for part in command]
        self.calls.append((program, args, kwargs))
        return subprocess.CompletedProcess(command, 0, stdout=self.answer(args), stderr="")

    def args(self):
        return [args for _program, args, _kwargs in self.calls]


class Speed(unittest.TestCase):
    def test_each_voice_gets_the_rate_in_its_own_unit(self):
        self.assertEqual([p.edge_rate(speed) for speed in (1.0, 1.2, 0.8, 3)], ["+0%", "+20%", "-20%", "+100%"])
        self.assertEqual([p.windows_rate(speed) for speed in (1.0, 2.0, 0.5)], [0, 6, -6])

    def test_normal_speed_keeps_old_voices_and_a_new_speed_records_again(self):
        normal = p.voice_profile("edge")
        with options.applied(options.replace(options.DEFAULT, voice_speed=1.2)):
            faster = p.voice_profile("edge")
        self.assertEqual(normal, ["edge", options.DEFAULT.edge_voice, p.SAMPLE_RATE])
        self.assertEqual(faster[-1], 1.2)

    def test_minimax_is_asked_for_the_speed(self):
        sent = {}

        class Opener:
            def open(self, request, timeout):
                sent.update(json.loads(request.data))
                raise minimax_voice.URLError("stop")
        with mock.patch.object(minimax_voice, "build_opener", return_value=Opener()):
            with self.assertRaises(ValueError):
                minimax_voice.synthesize("你好", "key", 1.3)
        self.assertEqual(sent["voice_setting"]["speed"], 1.3)


class Music(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=HOME))
        for name in ("a 轻快.mp3", "b 温柔.m4a", "说明.txt"):
            (self.folder / name).write_bytes(b"x")

    def pick(self, project, folder=None):
        with options.applied(options.replace(options.DEFAULT, bgm_folder=str(folder or self.folder), bgm_volume=25)):
            return music.pick(project)

    def test_a_video_keeps_its_track_and_can_choose_or_drop_one(self):
        self.assertEqual([item.name for item in music.tracks(self.folder)], ["a 轻快.mp3", "b 温柔.m4a"])
        first = self.pick({"quick_topic": "给男顾客剪清爽短发"})
        self.assertEqual(first, self.pick({"quick_topic": "给男顾客剪清爽短发", "title": "改了标题"}))
        self.assertEqual(first["volume"], 25)
        self.assertIsNone(self.pick({"bgm": "none"}))
        self.assertEqual(self.pick({"bgm": "b 温柔.m4a"})["name"], "b 温柔.m4a")
        with self.assertRaisesRegex(ValueError, "不在曲库"):
            self.pick({"bgm": "删掉的.mp3"})
        self.assertIsNone(self.pick({}, folder=Path(HOME) / "没有这个文件夹"))
        with options.applied(options.DEFAULT):
            self.assertIsNone(music.pick({}))     # the module is off: no folder in the options

    @unittest.skipUnless(shutil.which("ffmpeg"), "needs ffmpeg")
    def test_the_track_loops_under_the_voice_and_the_cut_keeps_the_voice_length(self):
        folder = Path(tempfile.mkdtemp(dir=HOME))
        voice, song, out = folder / "旁白.wav", folder / "曲.mp3", folder / "out.m4a"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=5", "-ar", "48000", "-ac", "1", str(voice)], check=True)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=220:d=2", str(song)], check=True)
        track = {"name": "曲.mp3", "path": str(song), "volume": 20}
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(voice), "-stream_loop", "-1", "-i", str(song),
                        *music.mix_args(track, 5.0, voice_input=0, music_input=1), "-c:a", "aac", str(out)], check=True)
        seconds = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
                                       capture_output=True, text=True).stdout)
        self.assertAlmostEqual(seconds, 5.0, delta=0.1)


class Bitable(unittest.TestCase):
    def test_links(self):
        self.assertEqual(feishu_more.bitable_target("https://abc.feishu.cn/base/BascnAbCdEfGh123?table=tblAbCd1234&view=vew1"),
                         ("BascnAbCdEfGh123", "tblAbCd1234"))
        with self.assertRaisesRegex(ValueError, "知识库"):
            feishu_more.bitable_target("https://abc.feishu.cn/wiki/WikAbCdEfGh123?table=tblAbCd1234")
        with self.assertRaisesRegex(ValueError, "table=tbl"):
            feishu_more.bitable_target("https://abc.feishu.cn/base/BascnAbCdEfGh123")

    def test_only_the_tables_own_columns_are_filled_in_their_types(self):
        fields = [{"field_name": "标题", "type": 1}, {"field_name": "飞书链接", "type": 15}, {"field_name": "时长", "type": 2},
                  {"field_name": "交付时间", "type": 5}, {"field_name": "状态", "type": 3}, {"field_name": "备注", "type": 1}]
        values = feishu_more.row_values({"title": "当天的花", "url": "https://x.feishu.cn/file/box1", "name": "当天的花.mp4",
                                         "duration": 10.63, "lines": ["一句"]})
        row = feishu_more.fill(fields, values)
        self.assertEqual(row["标题"], "当天的花")
        self.assertEqual(row["飞书链接"], {"link": "https://x.feishu.cn/file/box1", "text": "当天的花.mp4"})
        self.assertEqual(row["时长"], 10.6)
        self.assertIsInstance(row["交付时间"], int)
        self.assertEqual(row["状态"], "已交付")
        self.assertNotIn("备注", row)
        self.assertEqual(feishu_more.fill([{"field_name": "时长", "type": 1}], values)["时长"], "10.6 秒")

    def test_after_upload_writes_one_row_and_one_message_per_file(self):
        folder = Path(tempfile.mkdtemp(dir=HOME))
        cli = folder / "lark-cli.exe"

        def answer(args):
            joined = " ".join(args)
            if "/fields" in joined:
                return json.dumps({"code": 0, "data": {"items": [{"field_name": "标题", "type": 1}, {"field_name": "链接", "type": 15}]}})
            if "/records" in joined:
                return json.dumps({"code": 0, "data": {"record": {"record_id": "rec123"}}})
            if "/im/v1/chats" in joined:
                return json.dumps({"code": 0, "data": {"items": [{"chat_id": "oc_abcdefghij12", "name": "门店交付群"}]}})
            return json.dumps({"ok": True, "data": {"message_id": "om_1"}})

        tool = FakeTool(answer)
        receipt = {"url": "https://x.feishu.cn/file/box1", "name": "花.mp4", "sha256": "ab" * 32}
        info = {"title": "当天的花", "duration": 10.6, "lines": ["一句"], "version": "定稿"}
        link = "https://abc.feishu.cn/base/BascnAbCdEfGh123?table=tblAbCd1234"
        with mock.patch.object(delivery, "lark_binary", return_value=cli), mock.patch.object(delivery.subprocess, "run", tool):
            receipt, notes = feishu_more.after_upload(folder, receipt, info, bitable=link, chat="门店交付群")
            again, notes_again = feishu_more.after_upload(folder, receipt, info, bitable=link, chat="门店交付群")
        self.assertEqual({program for program, _args, _kwargs in tool.calls}, {str(cli)})
        self.assertTrue(all(kwargs["cwd"] == folder for _program, _args, kwargs in tool.calls))
        calls = tool.args()
        writes = [call for call in calls if "POST" in call]
        sends = [call for call in calls if "+messages-send" in call]
        self.assertEqual((len(writes), len(sends)), (1, 1))
        body = json.loads(writes[0][writes[0].index("--data") + 1])
        self.assertEqual(body["fields"]["链接"], {"link": "https://x.feishu.cn/file/box1", "text": "花.mp4"})
        self.assertEqual(sends[0][sends[0].index("--chat-id") + 1], "oc_abcdefghij12")
        self.assertIn("--profile", calls[0])
        self.assertEqual(notes, ["已写进多维表格：标题、链接", "已通知群"])
        self.assertEqual(notes_again, ["多维表格里已经有这一条", "这个群已经通知过"])

    def test_a_failing_extra_is_reported_not_raised(self):
        with mock.patch.object(delivery, "lark_binary", return_value=Path("/nonexistent")), \
                mock.patch.object(feishu_more, "chat_id", side_effect=ValueError("机器人所在的群里没有叫「x」的群。")):
            receipt, notes = feishu_more.after_upload(HOME, {"sha256": "a"}, {"title": "t"}, chat="x")
        self.assertEqual(notes, ["群通知没发出去：机器人所在的群里没有叫「x」的群。"])


class Drive(unittest.TestCase):
    def test_folder_links(self):
        for link in ("https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQr", "https://drive.google.com/drive/u/0/folders/1AbCdEfGhIjKlMnOpQr?usp=sharing",
                     "https://drive.google.com/open?id=1AbCdEfGhIjKlMnOpQr", "1AbCdEfGhIjKlMnOpQr"):
            self.assertEqual(gdrive.folder_id(link), "1AbCdEfGhIjKlMnOpQr")
        with self.assertRaises(ValueError):
            gdrive.folder_id("https://example.com/folders/1AbCdEfGhIjKlMnOpQr")

    def test_upload_then_reuse_without_changing_sharing(self):
        folder = Path(tempfile.mkdtemp(dir=HOME))
        files = []     # what the Drive folder holds

        def answer(args):
            if args[0] == "lsjson":
                return json.dumps(files)
            if args[0] == "copyto":
                files.append({"Name": args[2].split(":", 1)[1], "Size": os.path.getsize(args[1]), "ID": "1FileIdAbCdEfGhIjK"})
            return ""

        tool = FakeTool(answer)
        video = folder / "成片.mp4"
        video.write_bytes(b"video" * 100)
        rclone = str(folder / "rclone.exe")
        # Not looked up on PATH, so the test is the same whether or not this computer has rclone.
        with mock.patch.object(gdrive, "binary", return_value=rclone), mock.patch.object(gdrive.subprocess, "run", tool):
            first = gdrive.upload(video, "https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOpQr", "当天的花", lambda note: None)
            second = gdrive.upload(video, "1AbCdEfGhIjKlMnOpQr", "当天的花", lambda note: None)
        self.assertEqual({program for program, _args, _kwargs in tool.calls}, {rclone})
        calls = tool.args()
        self.assertEqual(sum(call[0] == "copyto" for call in calls), 1)
        copy = next(call for call in calls if call[0] == "copyto")
        self.assertEqual(copy[1:3], [str(video), f"{gdrive.REMOTE}:{first['name']}"])
        self.assertTrue(all(call[call.index("--drive-root-folder-id") + 1] == "1AbCdEfGhIjKlMnOpQr" for call in calls))
        self.assertEqual({call[0] for call in calls}, {"lsjson", "copyto"})     # nothing makes a link or changes sharing
        self.assertEqual(first["url"], "https://drive.google.com/file/d/1FileIdAbCdEfGhIjK/view")
        self.assertEqual(second["url"], first["url"])
        self.assertEqual((first["reused"], second["reused"]), (False, True))
        self.assertTrue(first["name"].startswith("当天的花-"))

    def test_rclone_installs_with_winget_and_signs_in_in_a_window(self):
        item = environment.BY_ID["rclone"]
        self.assertEqual((item["kind"], item["package"]), ("winget", "Rclone.Rclone"))
        self.assertEqual(item["login"][:4], ["rclone", "config", "create", gdrive.REMOTE])
        self.assertEqual(environment.FOR_MODULE["gdrive"], "rclone")


class Settings_(unittest.TestCase):
    def test_export_folder_name_pattern(self):
        result = {"title": "当天的花", "duration": 10.63}
        self.assertEqual(publish.package_name(result, "{标题}-发布包"), "当天的花-发布包")
        self.assertRegex(publish.package_name(result, "{日期}-{标题}-{时长}"), r"^\d{4}-\d\d-\d\d-当天的花-11秒$")

    def test_unclear_items_count_as_reshoots_only_when_asked(self):
        checklist = [{"number": 1, "what": "剪花茎", "status": "不够清楚", "note": "太暗"}]
        self.assertTrue(quick_video.needs_reshoot({"checklist": checklist}))
        self.assertFalse(quick_video.needs_reshoot({"checklist": checklist, "reshoot_unclear": False}))

    def test_block_mode_stops_exports_and_uploads(self):
        folder = Path(tempfile.mkdtemp(dir=HOME))
        settings = Settings(folder / "console.json", FileStore(folder / "keys.json"))
        flagged = {"wording": ["“最好”：绝对化用语"]}
        studio.blocked_wording(settings, flagged)          # 只提醒 (the default) lets it through
        settings.set_module("wording", True, {"mode": "block"})
        with self.assertRaisesRegex(ValueError, "不改不让导出"):
            studio.blocked_wording(settings, flagged)
        studio.blocked_wording(settings, {"wording": []})

    def test_modules_no_longer_say_planned(self):
        from workbench.web import catalog
        self.assertFalse([(item["id"], field["key"]) for item in catalog.MODULES for field in item["fields"] if field.get("planned")])

    def test_settings_reach_the_pipeline(self):
        folder = Path(tempfile.mkdtemp(dir=HOME))
        settings = Settings(folder / "console.json", FileStore(folder / "keys.json"))
        settings.set_module("voice", True, {"speed": 1.25})
        settings.set_module("bgm", True, {"folder": str(folder), "duck": 30})
        settings.set_module("export", True, {"pattern": "{日期}-{标题}"})
        settings.set_module("coverage", True, {"unclear_in_reshoot": False})
        built = studio.build_options(settings)
        self.assertEqual((built.voice_speed, built.bgm_folder, built.bgm_volume, built.export_pattern, built.unclear_in_reshoot),
                         (1.25, str(folder), 30, "{日期}-{标题}", False))
        settings.set_module("bgm", False, {})
        self.assertEqual(studio.build_options(settings).bgm_folder, "")


class NewCut(unittest.TestCase):
    def test_a_new_cut_forgets_the_old_uploads(self):
        """Changing only the music keeps the lines and shots (and their signature), but it is another file."""
        identifier = studio.create("换音乐")
        studio.change(identifier, lambda record: record.update(gdrive_delivery={"signature": "s", "url": "u"},
                                                               quick_delivery={"signature": "s"}))
        snapshot = dict(studio.library().entries[identifier], assets=[], rows=[])
        studio.finish(identifier, snapshot, {"video": str(Path(HOME) / "none" / "成片.mp4"), "duration": 1},
                      mock.Mock(summary=lambda: []))
        saved = studio.library().entries[identifier]
        self.assertNotIn("gdrive_delivery", saved)
        self.assertEqual(saved["quick_delivery"], {})


class SideBySide(unittest.TestCase):
    def test_the_system_setting_decides_how_many_videos_generate_at_once(self):
        folder = Path(tempfile.mkdtemp(dir=HOME))
        console = Console(Settings(folder / "console.json", FileStore(folder / "keys.json")))
        release = threading.Event()
        work = lambda job: release.wait(5)   # noqa: E731
        try:
            console.start("a", "generate", "生成视频", work)
            with self.assertRaisesRegex(ValueError, "已经有 1 条视频在生成"):
                console.start("b", "generate", "生成视频", work)
            console.settings.set_system({"concurrency": 2})
            console.start("b", "generate", "生成视频", work)
            with self.assertRaisesRegex(ValueError, "已经有 2 条"):
                console.start("c", "generate", "生成视频", work)
        finally:
            release.set()
        for _ in range(100):
            if not console.jobs.running("generate"):
                break
            time.sleep(0.05)


if __name__ == "__main__":
    unittest.main()
