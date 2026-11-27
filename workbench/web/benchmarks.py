"""对标拆解 and 模板库 in the web console: benchmark videos, their analysis jobs, templates, and new videos from them."""

from pathlib import Path
import re
import shutil
import time

from .. import benchmark, pipeline as p
from . import environment, studio

UPLOAD_LIMIT = 2 * 1024 ** 3


def upload_target(name):
    """Where an uploaded benchmark video lands before it gets its own folder."""
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(name).name).strip(" .") or "对标.mp4"
    if Path(clean).suffix.lower() not in p.VIDEO_TYPES:
        raise ValueError(f"请选择常见的视频文件：{clean}")
    folder = benchmark.benchmark_root() / "incoming"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{int(time.time() * 1000)}-{clean}"


def add(path, name="", move=False, source_url=""):
    path = Path(path)
    p.clip_info(path)   # readable video, or a clear error before anything is kept
    record = benchmark.new_benchmark(path, name or re.sub(r"^\d+-", "", path.stem), move=move, source_url=source_url)
    return record["id"]


def from_link(settings, text, job):
    """The link job: download the video a pasted share text points to, keep it as a benchmark, then take it apart."""
    values = settings.module_values(settings.raw(), "benchmark")
    if not settings.raw()["modules"]["benchmark"]["enabled"]:
        raise ValueError("「对标拆解」模块已关闭，请在「功能模块」里打开。")
    if not values.get("link_parse"):
        raise ValueError("「粘贴平台链接自动下载」已关闭，请在「功能模块 → 对标拆解」里打开，或改为上传文件。")
    url = benchmark.link_in(text)
    environment.require("yt_dlp")
    environment.require("ffmpeg")
    folder = benchmark.benchmark_root() / "incoming" / f"link-{int(time.time() * 1000)}"
    try:
        path, title = benchmark.download(url, folder, lambda note: job.progress(note, 10),
                                         browser=values.get("cookies_browser") or "")
        identifier = add(path, title or "链接视频", move=True, source_url=url)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    job.project = "bench:" + identifier
    job.result_hint = identifier
    return {"id": identifier, **analyze(settings, identifier, job)}


def view(record, media, running=False):
    """A benchmark for the page: file paths become media URLs."""
    out = dict(record)
    out["video_url"] = media(record["video"]) if record.get("kept") and Path(record["video"]).is_file() else ""
    out["frames"] = [{"at": item["at"], "image": media(item["image"])} for item in record.get("frames", [])]
    out["running"] = running
    out.pop("video", None)
    return out


def summary(record, media, running=False):
    analysis = record.get("analysis") or {}
    return {"id": record["id"], "name": record["name"], "status": "running" if running else record["status"],
            "error": record.get("error", ""), "created": record["created"],
            "seconds": (analysis.get("pace") or {}).get("seconds"), "sections": len(analysis.get("sections") or []),
            "cover": media(record["frames"][0]["image"]) if record.get("frames") else ""}


def analyze(settings, identifier, job):
    """The analysis job: measure, read and save; a failure is kept on the record so the page can say why."""
    if not settings.raw()["modules"]["benchmark"]["enabled"]:
        raise ValueError("「对标拆解」模块已关闭，请在「功能模块」里打开。")
    environment.require("ffmpeg")
    record = benchmark.benchmark(identifier)
    if not Path(record["video"]).is_file():
        raise ValueError("对标原片已过保留期被删除，请重新上传。")
    record.update(status="running", error="")
    benchmark.save_benchmark(record)
    try:
        with studio.running(settings, job) as router:
            analysis, thumbs = benchmark.analyze(router, record["video"], lambda note: job.progress(note))
            services = router.summary()
    except Exception as error:
        benchmark.fail_benchmark(identifier, error)
        raise
    benchmark.finish_benchmark(identifier, analysis, thumbs, services)
    return {"sections": len(analysis["sections"]), "services": services}


def expire(settings):
    days = settings.module_values(settings.raw(), "benchmark")["keep_days"]
    return benchmark.expire_videos(days)


def new_video(settings, chosen, topic, title=""):
    """A video project that follows this template; its shot list is written by the caller's job."""
    topic = " ".join(str(topic).split())
    if not topic:
        raise ValueError("先写一句这条视频要拍什么。")
    if len(topic) > 240:
        raise ValueError("主题最多 240 字，用一句话说清楚就好。")
    identifier = studio.create(title or topic[:20])
    studio.edit(identifier, {"topic": topic, "template": chosen["id"]})
    return identifier
