"""The installed workbench's entry point (the Start-menu shortcut runs it with pythonw).

    launch.pyw              open the web console (or its window, when it is already running)
    launch.pyw --check      print what is ready (used by the installer test)
    launch.pyw --stop       stop the console that runs from this folder (the uninstaller runs this first);
                            exit code 3 when it has a task in progress, add --force to stop anyway
"""
import os
from pathlib import Path
import sys


root = Path(__file__).resolve().parent
bin_folder = root / "runtime" / "ffmpeg" / "bin"
sys.path.insert(0, str(root))
os.environ["PATH"] = str(bin_folder) + os.pathsep + os.environ.get("PATH", "")


if __name__ == "__main__":
    arguments = sys.argv[1:]
    if "--check" in arguments:
        from workbench.bootstrap import main
        raise SystemExit(main())
    if "--stop" in arguments:
        from workbench.web.instance import stop_here
        raise SystemExit(stop_here(force="--force" in arguments))

    from workbench.web.__main__ import main
    raise SystemExit(main(["--background", *[item for item in arguments if item in ("--no-window",)]]))
