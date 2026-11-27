from __future__ import annotations

from array import array
import base64
from collections import defaultdict, deque
from dataclasses import dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import time
import uuid
import wave

from . import minimax_voice, options


ROOT = Path(__file__).resolve().parent.parent
DATA_HOME = Path(os.environ.get("VIDEO_WORKBENCH_HOME") or (
    Path(os.environ["LOCALAPPDATA"]) / "VideoWorkbench" if (ROOT / ".release").is_file() else ROOT
)).expanduser().resolve()
STATE = DATA_HOME / ".workbench"
OUTPUT = DATA_HOME / "output" / "workbench"
DEMO = ROOT / "output" / "cnc-lathe-trial"
FPS = 30
SAMPLE_RATE = 48_000
SAMPLES_PER_FRAME = SAMPLE_RATE // FPS
VIDEO_TYPES = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".wmv"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
DEFAULT_VOICE = "minimax"
EDGE_VOICE = "zh-CN-YunyangNeural"
VOICE_OPTIONS = {"minimax": minimax_voice.LABEL, "windows": "Windows 本机语音", "edge": "Edge 在线语音（免费）"}

DEMO_TAGS = (
    "买数控车床，能不能做，开场",
    "刀具，切屑，切削",
    "量具，外径，关键尺寸",
    "实测值，图纸公差，合格，表盘",
    "约试切，准备，零件图，材料，公差要求",
)


def run(*args, timeout=120, env=None, input_text=None, cwd=None) -> str:
    try:
        result = subprocess.run(
            [str(arg) for arg in args], capture_output=True, encoding="utf-8", errors="replace",
            timeout=timeout, creationflags=NO_WINDOW, env=env, input=input_text, cwd=cwd,
        )
    except FileNotFoundError as error:
        raise ValueError(f"找不到 {args[0]}，请确认它已安装。") from error
    except subprocess.TimeoutExpired as error:
        raise ValueError(f"{args[0]} 处理超时，请检查素材后重试。") from error
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise ValueError(f"{args[0]} 处理失败\n{detail[-1500:]}")
    return result.stdout.strip()


def run_bytes(*args, timeout=120) -> bytes:
    """Like run(), for tools whose output is binary data on stdout."""
    try:
        result = subprocess.run([str(arg) for arg in args], capture_output=True, timeout=timeout,
                                creationflags=NO_WINDOW)
    except FileNotFoundError as error:
        raise ValueError(f"找不到 {args[0]}，请确认它已安装。") from error
    except subprocess.TimeoutExpired as error:
        raise ValueError(f"{args[0]} 处理超时，请检查素材后重试。") from error
    if result.returncode:
        raise ValueError(f"{args[0]} 处理失败\n{result.stderr.decode('utf-8', 'replace')[-1500:]}")
    return result.stdout


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    # A distinct file allows unrelated project operations to complete independently.
    temporary = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        write_json(temporary, value)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def load_session():
    path = STATE / "project.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"title": "短视频项目", "assets": [], "rows": [], "draft_root": ""}


def clip_info(path, tags=""):
    path = Path(path).resolve(strict=True)
    if path.suffix.lower() not in VIDEO_TYPES:
        raise ValueError(f"请选择常见的视频文件：{path.name}")
    info = json.loads(run(
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=codec_type,duration:format=duration", "-of", "json", path,
    ))
    streams = info.get("streams", [])
    if not streams:
        raise ValueError(f"素材没有可读取的视频画面：{path.name}")
    raw_duration = streams[0].get("duration", info.get("format", {}).get("duration", 0))
    if raw_duration == "N/A":
        raw_duration = info.get("format", {}).get("duration", 0)
    seconds = float(raw_duration)
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError(f"无法读取素材时长：{path.name}")
    return {"path": str(path), "name": path.name, "seconds": seconds, "tags": tags}


def thumbnail(asset):
    path = Path(asset["path"])
    stat = path.stat()
    key = hashlib.sha256(f"{path}:{stat.st_size}:{stat.st_mtime_ns}".encode()).hexdigest()[:18]
    image = STATE / "thumbs" / (key + ".png")
    if not image.is_file():
        image.parent.mkdir(parents=True, exist_ok=True)
        run(
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-ss", min(1, asset["seconds"] / 3), "-i", path, "-frames:v", "1",
            "-vf", "scale=260:174:force_original_aspect_ratio=decrease,pad=260:174:(ow-iw)/2:(oh-ih)/2:color=0x102323",
            "-threads", "1", image, timeout=20,
        )
    return image


