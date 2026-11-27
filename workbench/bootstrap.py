import argparse
import importlib.util
import shutil
import site
import subprocess
import sys

from . import delivery, pipeline as p


def dependencies_available(folder):
    if folder.is_dir():
        site.addsitedir(str(folder))
    return all(importlib.util.find_spec(name) is not None for name in ("pyJianYingDraft", "PIL", "win32gui"))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--web", action="store_true", help="（旧参数，现在总是打开网页工作台）")
    args = parser.parse_args()
    if sys.platform != "win32" or sys.version_info < (3, 11):
        print("视频工作台需要 Windows 和 Python 3.11 或以上版本。")
        return 1
    # tkinter is only for the 「从本机选文件」 window; the rest of the workbench runs without it.
    picker = importlib.util.find_spec("tkinter") is not None

    folder = p.STATE / "deps"
    ready = dependencies_available(folder)
    missing = [name for name in ("ffmpeg", "ffprobe") if shutil.which(name) is None]
    if args.check:
        print(f"用户数据目录：{p.DATA_HOME}")
        print("草稿组件：" + ("已就绪" if ready else "首次启动时安装"))
        print("视频工具：" + ("缺少 " + "、".join(missing) if missing else "FFmpeg 和 FFprobe 已就绪"))
        editor = p.known_editor()
        print("剪映：" + (str(editor) if editor else "未检测到，安装国内剪映后可重新检查。"))
        if not picker:
            print("选文件窗口：当前 Python 没有 tkinter，「从本机选文件」用不了，可以把视频拖进页面。")
        try:
            delivery.lark_binary()
        except ValueError:
            print("飞书：需要安装 lark-cli 才能交付。")
        else:
            print("飞书：已找到 lark-cli。交付需要配置 video-workbench 机器人。")
        return int(bool(missing))
    if missing:
        print("请先安装 FFmpeg 并把包含 ffmpeg.exe、ffprobe.exe 的目录加入 PATH。")
        return 1
    if not ready:
        result = subprocess.run([
            sys.executable, "-m", "pip", "install", "--disable-pip-version-check",
            "--no-input", "--target", str(folder), "-r", str(p.ROOT / "requirements.txt"),
        ])
        if result.returncode:
            print("草稿组件安装失败。请检查网络和 Python 的 pip 后再启动。")
            return result.returncode

    # The console runs in this window, so closing the window stops it.
    return subprocess.run([sys.executable, "-X", "utf8", "-m", "workbench.web"], cwd=p.ROOT).returncode


if __name__ == "__main__":
    raise SystemExit(main())
