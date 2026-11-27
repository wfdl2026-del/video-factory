"""Install and release: one console per user, stopping it, stopping by itself, the packages. Runs on any system."""

import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import textwrap
import threading
import time
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

HOME = os.environ.setdefault("VIDEO_WORKBENCH_HOME", tempfile.mkdtemp(prefix="vw-release-test-"))
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from workbench import pipeline as p  # noqa: E402
from workbench.web import __main__ as start, instance  # noqa: E402
from workbench.web.keystore import FileStore  # noqa: E402
from workbench.web.server import Console, make_server  # noqa: E402
from workbench.web.settings import Settings  # noqa: E402


def console_in(folder):
    return Console(Settings(Path(folder) / "console.json", FileStore(Path(folder) / "keys.json")))


class Running(unittest.TestCase):
    """A real server on a free port, as the launcher starts it."""

    def setUp(self):
        folder = Path(tempfile.mkdtemp(dir=HOME))
        self.console = console_in(folder)
        self.server = make_server(self.console)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.console.port
        self.addCleanup(self.server.server_close)
        self.addCleanup(lambda: self.thread.is_alive() and self.server.shutdown())

    def call(self, method, path, body=None, token=None):
        request = Request(f"http://127.0.0.1:{self.port}/api/{path}", method=method,
                          data=json.dumps(body).encode() if body is not None else None,
                          headers={"X-WB-Token": self.console.token if token is None else token, "Content-Type": "application/json"})
        try:
            with urlopen(request, timeout=10) as response:
                return response.status, json.loads(response.read() or b"{}")
        except HTTPError as error:
            return error.code, json.loads(error.read() or b"{}")

    def busy(self):
        release = threading.Event()
        self.console.jobs.start("quick", "做一条视频", lambda job: release.wait(10))
        self.addCleanup(release.set)
        return release

    def test_alive_tells_the_workbench_apart_without_a_token(self):
        info = instance.probe(self.port)
        self.assertEqual((info["app"], info["root"], info["pid"], info["busy"]), (instance.APP, str(p.ROOT), os.getpid(), False))
        self.assertEqual(instance.token(self.port), self.console.token)
        self.assertEqual(self.call("GET", "ping", token="wrong")[0], 403)
        self.assertEqual(self.call("GET", "ping"), (200, {"ok": True}))

    def test_nothing_else_counts_as_the_workbench(self):
        self.assertIsNone(instance.probe(1))     # nothing listens there

    def test_quit_is_refused_while_a_video_is_being_made(self):
        release = self.busy()
        status, reply = self.call("POST", "shutdown", {})
        self.assertEqual(status, 422)
        self.assertIn("做一条视频", reply["error"])
        self.assertTrue(instance.probe(self.port)["busy"])
        self.assertFalse(instance.request_stop(self.port))
        release.set()
        time.sleep(0.2)
        self.assertTrue(instance.request_stop(self.port))
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())

    def test_uninstall_can_force_it(self):
        self.busy()
        self.assertTrue(instance.request_stop(self.port, force=True))
        self.thread.join(5)
        self.assertFalse(self.thread.is_alive())

    def test_stops_by_itself_only_when_idle(self):
        stopped = threading.Event()
        release = self.busy()
        instance.stop_when_idle(self.console, stopped.set, idle=0.2, every=0.05)
        time.sleep(0.5)
        self.assertFalse(stopped.is_set(), "stopped while a task was running")
        self.call("GET", "ping")
        release.set()
        for _ in range(3):     # a page checking in keeps it running
            time.sleep(0.1)
            self.call("GET", "ping")
        self.assertFalse(stopped.is_set(), "stopped while a page was open")
        self.assertTrue(stopped.wait(2), "did not stop once idle")

    def test_a_long_request_counts_as_use(self):
        watch = instance.Watch()
        watch.seen -= 1000
        watch.begin()
        self.assertEqual(watch.idle_for(), 0)
        watch.end()
        self.assertLess(watch.idle_for(), 1)