def parse_copy(text):
    sentences = [
        part.strip()
        for line in text.splitlines()
        for part in re.split(r"(?<=[。！？!?])\s*(?=[^」』”\"）)])", line.strip())
        if part.strip()
    ]
    if not sentences:
        raise ValueError("请先输入或导入文案。")
    if len(sentences) > 40 or any(len(line) > 160 for line in sentences):
        raise ValueError("请将文案写成 40 句以内，每句最多 160 个字。")
    return sentences


def read_copy(path):
    raw = Path(path).read_bytes()
    if len(raw) > 64 * 1024:
        raise ValueError("文案文件过大，请导入 64 KB 以内的纯文本。")
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("无法读取文案，请保存为 UTF-8 文本后重新导入。")


def apply_copy(project, text):
    old_rows = defaultdict(deque)
    for row in project["rows"]:
        old_rows[row["line"]].append(row)
    project["rows"] = [
        old_rows[line].popleft() if old_rows[line] else {"line": line, "asset": "", "caption": ""}
        for line in parse_copy(text)
    ]


def load_demo():
    assets = sorted((DEMO / "剪映素材").glob("*.mp4"))
    captions = [
        "\n".join(block.splitlines()[2:])
        for block in re.split(r"\n\s*\n", (DEMO / "数控车床试切_字幕.srt").read_text(encoding="utf-8-sig").strip())
    ]
    if len(assets) != len(DEMO_TAGS) or len(captions) != len(DEMO_TAGS):
        raise ValueError("原样片不完整，需要五段剪映素材和对应的字幕文件。")
    return {
        "title": "数控车床试切",
        "assets": [clip_info(path, tags) for path, tags in zip(assets, DEMO_TAGS)],
        "rows": [{"line": caption.replace("\n", ""), "caption": caption, "asset": ""} for caption in captions],
    }


def file_revision(path):
    stat = Path(path).stat()
    return [stat.st_size, stat.st_mtime_ns]


def visual_labels(asset):
    result = asset.get("visual_labels")
    if result:
        try:
            if result["revision"] == file_revision(asset["path"]):
                return result
        except OSError:
            pass
    return None


def effective_tags(asset, visual):
    if asset["tags"] or asset.get("tags_reviewed"):
        return asset["tags"]
    return "，".join(visual["tags"]) if visual else ""


def auto_match(project):
    candidates = []
    for asset in project["assets"]:
        if asset.get("source_only") or not Path(asset["path"]).is_file():
            continue
        text = effective_tags(asset, visual_labels(asset)).casefold()
        tags = set(re.split(r"[,，、；;|\s]+", text))
        if not asset.get("origin"):
            tags.update(re.findall(r"[^\W\d_]+", Path(asset["name"]).stem.casefold()))
        candidates.append((asset["path"], {tag for tag in tags if len(tag) >= 2}))
    for row in project["rows"]:
        if row["asset"]:
            continue
        text = row["line"].casefold()
        scores = []
        for path, tags in candidates:
            score = sum(len(tag) ** 2 for tag in tags if tag in text)
            scores.append((score, path))
        scores.sort(reverse=True)
        if scores and scores[0][0] > 0 and (len(scores) == 1 or scores[0][0] > scores[1][0]):
            row["asset"] = scores[0][1]
            row.pop("match_reason", None)
    return sum(bool(row["asset"]) for row in project["rows"])


def checked_rows(project):
    assets = {asset["path"]: asset for asset in project["assets"]}
    if not project["rows"]:
        raise ValueError("先导入或输入文案。")
    result = []
    for index, row in enumerate(project["rows"], 1):
        if row["asset"] not in assets:
            raise ValueError(f"第 {index} 句还没有镜头，请先匹配或手动选片。")
        asset = assets[row["asset"]]
        if not Path(asset["path"]).is_file():
            raise ValueError(f"第 {index} 句的素材已移动：{asset['name']}")
        result.append((row, asset))
    return result


def format_caption(line):
    lines = []
    while len(line) > 15:
        stops = [index + 1 for index, char in enumerate(line[:15]) if char in "，、；： ,"]
        split = stops[-1] if stops and stops[-1] >= 6 else 15
        lines.append(line[:split])
        line = line[split:].lstrip()
    return "\n".join(lines + [line])


def srt_timestamp(frames):
    seconds, millis = divmod(round(frames * 1000 / FPS), 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02},{millis:03}"


def micros(frames):
    return round(frames * 1_000_000 / FPS)


@dataclass(frozen=True)
class Cut:
    asset: dict
    line: str
    caption: str
    start: int
    end: int
    freeze: int
    caption_start: int
    caption_end: int


