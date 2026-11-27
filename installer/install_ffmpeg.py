"""Get the FFmpeg Windows build the workbench uses into runtime/ffmpeg (installer step and the 运行环境 page).

Where it comes from, first match wins:
1. Already here: the stamp matches and the files are there.
2. Another copy of the same build on this computer: another installed version of the workbench, or the data folder's
   runtime/ffmpeg. Every file is checked against its SHA-256 before and after copying, so upgrades never download again.
3. The archive (ffmpeg-8.1.2-essentials_build.zip) in a folder the caller names (the installer passes the folder the
   Setup runs from) or in the user's Downloads folder, checked against the archive's SHA-256. For stores whose
   network cannot finish the download: download it once with a browser and put it next to the Setup.
4. Download from GitHub, the only source that still has 8.1.2 (gyan.dev now serves 9.x and 404s for 8.1.2).

The download has hard limits so a bad network ends with a clear message instead of a hung installer:
- connecting (name lookup, TLS, redirect) gets CONNECT seconds; no data for STALL seconds ends the attempt;
- an interrupted attempt resumes where it stopped (HTTP Range) for up to ATTEMPTS attempts;
- the whole download gets DEADLINE seconds, and gives up early when the measured speed cannot finish in time.
The partial file is kept as runtime/ffmpeg-<hash>.zip.part, so running the installer again resumes it.

Every step goes to install-ffmpeg.log next to this script with the time, the source, the phase (connecting /
connected with status and final host / reading) and the bytes so far.
"""
from hashlib import file_digest
import os
from pathlib import Path
import shutil
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile


VERSION = "8.1.2"
ARCHIVE = f"ffmpeg-{VERSION}-essentials_build"
SHA256 = "db580001caa24ac104c8cb856cd113a87b0a443f7bdf47d8c12b1d740584a2ec"
ARCHIVE_BYTES = 109728040
URLS = (f"https://github.com/GyanD/codexffmpeg/releases/download/{VERSION}/{ARCHIVE}.zip",)
FILES = {
    "bin/ffmpeg.exe": "1326dde4c84ff1f96fe6b8916c5bed29e163e9b5dccf995f6f3db069d143ec5e",
    "bin/ffprobe.exe": "b49ccc7c6547b141ad5a2f6ec69cc04323d7133d7704d70b331b904c63eecb07",
    "LICENSE": "8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903",
    "README.txt": "9172433fb251059a58d2ff11ba8c6132e04819136ed96e809563911ff0d13816",
}
CHUNK = 256 * 1024
CONNECT = 45          # seconds to get response headers (name lookup, connect, TLS, redirect)
STALL = 45            # seconds without a byte before an attempt is given up
ATTEMPTS = 4
DEADLINE = 20 * 60    # seconds for the whole download
JUDGE_AFTER = 120     # seconds before the speed decides whether the deadline can be met
REPORT_EVERY = 5      # seconds between progress lines
RETRY_PAUSE = 2       # seconds before the next attempt, times the attempt number (at most 10)
LOG_FILE = Path(__file__).resolve().with_name("install-ffmpeg.log")


class Failed(Exception):
    """The FFmpeg step did not finish; the message says why in a sentence."""


def say(message):
    """A progress line for whoever runs this (the installer window or the 运行环境 page); replaced by callers."""
    if os.name == "nt":
        # NSIS nsExec reads its child process output in the Windows ANSI code page (936 on Chinese Windows).
        sys.stdout.buffer.write((message + "\r\n").encode("mbcs", errors="replace"))
        sys.stdout.buffer.flush()
    else:
        print(message, flush=True)


def log(message, show=True):
    try:
        with LOG_FILE.open("a", encoding="utf-8") as out:
            out.write(time.strftime("%Y-%m-%d %H:%M:%S ") + message + "\n")
    except OSError:
        pass
    if show:
        say(message)


def file_hash(path):
    with Path(path).open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def stamped(target):
    stamp = target / ".source-sha256"
    try:
        return stamp.read_text(encoding="ascii") == SHA256 and all((target / name).is_file() for name in FILES)
    except OSError:
        return False


def verified_copy(folder):
    """True when folder holds exactly this build's files (each checked by SHA-256)."""
    try:
        return all((folder / name).is_file() and (folder / name).stat().st_size and file_hash(folder / name) == digest
                   for name, digest in FILES.items())
    except OSError:
        return False


def default_copies(target):
    """Other places on this computer that may hold the same build."""
    found = []
    base = os.environ.get("LOCALAPPDATA")
    if base:
        found += sorted(Path(base, "Programs", "VideoWorkbench").glob("*/runtime/ffmpeg"), reverse=True)
        found.append(Path(base, "VideoWorkbench", ".workbench", "runtime", "ffmpeg"))
    home = os.environ.get("VIDEO_WORKBENCH_HOME")
    if home:
        found.append(Path(home, ".workbench", "runtime", "ffmpeg"))
    target = os.path.normcase(os.path.abspath(target))
    return [folder for folder in found if os.path.normcase(os.path.abspath(folder)) != target]


