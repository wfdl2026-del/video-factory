from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit

from . import jianying_export, pipeline as p


TOKEN = re.compile(r"[A-Za-z0-9_-]{10,128}\Z")
RECEIPT = "飞书交付回执.json"
PROFILE = "video-workbench"
RETRY_DELAYS = (4, 10, 20)


class TemporaryFeishuError(ValueError):
    pass


def folder_token(value):
    value = value.strip()
    if TOKEN.fullmatch(value):
        return value
    url = urlsplit(value)
    host = url.hostname or ""
    parts = url.path.strip("/").split("/")
    if (url.scheme == "https" and any(host == domain or host.endswith(f".{domain}")
                                     for domain in ("feishu.cn", "larksuite.com"))
            and len(parts) == 3 and parts[:2] == ["drive", "folder"] and TOKEN.fullmatch(parts[2])):
        return parts[2]
    raise ValueError("请输入飞书云空间的文件夹链接或文件夹 ID。")


def export_file(draft):
    output = Path(draft["output"]).resolve(strict=True)
    if output.parent != p.OUTPUT.resolve() or not output.is_dir():
        raise ValueError("找不到这份剪映草稿对应的工作台输出目录。")
    title = draft["name"].split("｜工作台", 1)[0]
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip(" .") or "短视频"
    return output / f"{title}-{output.name.rsplit('-', 1)[-1]}.mp4"


def new_export_file(base):
    now = datetime.now()
    revision = now.strftime("%Y%m%d-%H%M%S-%f")
    directory = base.parent / "成片" / revision
    directory.mkdir(parents=True)
    return directory / f"{base.stem}-{now.strftime('%H%M%S%f')[:9]}.mp4"


def last_export_file(base, previous):
    if previous:
        path = Path(previous).resolve()
        if path.parent.parent == base.parent / "成片" and path.suffix == ".mp4" and path.is_file():
            return path
    return base


def available_drafts():
    drafts = []
    for record in sorted(p.OUTPUT.glob("*/剪映草稿位置.json"), reverse=True):
        try:
            draft = json.loads(record.read_text(encoding="utf-8-sig"))
            native = Path(draft["draft"])
            if (Path(draft["output"]).resolve() == record.parent.resolve()
                    and draft["name"] == native.name
                    and native.name.endswith(f"｜工作台 {record.parent.name}")
                    and (native / "draft_info.json").is_file()):
                drafts.append(draft)
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return drafts


def export_alternates(source):
    # Jianying can retain an earlier project's destination when switching drafts.
    # Accept only this render's unique filename within managed Workbench directories.
    project = source.parent.parent.parent
    managed_root = project.parent
    alternates = [project / source.name]
    alternates.extend(
        record.parent / source.name for record in managed_root.glob("*/剪映草稿位置.json")
        if record.parent != project and record.parent.resolve().is_relative_to(managed_root)
    )
    alternates.extend(
        folder / source.name for folder in managed_root.glob("*/成片/*")
        if folder != source.parent and folder.is_dir() and folder.resolve().is_relative_to(managed_root)
        and re.fullmatch(r"\d{8}-\d{6}-\d{6}", folder.name)
    )
    return alternates


def complete_render(source, stop, progress, *, alternates=None):
    if alternates is None:
        alternates = export_alternates(source)
    progress("正在确认剪映成片文件完整…")
    rendered, _ = wait_for_video(source, stop, alternates=alternates)
    if rendered != source:
        rendered.rename(source)
    return source


def render_video(draft, stop, progress, *, on_render_started, on_target=None, on_submit=None, wait_stop=None, source=None):
    source = source or new_export_file(export_file(draft))
    alternates = export_alternates(source)
    if any(candidate.exists() for candidate in alternates):
        raise ValueError("剪映导出文件名已存在，请重试创建新的成片版本。")
    if on_target is not None:
        on_target(source)
    promotions, editor_pid = jianying_export.export(
        draft, source, stop, progress, on_render_started=on_render_started, on_submit=on_submit,
    )
    complete_render(source, wait_stop or stop, progress, alternates=alternates)
    return source, promotions, editor_pid


