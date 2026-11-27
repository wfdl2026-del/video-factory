import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
from statistics import median
import subprocess
from tempfile import TemporaryDirectory
import time

from . import pipeline as p


class StaleWindow(ValueError):
    """The 剪映 window being driven was destroyed or replaced (it does this while starting up)."""


def root_at(gui, point):
    """The top-level window under a screen point, or 0 while the window there is being created or destroyed.

    WindowFromPoint and GetAncestor are two calls: on a cold start 剪映 replaces its loading surfaces between
    them, and GetAncestor then fails with error 1400 (invalid window handle)."""
    try:
        hit = gui.WindowFromPoint(point)
        return gui.GetAncestor(hit, 2) if hit else 0
    except gui.error:
        return 0


def describe(gui, handle):
    """Class, title and handle of a window for the job log, without failing on a vanished one."""
    if not handle:
        return "没有窗口（正在切换）"
    try:
        return f"{gui.GetClassName(handle)}「{gui.GetWindowText(handle)}」#{handle}"
    except gui.error:
        return f"已失效的窗口 #{handle}"


def settle(observe, wait, seconds=30, steady=3):
    """Wait until observe() gives the same non-empty answer `steady` times in a row (one call per wait()).

    Used after launching 剪映: its first visible window is a placeholder that is replaced as it loads."""
    deadline = time.monotonic() + seconds
    last, count = None, 0
    while time.monotonic() < deadline:
        current = observe()
        count = count + 1 if current and current == last else (1 if current else 0)
        last = current
        if count >= steady:
            return current
        if wait():
            raise InterruptedError
    return last if count else None


