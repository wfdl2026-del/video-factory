"""python -m workbench opens the web console, the same as python -m workbench.web."""

from .web.__main__ import main

if __name__ == "__main__":
    raise SystemExit(main())