def receipt_for(path):
    receipt = path.with_name(RECEIPT)
    if receipt.is_file():
        return json.loads(receipt.read_text(encoding="utf-8"))
    return {}


def lark_binary():
    executable = shutil.which("lark-cli.exe") or (shutil.which("lark-cli") if os.name != "nt" else None)
    if executable:
        return Path(executable)
    shim = shutil.which("lark-cli.cmd")
    if shim:
        executable = Path(shim).parent / "node_modules" / "@larksuite" / "cli" / "bin" / "lark-cli.exe"
        if executable.is_file():
            return executable
    raise ValueError("找不到 lark-cli，请先安装并配置飞书 CLI。")


def lark(binary, cwd, *args, timeout=35):
    """A drive command of the 飞书 CLI as the workbench's bot; returns its data."""
    return lark_run(binary, cwd, "drive", *args, timeout=timeout)


def lark_run(binary, cwd, *args, timeout=35):
    """Any 飞书 CLI command as the workbench's bot (profile video-workbench); returns the response's data.

    Typed commands answer {"ok": true, "data": …}; the raw `api` command answers the Open API body
    {"code": 0, "data": …}. Both are accepted, and both kinds of failure become a readable error."""
    env = os.environ.copy()
    env.update(LARKSUITE_CLI_NO_UPDATE_NOTIFIER="1", LARKSUITE_CLI_NO_SKILLS_NOTIFIER="1")
    try:
        result = subprocess.run(
            [str(binary), "--profile", PROFILE, *args, "--as", "bot", "--format", "json"],
            cwd=cwd, env=env, capture_output=True, encoding="utf-8", errors="replace",
            timeout=timeout, creationflags=p.NO_WINDOW,
        )
    except subprocess.TimeoutExpired as error:
        raise TemporaryFeishuError("飞书请求超时。") from error

    output = result.stderr if result.returncode else result.stdout
    if result.returncode and not re.search(r"(?m)^\s*\{", output):
        output = result.stdout     # some commands print the error body on stdout
    try:
        json_start = re.search(r"(?m)^\s*\{", output)
        if not json_start:
            raise ValueError("无 JSON 结果")
        response, _ = json.JSONDecoder().raw_decode(output[json_start.start():].lstrip())
    except ValueError as error:
        raise ValueError("飞书 CLI 未返回有效结果。请检查本机的飞书 CLI 配置与网络。") from error
    if "ok" not in response and "code" in response:
        if response.get("code") == 0 and not result.returncode:
            return response.get("data") or {}
        response = {"ok": False, "error": {"type": "api", "message": f"飞书返回错误 {response.get('code')}：{response.get('msg', '')}"}}
    if result.returncode or not response.get("ok"):
        error = response.get("error", {})
        link = error.get("console_url", "")
        message = error.get("message", "飞书请求未完成。")
        kind = error.get("type")
        if kind == "config":
            message = f"请先配置工作台专用的飞书 CLI 配置 {PROFILE}。\n{message}"
        elif kind == "authorization":
            message = f"当前飞书机器人无法访问目标文件夹或缺少云空间权限。\n{message}"
        elif kind in ("network", "rate_limit"):
            raise TemporaryFeishuError(message)
        raise ValueError(f"{message}\n{link}".strip())
    return response.get("data") or {}


def folder_files(binary, cwd, token):
    params = {"folder_token": token, "page_size": 100}
    seen = set()
    while True:
        page = lark(binary, cwd, "files", "list", "--params", json.dumps(params))
        yield from (page.get("files") or [])
        if not page.get("has_more"):
            return
        next_page = page.get("next_page_token")
        if not next_page or next_page in seen:
            raise ValueError("飞书返回的文件夹分页信息不完整，请重试。")
        seen.add(next_page)
        params["page_token"] = next_page


def find_uploaded(binary, cwd, token, name):
    return next((item for item in folder_files(binary, cwd, token)
                 if item.get("type") == "file" and item.get("name") == name), None)


