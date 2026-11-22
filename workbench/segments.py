"""Create reusable, immutable cuts from source media."""

import hashlib
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from . import pipeline as p


def timecode(milliseconds):
    whole, millis = divmod(milliseconds, 1000)
    minutes, seconds = divmod(whole, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}.{millis:03}"


def parse_time(value):
    parts = value.strip().split(":")
    if (len(parts) > 3 or any(not part.isdecimal() for part in parts[:-1])
            or not re.fullmatch(r"\d+(?:\.\d{1,3})?", parts[-1])):
        raise ValueError("时间请输入秒数或时间码，例如 12.500 或 00:12.500。")
    second, _, fraction = parts[-1].partition(".")
    fields = [int(part) for part in parts[:-1]] + [int(second)]
    if any(part >= 60 for part in fields[1:]):
        raise ValueError("时间码里的分或秒应小于 60。也可以直接输入秒数。")
    seconds = 0
    for field in fields:
        seconds = seconds * 60 + field
    return seconds * 1000 + int(fraction.ljust(3, "0"))


def duration_ms(asset):
    return int(asset["seconds"] * 1000 + 1e-6)


def original(asset):
    source = p.clip_info(asset.get("origin", {}).get("path", asset["path"]))
    source["revision"] = p.file_revision(source["path"])
    return source


def interval(source, start, end):
    start_ms, end_ms = parse_time(start), parse_time(end)
    if not 0 <= start_ms < end_ms <= duration_ms(source):
        raise ValueError(f"区间应在 00:00:00.000 到 {timecode(duration_ms(source))} 内，结束须晚于开始。")
    return start_ms, end_ms


def name_for(origin):
    stem = Path(origin["path"]).stem[:38]
    start = timecode(origin["start_ms"])
    end = timecode(origin["end_ms"])
    return f"{start}–{end} · {stem}"


def cut(source, start_ms, end_ms):
    if not 0 <= start_ms < end_ms <= duration_ms(source):
        raise ValueError("开始和结束时间超出原片范围。")
    path = Path(source["path"])
    revision = p.file_revision(path)
    if source.get("revision", revision) != revision:
        raise ValueError("原片已改变，请重新打开片段区间。")
    origin = {"path": str(path), "start_ms": start_ms, "end_ms": end_ms, "revision": revision}
    key = hashlib.sha256(json.dumps(origin, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    folder = p.STATE / "segments"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{key[:32]}.mp4"
    if not target.is_file():
        with TemporaryDirectory(prefix="cut-", dir=folder) as temporary:
            candidate = Path(temporary) / "clip.mp4"
            p.run(
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
                "-ss", f"{start_ms / 1000:.3f}", "-i", path, "-t", f"{(end_ms - start_ms) / 1000:.3f}",
                "-map", "0:v:0", "-map", "0:a:0?", "-map_metadata", "-1",
                "-vf", r"scale=min(1920\,iw):min(1920\,ih):force_original_aspect_ratio=decrease:force_divisible_by=2",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p", "-threads", "4",
                "-c:a", "aac", "-ac", "2", "-movflags", "+faststart", candidate, timeout=180,
            )
            p.clip_info(candidate)
            if revision != p.file_revision(path):
                raise ValueError("切段期间原片发生变化，请重新打开片段区间。")
            try:
                candidate.rename(target)
            except FileExistsError:
                pass
    return {**p.clip_info(target), "name": name_for(origin), "origin": origin}
