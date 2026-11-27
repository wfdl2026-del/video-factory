"""Install and release: one console per user, stopping it, stopping by itself, the packages. Runs on any system."""

import json
import os
from pathlib import Path
import runpy
import shutil
import sys
import tempfile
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


if __name__ == "__main__":
    unittest.main()
