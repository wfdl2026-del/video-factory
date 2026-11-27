import argparse
from hashlib import file_digest
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
CACHE = DIST / "installer-cache"
PYTHON_ARCHIVE = "cpython-3.11.18.tar.gz"
PYTHON_URL = (
    "https://github.com/astral-sh/python-build-standalone/releases/download/20261110/"
    "cpython-3.11.18%2B20261110-x86_64-pc-windows-msvc-install_only.tar.gz"
)
PYTHON_SHA = "5ca7e23bbcc8933a75f4ae9c3a5e5d1ffae5fd143aec9a9d77cf5124cc6e0eef"
NSIS_ARCHIVE = "nsis-3.13.zip"
NSIS_URL = f"https://downloads.sourceforge.net/project/nsis/NSIS%203/3.13/{NSIS_ARCHIVE}"
NSIS_SHA = "ba63dffc4410ee89193e1cb5a41989991bd77c61068da17e3156d136b7b0b3d8"


def sha256(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def download(name, url, digest, scratch):
    cached = CACHE / name
    if cached.is_file() and sha256(cached) == digest:
        return cached
    partial = scratch / name
    print(f"Downloading {name} ...", flush=True)
    with urlopen(url, timeout=90) as response, partial.open("wb") as stream:
        shutil.copyfileobj(response, stream)
    if sha256(partial) != digest:
        raise ValueError(f"SHA-256 mismatch: {name}")
    partial.replace(cached)
    return cached


def build(version):
    CACHE.mkdir(parents=True, exist_ok=True)
    output = DIST / f"VideoWorkbench-{version}-Windows-x64-Setup.exe"
    with TemporaryDirectory(dir=DIST, prefix="build-installer-") as directory:
        scratch = Path(directory)
        payload = scratch / "payload"
        payload.mkdir()
        with tarfile.open(download(PYTHON_ARCHIVE, PYTHON_URL, PYTHON_SHA, scratch)) as package:
            package.extractall(scratch, filter="data")
        runtime = payload / "runtime"
        (scratch / "python").rename(runtime)
        interpreter = runtime / "python.exe"
        subprocess.run([
            interpreter, "-I", "-m", "pip", "--isolated", "install", "--only-binary", ":all:",
            "--no-compile", "--disable-pip-version-check", "--no-input", "-r", ROOT / "requirements.txt",
        ], check=True)
        subprocess.run([interpreter, "-I", "-c", "import tkinter, pyJianYingDraft, PIL, win32gui, edge_tts"], check=True)
        shutil.copytree(ROOT / "workbench", payload / "workbench",
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for name in ("README.md", "requirements.txt"):
            shutil.copy2(ROOT / name, payload)
        for name in ("launch.pyw", "install_ffmpeg.py"):
            shutil.copy2(ROOT / "installer" / name, payload)
        (payload / ".release").write_text(version + "\n", encoding="ascii")

        with ZipFile(download(NSIS_ARCHIVE, NSIS_URL, NSIS_SHA, scratch)) as package:
            package.extractall(scratch)
        candidate = scratch / output.name
        subprocess.run([
            scratch / "nsis-3.13" / "makensis.exe", "/V2", "/INPUTCHARSET", "UTF8",
            f"/DVERSION={version}", f"/DPAYLOAD={payload}", f"/DOUTPUT={candidate}", ROOT / "installer" / "setup.nsi",
        ], check=True)
        candidate.replace(output)
    output.with_suffix(".exe.sha256").write_text(f"{sha256(output)}  {output.name}\n", encoding="ascii")
    print(output)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("version")
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Build the installer on Windows.")
    if not re.fullmatch(r"v\d+\.\d+\.\d+(?:-[A-Za-z0-9.]+)?", args.version):
        parser.error("Specify a release tag such as v0.3.0.")
    build(args.version)


if __name__ == "__main__":
    main()