class Record(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lambda: instance.RUNNING.unlink(missing_ok=True))

    def test_record_and_forget_only_this_process(self):
        instance.record(8765)
        data = json.loads(instance.RUNNING.read_text(encoding="utf-8"))
        self.assertEqual((data["port"], data["root"], data["pid"]), (8765, str(p.ROOT), os.getpid()))
        instance.RUNNING.write_text(json.dumps({**data, "pid": 1}), encoding="utf-8")
        instance.forget()
        self.assertTrue(instance.RUNNING.exists(), "removed another process's record")
        instance.record(8765)
        instance.forget()
        self.assertFalse(instance.RUNNING.exists())

    def test_a_stale_record_is_not_a_running_console(self):
        instance.RUNNING.parent.mkdir(parents=True, exist_ok=True)
        instance.RUNNING.write_text(json.dumps({"port": 1}), encoding="utf-8")
        self.assertIsNone(instance.find())

    def test_version_comes_from_the_release_file(self):
        with mock.patch.object(p, "ROOT", Path(tempfile.mkdtemp(dir=HOME))):
            self.assertEqual(instance.release(), "源码")
            (p.ROOT / ".release").write_text("v0.3.0\n", encoding="ascii")
            self.assertEqual(instance.release(), "v0.3.0")


class StartAgain(unittest.TestCase):
    """What a second start does when a console is already running."""

    def take_over(self, running, stops=True):
        opened = []
        with mock.patch.object(instance, "find", return_value=running), \
                mock.patch.object(instance, "request_stop", return_value=stops) as stop, \
                mock.patch.object(instance, "wait_gone", return_value=True), \
                mock.patch.object(start, "open_window", opened.append), mock.patch("builtins.print"):
            took = start.take_over(True)
        return took, opened, stop.call_args_list

    def test_nothing_running(self):
        self.assertEqual(self.take_over(None), (False, [], []))

    def test_same_installation_opens_its_window(self):
        took, opened, stops = self.take_over({"port": 8765, "root": str(p.ROOT), "version": "v0.3.0"})
        self.assertEqual((took, opened, stops), (True, ["http://127.0.0.1:8765/"], []))

    def test_another_version_is_replaced_when_idle(self):
        took, opened, stops = self.take_over({"port": 8765, "root": "/old/version", "version": "v0.2.0"})
        self.assertEqual((took, opened, len(stops)), (False, [], 1))

    def test_another_version_with_a_task_is_opened_instead(self):
        took, opened, stops = self.take_over({"port": 8765, "root": "/old/version", "version": "v0.2.0"}, stops=False)
        self.assertEqual((took, opened, len(stops)), (True, ["http://127.0.0.1:8765/"], 1))

    def test_stop_here_leaves_other_installations_alone(self):
        with mock.patch.object(instance, "find", return_value={"port": 8765, "root": "/other"}), \
                mock.patch.object(instance, "request_stop") as stop:
            self.assertEqual(instance.stop_here(), 0)
        stop.assert_not_called()
        with mock.patch.object(instance, "find", return_value={"port": 8765, "root": str(p.ROOT)}), \
                mock.patch.object(instance, "request_stop", return_value=False):
            self.assertEqual(instance.stop_here(), instance.BUSY)
        with mock.patch.object(instance, "find", return_value=None):
            self.assertEqual(instance.stop_here(), 0)


