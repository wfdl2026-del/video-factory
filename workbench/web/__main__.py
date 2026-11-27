"""Start the console: python -m workbench.web [--port N] [--no-window] [--background]

Opens the page in an Edge app window on Windows (no tabs or address bar), otherwise in the default browser.

When a console is already running, this opens its window and returns; a console from another installed version with
nothing in progress is stopped first and this one takes over. --background is how the shortcut starts it (pythonw, no
console window): output goes to .workbench/console.log and the server stops by itself once nobody has used it for a
while (see instance.py). Without it the console runs in the window it was started from, and closing that window
stops it.
"""

import argparse
import atexit
import ntpath
import os
from pathlib import Path
import shutil
import site
import subprocess
import time
import traceback
from urllib.parse import urlsplit
import webbrowser

from .. import pipeline as p
from . import instance


def edge():
    found = shutil.which("msedge")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base and (Path(base) / "Microsoft/Edge/Application/msedge.exe").is_file():
            return str(Path(base) / "Microsoft/Edge/Application/msedge.exe")
    return None


TITLE = "视频工作台"
ON_WINDOWS = os.name == "nt"


def window_title(port):
    """The page's title, which Edge shows as the app window's title. app.js sets it with this instance's port, so a
    window of another program (or of a console on another port) is never taken for this one."""
    return f"{TITLE} · {port}"


def is_workbench_window(title, program, port):
    """A window shows this console when it belongs to Edge and its title is the page's, exactly. A normal Edge window
    adds " - 个人 - Microsoft Edge" and the like after the page title; other Chromium apps (Ego…) are not msedge.exe."""
    want = window_title(port)
    return ntpath.basename(str(program or "")).lower() == "msedge.exe" and (title == want or title.startswith(want + " - "))


def window_program(user32, handle):
    """The program file of the process that owns a window."""
    from ctypes import byref, wintypes
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(handle, byref(pid))
    return instance.program_of(pid.value)


def workbench_windows(port):
    """Handles of open Edge windows showing this console (Windows only)."""
    if not ON_WINDOWS:
        return []
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(handle, _):
        if user32.IsWindowVisible(handle):
            title = ctypes.create_unicode_buffer(256)
            kind = ctypes.create_unicode_buffer(64)
            user32.GetWindowTextW(handle, title, 256)
            user32.GetClassNameW(handle, kind, 64)
            if kind.value == "Chrome_WidgetWin_1" and title.value.startswith(TITLE) and \
                    is_workbench_window(title.value, window_program(user32, handle), port):
                found.append(handle)
        return True

    user32.EnumWindows(each, 0)
    return found


def front_within(user32, handle, seconds, step=0.05):
    """Whether handle becomes the foreground window within `seconds`. Windows switches the foreground window
    asynchronously, so reading it straight after SetForegroundWindow can still show the previous window."""
    deadline = time.monotonic() + seconds
    while True:
        if user32.GetForegroundWindow() == handle:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(step)


def bring_forward(user32, handle, wait=2.0):
    """Restore and raise a window; True once it really is in front (checked until `wait` seconds have passed)."""
    if user32.IsIconic(handle):
        user32.ShowWindow(handle, 9)     # SW_RESTORE
    user32.SetForegroundWindow(handle)
    if front_within(user32, handle, min(0.5, wait)):
        return True
    user32.SwitchToThisWindow(handle, True)     # when Windows refuses SetForegroundWindow, this still raises it
    return front_within(user32, handle, wait)


def focus_window(port):
    """Bring this console's open window to the front. False when there is none (closed, or showing another port).
    The log says what Windows finally did, not what it showed the moment after asking."""
    windows = workbench_windows(port)
    if not windows:
        return False
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND     # the default int would cut a 64-bit handle
    if bring_forward(user32, windows[0]):
        print(f"已把打开着的工作台窗口（{window_title(port)}）切到前面。", flush=True)
    else:
        print(f"找到了打开着的工作台窗口（{window_title(port)}），等了 2 秒 Windows 仍没让它切到前面。", flush=True)
    return True


def open_window(url):
    """Show the workbench: this console's window when it is open, else a new Edge app window (the default browser
    elsewhere)."""
    port = urlsplit(url).port
    if focus_window(port):
        return
    browser = edge() if ON_WINDOWS else None
    if browser:
        subprocess.Popen([browser, f"--app={url}", "--window-size=1360,880"])
    else:
        webbrowser.open(url)


def take_over(show):
    """When a console is already running: open it and return True, or stop it (another version, idle) and return False."""
    running = instance.find()
    if not running:
        return False
    if not instance.same_folder(running.get("root", ""), p.ROOT):
        try:
            stopped = instance.request_stop(running["port"]) and instance.wait_gone(running["port"])
        except (OSError, ValueError):
            stopped = False
        if stopped:
            print(f"已停止之前运行的 {running.get('version', '')}，改用这一版。", flush=True)
            return False
        print(f"{running.get('version', '另一版')} 的工作台还有任务在进行，先打开它；任务完成后再启动就会换成这一版。", flush=True)
    url = f"http://127.0.0.1:{running['port']}/"
    print(f"视频工作台已经在运行：{url}", flush=True)
    if show:
        open_window(url)
    return True


def serve(args):
    from .server import default_console, make_server

    if (p.STATE / "deps").is_dir():
        site.addsitedir(str(p.STATE / "deps"))  # pywin32 for the Windows key store when started from the ZIP
    show = not args.no_window
    if take_over(show):
        return 0
    console = default_console()
    system = console.settings.raw()["system"]
    port = args.port if args.port is not None else system["port"]
    show = show and system["open_window"]
    try:
        server = make_server(console, port, fallback=False)
    except OSError:
        if instance.probe(port):     # started twice at once: the other one has the port
            url = f"http://127.0.0.1:{port}/"
            print(f"视频工作台已经在运行：{url}", flush=True)
            if show:
                open_window(url)
            return 0
        server = make_server(console, 0)
    instance.record(console.port)
    atexit.register(instance.forget)
    url = f"http://127.0.0.1:{console.port}/"
    if args.background:
        instance.stop_when_idle(console, console.stop)
        print(f"视频工作台已启动：{url}（关掉窗口 {instance.IDLE // 60} 分钟后没有任务会自动停止）", flush=True)
    else:
        print(f"视频工作台已启动：{url}（关闭这个窗口即停止）", flush=True)
    if show:
        open_window(url)     # an open window of this port (showing 「已经停止」) reloads itself on focus
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        instance.forget()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="视频工作台网页控制台")
    parser.add_argument("--port", type=int)
    parser.add_argument("--no-window", action="store_true", help="只启动服务，不打开窗口")
    parser.add_argument("--background", action="store_true", help="没有命令窗口：输出写进日志，没人用时自动停止")
    args = parser.parse_args(argv)
    if not args.background:
        return serve(args)
    instance.log_to_file()
    try:
        return serve(args)
    except Exception:  # noqa: BLE001 - nobody sees a traceback without a console window
        traceback.print_exc()
        instance.show_error(f"视频工作台没能启动。详细原因写在：\n{instance.LOG}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