def default_archives(folders=()):
    names = [Path(folder) / f"{ARCHIVE}.zip" for folder in folders if folder]
    downloads = Path.home() / "Downloads"
    names.append(downloads / f"{ARCHIVE}.zip")
    return names


def place(files, target):
    """files: {name: source path}. Copy into target through a temporary name, check, then write the stamp."""
    (target / "bin").mkdir(parents=True, exist_ok=True)
    for name, source in files.items():
        partial = target / (name + ".partial")
        shutil.copyfile(source, partial)
        if file_hash(partial) != FILES[name]:
            partial.unlink(missing_ok=True)
            raise Failed(f"复制后的 {name} 校验不一致。")
        os.replace(partial, target / name)
    (target / ".source-sha256").write_text(SHA256, encoding="ascii")


def unpack(archive, target):
    scratch = target.parent / f"ffmpeg-unpack-{os.getpid()}"
    try:
        with ZipFile(archive) as package:
            for name in FILES:
                package.extract(f"{ARCHIVE}/{name}", scratch)
        place({name: scratch / ARCHIVE / name for name in FILES}, target)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def archive_ok(path):
    try:
        return path.is_file() and path.stat().st_size == ARCHIVE_BYTES and file_hash(path) == SHA256
    except OSError:
        return False


# ---------- download ----------
class Attempt:
    """One request in a worker thread; the caller watches it and can abandon it at any time.

    Bytes are appended to `part` only while the attempt is not abandoned (checked under the lock), so a worker that
    wakes up after being given up never writes into the file the next attempt resumes."""

    def __init__(self, url, part, opener=urlopen):
        self.url, self.part, self.opener = url, part, opener
        self.lock = threading.Lock()
        self.phase = "connecting"
        self.detail = ""
        self.error = None
        self.done = False
        self.abandoned = False
        self.received = 0
        self.logged = False
        self.last_byte = time.monotonic()
        self.started = time.monotonic()
        self.thread = threading.Thread(target=self.run, name="ffmpeg-download", daemon=True)

    def abandon(self):
        with self.lock:
            self.abandoned = True

    def run(self):
        try:
            have = self.part.stat().st_size if self.part.exists() else 0
            headers = {"User-Agent": "video-workbench-installer", **({"Range": f"bytes={have}-"} if have else {})}
            with self.opener(Request(self.url, headers=headers), timeout=STALL) as response:
                status = getattr(response, "status", 200)
                final = urlsplit(response.geturl()).hostname or ""
                length = response.headers.get("Content-Length", "?")
                if have and status != 206:
                    have = 0     # the server ignored Range: start over
                with self.lock:
                    if self.abandoned:
                        return
                    self.phase = "reading"
                    self.detail = f"HTTP {status}, {final}, {length} bytes" + (f" from byte {have}" if have else "")
                    self.last_byte = time.monotonic()
                mode = "ab" if have else "wb"
                with self.part.open(mode) as stream:
                    while True:
                        chunk = response.read(CHUNK)
                        if not chunk:
                            break
                        with self.lock:
                            if self.abandoned:
                                return
                            if have + self.received + len(chunk) > ARCHIVE_BYTES:
                                raise Failed("下载的文件比应有的大。")
                            stream.write(chunk)
                            self.received += len(chunk)
                            self.last_byte = time.monotonic()
            if have + self.received < ARCHIVE_BYTES:
                # The server closed the connection early; the next attempt resumes from here.
                self.error = f"connection closed at byte {have + self.received} of {ARCHIVE_BYTES}"
                return
            with self.lock:
                self.done = True
        except HTTPError as error:
            if error.code == 416 and self.part.exists() and self.part.stat().st_size == ARCHIVE_BYTES:
                with self.lock:
                    self.done = True     # already complete
                return
            if error.code == 416:
                with self.lock:
                    if not self.abandoned:
                        self.part.unlink(missing_ok=True)     # a partial file the server does not recognise: start over
            self.error = f"HTTP {error.code}"
        except TimeoutError:
            self.error = f"no data for {STALL} s" if self.phase == "reading" else f"no response within {STALL} s"
        except Exception as error:  # noqa: BLE001 - the watcher reports it
            self.error = f"{type(error).__name__}: {error}"


