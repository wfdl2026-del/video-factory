from hashlib import file_digest
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import BadZipFile, ZipFile


VERSION = "8.1.2"
ARCHIVE = f"ffmpeg-{VERSION}-essentials_build"
SHA256 = "db580001caa24ac104c8cb856cd113a87b0a443f7bdf47d8c12b1d740584a2ec"
ARCHIVE_BYTES = 109728040
URLS = (
    f"https://github.com/GyanD/codexffmpeg/releases/download/{VERSION}/{ARCHIVE}.zip",
    f"https://www.gyan.dev/ffmpeg/builds/packages/{ARCHIVE}.zip",
)
FILES = ("bin/ffmpeg.exe", "bin/ffprobe.exe", "LICENSE", "README.txt")


def log(message):
    # NSIS nsExec reads its child process output using the Windows code page.
    print(message.encode("ascii", errors="backslashreplace").decode("ascii"), flush=True)


def install(target):
    target.mkdir(parents=True, exist_ok=True)
    stamp = target / ".source-sha256"
    if stamp.is_file() and stamp.read_text(encoding="ascii") == SHA256 and all(
        (target / name).is_file() for name in FILES
    ):
        log(f"FFmpeg {VERSION} is already installed.")
        return

    with TemporaryDirectory(dir=target.parent, prefix="ffmpeg-") as directory:
        scratch = Path(directory)
        archive = scratch / "ffmpeg.zip"
        for url in URLS:
            try:
                log(f"Downloading FFmpeg {VERSION}...")
                with urlopen(url, timeout=40) as response, archive.open("wb") as stream:
                    downloaded = 0
                    for chunk in iter(lambda: response.read(8 * 1024 * 1024), b""):
                        downloaded += len(chunk)
                        if downloaded > ARCHIVE_BYTES:
                            raise ValueError("Download exceeds the expected size.")
                        stream.write(chunk)
                        log(f"FFmpeg download: {downloaded * 100 // ARCHIVE_BYTES}%")
                with archive.open("rb") as stream:
                    if file_digest(stream, "sha256").hexdigest() != SHA256:
                        raise ValueError("FFmpeg archive SHA-256 mismatch.")
                log("FFmpeg archive SHA-256 verified.")
                break
            except (OSError, ValueError) as error:
                log(f"Download attempt failed: {error}")
        else:
            raise ValueError("Unable to download and verify the FFmpeg Windows build.")
        with ZipFile(archive) as package:
            for name in FILES:
                package.extract(f"{ARCHIVE}/{name}", scratch)
        (target / "bin").mkdir(exist_ok=True)
        for name in FILES:
            os.replace(scratch / ARCHIVE / name, target / name)
        stamp.write_text(SHA256, encoding="ascii")
        log(f"FFmpeg {VERSION} and FFprobe are ready.")


if __name__ == "__main__":
    try:
        install(Path(__file__).resolve().parent / "runtime" / "ffmpeg")
    except (OSError, ValueError, KeyError, BadZipFile) as error:
        log(f"FFmpeg setup failed: {error}")
        sys.exit(1)