def voice_provider(project):
    value = project.get("voice_provider")
    return value if value in VOICE_OPTIONS else DEFAULT_VOICE


def digest(data):
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def file_hash(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def fallback_voice():
    return "windows" if os.name == "nt" else "edge"


def voice_profile(provider):
    speed = options.get().voice_speed
    # The rate is part of the profile only when it is not the normal one, so voices recorded before the setting
    # existed are still reused.
    rate = [round(speed, 2)] if abs(speed - 1) > 0.001 else []
    if provider == "minimax":
        return [provider, minimax_voice.VOICE_ID, minimax_voice.MODEL, SAMPLE_RATE, *rate]
    if provider == "edge":
        return [provider, options.get().edge_voice, SAMPLE_RATE, *rate]
    return [provider, file_hash(ROOT / "workbench" / "voice.ps1"), SAMPLE_RATE, *rate]


def edge_rate(speed):
    """Edge read-aloud takes the rate as a percentage change, e.g. "+20%"."""
    return f"{round((min(2.0, max(0.5, speed)) - 1) * 100):+d}%"


def windows_rate(speed):
    """System.Speech takes -10..10; +10 is roughly three times as fast and -10 a third, so the scale is logarithmic."""
    return max(-10, min(10, round(math.log(min(2.0, max(0.5, speed)), 3) * 10)))


def signature(project):
    pairs = checked_rows(project)
    return digest({
        "title": project["title"], "voice": voice_profile(voice_provider(project)),
        "rows": [[row["line"], row.get("caption") or format_caption(row["line"]), row.get("copy_review"),
                  asset["path"], asset.get("origin"), file_revision(asset["path"])] for row, asset in pairs],
    })


def synthesize_windows(requests, scratch):
    if os.name != "nt":
        raise ValueError("Windows 本机语音只能在 Windows 上用。")
    job = scratch / "voice-request.json"
    write_json(job, {"items": requests, "rate": windows_rate(options.get().voice_speed)})
    script = (ROOT / "workbench" / "voice.ps1").read_text(encoding="utf-8-sig")
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    shell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    return run(
        shell, "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded,
        env={**os.environ, "VIDEO_FACTORY_VOICE_JOB": str(job)}, timeout=180,
    )


def synthesize_minimax(requests, scratch, progress):
    key = minimax_voice.load_key()
    if not key:
        raise ValueError("请先点「配置 MiniMax Key」，或在配音菜单选择 Windows 本机语音。")
    source = scratch / "minimax-source.wav"
    for index, request in enumerate(requests, 1):
        progress(f"MiniMax 正在合成第 {index}/{len(requests)} 句（沉稳高管）…")
        try:
            source.write_bytes(minimax_voice.synthesize(request["text"], key, options.get().voice_speed))
            run("ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", source,
                "-ac", "1", "-ar", SAMPLE_RATE, "-c:a", "pcm_s16le", request["path"], timeout=30)
        except ValueError as error:
            raise ValueError(f"第 {index} 句配音失败。{error}") from None
    return minimax_voice.LABEL


def synthesize_edge(requests, scratch, progress):
    """Microsoft Edge read-aloud voices: free, online, sends only the narration text."""
    try:
        import asyncio
        import edge_tts
    except ImportError:
        raise ValueError("Edge 在线语音需要 edge-tts 组件，请在配音菜单换用其他音色。") from None
    source = scratch / "edge-source.mp3"
    for index, request in enumerate(requests, 1):
        progress(f"Edge 在线语音正在合成第 {index}/{len(requests)} 句…")
        try:
            asyncio.run(edge_tts.Communicate(request["text"], options.get().edge_voice,
                                             rate=edge_rate(options.get().voice_speed)).save(str(source)))
            run("ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", source,
                "-ac", "1", "-ar", SAMPLE_RATE, "-c:a", "pcm_s16le", request["path"], timeout=30)
        except Exception as error:
            raise ValueError(f"第 {index} 句配音失败，请检查网络后重试。{error}") from None
    return VOICE_OPTIONS["edge"]


def wav_length(path):
    try:
        with wave.open(str(path), "rb") as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) == (1, 2, SAMPLE_RATE):
                return audio.getnframes()
    except (OSError, EOFError, wave.Error):
        pass
    return 0