class Packages(unittest.TestCase):
    def test_the_tk_window_is_gone(self):
        from workbench import __main__ as package_main
        self.assertIs(package_main.main, start.main)
        for name in ("archive_desk", "batch", "copy_desk", "quick_home", "quick_windows", "review_desk"):
            self.assertFalse((ROOT / "workbench" / f"{name}.py").exists(), name)
        self.assertFalse((ROOT / "启动网页工作台.cmd").exists())
        self.assertIn("workbench.web", (ROOT / "workbench" / "bootstrap.py").read_text(encoding="utf-8"))

    def test_the_zip_carries_the_web_console(self):
        # Built from a copy of the source into that copy's dist/, so the repository's dist/ is not touched.
        folder = Path(tempfile.mkdtemp(dir=HOME))
        for name in ("启动工作台.cmd", "README.md", "requirements.txt"):
            shutil.copy2(ROOT / name, folder)
        shutil.copytree(ROOT / "workbench", folder / "workbench")
        (folder / "workbench" / "__pycache__").mkdir(exist_ok=True)
        (folder / "workbench" / "__pycache__" / "x.pyc").write_bytes(b"")
        main = runpy.run_path(str(ROOT / "scripts" / "build_release.py"))["main"]
        main.__globals__["ROOT"] = folder
        with mock.patch.object(sys, "argv", ["build_release.py", "v0.0.0-test"]), mock.patch("builtins.print"):
            main()
        with ZipFile(folder / "dist" / "VideoWorkbench-v0.0.0-test-Windows.zip") as archive:
            names = set(archive.namelist())
        prefix = "VideoWorkbench-v0.0.0-test-Windows/"
        for needed in ("启动工作台.cmd", "workbench/web/__main__.py", "workbench/web/instance.py", "workbench/web/static/index.html",
                       "workbench/web/static/app.js", "workbench/web/static/vendor/lucide.min.js", "workbench/voice.ps1", ".release"):
            self.assertIn(prefix + needed, names)
        self.assertFalse(any("__pycache__" in name for name in names))

    def test_the_installer_stops_the_console_first(self):
        script = (ROOT / "installer" / "setup.nsi").read_text(encoding="utf-8")
        self.assertIn('launch.pyw" --stop', script)
        install = script[script.index('Section "安装视频工作台"'):]
        self.assertLess(install.index("Call StopConsole"), install.index("File /r"))
        uninstall = script[script.index('Section "Uninstall"'):]
        self.assertLess(uninstall.index("Call un.StopConsole"), uninstall.index("RMDir /r"))


sys.path.insert(0, str(ROOT / "installer"))
import install_ffmpeg as ff  # noqa: E402


