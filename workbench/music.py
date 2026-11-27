"""Background music from the store's own music folder (背景音乐 module).

The folder holds tracks the store may use (bought or royalty-free). A video gets one track: the one picked for it on
the result page, or, by default, one chosen from the folder by the video's topic, so regenerating the same video keeps
its music. The track loops if it is shorter than the video, sits under the narration at the set volume, fades in at
the start and out at the end, and goes into the 剪映 draft as its own track.
"""

from pathlib import Path

from . import options, pipeline as p

TYPES = {".mp3", ".m4a", ".aac", ".wav", ".flac", ".ogg"}
AUTO, NONE = "auto", "none"


def tracks(folder=None):
    folder = Path(folder if folder is not None else options.get().bgm_folder or "")
    if not str(folder) or not folder.is_dir():
        return []
    return sorted((item for item in folder.iterdir() if item.is_file() and item.suffix.lower() in TYPES),
                  key=lambda item: item.name)


def pick(project):
    """The track for this video ({"name", "path", "volume"}), or None for no music.

    project["bgm"]: absent or "auto" lets the folder choose; "none" means no music; otherwise a file name."""
    o = options.get()
    found = tracks()
    if not found:
        return None
    choice = project.get("bgm") or AUTO
    if choice == NONE:
        return None
    if choice == AUTO:
        key = project.get("quick_topic") or (project.get("script") or {}).get("title") or project.get("title") or ""
        chosen = found[int(p.digest([key])[:8], 16) % len(found)]
    else:
        chosen = next((item for item in found if item.name == choice), None)
        if chosen is None:
            raise ValueError(f"背景音乐「{choice}」不在曲库文件夹里了，请重新选一首或选「不加」。")
    return {"name": chosen.name, "path": str(chosen), "volume": max(0, min(100, int(o.bgm_volume)))}


def mix_args(track, seconds, voice_input=1, music_input=2):
    """FFmpeg arguments that mix the looping track under the narration; the inputs are added by the caller."""
    level = track["volume"] / 100
    fade_out = max(0.0, seconds - 1.2)
    graph = (f"[{music_input}:a]aresample={p.SAMPLE_RATE},volume={level:.3f},afade=t=in:d=0.6,"
             f"afade=t=out:st={fade_out:.3f}:d=1.2[music];"
             f"[{voice_input}:a][music]amix=inputs=2:duration=first:normalize=0[mixed]")
    return ["-filter_complex", graph, "-map", "[mixed]"]
