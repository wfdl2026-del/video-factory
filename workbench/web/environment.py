"""What this computer needs for each service and module, whether it is there, and how to install it.

Python components install into the workbench's own folder (pip --target, the same folder bootstrap.py installs into when started from the ZIP), so
nothing global changes. FFmpeg comes from the installer's checked download. Command-line tools (Codex, Claude Code,
飞书 CLI) install with npm, which needs Node.js; when Node.js is missing and winget exists, Node.js LTS is installed
first. Logging in always happens in a window the user sees: the console never handles those passwords.
"""

import importlib
import importlib.util
import os
from pathlib import Path
import re
import shutil
import site
import subprocess
import sys

from .. import pipeline as p

DEPS = p.STATE / "deps"
FFMPEG = p.STATE / "runtime" / "ffmpeg"
WINDOWS = os.name == "nt"


def requirement(name):
    """The pinned line for a package in requirements.txt, e.g. edge-tts==7.3.1."""
    for line in (p.ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines():
        line = line.split("#")[0].strip()
        if re.match(rf"{re.escape(name)}\s*(==|>=|$)", line, re.I):
            return line
    return name


def use_installed():
    """Make components installed by this console (or by bootstrap.py) importable and runnable in this process."""
    if DEPS.is_dir() and str(DEPS) not in sys.path:
        site.addsitedir(str(DEPS))
    importlib.invalidate_caches()
    for folder in (FFMPEG / "bin", p.ROOT / "runtime" / "ffmpeg" / "bin"):
        if folder.is_dir() and str(folder) not in os.environ.get("PATH", "").split(os.pathsep):
            os.environ["PATH"] = str(folder) + os.pathsep + os.environ.get("PATH", "")


def which(*names):
    return next((shutil.which(name) for name in names if shutil.which(name)), None)


# ---------- components ----------
# kind: "python" (module, package), "ffmpeg", "npm" (commands, package, login), "app" (detect only).
COMPONENTS = (
    {"id": "edge_tts", "name": "Edge 在线语音组件", "kind": "python", "module": "edge_tts", "package": "edge-tts",
     "for": "Edge 在线语音配音"},
    {"id": "pillow", "name": "图片处理组件", "kind": "python", "module": "PIL", "package": "Pillow", "for": "封面、看片联络表、缩略图", "required": True},
    {"id": "numpy", "name": "数值计算组件", "kind": "python", "module": "numpy", "package": "numpy", "for": "镜头相似度判断", "required": True},
    {"id": "pywin32", "name": "Windows 系统组件", "kind": "python", "module": "win32cred", "package": "pywin32",
     "for": "保存 API Key、剪映窗口操作", "windows": True, "required": True},
    {"id": "jianying_draft", "name": "剪映草稿组件", "kind": "python", "module": "pyJianYingDraft", "package": "pyJianYingDraft", "for": "生成剪映草稿"},
    {"id": "mediainfo", "name": "媒体信息组件", "kind": "python", "module": "pymediainfo", "package": "pymediainfo", "for": "读取素材信息"},
    {"id": "yt_dlp", "name": "链接下载组件", "kind": "python", "module": "yt_dlp", "package": "yt-dlp",
     "for": "粘贴抖音、快手等平台链接下载对标视频（总是装最新版，平台改版后点「一键安装」更新）"},
    {"id": "uiautomation", "name": "界面自动化组件", "kind": "python", "module": "uiautomation", "package": "uiautomation",
     "for": "剪映自动导出", "windows": True},
    {"id": "ffmpeg", "name": "FFmpeg 和 FFprobe", "kind": "ffmpeg", "for": "切镜头、合成视频、抽帧", "required": True},
    {"id": "node", "name": "Node.js", "kind": "node", "for": "安装 Codex、Claude Code、飞书命令行"},
    {"id": "codex", "name": "Codex 命令行", "kind": "npm", "commands": ("codex.exe", "codex.cmd", "codex"), "package": "@openai/codex",
     "login": ["codex", "login"], "for": "用 Codex 看素材、写清单和文案"},
    {"id": "claude", "name": "Claude Code 命令行", "kind": "npm", "commands": ("claude.exe", "claude.cmd", "claude"),
     "package": "@anthropic-ai/claude-code", "login": ["claude"], "for": "用 Claude Code 看素材、写清单和文案"},
    {"id": "lark", "name": "飞书命令行", "kind": "npm", "commands": ("lark-cli.exe", "lark-cli.cmd", "lark-cli"), "package": "@larksuite/cli",
     "login": ["lark-cli", "--profile", "video-workbench", "config", "init"], "for": "飞书交付"},
    {"id": "rclone", "name": "rclone（Google Drive 上传）", "kind": "winget", "package": "Rclone.Rclone",
     "commands": ("rclone.exe", "rclone"), "login": ["rclone", "config", "create", "video-workbench-gdrive", "drive", "scope", "drive"],
     "for": "把成片上传到 Google Drive。装好后点「登录」，在浏览器里登录一次 Google 账号"},
    {"id": "jianying", "name": "剪映专业版", "kind": "app", "url": "https://www.capcut.cn/", "for": "剪映草稿精修和导出", "windows": True},
)
BY_ID = {item["id"]: item for item in COMPONENTS}
# Which component a service kind or a module cannot work without.
FOR_PROVIDER = {"edge": "edge_tts", "codex_cli": "codex", "claude_cli": "claude"}
FOR_MODULE = {"feishu": "lark", "gdrive": "rclone", "jianying": "jianying_draft", "understand": "ffmpeg", "subtitle": "ffmpeg", "cover": "pillow"}


class MissingComponent(ValueError):
    def __init__(self, component_id, message=None):
        item = BY_ID[component_id]
        super().__init__(message or f"缺少{item['name']}，点「一键安装」装好后再试。")
        self.component = component_id


def check(item):
    """(state, detail): state is ok, missing or unsupported."""
    if item.get("windows") and not WINDOWS:
        return "unsupported", "只在 Windows 上需要"
    kind = item["kind"]
    if kind == "python":
        try:
            found = importlib.util.find_spec(item["module"]) is not None
        except (ImportError, ValueError):
            found = False
        return ("ok", requirement(item["package"])) if found else ("missing", "未安装")
    if kind == "ffmpeg":
        ffmpeg, ffprobe = which("ffmpeg"), which("ffprobe")
        if ffmpeg and ffprobe:
            return "ok", ffmpeg
        return "missing", "缺少 " + "、".join(name for name, path in (("ffmpeg", ffmpeg), ("ffprobe", ffprobe)) if not path)
    if kind == "node":
        npm = which("npm.cmd", "npm")
        return ("ok", npm) if npm else ("missing", "未安装")
    if kind in ("npm", "winget"):
        found = which(*item["commands"])
        return ("ok", found) if found else ("missing", "未安装")
    if kind == "app":
        editor = p.known_editor() if WINDOWS else None
        return ("ok", str(editor)) if editor else ("missing", "未检测到")
    return "missing", ""


def status():
    use_installed()
    rows = []
    for item in COMPONENTS:
        state, detail = check(item)
        rows.append({"id": item["id"], "name": item["name"], "for": item["for"], "state": state, "detail": detail,
                     "required": bool(item.get("required")), "installable": installable(item), "login": bool(item.get("login")),
                     "url": item.get("url", "")})
    return rows


def installable(item):
    if item.get("windows") and not WINDOWS:
        return False
    if item["kind"] == "ffmpeg":
        return WINDOWS
    if item["kind"] in ("node", "winget"):
        return WINDOWS and bool(which("winget.exe", "winget"))
    return item["kind"] in ("python", "npm")


def require(component_id):
    """Raise MissingComponent when a component is not there."""
    use_installed()
    if check(BY_ID[component_id])[0] == "missing":
        raise MissingComponent(component_id)


# ---------- installing ----------
def install(component_id, job):
    item = BY_ID.get(component_id)
    if not item or not installable(item):
        raise ValueError("这个组件不能自动安装，请按页面上的说明手动安装。")
    use_installed()
    if check(item)[0] == "ok":
        job.progress(f"{item['name']}已经装好了。", 100)
        return {"component": component_id}
    kind = item["kind"]
    if kind == "python":
        install_python([item["package"]], job)
    elif kind == "ffmpeg":
        install_ffmpeg(job)
    elif kind == "node":
        install_node(job)
    elif kind == "winget":
        job.progress(f"正在用 winget 安装{item['name']}…", 10)
        job.run([which("winget.exe", "winget"), "install", "--id", item["package"], "-e", "--silent",
                 "--accept-package-agreements", "--accept-source-agreements"])
        refresh_path()
    elif kind == "npm":
        npm = which("npm.cmd", "npm")
        if not npm:
            if not installable(BY_ID["node"]):
                raise MissingComponent("node", "需要先安装 Node.js（https://nodejs.org 下载 LTS 版），再回来点安装。")
            install_node(job)
            npm = which("npm.cmd", "npm") or node_npm()
            if not npm:
                raise ValueError("Node.js 装好了，但当前窗口还找不到 npm。请关闭工作台重新打开后再点安装。")
        job.progress(f"正在安装 {item['name']}（npm install -g {item['package']}）…", 20)
        job.run([npm, "install", "-g", item["package"]])
        refresh_path()
    use_installed()
    state, detail = check(item)
    if state != "ok":
        raise ValueError(f"安装命令执行完了，但还是找不到{item['name']}。请关闭工作台重新打开再检查。")
    job.progress(f"{item['name']}已安装：{detail}", 100)
    return {"component": component_id}


def install_python(packages, job):
    specs = [requirement(name) for name in packages]
    job.progress("正在安装 " + "、".join(specs) + "…", 10)
    DEPS.mkdir(parents=True, exist_ok=True)
    job.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-input", "--upgrade",
             "--target", str(DEPS), *specs])