class Archive(BaseHTTPRequestHandler):
    """Serves a stand-in FFmpeg archive in the ways a store's network can behave. Path = behaviour."""

    data = b""
    requests = []

    def log_message(self, *args):
        pass

    def do_GET(self):
        type(self).requests.append((self.path, self.headers.get("Range")))
        data, start = type(self).data, 0
        if self.path == "/missing":
            self.send_response(404)
            self.end_headers()
            return
        if self.path == "/bad":
            data = bytes(len(data))
        match = re.fullmatch(r"bytes=(\d+)-", self.headers.get("Range") or "")
        if match and self.path != "/norange":
            start = int(match[1])
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{len(data) - 1}/{len(data)}")
        else:
            self.send_response(200)
        self.send_header("Content-Length", str(len(data) - start))
        self.end_headers()
        body = data[start:]
        first = start == 0
        try:
            if self.path == "/cut" and first:          # the connection drops half way
                self.wfile.write(body[:len(body) // 2])
                return
            if self.path == "/stall" and first:        # half arrives, then nothing
                self.wfile.write(body[:len(body) // 2])
                self.wfile.flush()
                time.sleep(4)
                return
            if self.path == "/slow":                   # a trickle: never silent long enough to time out
                for at in range(0, len(body), 1024):
                    self.wfile.write(body[at:at + 1024])
                    self.wfile.flush()
                    time.sleep(0.05)
                return
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


class FFmpegStep(unittest.TestCase):
    """installer/install_ffmpeg.py with a small stand-in archive and short limits."""

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Archive)
        cls.server.daemon_threads = True
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=HOME))
        contents = {"bin/ffmpeg.exe": os.urandom(150_000), "bin/ffprobe.exe": os.urandom(150_000), "LICENSE": b"GPL", "README.txt": b"readme"}
        self.contents = contents
        archive = self.folder / "made.zip"
        with ZipFile(archive, "w") as package:
            for name, data in contents.items():
                package.writestr(f"{ff.ARCHIVE}/{name}", data)
        Archive.data = archive.read_bytes()
        Archive.requests = []
        self.lines = []
        for name, value in {"SHA256": hashlib.sha256(Archive.data).hexdigest(), "ARCHIVE_BYTES": len(Archive.data),
                            "FILES": {name: hashlib.sha256(data).hexdigest() for name, data in contents.items()},
                            "CHUNK": 8192, "CONNECT": 1, "STALL": 1, "ATTEMPTS": 3, "DEADLINE": 30, "JUDGE_AFTER": 0.5,
                            "REPORT_EVERY": 0.2, "RETRY_PAUSE": 0, "LOG_FILE": self.folder / "install-ffmpeg.log",
                            "say": self.lines.append}.items():
            patcher = mock.patch.object(ff, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.target = self.folder / "runtime" / "ffmpeg"

    def install(self, path, **kwargs):
        with mock.patch.object(ff, "URLS", (self.base + path,)), mock.patch.object(Path, "home", return_value=self.folder):
            return ff.install(self.target, copies=kwargs.pop("copies", []), **kwargs)

    def installed(self):
        return all((self.target / name).read_bytes() == data for name, data in self.contents.items())

    def logged(self):
        return ff.LOG_FILE.read_text(encoding="utf-8")

    def test_a_dropped_connection_resumes_where_it_stopped(self):
        self.assertEqual(self.install("/cut"), "downloaded")
        self.assertTrue(self.installed())
        self.assertEqual([r for _, r in Archive.requests][0], None)
        self.assertRegex(Archive.requests[1][1], r"^bytes=[1-9]\d*-$")
        self.assertIn("Connected: HTTP 206", self.logged())
        self.assertFalse(list(self.target.parent.glob("*.part")), "the partial file is cleaned up")

    def test_no_data_ends_the_attempt_and_the_next_one_resumes(self):
        started = time.monotonic()
        self.assertEqual(self.install("/stall"), "downloaded")
        self.assertLess(time.monotonic() - started, 4, "waited for the stalled connection instead of giving up")
        self.assertIn("no data for 1 s", self.logged())
        self.assertTrue(self.installed())

    def test_a_connection_that_never_answers_has_a_time_limit(self):
        # Name lookup can hang where the socket timeout does not reach; the watcher still gives up.
        hang = lambda request, timeout: time.sleep(30)  # noqa: E731
        started = time.monotonic()
        with self.assertRaises(ff.Failed) as failed:
            ff.download(self.folder / "x.part", urls=("https://example.invalid/x",), opener=hang)
        self.assertLess(time.monotonic() - started, 6)
        self.assertIn("1 秒内没连上", str(failed.exception))
        self.assertEqual(self.logged().count("no response within 1 s"), 3)

    def test_a_trickle_gives_up_early_with_the_speed(self):
        with mock.patch.object(ff, "DEADLINE", 2):
            started = time.monotonic()
            with self.assertRaises(ff.Failed) as failed:
                self.install("/slow")
        self.assertLess(time.monotonic() - started, 3)
        self.assertIn("网速太慢", str(failed.exception))
        self.assertIn("KB/s", self.logged())
        self.assertTrue(any("FFmpeg download:" in line for line in self.lines), "no progress lines")

    def test_a_server_that_ignores_range_starts_over(self):
        part = self.target.parent / f"ffmpeg-{ff.SHA256[:12]}.zip.part"
        part.parent.mkdir(parents=True)
        part.write_bytes(b"x" * 1000)     # left from an earlier run
        self.assertEqual(self.install("/norange"), "downloaded")
        self.assertTrue(self.installed())

    def test_a_wrong_file_is_refused_and_removed(self):
        with self.assertRaises(ff.Failed) as failed:
            self.install("/bad")
        self.assertIn("SHA-256", str(failed.exception))
        self.assertFalse(list(self.target.parent.glob("*.part")))
        self.assertFalse((self.target / "bin" / "ffmpeg.exe").exists())

    def test_a_missing_file_fails_with_the_reason(self):
        with self.assertRaises(ff.Failed) as failed:
            self.install("/missing")
        self.assertIn("HTTP 404", str(failed.exception))

    def test_the_same_build_elsewhere_on_this_computer_is_copied_not_downloaded(self):
        other = self.folder / "v0.0.1" / "runtime" / "ffmpeg"
        for name, data in self.contents.items():
            (other / name).parent.mkdir(parents=True, exist_ok=True)
            (other / name).write_bytes(data)
        tampered = self.folder / "tampered"
        shutil.copytree(other, tampered)
        (tampered / "bin" / "ffmpeg.exe").write_bytes(b"not ffmpeg")
        self.assertEqual(self.install("/missing", copies=[tampered, other]), "copied")
        self.assertTrue(self.installed())
        self.assertEqual(Archive.requests, [], "downloaded although a copy was there")
        self.assertEqual(self.install("/missing", copies=[]), "already")

    def test_the_archive_next_to_the_setup_is_used_after_checking(self):
        beside = self.folder / "setup"
        beside.mkdir()
        (beside / f"{ff.ARCHIVE}.zip").write_bytes(Archive.data)
        self.assertEqual(self.install("/missing", archive_folders=[beside]), "archive")
        self.assertTrue(self.installed())
        self.assertEqual(Archive.requests, [])

    def test_upgrades_look_in_other_installed_versions(self):
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.folder)}):
            copies = ff.default_copies(self.folder / "Programs" / "VideoWorkbench" / "v2" / "runtime" / "ffmpeg")
        self.assertIn(self.folder / "VideoWorkbench" / ".workbench" / "runtime" / "ffmpeg", copies)
        (self.folder / "Programs" / "VideoWorkbench" / "v1" / "runtime" / "ffmpeg").mkdir(parents=True)
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(self.folder)}):
            copies = ff.default_copies(self.folder / "Programs" / "VideoWorkbench" / "v2" / "runtime" / "ffmpeg")
        self.assertIn(self.folder / "Programs" / "VideoWorkbench" / "v1" / "runtime" / "ffmpeg", copies)

    def test_the_installer_passes_its_folder_and_keeps_a_backstop_timeout(self):
        script = (ROOT / "installer" / "setup.nsi").read_text(encoding="utf-8")
        line = next(line for line in script.splitlines() if "install_ffmpeg.py" in line and "nsExec" in line)
        self.assertIn('--archive-folder "$EXEDIR"', line)
        self.assertGreater(int(re.search(r"/TIMEOUT=(\d+)", line)[1]) / 1000, ff.DEADLINE + 5 * 60 if ff.DEADLINE > 60 else 25 * 60)
        self.assertIn("install-ffmpeg.log", script)


