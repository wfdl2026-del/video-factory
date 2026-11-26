"""Start the console: python -m workbench.web [--port N] [--no-window]

Opens the page in an Edge app window on Windows (no tabs or address bar), otherwise in the default browser.
"""

import argparse
import os
from pathlib import Path
import shutil
import site
import subprocess
import webbrowser

from .. import pipeline as p
from .server import default_console, make_server


def edge():
    found = shutil.which("msedge")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base and (Path(base) / "Microsoft/Edge/Application/msedge.exe").is_file():
            return str(Path(base) / "Microsoft/Edge/Application/msedge.exe")
    return None


def open_window(url):
    browser = edge() if os.name == "nt" else None
    if browser:
        subprocess.Popen([browser, f"--app={url}", "--window-size=1360,880"])
    else:
        webbrowser.open(url)


def main():
    parser = argparse.ArgumentParser(description="视频工作台网页控制台")
    parser.add_argument("--port", type=int)
    parser.add_argument("--no-window", action="store_true", help="只启动服务，不打开窗口")
    args = parser.parse_args()
    if (p.STATE / "deps").is_dir():
        site.addsitedir(str(p.STATE / "deps"))  # pywin32 for the Windows key store, as the Tk workbench does
    console = default_console()
    system = console.settings.raw()["system"]
    server = make_server(console, args.port if args.port is not None else system["port"])
    url = f"http://127.0.0.1:{console.port}/"
    print(f"视频工作台已启动：{url}（关闭这个窗口即停止）", flush=True)
    if system["open_window"] and not args.no_window:
        open_window(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