def cached_speech(pairs, profile, scratch, progress):
    provider = profile[0]
    folder = STATE / "speech"
    folder.mkdir(parents=True, exist_ok=True)
    requests, missing = [], {}
    for row, _ in pairs:
        text = row["line"]
        target = folder / (digest([profile, text]) + ".wav")
        requests.append({"text": text, "path": str(target)})
        if target not in missing and not wav_length(target):
            missing[target] = {"text": text, "path": str(scratch / f"speech-{len(missing):02}.wav")}
    jobs = list(missing.values())
    voice = VOICE_OPTIONS[provider]
    if jobs:
        try:
            if provider == "minimax":
                voice = synthesize_minimax(jobs, scratch, progress)
            elif provider == "edge":
                voice = synthesize_edge(jobs, scratch, progress)
            else:
                progress(f"Windows 本机语音正在合成 {len(jobs)} 句新旁白…")
                voice = synthesize_windows(jobs, scratch)
        except ValueError as error:
            raise VoiceError(str(error)) from None
        for target, request in missing.items():
            path = Path(request["path"])
            if not wav_length(path):
                raise ValueError("新合成的旁白不是可用的 WAV 文件。")
            path.replace(target)
    else:
        progress("沿用已合成的逐句旁白…")
    return requests, len(jobs), voice


