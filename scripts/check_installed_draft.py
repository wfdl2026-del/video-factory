"""Smoke-test the installed Windows application with generated media and local speech."""
import json
from pathlib import Path
import runpy
import shutil
import sys
import time
import tkinter as tk


def main(installation, project_folder):
    installation = Path(installation).resolve()
    runtime = installation / "runtime"
    assert Path(sys.prefix).resolve() == runtime
    runpy.run_path(str(installation / "launch.pyw"), run_name="installed_environment")

    from workbench import pipeline as p
    from workbench.__main__ import Workbench

    for executable in ("ffmpeg", "ffprobe"):
        found = Path(shutil.which(executable)).resolve()
        assert found.parent == runtime / "ffmpeg" / "bin", found
    assert not (p.STATE / "projects.json").exists(), "An existing project was found in the clean test directory."
    scratch = Path(project_folder)
    scratch.mkdir(parents=True)
    editor_root = scratch / "jianying-drafts"
    editor_root.mkdir()
    media = scratch / "sample.mp4"
    p.run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=teal:s=360x640:d=6",
          "-an", "-c:v", "libx264", media)

    root = tk.Tk()
    root.withdraw()
    try:
        app = Workbench(root)
        errors = []
        app.error = errors.append
        app.project["assets"].append(p.clip_info(media))
        app.project["voice_provider"] = "windows"
        app.project["draft_root"] = str(editor_root)
        app.draft_option.set(str(editor_root))
        app.title.set("Installation acceptance")
        app.set_copy("This sample confirms that the installed workbench can create an editable video draft.")
        app.match()
        assert app.project["rows"][0]["asset"] == str(media.resolve())
        app.start_job(make_draft=True)
        deadline = time.monotonic() + 150
        while app.busy and time.monotonic() < deadline:
            root.update()
            time.sleep(0.05)
        assert not errors, errors
        assert not app.busy and app.last_result, app.note.get()
        result = app.last_result
        draft = Path(result["draft"])
        content = json.loads((draft / "draft_info.json").read_text(encoding="utf-8"))
        tracks = {track["type"]: len(track["segments"]) for track in content["tracks"]}
        assert tracks == {"video": 1, "text": 1, "audio": 1}, tracks
        output = Path(result["output"])
        assert (output / "旁白.wav").stat().st_size > 44
        assert "-->" in (output / "字幕.srt").read_text(encoding="utf-8-sig")
        assert (p.STATE / "projects.json").is_file()
        print(json.dumps({"python": sys.version.split()[0], "duration": result["duration"],
                          "tracks": tracks, "editor_detected": bool(p.known_editor())}))
    finally:
        root.destroy()


if __name__ == "__main__":
    main(*sys.argv[1:])