def download(part, urls=None, opener=urlopen):
    """Download into part (resuming what is there) within the limits above. Raises Failed with the reason."""
    urls = urls or URLS
    clock = time.monotonic
    begin = clock()
    last_report = 0
    attempt_no = 0
    reasons = []
    while attempt_no < ATTEMPTS * len(urls):
        url = urls[attempt_no % len(urls)]
        attempt_no += 1
        start_size = part.stat().st_size if part.exists() else 0
        if start_size == ARCHIVE_BYTES:
            return
        if start_size > ARCHIVE_BYTES:
            part.unlink()
            start_size = 0
        attempt = Attempt(url, part, opener)
        log(f"Attempt {attempt_no}: {url}" + (f" (resuming at {start_size // 1048576} MiB)" if start_size else ""))
        attempt.thread.start()
        while True:
            time.sleep(0.2)
            now = clock()
            with attempt.lock:
                phase, done, error, received, since = attempt.phase, attempt.done, attempt.error, attempt.received, attempt.last_byte
            have = start_size + received
            if phase == "reading" and not attempt.logged:
                attempt.logged = True
                log(f"Connected: {attempt.detail}")
            if done:
                log(f"Downloaded {have // 1048576} MiB in {int(now - begin)} s.")
                return
            if error:
                reasons.append(f"第 {attempt_no} 次：{error}")
                log(f"Attempt {attempt_no} failed while {phase}: {error}")
                break
            if phase == "connecting" and now - attempt.started > CONNECT:
                attempt.abandon()
                reasons.append(f"第 {attempt_no} 次：{CONNECT} 秒内没连上")
                log(f"Attempt {attempt_no}: no response within {CONNECT} s (name lookup, connection or TLS), giving up this attempt.")
                break
            if phase == "reading" and now - since > STALL:
                attempt.abandon()
                reasons.append(f"第 {attempt_no} 次：{STALL} 秒没有收到数据")
                log(f"Attempt {attempt_no}: no data for {STALL} s at {have // 1048576} MiB, giving up this attempt.")
                break
            elapsed = now - begin
            if elapsed > DEADLINE:
                attempt.abandon()
                log(f"Gave up after {int(elapsed)} s at {have // 1048576} of {ARCHIVE_BYTES // 1048576} MiB.")
                raise Failed(f"FFmpeg 在 {DEADLINE // 60} 分钟内没下载完（{have // 1048576}/{ARCHIVE_BYTES // 1048576} MB）。")
            if now - last_report >= REPORT_EVERY and phase == "reading":
                last_report = now
                speed = received / max(now - attempt.started, 0.001)
                log(f"FFmpeg download: {have * 100 // ARCHIVE_BYTES}% ({have // 1048576}/{ARCHIVE_BYTES // 1048576} MiB, {speed / 1024:.0f} KB/s)")
                left = (ARCHIVE_BYTES - have) / max(speed, 1)
                if elapsed > JUDGE_AFTER and elapsed + left > DEADLINE * 1.5:
                    attempt.abandon()
                    log(f"At {speed / 1024:.0f} KB/s the rest needs about {int(left // 60)} more minutes, over the {DEADLINE // 60}-minute limit; giving up.")
                    raise Failed(f"网速太慢（约 {speed / 1024:.0f} KB/s），FFmpeg 预计还要 {int(left // 60)} 分钟才能下完。")
        time.sleep(min(RETRY_PAUSE * attempt_no, 10))
    raise Failed("FFmpeg 下载没成功：" + "；".join(reasons[-3:]))


def install(target, archive_folders=(), copies=None):
    """Make target hold the build. Raises Failed (or OSError) with the reason."""
    target = Path(target)
    target.mkdir(parents=True, exist_ok=True)
    if stamped(target):
        log(f"FFmpeg {VERSION} is already installed.")
        return "already"
    for folder in default_copies(target) if copies is None else copies:
        if verified_copy(Path(folder)):
            log(f"Using the same FFmpeg {VERSION} files from {folder} (each file SHA-256 checked).")
            place({name: Path(folder) / name for name in FILES}, target)
            log(f"FFmpeg {VERSION} and FFprobe are ready.")
            return "copied"
    for archive in default_archives(archive_folders):
        if archive.is_file():
            log(f"Found {archive}, checking it...")
            if archive_ok(archive):
                unpack(archive, target)
                log(f"FFmpeg {VERSION} and FFprobe are ready (from {archive}).")
                return "archive"
            log(f"{archive} is not the expected file (size or SHA-256 differs), ignoring it.")
    part = target.parent / f"ffmpeg-{SHA256[:12]}.zip.part"
    log(f"Downloading FFmpeg {VERSION} ({ARCHIVE_BYTES // 1048576} MiB). Log: {LOG_FILE}")
    download(part)
    if not archive_ok(part):
        part.unlink(missing_ok=True)
        raise Failed("下载的 FFmpeg 校验不一致（SHA-256），已删除，请重试。")
    log("FFmpeg archive SHA-256 verified.")
    try:
        unpack(part, target)
    finally:
        part.unlink(missing_ok=True)
    log(f"FFmpeg {VERSION} and FFprobe are ready.")
    return "downloaded"


def main(argv):
    folders = [argv[argv.index("--archive-folder") + 1]] if "--archive-folder" in argv else []
    log(f"FFmpeg step started (Python {sys.version.split()[0]}).", show=False)
    try:
        install(Path(__file__).resolve().parent / "runtime" / "ffmpeg", folders)
    except (Failed, OSError, KeyError, BadZipFile) as error:
        log(f"FFmpeg setup failed: {error}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