def assemble_narration(pairs, requests, narrator, cloud_voice):
    cuts = []
    cursor = 0
    block = SAMPLE_RATE // 100
    with wave.open(str(narrator), "wb") as output:
        output.setparams((1, 2, SAMPLE_RATE, 0, "NONE", "not compressed"))
        for index, ((row, asset), request) in enumerate(zip(pairs, requests), 1):
            with wave.open(request["path"], "rb") as source:
                pcm = source.readframes(source.getnframes())
            samples = array("h")
            samples.frombytes(pcm)
            end = next((stop for stop in range(len(samples), 0, -block)
                        if max(map(abs, samples[max(0, stop - block):stop])) > 180), 0)
            if not end:
                raise ValueError(f"第 {index} 句旁白没有可听声音。")
            source_frames = max(1, round(asset["seconds"] * FPS))
            clip_start = 0
            if cloud_voice:
                first = next((start for start in range(0, end, block)
                              if max(map(abs, samples[start:start + block])) > 180), 0)
                clip_start = max(0, first - 2 * block)
                clip_end = min(end + 8 * block, len(samples))
                leading = 13 * block
                trailing = 32 * block if index == len(pairs) else 21 * block
                duration = math.ceil((leading + clip_end - clip_start + trailing) / SAMPLES_PER_FRAME)
                caption_start = cursor + max(0, (leading + first - clip_start) // SAMPLES_PER_FRAME - 2)
                caption_end = min(cursor + duration, cursor + math.ceil(
                    (leading + end - clip_start + 17 * block) / SAMPLES_PER_FRAME))
            else:
                clip_end = min(end + 13 * block, len(samples))
                leading = 14 * block
                duration = max(math.ceil((leading + clip_end + 12 * block) / SAMPLES_PER_FRAME),
                               min(source_frames, FPS * 6))
                caption_start, caption_end = cursor, cursor + duration
            output.writeframes(bytes(2 * leading))
            output.writeframes(pcm[clip_start * 2:clip_end * 2])
            output.writeframes(bytes(2 * (duration * SAMPLES_PER_FRAME - leading - clip_end + clip_start)))
            cuts.append(Cut(asset, row["line"], row.get("caption") or format_caption(row["line"]),
                            cursor, cursor + duration, max(duration - source_frames, 0), caption_start, caption_end))
            cursor += duration
    return cuts, cursor


def earlier_runs(project, previous_folder):
    last = (project.get("last_draft") or {}).get("output")
    for folder in dict.fromkeys(Path(path) for path in (previous_folder, last) if path):
        try:
            manifest = json.loads((folder / "制作清单.json").read_text(encoding="utf-8-sig"))
            if manifest.get("production") and manifest["fps"] == FPS:
                yield folder, manifest
        except (OSError, ValueError, KeyError):
            continue


def same_narration(pairs, voice_key, runs):
    for folder, manifest in runs:
        production = manifest["production"]
        if production.get("voice_key") != voice_key:
            continue
        records = manifest["clips"]
        if [item["text"] for item in records] != [row["line"] for row, _ in pairs]:
            continue
        cursor = 0
        cuts = []
        for (row, asset), item in zip(pairs, records, strict=True):
            start, end = item["start_frame"], item["end_frame"]
            subtitle_start, subtitle_end = item["caption_start_frame"], item["caption_end_frame"]
            if start != cursor or not start <= subtitle_start < subtitle_end <= end:
                break
            cuts.append(Cut(asset, row["line"], row.get("caption") or format_caption(row["line"]), start, end,
                            max(end - start - max(1, round(asset["seconds"] * FPS)), 0),
                            subtitle_start, subtitle_end))
            cursor = end
        audio = folder / "旁白.wav"
        if (len(cuts) == len(pairs) and wav_length(audio) == cursor * SAMPLES_PER_FRAME
                and file_hash(audio) == production.get("audio_hash")):
            return folder, manifest, cuts, cursor
    return None


class DurationError(ValueError):
    """The narration cannot be fitted into the asked length."""


class VoiceError(ValueError):
    """The chosen voice service could not read the narration; another voice may."""


def fit_duration(cuts, frames, audio, bounds):
    lower, upper = bounds
    seconds = frames / FPS
    if lower <= seconds <= upper:
        return cuts, frames
    # Nudge narration tempo only when necessary, preserving caption and cut alignment.
    target = round((lower + 1 if seconds < lower else upper - 1) * FPS)
    tempo = frames / target
    if not 0.80 <= tempo <= 1.25:
        raise DurationError(f"自动文案的配音时长偏离 {lower:g}–{upper:g} 秒。请用一句话聚焦一个主题后重新生成。")
    staged = audio.with_name("旁白调速.wav")
    run("ffmpeg", "-v", "error", "-y", "-i", audio,
        "-af", f"atempo={tempo:.8f},apad,atrim=end_sample={target * SAMPLES_PER_FRAME}", staged)
    staged.replace(audio)

    def scale(frame):
        return round(frame * target / frames)

    fitted = [Cut(cut.asset, cut.line, cut.caption, scale(cut.start), scale(cut.end),
                  max(0, scale(cut.end) - scale(cut.start) - round(cut.asset["seconds"] * FPS)),
                  scale(cut.caption_start), max(scale(cut.caption_start) + 1, scale(cut.caption_end)))
              for cut in cuts]
    return fitted, target


def prepare(project, progress, previous_folder=None, *, duration_bounds=None):
    pairs = checked_rows(project)
    provider = voice_provider(project)
    profile = voice_profile(provider)
    voice_key = digest([profile, [row["line"] for row, _ in pairs]])
    subtitle_key = digest([row.get("caption") or format_caption(row["line"]) for row, _ in pairs])
    stamp = signature(project)
    earlier = list(earlier_runs(project, previous_folder))
    reusable = same_narration(pairs, voice_key, earlier)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    run_dir = OUTPUT / (time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:5])
    with TemporaryDirectory(prefix=".voice-", dir=OUTPUT) as temporary:
        scratch = Path(temporary)
        stage = scratch / "prepared"
        stage.mkdir()
        audio, subtitles = stage / "旁白.wav", stage / "字幕.srt"
        reuse = {"narration": "", "subtitles": "", "speech_synthesized": 0}
        if reusable:
            folder, previous, cuts, frames = reusable
            voice = previous["voice"]
            previous = previous["production"]
            shutil.copyfile(folder / audio.name, audio)
            reuse["narration"] = folder.name
            old_srt = folder / subtitles.name
            if (previous.get("subtitle_key") == subtitle_key and old_srt.is_file()
                    and file_hash(old_srt) == previous.get("subtitle_hash")):
                shutil.copyfile(old_srt, subtitles)
                reuse["subtitles"] = folder.name
            progress("沿用上一版的旁白与时间轴…")
        else:
            requests, reuse["speech_synthesized"], voice = cached_speech(pairs, profile, scratch, progress)
            progress("正在对齐镜头和字幕…")
            cuts, frames = assemble_narration(pairs, requests, audio, provider != "windows")
        if duration_bounds and not duration_bounds[0] <= frames / FPS <= duration_bounds[1]:
            cuts, frames = fit_duration(cuts, frames, audio, duration_bounds)
            subtitles.unlink(missing_ok=True)
            reuse["narration"] = reuse["subtitles"] = ""
        if not subtitles.is_file():
            srt = "\n\n".join(
                f"{i}\n{srt_timestamp(cut.caption_start)} --> {srt_timestamp(cut.caption_end)}\n{cut.caption}"
                for i, cut in enumerate(cuts, 1)
            )
            subtitles.write_text(srt + "\n", encoding="utf-8-sig")
        manifest = {
            "project": project["title"], "voice": voice, "voice_provider": provider, "fps": FPS,
            "duration": frames / FPS,
            "clips": [manifest_clip(cut, row) for cut, (row, _) in zip(cuts, pairs, strict=True)],
            "production": {"signature": stamp, "voice_key": voice_key, "subtitle_key": subtitle_key,
                           "audio_hash": file_hash(audio), "subtitle_hash": file_hash(subtitles), "reuse": reuse},
        }
        if provider == "minimax":
            manifest.update(voice_id=minimax_voice.VOICE_ID, voice_model=minimax_voice.MODEL)
        write_json(stage / "制作清单.json", manifest)
        stage.rename(run_dir)
    return {"folder": run_dir, "audio": run_dir / "旁白.wav", "cuts": cuts, "frames": frames, "voice": voice,
            "signature": stamp, "previous": earlier}


