from hashlib import file_digest
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from urllib.request import urlopen
from zipfile import ZipFile


VERSION = "8.1.2"
ARCHIVE = f"ffmpeg-{VERSION}-essentials_build"
SHA256 = "db580001caa24ac104c8cb856cd113a87b0a443f7bdf47d8c12b1d740584a2ec"
ARCHIVE_BYTES = 109728040
URLS = (
    f"https://github.com/GyanD/codexffmpeg/releases/download/{VERSION}/{ARCHIVE}.zip",
    f"https://www.gyan.dev/ffmpeg/builds/packages/{ARCHIVE}.zip",
)
FILES = ("bin/ffmpeg.exe", "bin/ffprobe.exe", "LICENSE", "README.txt")


def install(target):
    target.mkdir(parents=True, exist_ok=True)
    stamp = target / ".source-sha256"
    if stamp.is_file() and stamp.read_text(encoding="ascii") == SHA256 and all(
        (target / name).is_file() for name in FILES
    ):
        print(f"FFmpeg {VERSION} 已就绪。", flush=True)
        return

    with TemporaryDirectory(dir=target.parent, prefix="ffmpeg-") as directory:
        scratch = Path(directory)
        archive = scratch / "ffmpeg.zip"
        for url in URLS:
            try:
                print(f"正在下载 FFmpeg {VERSION}…", flush=True)
                with urlopen(url, timeout=40) as response, archive.open("wb") as stream:
                    downloaded = 0
                    for chunk in iter(lambda: response.read(8 * 1024 * 1024), b""):
                        downloaded += len(chunk)
                        if downloaded > ARCHIVE_BYTES:
                            raise ValueError("下载文件超过预期大小。")
                        stream.write(chunk)
                        print(f"FFmpeg 下载进度 {downloaded * 100 // ARCHIVE_BYTES}%", flush=True)
                with archive.open("rb") as stream:
                    if file_digest(stream, "sha256").hexdigest() != SHA256:
                        raise ValueError("下载文件的 SHA-256 不匹配。")
                break
            except (OSError, ValueError) as error:
                print(error, flush=True)
        else:
            raise ValueError("无法下载并验证 FFmpeg 官方推荐的 Windows 构建。")
        with ZipFile(archive) as package:
            for name in FILES:
                package.extract(f"{ARCHIVE}/{name}", scratch)
        (target / "bin").mkdir(exist_ok=True)
        for name in FILES:
            os.replace(scratch / ARCHIVE / name, target / name)
        stamp.write_text(SHA256, encoding="ascii")
        print(f"FFmpeg {VERSION} 和 FFprobe 已就绪。", flush=True)


if __name__ == "__main__":
    try:
        install(Path(__file__).resolve().parent / "runtime" / "ffmpeg")
    except (OSError, ValueError, KeyError) as error:
        sys.exit(str(error))
