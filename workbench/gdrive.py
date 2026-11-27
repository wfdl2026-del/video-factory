"""Google Drive delivery through rclone (Google Drive 交付 module).

rclone is installed from the 运行环境 page (winget) and signed in once with 「登录」, which runs
`rclone config create video-workbench-gdrive drive scope drive` in a window the person sees; Google's sign-in opens
in the browser and the token stays in rclone's own config on this computer.

Uploads go into the folder from the link the person pasted (--drive-root-folder-id), named "<标题>-<hash>.mp4"
like the Feishu upload. A file of that name and size already in the folder is reused. The link points at the file
(https://drive.google.com/file/d/<id>/view); sharing is left as the folder has it, nothing is made public.
"""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import parse_qs, urlsplit

from . import pipeline as p

REMOTE = os.environ.get("VIDEO_WORKBENCH_RCLONE_REMOTE", "video-workbench-gdrive")


def folder_id(link):
    """The folder ID from a Drive folder link (…/drive/folders/<id>, …/drive/u/0/folders/<id>, ?id=<id>) or the ID."""
    value = str(link or "").strip()
    if re.fullmatch(r"[A-Za-z0-9_-]{15,}", value):
        return value
    url = urlsplit(value)
    if url.scheme == "https" and (url.hostname or "") == "drive.google.com":
        match = re.search(r"/folders/([A-Za-z0-9_-]{15,})", url.path)
        if match:
            return match[1]
        ids = parse_qs(url.query).get("id") or []
        if ids and re.fullmatch(r"[A-Za-z0-9_-]{15,}", ids[0]):
            return ids[0]
    raise ValueError("请填 Google Drive 文件夹的链接（https://drive.google.com/drive/folders/…）。")


def binary():
    found = shutil.which("rclone.exe") or shutil.which("rclone")
    if not found:
        raise ValueError("缺少 rclone，到「运行环境」里一键安装后再试。")
    return found


def run(*args, timeout=60):
    try:
        result = subprocess.run([binary(), *args], capture_output=True, encoding="utf-8", errors="replace",
                                timeout=timeout, creationflags=p.NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise ValueError("连 Google Drive 超时了，请检查网络后重试。") from None
    if result.returncode:
        text = (result.stderr or result.stdout).strip().splitlines()
        detail = next((line for line in reversed(text) if line.strip()), "")
        if "didn't find section in config file" in detail or ("not found" in detail.lower() and REMOTE in detail):
            raise ValueError("rclone 还没登录 Google Drive。到「运行环境」里点 rclone 的「登录」，在浏览器里登录一次。")
        if "File not found" in detail or "notFound" in detail:
            raise ValueError("登录的 Google 账号看不到这个文件夹。确认链接对、这个账号对文件夹有编辑权限。")
        raise ValueError("Google Drive 上传没完成：" + re.sub(r"^\d{4}/\d\d/\d\d \d\d:\d\d:\d\d\s+(ERROR|NOTICE)\s*:\s*", "", detail)[:200])
    return result.stdout


def existing(folder, name):
    listing = json.loads(run("lsjson", f"{REMOTE}:", "--drive-root-folder-id", folder, "--files-only",
                             "--no-modtime", "--no-mimetype") or "[]")
    return next((item for item in listing if item.get("Name") == name), None)


def upload(path, link, title, progress):
    """Upload path into the folder; returns a receipt {file_id, url, name, folder, sha256, bytes}."""
    folder = folder_id(link)
    path = Path(path)
    with path.open("rb") as media:
        digest = hashlib.file_digest(media, "sha256").hexdigest()
    safe = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", title).strip(" .") or "短视频"
    name = f"{safe}-{digest[:10]}.mp4"
    progress("正在检查 Google Drive 文件夹里是否已有这个成片…")
    found = existing(folder, name)
    if found and found.get("Size") == path.stat().st_size:
        reused = True
    else:
        progress("正在上传到 Google Drive…")
        run("copyto", str(path), f"{REMOTE}:{name}", "--drive-root-folder-id", folder, timeout=1800)
        found = existing(folder, name) or {}
        reused = False
    file_id = found.get("ID", "")
    return {"file_id": file_id, "url": f"https://drive.google.com/file/d/{file_id}/view" if file_id else "",
            "name": name, "folder": folder, "sha256": digest, "bytes": path.stat().st_size, "reused": reused}