def manifest_clip(cut, row):
    record = {"text": cut.line, "source": cut.asset["path"], "source_start": 0,
              "start_frame": cut.start, "end_frame": cut.end, "hold_frames": cut.freeze,
              "caption": cut.caption,
              "caption_start_frame": cut.caption_start, "caption_end_frame": cut.caption_end,
              "video_key": digest(["vertical-1080-v2", cut.asset["path"], file_revision(cut.asset["path"]),
                                   cut.end - cut.start])}
    if origin := cut.asset.get("origin"):
        used_frames = cut.end - cut.start - cut.freeze
        used_end = min(origin["end_ms"], origin["start_ms"] + round(used_frames * 1000 / FPS))
        record.update(clip_name=cut.asset["name"], origin=origin,
                      original_used_start_ms=origin["start_ms"], original_used_end_ms=used_end)
    if "copy_review" in row:
        record["copy_review"] = row["copy_review"]
    return record


def default_draft_root():
    return Path(os.environ["LOCALAPPDATA"]) / "JianyingPro" / "User Data" / "Projects" / "com.lveditor.draft"


def editor_running():
    tasks = run("tasklist.exe", "/FI", "IMAGENAME eq JianyingPro.exe", "/FO", "CSV", "/NH", timeout=15)
    return '"jianyingpro.exe"' in tasks.casefold()


def known_editor():
    choices = [os.environ.get("VIDEO_WORKBENCH_JIANYING_EXE"), shutil.which("JianyingPro.exe")]
    custom = STATE / "editor-path.txt"
    if custom.is_file():
        choices.insert(0, custom.read_text(encoding="utf-8-sig").strip())
    install = Path(os.environ["LOCALAPPDATA"]) / "JianyingPro"
    choices.extend((install / "Apps" / "JianyingPro.exe", install / "JianyingPro.exe"))
    found = next((Path(path) for path in choices if path and Path(path).is_file()
                  and Path(path).name.casefold() == "jianyingpro.exe"), None)
    if found:
        return found
    for directory in editor_install_directories():
        for relative in ("JianyingPro.exe", "Apps/JianyingPro.exe"):
            candidate = directory / relative
            if candidate.is_file():
                return candidate
    return None


def editor_install_directories():
    import winreg

    base = r"Software\Microsoft\Windows\CurrentVersion"
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        for view in (winreg.KEY_WOW64_64KEY, winreg.KEY_WOW64_32KEY):
            access = winreg.KEY_READ | view
            try:
                with winreg.OpenKey(hive, base + r"\App Paths\JianyingPro.exe", 0, access) as key:
                    executable, _ = winreg.QueryValueEx(key, "")
                    yield Path(os.path.expandvars(executable.strip('"'))).parent
            except OSError:
                pass
            try:
                with winreg.OpenKey(hive, base + r"\Uninstall", 0, access) as uninstall:
                    for index in range(winreg.QueryInfoKey(uninstall)[0]):
                        try:
                            with winreg.OpenKey(uninstall, winreg.EnumKey(uninstall, index), 0, access) as key:
                                name, _ = winreg.QueryValueEx(key, "DisplayName")
                                if "剪映" not in name and "jianyingpro" not in name.casefold():
                                    continue
                                try:
                                    install, _ = winreg.QueryValueEx(key, "InstallLocation")
                                    if install:
                                        yield Path(os.path.expandvars(install.strip('"')))
                                except OSError:
                                    pass
                                icon, _ = winreg.QueryValueEx(key, "DisplayIcon")
                                path = re.sub(r",\s*-?\d+$", "", icon).strip('"')
                                if path:
                                    yield Path(os.path.expandvars(path)).parent
                        except OSError:
                            continue
            except OSError:
                continue


def write_registered_entry(root, entry, output):
    path = root / "root_meta_info.json"
    if path.exists():
        original = path.read_bytes()
        index = json.loads(original.decode("utf-8-sig"))
        (output / ".剪映索引备份.json").write_bytes(original)
    else:
        original = None
        index = {"all_draft_store": []}
    entries = index.setdefault("all_draft_store", [])
    if not isinstance(entries, list):
        raise ValueError("剪映的本地草稿索引格式无法识别。")
    if any(item.get("draft_id") == entry["draft_id"] for item in entries):
        return
    if original != (path.read_bytes() if path.exists() else None):
        raise ValueError("剪映的草稿列表正在变化，稍后重试登记。")
    entries.insert(0, entry)
    atomic_json(path, index)


