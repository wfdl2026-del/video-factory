import os
from pathlib import Path
import sys


root = Path(__file__).resolve().parent
bin_folder = root / "runtime" / "ffmpeg" / "bin"
sys.path.insert(0, str(root))
os.environ["PATH"] = str(bin_folder) + os.pathsep + os.environ.get("PATH", "")


if __name__ == "__main__":
    if "--check" in sys.argv[1:]:
        from workbench.bootstrap import main
        raise SystemExit(main())

    from workbench.__main__ import main
    main()