def install_ffmpeg(job):
    """The installer's FFmpeg step (installer/install_ffmpeg.py from source, install_ffmpeg.py next to launch.pyw when
    installed), with its progress on the job and its log in the data folder."""
    folder = next((folder for folder in (p.ROOT / "installer", p.ROOT) if (folder / "install_ffmpeg.py").is_file()), None)
    if folder is None:
        raise ValueError("找不到 FFmpeg 安装脚本，请重新安装工作台。")
    sys.path.insert(0, str(folder))
    try:
        import install_ffmpeg
    finally:
        sys.path.pop(0)
    original = install_ffmpeg.say, install_ffmpeg.LOG_FILE
    install_ffmpeg.say = lambda message: job.progress(message)
    install_ffmpeg.LOG_FILE = p.STATE / "install-ffmpeg.log"
    try:
        install_ffmpeg.install(FFMPEG)
    except install_ffmpeg.Failed as error:
        raise ValueError(f"{error} 详细记录在 {install_ffmpeg.LOG_FILE}。") from None
    finally:
        install_ffmpeg.say, install_ffmpeg.LOG_FILE = original


def install_node(job):
    winget = which("winget.exe", "winget")
    if not winget:
        raise ValueError("这台电脑没有 winget，请到 https://nodejs.org 下载安装 Node.js LTS 版。")
    job.progress("正在用 winget 安装 Node.js LTS，可能会弹出系统授权窗口…", 10)
    job.run([winget, "install", "--id", "OpenJS.NodeJS.LTS", "-e", "--silent", "--accept-package-agreements",
             "--accept-source-agreements"])
    refresh_path()