def render_plates(prepared, progress):
    run_dir = prepared["folder"]
    manifest_path = run_dir / "制作清单.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    old_plates = {
        item["video_key"]: (folder / f"镜头-{index:02}.mp4", item["video_hash"])
        for folder, prior in reversed(prepared["previous"])
        for index, item in enumerate(prior["clips"], 1) if "video_key" in item and "video_hash" in item
    }
    plates, reused_video = [], []
    for index, cut in enumerate(prepared["cuts"], 1):
        progress(f"正在准备镜头 {index}/{len(prepared['cuts'])}…")
        plate = run_dir / f"镜头-{index:02}.mp4"
        item = manifest["clips"][index - 1]
        if item.get("video_hash") and plate.is_file() and file_hash(plate) == item["video_hash"]:
            plates.append(plate)
            reused_video.append(index)
            continue
        previous_plate, expected_hash = old_plates.get(item["video_key"], (None, None))
        if previous_plate and previous_plate.is_file() and file_hash(previous_plate) == expected_hash:
            shutil.copyfile(previous_plate, plate)
            item["video_hash"] = expected_hash
            plates.append(plate)
            reused_video.append(index)
            continue
        frame_count = cut.end - cut.start
        # Keep the original composition and create exact 30 fps clip boundaries.
        # Footage that is not already vertical sits on a blurred copy of itself instead of black bars.
        filters = ("split[full][back];"
                   "[back]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,boxblur=12:2,"
                   "eq=brightness=-0.06,scale=1080:1920,setsar=1[bg];"
                   "[full]scale=1080:1920:force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1[fg];"
                   "[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30,"
                   f"tpad=stop_mode=clone:stop_duration={frame_count / FPS:.6f}")
        run("ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", cut.asset["path"],
            "-filter_complex", filters, "-frames:v", frame_count, "-an", "-threads", 4, "-c:v", "libx264",
            "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", plate, timeout=180)
        item["video_hash"] = file_hash(plate)
        plates.append(plate)
    manifest["production"]["reuse"]["video"] = reused_video
    atomic_json(manifest_path, manifest)
    return plates


