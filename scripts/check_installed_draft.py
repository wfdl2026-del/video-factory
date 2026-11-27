"""Smoke-test the installed Windows application: the web console starts the way the shortcut starts it, and the
installed runtime makes a 剪映 draft from generated media with local speech.

    python -I -X utf8 check_installed_draft.py <installed folder> <empty scratch folder>

Uses the installed runtime and the data folder in VIDEO_WORKBENCH_HOME (the installer test sets a fresh one).
"""
import json
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen


def api(port, token, method, path, body=None):
    request = Request(f"http://127.0.0.1:{port}/api/{path}", method=method,
                      data=json.dumps(body).encode() if body is not None else None,
                      headers={"X-WB-Token": token, "Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=30) as response:
            return json.loads(response.read() or b"{}")
    except HTTPError as error:
        raise AssertionError(f"{method} {path}: {error.code} {error.read().decode('utf-8', 'replace')}") from None


def check_console(installation):
    """Start launch.pyw with pythonw like the shortcut, use the page's API, start it again, then stop it."""
    from workbench.web import instance

    assert not instance.find(), "A console is already running for this data folder."
    launcher = [str(installation / "runtime" / "pythonw.exe"), "-I", "-X", "utf8", str(installation / "launch.pyw"), "--no-window"]
    subprocess.Popen(launcher, cwd=installation, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 60
    running = None
    while not running and time.monotonic() < deadline:
        time.sleep(0.5)
        running = instance.find()
    assert running, f"The console did not start. Log: {instance.LOG.read_text(encoding='utf-8') if instance.LOG.exists() else 'none'}"
    assert instance.same_folder(running["root"], installation), running
    port = running["port"]
    token = instance.token(port)
    state = api(port, token, "GET", "state")
    components = {item["id"]: item["state"] for item in state["components"]}
    for needed in ("ffmpeg", "jianying_draft", "edge_tts"):
        if needed in components:
            assert components[needed] != "missing", (needed, components)
    assert state["env"]["version"] == (installation / ".release").read_text(encoding="ascii").strip(), state["env"]
    created = api(port, token, "POST", "projects", {"title": "安装验收"})
    assert created.get("id"), created

    # A second start opens the running console instead of starting another one.
    second = subprocess.run(launcher, cwd=installation, timeout=60, stdin=subprocess.DEVNULL)
    assert second.returncode == 0, second.returncode
    assert instance.find()["pid"] == running["pid"], "A second console started."

    assert subprocess.run([str(installation / "runtime" / "python.exe"), "-I", "-X", "utf8", str(installation / "launch.pyw"), "--stop"],
                          timeout=60).returncode == 0
    assert not instance.probe(port), "The console is still running after --stop."
    return {"port": port, "components": components}


def check_draft(scratch):
    from workbench import pipeline as p, projects

    for executable in ("ffmpeg", "ffprobe"):
        found = Path(shutil.which(executable)).resolve()
        assert found.parent == Path(sys.prefix).resolve() / "ffmpeg" / "bin", found
    editor_root = scratch / "jianying-drafts"
    editor_root.mkdir()
    media = scratch / "sample.mp4"
    p.run("ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=teal:s=360x640:d=6",
          "-an", "-c:v", "libx264", media)
    project = projects.new_project("Installation acceptance", {})
    project["assets"].append(p.clip_info(media))
    project["voice_provider"] = "windows"
    project["draft_root"] = str(editor_root)
    p.apply_copy(project, "This sample confirms that the installed workbench can create an editable video draft.")
    assert p.auto_match(project) == len(project["rows"]) == 1, project["rows"]
    assert project["rows"][0]["asset"] == str(media.resolve())
    notes = []
    prepared = p.prepare(project, notes.append, None)
    result = p.export_draft(project, prepared, editor_root, notes.append)
    content = json.loads((Path(result["draft"]) / "draft_info.json").read_text(encoding="utf-8"))
    tracks = {track["type"]: len(track["segments"]) for track in content["tracks"]}
    assert tracks == {"video": 1, "text": 1, "audio": 1}, tracks
    output = Path(result["output"])
    assert (output / "旁白.wav").stat().st_size > 44
    assert "-->" in (output / "字幕.srt").read_text(encoding="utf-8-sig")
    return {"duration": result["duration"], "tracks": tracks, "editor_detected": bool(p.known_editor())}


def main(installation, project_folder):
    installation = Path(installation).resolve()
    runtime = installation / "runtime"
    assert Path(sys.prefix).resolve() == runtime
    runpy.run_path(str(installation / "launch.pyw"), run_name="installed_environment")

    from workbench import pipeline as p

    assert not (p.STATE / "projects.json").exists(), "An existing project was found in the clean test directory."
    scratch = Path(project_folder)
    scratch.mkdir(parents=True)
    console = check_console(installation)
    assert (p.STATE / "projects.json").is_file(), "The console did not save the new project."
    draft = check_draft(scratch)
    print(json.dumps({"python": sys.version.split()[0], "console_port": console["port"], **draft}))


if __name__ == "__main__":
    main(*sys.argv[1:])