def node_npm():
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base and (Path(base) / "nodejs" / "npm.cmd").is_file():
            return str(Path(base) / "nodejs" / "npm.cmd")
    return None


def refresh_path():
    """Pick up PATH changes an installer just made (npm global folder, Node.js) without restarting."""
    if not WINDOWS:
        return
    folders = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        folders.append(Path(appdata) / "npm")
    local = os.environ.get("LOCALAPPDATA")
    if local:
        folders.append(Path(local) / "Microsoft" / "WinGet" / "Links")   # where winget puts portable apps like rclone
    for base in (os.environ.get("ProgramFiles"), os.environ.get("ProgramFiles(x86)")):
        if base:
            folders.append(Path(base) / "nodejs")
    current = os.environ.get("PATH", "").split(os.pathsep)
    for folder in folders:
        if folder.is_dir() and str(folder) not in current:
            os.environ["PATH"] = str(folder) + os.pathsep + os.environ["PATH"]


def open_login(component_id):
    """Open the tool's own sign-in in a console window the user can see and type into."""
    item = BY_ID.get(component_id)
    if not item or not item.get("login"):
        raise ValueError("这个组件不需要登录。")
    require(component_id)
    command = [which(*item["commands"]) or item["login"][0], *item["login"][1:]]
    if WINDOWS:
        subprocess.Popen(["cmd", "/k", *command], creationflags=subprocess.CREATE_NEW_CONSOLE)
        return f"已打开{item['name']}的登录窗口，按窗口里的提示完成登录。"
    return "请在终端里运行：" + " ".join(item["login"])