def export_draft(project, prepared, root, progress, music=None):
    import pyJianYingDraft as jy

    root = Path(root).expanduser().resolve()
    if not root.is_dir():
        raise ValueError("找不到剪映草稿目录。请先打开剪映一次，或在工作台选择剪映的草稿位置。")
    safe_title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", project["title"]).strip(". ")[:55] or "短视频"
    name = f"{safe_title}｜工作台 {prepared['folder'].name}"
    target = root / name
    run_dir = prepared["folder"]
    receipt = run_dir / "剪映草稿位置.json"
    if target.exists():
        if receipt.is_file():
            previous = json.loads(receipt.read_text(encoding="utf-8"))
            if Path(previous["draft"]) == target:
                return previous
        raise ValueError(f"草稿目录已存在：{target.name}")
    plates = render_plates(prepared, progress)
    progress("正在写入剪映画面、旁白和字幕三轨…")
    # Build outside the visible draft list, then publish the complete folder.
    stage_root = root / ".video-factory-staging"
    stage_root.mkdir(exist_ok=True)
    with TemporaryDirectory(prefix='draft-', dir=stage_root) as temporary:
        staged = Path(temporary) / name
        script = jy.DraftFolder(str(staged.parent)).create_draft(name, 1080, 1920, fps=FPS)
        script.append_tracks([
            jy.TrackSpec(jy.TrackType.video, "画面"),
            jy.TrackSpec(jy.TrackType.text, "字幕"),
            jy.TrackSpec(jy.TrackType.audio, "旁白"),
        ])
        for plate, cut in zip(plates, prepared["cuts"]):
            interval = jy.Timerange(micros(cut.start), micros(cut.end) - micros(cut.start))
            media = jy.VideoMaterial(str(plate), material_name=cut.asset["name"])
            if interval.duration - media.duration > 1000:
                raise ValueError(f"生成的镜头时长不足：{cut.asset['name']}")
            media.duration = max(media.duration, interval.duration)
            script.add_segment(jy.VideoSegment(media, interval, volume=0), "画面")
            caption_interval = jy.Timerange(micros(cut.caption_start),
                                           micros(cut.caption_end) - micros(cut.caption_start))
            caption = jy.TextSegment(
                cut.caption, caption_interval, style=jy.TextStyle(size=11, align=1, bold=True),
                clip_settings=jy.ClipSettings(transform_y=-.5),  # above the platform caption area, as in the MP4
                border=jy.TextBorder(color=(0, 0, 0), width=13.0),
            )
            script.add_segment(caption, "字幕")
        audio = jy.AudioMaterial(str(prepared["audio"]))
        with wave.open(str(prepared["audio"]), "rb") as pcm:
            # The metadata reader rounds to milliseconds. Use the actual WAV sample count.
            audio.duration = round(pcm.getnframes() * 1_000_000 / pcm.getframerate())
        script.add_segment(jy.AudioSegment(audio, jy.Timerange(0, micros(prepared["frames"]))), "旁白")
        if music and Path(music["path"]).is_file():
            # The same track and level as the MP4, on its own track so the editor can swap or move it.
            script.append_tracks([jy.TrackSpec(jy.TrackType.audio, "音乐")])
            song = jy.AudioMaterial(music["path"], material_name=music["name"])
            total, start = micros(prepared["frames"]), 0
            while start < total and song.duration > 0:
                length = min(song.duration, total - start)
                piece = jy.AudioSegment(song, jy.Timerange(start, length), source_timerange=jy.Timerange(0, length),
                                        volume=music["volume"] / 100)
                if start == 0 or start + length >= total:
                    piece.add_fade("0.6s" if start == 0 else 0, "1.2s" if start + length >= total else 0)
                script.add_segment(piece, "音乐")
                start += length
        script.save()
        content_path = staged / "draft_content.json"
        content = json.loads(content_path.read_text(encoding="utf-8"))
        identifier = str(uuid.uuid4()).upper()
        content["id"] = identifier
        content["name"] = name
        for filename in ("draft_content.json", "draft_info.json"):
            write_json(staged / filename, content)
        cover = "draft_cover.jpg"
        run("ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", plates[0],
            "-vf", "scale=320:-2", "-frames:v", 1, "-threads", 1, staged / cover)
        meta_path = staged / "draft_meta_info.json"
        metadata = json.loads(meta_path.read_text(encoding="utf-8"))
        now = time.time_ns() // 1000
        metadata.update(
            draft_id=identifier, draft_name=name, draft_fold_path=target.as_posix(),
            draft_root_path=root.as_posix(), draft_cover=cover, tm_draft_create=now,
            tm_draft_modified=now, tm_duration=micros(prepared["frames"]),
        )
        material_group = next(group for group in metadata["draft_materials"] if group["type"] == 0)
        for mode in ("videos", "audios"):
            for media in content["materials"][mode]:
                path = Path(media["path"])
                material_group["value"].append({
                    "id": media["id"], "type": 0, "file_Path": path.as_posix(), "extra_info": path.name,
                    "metetype": "video" if mode == "videos" else "music",
                    "duration": media["duration"], "width": media.get("width", 0), "height": media.get("height", 0),
                    "create_time": -1, "import_time": -1, "import_time_ms": -1, "item_source": 1, "enter_from": 0,
                    "roughcut_time_range": {"duration": -1, "start": -1},
                    "sub_time_range": {"duration": -1, "start": -1},
                })
        write_json(meta_path, metadata)
        staged.rename(target)
    result = {"name": name, "draft": str(target), "output": str(run_dir),
              "duration": prepared["frames"] / FPS, "registered": False, "warning": "",
              "production_signature": prepared["signature"]}
    try:
        if not editor_running():
            register_existing(result)
    except (ValueError, OSError) as error:
        result["warning"] = str(error)
    atomic_json(receipt, result)
    return result


def register_existing(result):
    target = Path(result["draft"])
    run_dir = Path(result["output"])
    metadata = json.loads((target / "draft_meta_info.json").read_text(encoding="utf-8-sig"))
    entry = {key: metadata[key] for key in (
        "draft_name", "draft_id", "draft_fold_path", "draft_root_path", "tm_duration", "tm_draft_create",
        "tm_draft_modified", "tm_draft_removed", "draft_is_invisible", "draft_new_version", "draft_type",
    )}
    entry.update(draft_json_file=(target / "draft_info.json").as_posix(),
                 draft_cover=(target / "draft_cover.jpg").as_posix(), streaming_edit_draft_ready=True)
    write_registered_entry(target.parent, entry, run_dir)
    result["registered"] = True
    result["warning"] = ""
    atomic_json(run_dir / "剪映草稿位置.json", result)
