import argparse
from hashlib import file_digest
from pathlib import Path
import re
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description="打包 Windows 视频工作台")
    parser.add_argument("version", help="例如 v0.2.0")
    args = parser.parse_args()
    if not re.fullmatch(r"v\d+\.\d+\.\d+(?:-[A-Za-z0-9.]+)?", args.version):
        parser.error("版本必须采用 v0.2.0 格式。")

    name = f"VideoWorkbench-{args.version}-Windows"
    target = ROOT / "dist" / f"{name}.zip"
    target.parent.mkdir(exist_ok=True)
    sources = [ROOT / path for path in ("启动工作台.cmd", "README.md", "requirements.txt")]
    # The whole package, including the web console's page files (workbench/web/static).
    sources.extend(path for path in (ROOT / "workbench").rglob("*")
                   if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc")
    with ZipFile(target, "w", ZIP_DEFLATED) as archive:
        for path in sorted(sources):
            archive.write(path, f"{name}/{path.relative_to(ROOT).as_posix()}")
        archive.writestr(f"{name}/.release", args.version + "\n")
    with target.open("rb") as stream:
        checksum = file_digest(stream, "sha256").hexdigest()
    target.with_suffix(".zip.sha256").write_text(f"{checksum}  {target.name}\n", encoding="ascii")
    print(target)


if __name__ == "__main__":
    main()