class StopForUninstall(unittest.TestCase):
    """launch.pyw --stop returns only when nothing from the folder holds its files."""

    def setUp(self):
        self.folder = Path(tempfile.mkdtemp(dir=HOME))
        self.addCleanup(lambda: instance.RUNNING.unlink(missing_ok=True))

    def test_waits_until_the_console_process_has_exited(self):
        child = subprocess.Popen([sys.executable, "-c", textwrap.dedent(f"""
            import sys, time
            sys.path.insert(0, {str(ROOT)!r})
            from pathlib import Path
            from workbench.web import instance
            from workbench.web.keystore import FileStore
            from workbench.web.server import Console, make_server
            from workbench.web.settings import Settings
            folder = Path({str(self.folder)!r})
            console = Console(Settings(folder / "console.json", FileStore(folder / "keys.json")))
            server = make_server(console)
            instance.record(console.port)
            print(console.port, flush=True)
            server.serve_forever()
            server.server_close()
            time.sleep(2)     # the port is closed but the process (and its DLLs) is still there
        """)], stdout=subprocess.PIPE, text=True, env={**os.environ, "VIDEO_WORKBENCH_HOME": HOME})
        self.addCleanup(lambda: child.poll() is None and child.kill())
        port = int(child.stdout.readline())
        self.assertTrue(instance.probe(port))
        self.assertEqual(instance.stop_here(runtime=self.folder / "empty"), 0)
        self.assertIsNotNone(child.poll(), "--stop returned while the console process was still running")

    def test_other_programs_from_the_runtime_are_named_and_ended(self):
        runtime = self.folder / "runtime"
        runtime.mkdir()
        if os.name == "nt":
            program = runtime / "PING.EXE"
            shutil.copy2(Path(os.environ["SystemRoot"]) / "System32" / "PING.EXE", program)
            args = [str(program), "-n", "60", "127.0.0.1"]
        else:
            program = runtime / "sleep"
            shutil.copy2(shutil.which("sleep"), program)
            args = [str(program), "60"]
        child = subprocess.Popen(args, stdout=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.addCleanup(lambda: child.poll() is None and child.kill())
        time.sleep(0.3)
        self.assertIn(child.pid, [pid for pid, _ in instance.processes_from(runtime)])
        with mock.patch.object(instance, "find", return_value=None), mock.patch.object(instance, "LEFTOVER_WAIT", 0.5):
            self.assertEqual(instance.stop_here(runtime=runtime), 0)
        self.assertIsNotNone(child.poll())
        self.assertIn(str(child.pid), instance.LOG.read_text(encoding="utf-8"))

    def test_a_busy_console_is_left_running(self):
        with mock.patch.object(instance, "find", return_value={"port": 1, "pid": 1, "root": str(p.ROOT)}), \
                mock.patch.object(instance, "request_stop", return_value=False), \
                mock.patch.object(instance, "processes_from") as sweep:
            self.assertEqual(instance.stop_here(), instance.BUSY)
        sweep.assert_not_called()


class OneWindow(unittest.TestCase):
    """A second start brings this console's own Edge window forward, and never another program's window."""

    EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

    def test_only_this_consoles_edge_window_counts(self):
        cases = [
            ("视频工作台 · 8765", self.EDGE, True),                                   # the app window
            ("视频工作台 · 8765 - 个人 - Microsoft Edge", self.EDGE, True),           # a normal Edge window on our tab
            ("视频工作台 - ego", r"C:\Users\qa\AppData\Local\Ego\ego.exe", False),     # Codex's case: Ego preview
            ("视频工作台 · 8765", r"C:\Users\qa\AppData\Local\Ego\ego.exe", False),    # same title, not Edge
            ("视频工作台 · 8777", self.EDGE, False),                                  # an old window of another port
            ("视频工作台", self.EDGE, False),                                         # a page from before titles had the port
            ("视频工作台 · 87650", self.EDGE, False),
            ("视频工作台 · 8765", "", False),                                         # owner unknown
        ]
        for title, program, expected in cases:
            with self.subTest(title=title, program=program):
                self.assertIs(start.is_workbench_window(title, program, 8765), expected)

    def test_the_page_sets_the_title_the_launcher_looks_for(self):
        script = (ROOT / "workbench" / "web" / "static" / "app.js").read_text(encoding="utf-8")
        self.assertIn("document.title = `视频工作台 · ${location.port}`", script)
        self.assertEqual(start.window_title(8765), "视频工作台 · 8765")

    def opened(self, url, windows):
        """open_window as on Windows, with the open windows given as {port: handles}; returns what was launched."""
        focused = []

        def focus(port):
            if windows.get(port):
                focused.append(port)
                return True
            return False

        with mock.patch.object(start, "ON_WINDOWS", True), mock.patch.object(start, "focus_window", side_effect=focus), \
                mock.patch.object(start, "edge", return_value=self.EDGE), \
                mock.patch.object(start.subprocess, "Popen") as popen, mock.patch.object(start.webbrowser, "open") as browser:
            start.open_window(url)
        browser.assert_not_called()     # on Windows the page opens in an Edge app window
        return focused, [call.args[0] for call in popen.call_args_list]

    def test_the_right_window_is_brought_forward_instead_of_opening_another(self):
        focused, launched = self.opened("http://127.0.0.1:8765/", {8765: [1]})
        self.assertEqual((focused, launched), ([8765], []))

    def test_a_closed_window_is_opened_again(self):
        focused, launched = self.opened("http://127.0.0.1:8765/", {})
        self.assertEqual(focused, [])
        self.assertEqual(launched, [[self.EDGE, "--app=http://127.0.0.1:8765/", "--window-size=1360,880"]])

    def test_on_another_port_a_new_window_is_opened(self):
        # Only a window of the old port is open: it is left alone and the new address gets its own window.
        focused, launched = self.opened("http://127.0.0.1:50000/", {8765: [1]})
        self.assertEqual(focused, [])
        self.assertEqual(launched, [[self.EDGE, "--app=http://127.0.0.1:50000/", "--window-size=1360,880"]])

    class Desktop:
        """user32 as far as bring_forward uses it: the foreground window changes `delay` seconds after a request
        (SetForegroundWindow, or SwitchToThisWindow when `refuse_set`), like Windows switching asynchronously."""

        def __init__(self, delay=0.0, refuse_set=False, never=False):
            self.delay, self.refuse_set, self.never = delay, refuse_set, never
            self.front, self.switch_at, self.calls = 99, None, []

        def IsIconic(self, handle):
            return False

        def ShowWindow(self, handle, how):
            self.calls.append("ShowWindow")

        def SetForegroundWindow(self, handle):
            self.calls.append("SetForegroundWindow")
            if not self.refuse_set and not self.never:
                self.switch_at = (time.monotonic() + self.delay, handle)
            return True

        def SwitchToThisWindow(self, handle, alt_tab):
            self.calls.append("SwitchToThisWindow")
            if not self.never:
                self.switch_at = (time.monotonic() + self.delay, handle)

        def GetForegroundWindow(self):
            if self.switch_at and time.monotonic() >= self.switch_at[0]:
                self.front = self.switch_at[1]
            return self.front

    def test_a_switch_that_lands_a_moment_later_counts(self):
        # Codex's case: Windows raised the window, but only after the first look at the foreground window.
        desk = self.Desktop(delay=0.3)
        self.assertTrue(start.bring_forward(desk, 7))
        self.assertEqual(desk.calls, ["SetForegroundWindow"])

    def test_a_refused_set_falls_back_to_switch(self):
        desk = self.Desktop(delay=0.2, refuse_set=True)
        self.assertTrue(start.bring_forward(desk, 7))
        self.assertEqual(desk.calls, ["SetForegroundWindow", "SwitchToThisWindow"])

    def test_a_window_that_never_comes_forward_is_reported(self):
        desk = self.Desktop(never=True)
        began = time.monotonic()
        self.assertFalse(start.bring_forward(desk, 7, wait=0.4))
        self.assertLess(time.monotonic() - began, 1.5)

    def test_the_log_says_what_windows_finally_did(self):
        for landed, expected in ((True, "已把打开着的工作台窗口（视频工作台 · 8789）切到前面"), (False, "仍没让它切到前面")):
            with mock.patch.object(start, "workbench_windows", return_value=[7]), mock.patch("ctypes.windll", mock.Mock(), create=True), \
                    mock.patch.object(start, "bring_forward", return_value=landed) as raised, mock.patch("builtins.print") as said:
                self.assertTrue(start.focus_window(8789))
            self.assertEqual(raised.call_args[0][1], 7)
            self.assertIn(expected, said.call_args[0][0])

    def test_without_windows_apis_the_default_browser_opens(self):
        with mock.patch.object(start, "ON_WINDOWS", False), mock.patch.object(start.subprocess, "Popen") as popen, \
                mock.patch.object(start.webbrowser, "open") as browser:
            start.open_window("http://127.0.0.1:8765/")
        popen.assert_not_called()
        browser.assert_called_once_with("http://127.0.0.1:8765/")


if __name__ == "__main__":
    unittest.main()