class KeyboardInput(ctypes.Structure):
    _fields_ = [("vk", wintypes.WORD), ("scan", wintypes.WORD), ("flags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class MouseInput(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG), ("data", wintypes.DWORD),
                ("flags", wintypes.DWORD), ("time", wintypes.DWORD), ("extra", ctypes.c_size_t)]


class InputData(ctypes.Union):
    _fields_ = [("keyboard", KeyboardInput), ("mouse", MouseInput)]


class Input(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("data", InputData)]


def normalized(value):
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def draft_number(text):
    return normalized(text).translate(str.maketrans("oils", "0115"))


def is_shortcut_conflict(text):
    content = "".join(text.split()).replace("冫中", "冲").replace("氵中", "冲")
    # OCR sometimes splits 冲 and reads the l in Ctrl or Alt as I.
    recording_shortcut = "录屏" in content or re.search(r"ctr[li]a[li]tp", normalized(text))
    return "热键冲突" in content and "不再提示" in content and bool(recording_shortcut)


def promotion_kind(text):
    compact = "".join(text.split())
    ascii_text = normalized(text).replace("aiuitra", "aiultra")
    if "领取新人福利" in compact and ("首月福" in compact or "会员专享" in compact):
        return "新人会员福利"
    if "aiultra" in ascii_text and "成本直降" in compact and "升级" in compact:
        return "AI Ultra 升级推广"
    if ("订阅服务" in compact and ("套餐" in compact or "续费" in compact)
            and ("aiultra" in ascii_text or "团队版" in compact)):
        return "订阅服务推广"
    if (re.search(r"开启推送[\u4e00-\u9fff]?知", compact) and "品更新" in compact
            and ("活动信" in compact or "动信" in compact)):
        return "推送通知邀请"
    if (re.search(r"[通涌]知提示", compact) and "应用" in compact
            and ("前往设置" in compact or "中设" in compact)):
        return "应用内通知提示"
    return None


PROMOTION_LAYOUTS = {
    "新人会员福利": ((464, 387), (0.672, 0.906), ((0.603, 0.9), (0.80, 0.903))),
    "AI Ultra 升级推广": ((810, 500), (0.977, 0.035), None),
    "订阅服务推广": ((511, 700), (0.965, 0.025), None),
    "推送通知邀请": ((192, 210), (0.72, 0.87), ((0.67, 0.84), (0.18, 0.84))),
    "应用内通知提示": ((334, 195), (0.934, 0.12), None),
}


def matches_popup_size(actual, reference, dpi_scale):
    return all(abs(value / dpi_scale / expected - 1) <= 0.17 for value, expected in zip(actual, reference))


def promotion_point(kind, image, dpi_scale):
    size, point, buttons = PROMOTION_LAYOUTS[kind]
    if not matches_popup_size(image.size, size, dpi_scale):
        return None
    if buttons:
        # The original dialogs pair a gray dismissal button with a colored opt-in button.
        colors = []
        radius = max(2, round(3 * dpi_scale))
        for x, y in buttons:
            left, top = round(x * image.width), round(y * image.height)
            patch = image.crop((left - radius, top - radius, left + radius, top + radius)).convert("RGB")
            colors.append(tuple(median(channel) for channel in zip(*patch.get_flattened_data())))
        gray, accent = colors
        if (not 35 <= max(gray) <= 135 or max(gray) - min(gray) > 17
                or max(accent) < 145 or max(accent) - min(accent) < 28):
            return None
    return round(point[0] * image.width), round(point[1] * image.height)


def inject(user32, keys, text=""):
    keys = [Input(1, InputData(keyboard=KeyboardInput(vk, 0, flags, 0, 0)))
            for vk, flags in keys]
    utf16 = text.encode("utf-16-le")
    for index in range(0, len(utf16), 2):
        code = int.from_bytes(utf16[index:index + 2], "little")
        keys.extend(Input(1, InputData(keyboard=KeyboardInput(0, code, flags, 0, 0))) for flags in (4, 6))
    buffer = (Input * len(keys))(*keys)
    if user32.SendInput(len(keys), buffer, ctypes.sizeof(Input)) != len(keys):
        raise ValueError("Windows 未能将输入发送到剪映。")


def enter_text(user32, text):
    inject(user32, ((0x11, 0), (0x41, 0), (0x41, 2), (0x11, 2)), text)


def export(draft, path, stop, progress, *, on_render_started, on_submit=None):
    return control_editor(draft, stop, progress, export_path=path,
                          on_render_started=on_render_started, on_submit=on_submit)


def open_draft(draft, executable, stop, progress):
    return control_editor(draft, stop, progress, launcher=executable)


def return_to_workbench(window, editor_pid, *, editor_title=None):
    import win32api
    import win32gui
    import win32process

    try:
        foreground = win32gui.GetForegroundWindow()
        if foreground == window:
            return True
        if not foreground or win32process.GetWindowThreadProcessId(foreground)[1] != editor_pid:
            return False
        if editor_title is not None and win32gui.GetWindowText(foreground) != editor_title:
            return False
        win32gui.SetForegroundWindow(window)
    except win32api.error:
        return False
    return win32gui.GetForegroundWindow() == window


def control_editor(draft, stop, progress, *, export_path=None, launcher=None, on_render_started=None, on_submit=None):
    try:
        from PIL import Image, ImageGrab, ImageOps
        import win32api
        import win32con
        import win32gui
        import win32process
    except ImportError as error:
        raise ValueError("剪映自动操作组件未安装。请用「启动工作台.cmd」重新启动工作台。") from error

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    set_dpi = user32.SetThreadDpiAwarenessContext
    set_dpi.argtypes = [wintypes.HANDLE]
    set_dpi.restype = wintypes.HANDLE
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT
    user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    user32.GetDpiForWindow.restype = wintypes.UINT
    user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindowAsync.restype = wintypes.BOOL
    previous_dpi = set_dpi(ctypes.c_void_p(-4))
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    promotions = []
    probed = {}
    close_requests = set()

    def ready():
        if stop.is_set():
            raise InterruptedError

    def windows(predicate):
        found = []
        def collect(handle, _):
            if win32gui.IsWindowVisible(handle) and predicate(handle):
                found.append(handle)
        win32gui.EnumWindows(collect, None)
        return found

    def process_id(handle):
        return win32process.GetWindowThreadProcessId(handle)[1]

    def editor_process(handle):
        try:
            process = win32api.OpenProcess(0x0410, False, process_id(handle))
            try:
                file = win32process.GetModuleFileNameEx(process, 0)
            finally:
                process.Close()
            if Path(file).name.casefold() == "jianyingpro.exe":
                return file
        except win32api.error:
            pass
        return None

    def is_jianying_window(handle):
        return (win32gui.GetWindowText(handle) == "剪映专业版"
                and win32gui.GetClassName(handle).endswith("QWindowIcon"))

    def window_kind(handle):
        try:
            kind = p.run(shell, "-NoProfile", "-NonInteractive", "-File",
                         Path(__file__).with_name("jianying_window.ps1"), "-WindowHandle", handle, timeout=8)
        except ValueError:
            kind = ""
        if kind in ("HomeWindow", "MainWindow"):
            return kind
        # Qt sometimes reports an empty automation ID for a visible window.
        editor_header = "".join(recognize(handle, region(handle, 0.48, 0.025, 0.81, 0.078)).split())
        if "播放器" in editor_header and "时间线" in editor_header:
            return "MainWindow"
        overview = "".join(recognize(handle, region(handle, 0.17, 0.06, 0.77, 0.77)).split())
        if "本地草稿" in overview and "开始创作" in overview:
            return "HomeWindow"
        return kind

    def require_focus(handle):
        ready()
        if win32gui.GetForegroundWindow() == handle:
            return
        progress("正在恢复剪映窗口，继续当前步骤…")
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            ready()
            if not win32gui.IsWindow(handle) or process_id(handle) != pid:
                break
            owner = win32gui.GetAncestor(handle, win32con.GA_ROOTOWNER)
            if owner and win32gui.IsIconic(owner):
                user32.ShowWindowAsync(owner, win32con.SW_RESTORE)
            if win32gui.IsIconic(handle):
                user32.ShowWindowAsync(handle, win32con.SW_RESTORE)
            if win32gui.IsWindowVisible(handle) and win32gui.IsWindowEnabled(handle):
                request_foreground(handle)
                if win32gui.GetForegroundWindow() == handle:
                    progress("已恢复剪映窗口，继续当前步骤。")
                    return
            dismiss_promotion(pid)
            if stop.wait(0.15):
                raise InterruptedError
        if not win32gui.IsWindow(handle):
            raise StaleWindow("剪映窗口在操作过程中被替换了。")
        raise ValueError("未能恢复剪映当前操作窗口。请查看剪映是否有需要处理的提示。")

    def region(handle, left, top, right, bottom):
        x, y, end_x, end_y = win32gui.GetWindowRect(handle)
        width, height = end_x - x, end_y - y
        return (round(x + left * width), round(y + top * height),
                round(x + right * width), round(y + bottom * height))

    def read_ocr(box, *, include_lines=False):
        image = ImageGrab.grab(bbox=box, all_screens=True)
        scale = min(5, 2300 / max(image.size))
        image = image.resize(tuple(round(dimension * scale) for dimension in image.size))
        image = ImageOps.invert(ImageOps.autocontrast(ImageOps.grayscale(image)))
        with TemporaryDirectory(prefix="video-workbench-ocr-") as temp:
            file = Path(temp) / "window.png"
            image.save(file)
            flags = ("-IncludeLines",) if include_lines else ()
            try:
                result = p.run(shell, "-NoProfile", "-NonInteractive", "-File",
                               Path(__file__).with_name("ocr.ps1"), "-ImagePath", file, *flags, timeout=12)
            except ValueError as error:
                raise ValueError("无法运行 Windows 简体中文 OCR。请检查 Windows 语言组件。") from error
        result = json.loads(result)
        if not include_lines:
            return result["text"]
        for line in result["lines"]:
            for key, origin in (("left", box[0]), ("right", box[0]), ("top", box[1]), ("bottom", box[1])):
                line[key] = round(origin + line[key] / scale)
        return result["lines"]

    def recognize(handle, box):
        require_focus(handle)
        return read_ocr(box)

    def request_foreground(handle):
        try:
            win32gui.SetForegroundWindow(handle)
        except win32api.error:
            # An active window can own the input queue while this worker requests focus.
            foreground = win32gui.GetForegroundWindow()
            if not foreground or not win32gui.IsWindow(handle):
                return
            active_thread, _ = win32process.GetWindowThreadProcessId(foreground)
            worker_thread = win32api.GetCurrentThreadId()
            if not active_thread or worker_thread == active_thread:
                return
            attached = False
            try:
                # Create the worker's message queue before attempting AttachThreadInput.
                user32.PeekMessageW(ctypes.byref(wintypes.MSG()), None, 0, 0, 0)
                win32process.AttachThreadInput(worker_thread, active_thread, True)
                attached = True
                win32gui.SetForegroundWindow(handle)
            except win32api.error:
                pass
            finally:
                if attached:
                    win32process.AttachThreadInput(worker_thread, active_thread, False)

    def popup_candidate(handle, pid):
        if not win32gui.IsWindowVisible(handle) or process_id(handle) != pid:
            return False
        if (win32gui.GetWindowText(handle) not in ("", "JianyingPro", "订阅服务")
                or not win32gui.GetClassName(handle).startswith("Qt")):
            return False
        left, top, right, bottom = win32gui.GetWindowRect(handle)
        scale = user32.GetDpiForWindow(handle) / 96
        return bool(scale and any(matches_popup_size((right - left, bottom - top), size, scale)
                                  for size, _, _ in PROMOTION_LAYOUTS.values()))

    def point_in_window(handle, point):
        try:
            hit = win32gui.WindowFromPoint(point)
            return hit == handle or bool(win32gui.IsChild(handle, hit))
        except win32gui.error:
            return False

    def dismiss_promotion(pid):
        # The subscription panel has an exact native title and a verified owner. Its close
        # message also works while the Workbench has focus and the panel blocks its owner.
        if len(promotions) < 5:
            for notice in windows(lambda h: win32gui.GetWindowText(h) == "订阅服务" and popup_candidate(h, pid)):
                if notice in close_requests:
                    continue
                owner = win32gui.GetWindow(notice, win32con.GW_OWNER)
                if (not owner or process_id(owner) != pid
                        or not (is_jianying_window(owner) or win32gui.GetWindowText(owner).startswith("导出-"))):
                    continue
                ready()
                close_requests.add(notice)
                win32gui.PostMessage(notice, win32con.WM_CLOSE, 0, 0)
                deadline = time.monotonic() + 1.5
                while win32gui.IsWindowVisible(notice) and time.monotonic() < deadline:
                    if stop.wait(0.1):
                        raise InterruptedError
                if not win32gui.IsWindowVisible(notice):
                    promotions.append("订阅服务推广")
                    progress("已关闭剪映的「订阅服务推广」，继续当前操作。")
                    return True

        foreground = win32gui.GetForegroundWindow()
        if not foreground or process_id(foreground) != pid:
            return False

        candidates = windows(lambda h: popup_candidate(h, pid))

        def collect_child(handle, _):
            if popup_candidate(handle, pid):
                candidates.append(handle)

        win32gui.EnumChildWindows(foreground, collect_child, None)
        for notice in candidates:
            box = win32gui.GetWindowRect(notice)
            center = ((box[0] + box[2]) // 2, (box[1] + box[3]) // 2)
            key = (notice, box)
            if not point_in_window(notice, center) or time.monotonic() - probed.get(key, 0) < 1.2:
                continue
            probed[key] = time.monotonic()
            kind = promotion_kind(f"{win32gui.GetWindowText(notice)} {read_ocr(box)}")
            scale = user32.GetDpiForWindow(notice) / 96
            if not kind and scale and matches_popup_size((box[2] - box[0], box[3] - box[1]), (192, 210), scale):
                kind = promotion_kind(read_ocr(region(notice, 0.07, 0.45, 0.93, 0.93)))
            if not kind:
                continue

            offset = promotion_point(kind, ImageGrab.grab(bbox=box, all_screens=True), scale)
            if not offset:
                continue
            point = (box[0] + offset[0], box[1] + offset[1])

            if len(promotions) >= 5:
                raise ValueError("剪映连续显示多个推广提示，未能自动继续。")
            ready()
            if (not win32gui.IsWindow(notice) or win32gui.GetWindowRect(notice) != box
                    or win32gui.GetForegroundWindow() != foreground or not point_in_window(notice, point)):
                continue
            win32api.SetCursorPos(point)
            if stop.wait(0.12):
                raise InterruptedError
            if win32gui.GetForegroundWindow() != foreground or not point_in_window(notice, point):
                continue
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
            win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

            deadline = time.monotonic() + 2
            while (win32gui.IsWindowVisible(notice) and win32gui.GetWindowRect(notice) == box
                   and point_in_window(notice, point) and win32gui.GetForegroundWindow() == foreground):
                if time.monotonic() >= deadline:
                    raise ValueError(f"剪映的「{kind}」仍未关闭，请查看当前提示。")
                if stop.wait(0.1):
                    raise InterruptedError
            promotions.append(kind)
            progress(f"已关闭剪映的「{kind}」，继续当前操作。")
            return True
        return False

    def dismiss_shortcut_conflict(editor, pid):
        def is_candidate(handle):
            if handle == editor or process_id(handle) != pid:
                return False
            if win32gui.GetWindowText(handle) != "JianyingPro":
                return False
            left, top, right, bottom = win32gui.GetWindowRect(handle)
            dpi = user32.GetDpiForWindow(handle)
            return (dpi and 220 <= (right - left) * 96 / dpi <= 420
                    and 90 <= (bottom - top) * 96 / dpi <= 245)

        for notice in windows(is_candidate):
            # Read only a visible notification from this copy of Jianying.
            probe = region(notice, 0.35, 0.52, 0.35, 0.52)
            if root_at(win32gui, probe[:2]) != notice:
                continue
            if not is_shortcut_conflict(read_ocr(win32gui.GetWindowRect(notice))):
                continue
            ready()
            if not win32gui.IsWindowVisible(notice) or not is_candidate(notice):
                continue
            win32gui.PostMessage(notice, win32con.WM_CLOSE, 0, 0)
            deadline = time.monotonic() + 2
            while win32gui.IsWindowVisible(notice):
                ready()
                if time.monotonic() >= deadline:
                    raise ValueError("剪映热键冲突提示仍未关闭。")
                stop.wait(0.1)
            progress("已关闭剪映热键冲突提示，继续导出…")
            return True
        return False

    def activate_editor(editor, pid):
        if win32gui.IsIconic(editor):
            progress("正在恢复最小化的剪映窗口…")
            user32.ShowWindowAsync(editor, win32con.SW_RESTORE)
        deadline = time.monotonic() + 6
        notice_checked = False
        while time.monotonic() < deadline:
            ready()
            if not win32gui.IsIconic(editor):
                if dismiss_promotion(pid):
                    deadline = time.monotonic() + 6
                    continue
                current = win32gui.GetForegroundWindow()
                owned_exports = windows(lambda h: is_export_window(h, editor, pid))
                if current in owned_exports:
                    state = "".join(read_ocr(region(current, 0.43, 0.07, 0.98, 0.27)).split())
                    if "导出成功" not in state and "导出完成" not in state:
                        raise ValueError("剪映当前还有未确认结束的导出窗口。请等它完成或关闭后重试。")
                    progress("正在关闭剪映上一次的导出完成窗口…")
                    win32gui.PostMessage(current, win32con.WM_CLOSE, 0, 0)
                    closed_by = time.monotonic() + 2
                    while win32gui.IsWindowVisible(current) and time.monotonic() < closed_by:
                        if stop.wait(0.1):
                            raise InterruptedError
                    if win32gui.IsWindowVisible(current):
                        label = "".join(recognize(current, region(current, 0.85, 0.92, 0.99, 0.99)).split())
                        if "关闭" not in label:
                            raise ValueError("未能确认剪映导出完成窗口的关闭按钮。")
                        click_at(current, 0.918, 0.953)
                    deadline = time.monotonic() + 6
                    continue
                if current and process_id(current) == pid:
                    if not notice_checked:
                        notice_checked = True
                        if dismiss_shortcut_conflict(editor, pid):
                            deadline = time.monotonic() + 6
                            request_foreground(editor)
                            continue
                    if current == editor:
                        return
                owned = [handle for handle in windows(lambda h: popup_candidate(h, pid))
                         if win32gui.GetWindow(handle, win32con.GW_OWNER) == editor]
                blockers = owned or owned_exports
                request_foreground(blockers[0] if blockers else editor)
            stop.wait(0.15)
        raise ValueError("未能恢复并激活剪映编辑器。请检查剪映是否有需要处理的弹窗。")

    def hit_test(handle, x, y, seconds=3):
        """Wait until the point lands on handle. A point on a window that is being swapped (cold start) or on a
        剪映 promotion is retried; anything else covering it for the whole time is reported by name."""
        deadline = time.monotonic() + seconds
        hit = 0
        while True:
            if not win32gui.IsWindow(handle):
                raise StaleWindow("剪映窗口在启动过程中被替换了。")
            hit = root_at(win32gui, (x, y))
            if hit == handle:
                return
            if dismiss_promotion(process_id(handle)):
                require_focus(handle)
                continue
            if time.monotonic() >= deadline:
                break
            if stop.wait(0.2):
                raise InterruptedError
            require_focus(handle)
        progress(f"点击位置 ({x}, {y}) 上是 {describe(win32gui, hit)}，不是剪映窗口 {describe(win32gui, handle)}。")
        raise ValueError("剪映控件被其他窗口遮挡，请在桌面上重试。")

    def click(handle, x, y, *, hover_delay=0, before_click=None):
        require_focus(handle)
        hit_test(handle, x, y)
        win32api.SetCursorPos((x, y))
        if hover_delay and stop.wait(hover_delay):
            raise InterruptedError
        require_focus(handle)
        if before_click is not None:
            before_click()
            require_focus(handle)
        hit_test(handle, x, y, seconds=1)
        win32api.SetCursorPos((x, y))
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)

    def click_at(handle, x, y, *, before_click=None):
        point = region(handle, x, y, x, y)
        click(handle, point[0], point[1], before_click=before_click)

    def click_control(window, control):
        left, top, right, bottom = win32gui.GetWindowRect(control)
        click(window, (left + right) // 2, (top + bottom) // 2)

    def toolbar_export(handle):
        require_focus(handle)
        scale = user32.GetDpiForWindow(handle) / 96
        _, top, right, _ = win32gui.GetWindowRect(handle)
        left = right - round(165 * scale)
        image = ImageGrab.grab(bbox=(left, top, right - round(96 * scale), top + round(33 * scale)), all_screens=True)
        mask = Image.new("L", image.size)
        mask.putdata([255 if g > 120 and b > 130 and min(g, b) - r > 65 else 0 for r, g, b in image.get_flattened_data()])
        bounds = mask.getbbox()
        if bounds:
            x, y, end_x, end_y = bounds
            width, height = (end_x - x) / scale, (end_y - y) / scale
            if 34 <= width <= 60 and 12 <= height <= 27:
                click(handle, left + (x + end_x) // 2, top + (y + end_y) // 2, hover_delay=0.2)
                return
        raise ValueError("没有识别到剪映右上角的导出按钮。请将剪映编辑器最大化后重试。")

    def await_window(expected, message, seconds=6, *, recover=None):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            ready()
            current = win32gui.GetForegroundWindow()
            if dismiss_promotion(pid):
                deadline = time.monotonic() + seconds
                continue
            if current and expected(current):
                return current
            if recover is not None:
                candidates = windows(recover)
                if len(candidates) == 1 and candidates[0] != current:
                    require_focus(candidates[0])
                    if expected(candidates[0]):
                        return candidates[0]
            stop.wait(0.15)
        raise ValueError(message)

    def is_export_window(handle, editor, pid):
        return (win32gui.GetWindowText(handle).startswith("导出-") and process_id(handle) == pid
                and win32gui.GetWindow(handle, win32con.GW_OWNER) == editor)

    def export_dialog(editor, pid):
        is_export = lambda handle: is_export_window(handle, editor, pid)
        def is_target_export(handle):
            return is_export(handle) and win32gui.GetWindowText(handle) == f"导出-{draft['name']}"

        deadline = time.monotonic() + 75
        use_shortcut = False
        while True:
            try:
                if not windows(is_export):
                    if use_shortcut:
                        require_focus(editor)
                        inject(user32, ((0x11, 0), (0x45, 0), (0x45, 2), (0x11, 2)))  # Ctrl+E
                    else:
                        toolbar_export(editor)
                return await_window(is_export, "剪映未打开导出设置。", recover=is_target_export)
            except ValueError:
                # A just-opened draft can show the toolbar before its buttons accept input.
                if time.monotonic() >= deadline or not win32gui.IsWindow(editor):
                    raise
                progress("剪映草稿已打开，正在等待导出设置响应…")
                use_shortcut = not use_shortcut
                if stop.wait(2):
                    raise InterruptedError

    def matching_title(handle, run_id=None):
        draft_root = Path(draft["draft"]).parent
        local_markers = [
            draft_number(match.group(1))
            for folder in draft_root.iterdir()
            if folder.is_dir() and (match := re.search(r"｜工作台 (\d{8}-\d{6}-[a-f0-9]{5})$", folder.name))
        ]
        markers = (draft_number(run_id),) if run_id else local_markers
        # Large Windows text scaling can clip the last characters of the title. Accept
        # the timestamp and three suffix characters only if they identify one local draft.
        prefixes = {marker[:-2] for marker in markers
                    if sum(number.startswith(marker[:-2]) for number in local_markers) == 1}
        for bounds in ((0.34, 0.003, 0.60, 0.027), (0.78, 0.075, 0.995, 0.19)):
            ready()
            if not win32gui.IsWindow(handle) or win32gui.GetForegroundWindow() != handle:
                return False
            try:
                number = draft_number(read_ocr(region(handle, *bounds)))
                if any(marker in number for marker in markers) or any(prefix in number for prefix in prefixes):
                    return True
            except win32gui.error:
                # The editor can replace its main window while the draft is loading.
                return False
        return False

    def open_from_home(home, run_id):
        dpi_scale = user32.GetDpiForWindow(home) / 96
        _, _, right, bottom = win32gui.GetWindowRect(home)
        for _ in range(4):
            require_focus(home)
            if dismiss_promotion(process_id(home)):
                require_focus(home)
            lines = read_ocr(region(home, 0.18, 0.29, 0.58, 0.92), include_lines=True)
            title = next((line for line in lines if "".join(line["text"].split()) == "本地草稿"), None)
            if title:
                break
            if stop.wait(0.3):
                raise InterruptedError
        else:
            raise ValueError("剪映首页未显示「本地草稿」。请关闭遮挡的窗口后重试。")
        y = (title["top"] + title["bottom"]) // 2
        search_right = right - round(242 * dpi_scale)
        search_center = right - round(365 * dpi_scale)
        for _ in range(2):
            click(home, search_right, y)
            if stop.wait(0.3):
                raise InterruptedError
            require_focus(home)
            colors = ImageGrab.grab(
                bbox=(search_center - 8, y - round(17 * dpi_scale), search_center + 8, y + 4),
                all_screens=True,
            ).convert("L")
            if median(colors.crop((0, colors.height - 8, colors.width, colors.height)).get_flattened_data()) + 12 < median(
                    colors.crop((0, 0, colors.width, 5)).get_flattened_data()):
                break
        else:
            raise ValueError("剪映首页的草稿搜索框未展开，请查看首页后重试。")
        click(home, search_center, y)
        enter_text(user32, run_id)
        if stop.wait(0.5):
            raise InterruptedError

        # The card title can be ellipsized even after searching for the full run ID.
        suffix = run_id[-4:]
        cards = (title["left"] - round(9 * dpi_scale), y + round(34 * dpi_scale),
                 right - round(22 * dpi_scale), min(bottom, y + round(205 * dpi_scale)))
        first_card = (cards[0], cards[1], min(cards[2], cards[0] + round(110 * dpi_scale)),
                      min(cards[3], y + round(154 * dpi_scale)))
        found_card = False
        for _ in range(4):
            if win32gui.GetForegroundWindow() != home:
                if found_card:
                    return
                require_focus(home)
            found = [line for line in read_ocr(cards, include_lines=True)
                     if draft_number(line["text"]).endswith(suffix)]
            if not found:
                # Long titles are ellipsized, leaving a few small digits on the first
                # result. Reading that card alone allows OCR to use a larger scale.
                found = [line for line in read_ocr(first_card, include_lines=True)
                         if draft_number(line["text"]).endswith(suffix)]
            if len(found) == 1:
                found_card = True
                card = found[0]
                card_y = (card["top"] + card["bottom"]) // 2
                x = (card["left"] + card["right"]) // 2
                if card_y - y > 110 * dpi_scale:
                    card_y -= round(52 * dpi_scale)
                click(home, x, card_y, hover_delay=0.15)
                deadline = time.monotonic() + 3
                while win32gui.GetForegroundWindow() == home and time.monotonic() < deadline:
                    if stop.wait(0.15):
                        raise InterruptedError
                if win32gui.GetForegroundWindow() != home:
                    return
            if stop.wait(0.3):
                raise InterruptedError
        if found_card:
            raise ValueError("剪映未打开搜索到的草稿。请查看剪映中的提示。")
        raise ValueError(f"剪映首页未找到编号为 {run_id} 的草稿。请确认工作台使用的是剪映当前的草稿目录。")

    def jianying_windows(seconds):
        """The 剪映 windows once the set has stopped changing (same handles, visible, not minimised)."""
        def observe():
            found = []
            for handle in windows(is_jianying_window):
                try:
                    if not win32gui.IsIconic(handle) and editor_process(handle):
                        found.append((handle, win32gui.GetWindowRect(handle)))
                except win32gui.error:
                    continue
            return tuple(found)
        settled = settle(observe, lambda: stop.wait(0.5), seconds=seconds)
        return [(handle, editor_process(handle)) for handle, _ in settled or ()
                if win32gui.IsWindow(handle) and editor_process(handle)]

    def find_control(window, test, error="找不到 Windows 文件夹选择器的控件。"):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            require_focus(window)
            found = []
            def collect(handle, _):
                if win32gui.IsWindowVisible(handle) and test(handle):
                    found.append(handle)
            win32gui.EnumChildWindows(window, collect, None)
            if found:
                return found[0]
            stop.wait(0.15)
        raise ValueError(error)

    def address_field(window):
        left, top, right, bottom = win32gui.GetWindowRect(window)
        require_focus(window)
        inject(user32, ((0x12, 0), (0x44, 0), (0x44, 2), (0x12, 2)))

        def is_address(handle):
            if win32gui.GetClassName(handle) != "Edit":
                return False
            x, y, end_x, _ = win32gui.GetWindowRect(handle)
            return y < top + (bottom - top) * 0.22 and end_x - x > (right - left) * 0.4

        return find_control(window, is_address)

    try:
        if launcher:
            run_id = Path(draft["output"]).name
            if (not re.fullmatch(r"\d{8}-\d{6}-[a-f0-9]{5}", run_id)
                    or not draft["name"].endswith(f"｜工作台 {run_id}")
                    or not (Path(draft["draft"]) / "draft_info.json").is_file()):
                raise ValueError("找不到这份工作台草稿，请重新生成。")
        progress("正在定位剪映窗口…")
        launched = False
        editors = [(handle, editor_process(handle)) for handle in windows(is_jianying_window)]
        editors = [(handle, file) for handle, file in editors if file]
        if launcher and not editors:
            if not p.editor_running() and not draft["registered"]:
                p.register_existing(draft)
            subprocess.Popen([str(launcher)], cwd=launcher.parent)
            launched = True
            progress("正在启动剪映，等它的首页加载稳定…")
            editors = jianying_windows(seconds=40)
            if not editors:
                raise ValueError("剪映没有打开首页。请检查启动提示后重试。")
        if len(editors) != 1:
            raise ValueError("请确认剪映专业版只有一个首页或编辑窗口后重试。")
        editor, executable = editors[0]
        version = win32api.GetFileVersionInfo(executable, "\\")["FileVersionMS"]
        if (version >> 16, version & 0xffff) != (11, 8):
            if launcher:
                raise ValueError("自动打开草稿适配剪映专业版 11.8。可从剪映首页手动打开工作台草稿。")
            raise ValueError("自动导出适配剪映专业版 11.8。当前可在剪映导出后用「上传已有成片」。")
        pid = process_id(editor)
        ready()
        activate_editor(editor, pid)

        if launcher:
            kind = window_kind(editor)
            if kind != "HomeWindow" and matching_title(editor, run_id):
                return tuple(promotions)
            if kind not in ("HomeWindow", "MainWindow") and matching_title(editor):
                kind = "MainWindow"
            home = editor
            if kind == "MainWindow":
                progress("正在保存上一份草稿并返回剪映首页…")
                require_focus(editor)
                win32gui.PostMessage(editor, win32con.WM_CLOSE, 0, 0)
                def is_next_window(handle):
                    return handle != editor and process_id(handle) == pid and is_jianying_window(handle)

                home = await_window(lambda h: is_next_window(h) and window_kind(h) == "HomeWindow",
                                    "剪映未返回首页。请查看剪映中的保存或导出提示。", seconds=18,
                                    recover=is_next_window)
                kind = "HomeWindow"
            if kind != "HomeWindow":
                raise ValueError("没有识别到剪映首页。请关闭挡住首页的提示后重试。")
            progress(f"正在打开工作台草稿 {run_id}…")
            try:
                open_from_home(home, run_id)
            except (StaleWindow, win32gui.error) as error:
                if isinstance(error, win32gui.error) and getattr(error, "winerror", 0) != 1400:
                    raise
                # A cold start can swap the home window while the search box is being clicked. The second try
                # finds the window 剪映 settled on; this was the "无效的窗口句柄" on the first open.
                if not launched:
                    raise
                progress("剪映首页刚加载完又换了窗口，重新定位后再打开…")
                found = jianying_windows(seconds=20)
                if len(found) != 1 or process_id(found[0][0]) != pid:
                    raise ValueError("剪映启动后首页窗口变了，没能重新定位。请再点一次「在剪映打开」。") from None
                home = found[0][0]
                activate_editor(home, pid)
                open_from_home(home, run_id)
            progress("正在核对剪映编辑器中的草稿编号…")
            def is_next_editor(handle):
                return handle != home and process_id(handle) == pid and is_jianying_window(handle)

            await_window(lambda h: is_next_editor(h) and matching_title(h, run_id),
                         f"未能核实剪映已打开草稿 {run_id}。请核对当前项目后再交付。",
                         seconds=24, recover=is_next_editor)
            return tuple(promotions)

        dialog = export_dialog(editor, pid)
        if win32gui.GetWindowText(dialog) != f"导出-{draft['name']}":
            raise ValueError(f"当前剪映窗口未打开目标草稿「{draft['name']}」。")
        for _ in range(4):
            settings = recognize(dialog, region(dialog, 0.68, 0.43, 0.99, 0.51))
            if "mp4" in normalized(settings):
                break
            if stop.wait(0.35):
                raise InterruptedError
        else:
            raise ValueError("无法确认剪映的 MP4 格式。请检查导出设置已选 MP4，再关掉设置窗口重试。")

        progress("正在填写剪映导出路径并启动导出…")
        click_at(dialog, 0.825, 0.14)
        require_focus(dialog)
        enter_text(user32, export_path.stem)
        click_at(dialog, 0.953, 0.19)
        def is_picker(handle):
            return (process_id(handle) == pid and win32gui.GetClassName(handle) == "#32770"
                    and win32gui.GetWindow(handle, win32con.GW_OWNER) == dialog)

        picker = await_window(is_picker, "剪映未打开选择导出目录的窗口。", recover=is_picker)
        is_accept = lambda h: win32gui.GetClassName(h) == "Button" and win32gui.GetDlgCtrlID(h) == 1
        find_control(picker, is_accept)
        click_control(picker, address_field(picker))
        require_focus(picker)
        enter_text(user32, str(export_path.parent))
        inject(user32, ((0x0d, 0), (0x0d, 2)))
        def is_selected_folder(handle):
            if win32gui.GetClassName(handle) != "ToolbarWindow32" or win32gui.GetDlgCtrlID(handle) != 1001:
                return False
            _, _, folder = win32gui.GetWindowText(handle).partition(": ")
            return bool(folder) and Path(folder) == export_path.parent

        find_control(picker, is_selected_folder, "未能在剪映文件夹选择器中确认指定的导出目录。")
        click_control(picker, find_control(picker, is_accept))
        await_window(lambda h: h == dialog, "剪映没有接受设置的导出目录。",
                     recover=lambda h: h == dialog and not win32gui.IsWindowVisible(picker))
        # Qt updates the export target after its native folder chooser closes.
        if stop.wait(0.65):
            raise InterruptedError

        click_at(dialog, 0.796, 0.963, before_click=on_submit)
        alternate = Path(draft["output"]) / export_path.name
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            ready()
            if dismiss_promotion(pid):
                deadline = time.monotonic() + 20
                continue
            active = win32gui.GetForegroundWindow()
            started = export_path.is_file() or alternate.is_file()
            if not started and active and process_id(active) == pid and win32gui.GetWindowText(active) == f"导出-{draft['name']}":
                try:
                    state = "".join(read_ocr(region(active, 0.54, 0.06, 0.98, 0.34)).split())
                except ValueError:
                    # Export may still succeed if the progress OCR is unavailable.
                    state = ""
                started = any(word in state for word in ("正在导出", "导出完成", "导出成功"))
            if started:
                ready()
                if on_render_started is not None:
                    on_render_started(pid)
                return tuple(promotions), pid
            if stop.wait(0.25):
                raise InterruptedError
        progress("已提交剪映导出，正在等待本次成片文件…")
        return tuple(promotions), pid
    finally:
        if previous_dpi:
            set_dpi(previous_dpi)
