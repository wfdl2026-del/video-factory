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
from pathlib import Path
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
EXIT_WAIT = 20       # seconds --stop waits for the console's process to exit after its port closed
LEFTOVER_WAIT = 10   # seconds --stop gives other programs from this runtime before ending them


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


# ---------- processes ----------
def kernel32():
    """kernel32 with the handle types declared (ctypes would otherwise cut 64-bit handles to int)."""
    import ctypes
    from ctypes import wintypes
    k = ctypes.windll.kernel32
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    k.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    k.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
    k.QueryFullProcessImageNameW.argtypes = (wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD))
    return k


def alive(pid):
    if os.name == "nt":
        k = kernel32()
        handle = k.OpenProcess(0x00100000 | 0x1000, False, int(pid))     # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            return k.WaitForSingleObject(handle, 0) == 0x102     # WAIT_TIMEOUT: still running
        finally:
            k.CloseHandle(handle)
    try:
        os.kill(int(pid), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:     # a zombie has exited and holds no files
        return Path(f"/proc/{int(pid)}/stat").read_text().split(") ", 1)[1][0] != "Z"
    except (OSError, IndexError):
        return True


def terminate(pid):
    if os.name == "nt":
        k = kernel32()
        handle = k.OpenProcess(0x0001, False, int(pid))     # PROCESS_TERMINATE
        if handle:
            k.TerminateProcess(handle, 1)
            k.CloseHandle(handle)
        return
    import signal
    try:
        os.kill(int(pid), signal.SIGKILL)
    except OSError:
        pass


def wait_exit(pids, seconds):
    """Wait until none of pids is running; returns the ones still running after `seconds`."""
    deadline = time.monotonic() + seconds
    left = [pid for pid in pids if alive(pid)]
    while left and time.monotonic() < deadline:
        time.sleep(0.2)
        left = [pid for pid in left if alive(pid)]
    return left


def program_of(pid):
    """The program file of a running process, or "" (Windows only)."""
    if os.name != "nt":
        return ""
    import ctypes
    from ctypes import wintypes
    k = kernel32()
    handle = k.OpenProcess(0x1000, False, int(pid))     # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size = wintypes.DWORD(1024)
        name = ctypes.create_unicode_buffer(1024)
        return name.value if k.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)) else ""
    finally:
        k.CloseHandle(handle)


def processes_from(folder):
    """[(pid, executable)] of processes whose program file is inside folder (not this process)."""
    found = []
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        class Entry(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                        ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260)]

        k = kernel32()
        snapshot = k.CreateToolhelp32Snapshot(0x2, 0)     # TH32CS_SNAPPROCESS
        if snapshot in (None, wintypes.HANDLE(-1).value):
            return found
        pids = []
        try:
            entry = Entry()
            entry.dwSize = ctypes.sizeof(Entry)
            more = k.Process32FirstW(snapshot, ctypes.byref(entry))
            while more:
                pids.append(entry.th32ProcessID)
                more = k.Process32NextW(snapshot, ctypes.byref(entry))
        finally:
            k.CloseHandle(snapshot)
        for pid in pids:
            handle = k.OpenProcess(0x1000, False, pid)     # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                continue
            try:
                size = wintypes.DWORD(1024)
                name = ctypes.create_unicode_buffer(1024)
                if k.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)):
                    found.append((pid, name.value))
            finally:
                k.CloseHandle(handle)
    else:
        for entry in Path("/proc").glob("[0-9]*"):
            try:
                found.append((int(entry.name), os.readlink(entry / "exe")))
            except (OSError, ValueError):
                continue
    folder = os.path.normcase(os.path.abspath(str(folder))) + os.sep
    return [(pid, exe) for pid, exe in found
            if pid != os.getpid() and os.path.normcase(os.path.abspath(exe)).startswith(folder) and alive(pid)]


def note(message):
    """A line in console.log (kept in the data folder, so it survives uninstalling)."""
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open("a", encoding="utf-8") as out:
            out.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
    except OSError:
        pass


def stop_here(force=False, runtime=None):
    """`launch.pyw --stop`, run by the installer before replacing or removing this folder.

    Stops the console when it runs from this folder, then waits until its process has really exited: the port closes
    before the process ends, and until it ends its DLLs (runtime\\DLLs\\libcrypto-3-x64.dll and the rest) cannot be
    deleted. Any other process still running a program from this folder's runtime (a file-picker window, a leftover
    helper) is named in console.log, given a few seconds, then ended.

    0 when nothing from here is running any more, BUSY when the console has a task in progress (nothing is stopped)."""
    runtime = Path(runtime or p.ROOT / "runtime")
    running = find()
    if running and same_folder(running.get("root", ""), p.ROOT):
        try:
            if not request_stop(running["port"], force):
                note(f"卸载/安装前停止工作台：还有任务在进行，没有停止（{p.ROOT}）。")
                return BUSY
        except (OSError, ValueError) as error:
            note(f"卸载/安装前停止工作台：请求停止没成功（{error}），继续检查进程。")
        wait_gone(running["port"])
        if wait_exit([running["pid"]], EXIT_WAIT):
            note(f"工作台进程 {running['pid']} 停止服务后 {EXIT_WAIT} 秒仍没退出，结束它。")
            terminate(running["pid"])
            wait_exit([running["pid"]], 5)
    others = processes_from(runtime)
    if others:
        note("卸载/安装前仍在运行这个安装目录里的程序：" + "；".join(f"{pid} {exe}" for pid, exe in others))
        left = wait_exit([pid for pid, _ in others], LEFTOVER_WAIT)
        for pid in left:
            terminate(pid)
        if wait_exit(left, 5):
            note("这些进程没能结束：" + "、".join(map(str, left)))
            return 1
    return 0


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
                print(time.strftime("%Y-%m-%d %H:%M:%S ") + f"{max(1, round(idle / 60))} 分钟没有打开的页面，也没有任务，工作台自动停止。")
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