def file_stamp(path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return (stat.st_size, stat.st_mtime_ns) if stat.st_size else None


def wait_for_video(path, stop, timeout=900, alternates=()):
    previous = {}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        for candidate in (path, *alternates):
            stamp = file_stamp(candidate)
            if stamp and stamp == previous.get(candidate):
                try:
                    info = json.loads(p.run(
                        "ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type",
                        "-of", "json", candidate, timeout=12,
                    ))
                    seconds = float(info.get("format", {}).get("duration", 0))
                except (TypeError, ValueError):
                    seconds, info = 0, {}
                video = any(stream.get("codec_type") == "video" for stream in info.get("streams", []))
                if video and math.isfinite(seconds) and seconds > 0 and file_stamp(candidate) == stamp:
                    return candidate, stamp
            previous[candidate] = stamp
        if stop.wait(2):
            raise InterruptedError
    raise ValueError(f"等待导出超时。请检查剪映是否已完整导出 {path.name}，然后重试。")


@contextmanager
def upload_lock(output, name=".feishu-upload.lock"):
    """One upload per output folder at a time, across workbench windows and processes."""
    with (output / name).open("a+b") as handle:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            lock, unlock = (lambda: msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1),
                            lambda: msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1))
        else:
            import fcntl
            lock, unlock = (lambda: fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB),
                            lambda: fcntl.flock(handle.fileno(), fcntl.LOCK_UN))
        try:
            lock()
        except OSError as error:
            raise ValueError("这份成片正在由另一个工作台上传。") from error
        try:
            yield
        finally:
            handle.seek(0)
            unlock()


def upload_video(binary, snapshot, target, name, stop, progress):
    for index, delay in enumerate((*RETRY_DELAYS, None), 1):
        if stop.is_set():
            raise InterruptedError
        try:
            # A failed response can arrive after Feishu has stored the previous request.
            progress("正在检查飞书文件夹中是否已有本次成片…")
            existing = find_uploaded(binary, snapshot.parent, target, name)
            if existing:
                return existing["token"], existing.get("url", "")
            if stop.is_set():
                raise InterruptedError
            progress("正在将成片上传到飞书…")
            result = lark(binary, snapshot.parent, "+upload", "--file", snapshot.name, "--folder-token", target,
                          "--name", name, timeout=600)
            if not result.get("file_token"):
                raise TemporaryFeishuError("飞书未返回成片标识。")
            return result["file_token"], result.get("url", "")
        except TemporaryFeishuError as error:
            if delay is None:
                raise ValueError(f"飞书交付重试 {len(RETRY_DELAYS)} 次后仍未完成。成片已保留。{error}") from error
            progress(f"飞书请求暂时失败，{delay} 秒后自动重试（{index}/{len(RETRY_DELAYS)}）。")
            if stop.wait(delay):
                raise InterruptedError from error


def deliver(path, target, stop, progress, *, draft=None, title=None):
    binary = lark_binary()
    if not path.exists():
        progress("等待剪映导出 MP4…")
    _, stamp = wait_for_video(path, stop)
    with upload_lock(path.parent), TemporaryDirectory(dir=path.parent, prefix=".delivery-") as directory:
        snapshot = Path(directory) / "export.mp4"
        shutil.copyfile(path, snapshot)
        if stamp != file_stamp(path) or snapshot.stat().st_size != stamp[0]:
            raise ValueError("导出文件在校验期间发生了变化。请等剪映导出完成后重试。")
        with snapshot.open("rb") as media:
            digest = hashlib.file_digest(media, "sha256").hexdigest()
        name = f"{title or path.stem}-{digest[:10]}.mp4"
        file_token, url = upload_video(binary, snapshot, target, name, stop, progress)
        receipt = {"file_token": file_token, "url": url, "folder_token": target,
                   "name": name, "source": str(path), "sha256": digest, "bytes": stamp[0]}
        if draft is not None:
            receipt["draft_name"] = draft["name"]
            receipt["draft_run_id"] = Path(draft["output"]).name
        p.atomic_json(path.with_name(RECEIPT), receipt)
        return receipt
