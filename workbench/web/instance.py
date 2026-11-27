"""One console per computer user: find the one that is running, stop it, and stop by itself when nobody uses it.

The running console writes .workbench/console-running.json (port, folder it runs from, process ID, version) and
answers GET /alive without a token, so a second start can tell "this is the workbench" from "another program has the
port". Starting again opens the running console's window instead of a second server. When the running one comes from
another installed version and has nothing in progress, it is asked to stop and the new one takes over.

Started from the shortcut there is no console window to close, so the server stops itself once no page has been in
touch for IDLE seconds and no task is running (the page checks in every minute while it is open). Its output goes to
.workbench/console.log.
"""

import json
import os
import re
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .. import pipeline as p

APP = "video-workbench"
RUNNING = p.STATE / "console-running.json"
LOG = p.STATE / "console.log"
IDLE = 10 * 60
BUSY = 3     # exit code of --stop when the console has a task in progress


def release():
    """The installed version (the .release file the packages carry), else "源码"."""
    try:
        return (p.ROOT / ".release").read_text(encoding="ascii").strip() or "源码"
    except OSError:
        return "源码"


def same_folder(a, b):
    return os.path.normcase(os.path.abspath(str(a))) == os.path.normcase(os.path.abspath(str(b)))


# ---------- the running console's record ----------
def record(port):
    RUNNING.parent.mkdir(parents=True, exist_ok=True)
    RUNNING.write_text(json.dumps({"app": APP, "port": port, "root": str(p.ROOT), "pid": os.getpid(), "version": release()},
                                  ensure_ascii=False), encoding="utf-8")


def forget():
    """Remove the record if it is this process's."""
    try:
        if json.loads(RUNNING.read_text(encoding="utf-8")).get("pid") == os.getpid():
            RUNNING.unlink()
    except (OSError, ValueError):
        pass


def probe(port, timeout=3):
    """What a console on this port says about itself, or None when nothing (or something else) answers."""
    try:
        with urlopen(f"http://127.0.0.1:{int(port)}/alive", timeout=timeout) as response:
            info = json.loads(response.read())
    except (OSError, ValueError, HTTPError, URLError):
        return None
    return info if isinstance(info, dict) and info.get("app") == APP else None


def find():
    """The running console {port, root, pid, version, busy}, or None."""
    try:
        port = int(json.loads(RUNNING.read_text(encoding="utf-8"))["port"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    info = probe(port)
    return {**info, "port": port} if info else None


def token(port):
    with urlopen(f"http://127.0.0.1:{port}/", timeout=5) as response:
        page = response.read().decode("utf-8")
    match = re.search(r'name="wb-token" content="([^"]+)"', page)
    if not match:
        raise ValueError("工作台页面里没有访问令牌。")
    return match[1]


def request_stop(port, force=False):
    """Ask the console on this port to stop. False when it has a task in progress (and force is off)."""
    request = Request(f"http://127.0.0.1:{port}/api/shutdown", method="POST",
                      data=json.dumps({"force": bool(force)}).encode(),
                      headers={"X-WB-Token": token(port), "Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=10):
            return True
    except HTTPError as error:
        if error.code == 422:
            return False
        raise


def wait_gone(port, seconds=20):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not probe(port, timeout=1):
            return True
        time.sleep(0.3)
    return False


def stop_here(force=False):
    """`launch.pyw --stop`, used before uninstalling: stop the console when it runs from this folder.

    0 when nothing from here is running (any more), BUSY when it has a task in progress."""
    running = find()
    if not running or not same_folder(running.get("root", ""), p.ROOT):
        return 0
    try:
        if not request_stop(running["port"], force):
            return BUSY
    except (OSError, ValueError):
        return 0 if wait_gone(running["port"], 1) else 1
    return 0 if wait_gone(running["port"]) else 1


# ---------- started from the shortcut ----------
def log_to_file():
    """stdout and stderr into console.log (pythonw has neither). The previous log is kept as console.old.log."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    try:
        if LOG.stat().st_size > 2_000_000:
            LOG.replace(LOG.with_name("console.old.log"))
    except OSError:
        pass
    import sys
    stream = LOG.open("a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stderr = stream
    print(time.strftime("\n%Y-%m-%d %H:%M:%S ") + f"工作台启动（{release()}，{p.ROOT}）")
    return stream


class Watch:
    """Counts requests in progress and remembers the last time a page was in touch."""

    def __init__(self):
        self.lock = threading.Lock()
        self.active = 0
        self.seen = time.monotonic()

    def begin(self):
        with self.lock:
            self.active += 1
            self.seen = time.monotonic()

    def end(self):
        with self.lock:
            self.active -= 1
            self.seen = time.monotonic()

    def idle_for(self):
        with self.lock:
            return 0 if self.active else time.monotonic() - self.seen


def stop_when_idle(console, stop, idle=IDLE, every=30):
    """A thread that calls stop() once nobody has used the console for `idle` seconds and nothing is running."""
    def loop():
        while True:
            time.sleep(every)
            if not console.jobs.running() and console.watch.idle_for() >= idle:
                print(time.strftime("%Y-%m-%d %H:%M:%S ") + f"{idle // 60} 分钟没有打开的页面，也没有任务，工作台自动停止。")
                stop()
                return
    thread = threading.Thread(target=loop, name="idle-stop", daemon=True)
    thread.start()
    return thread


def show_error(text):
    """A message box on Windows (the shortcut start has no window to print into)."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, "视频工作台", 0x10)
            return
        except Exception:  # noqa: BLE001 - fall back to the log
            pass
    print(text)
