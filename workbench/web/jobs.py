"""Background jobs the console starts: installs now, video generation in step 2.

A job runs in its own thread, writes log lines and a progress sentence the page polls, and ends done or failed with
a result or an error sentence. Finished jobs are kept in memory and the last ones are written to jobs.json.
"""

import json
import os
from pathlib import Path
import subprocess
import threading
import time
import traceback
import uuid

KEEP = 100


class Job:
    def __init__(self, kind, title):
        self.id = uuid.uuid4().hex[:12]
        self.kind, self.title = kind, title
        self.status = "running"
        self.note = "准备中…"
        self.percent = None
        self.lines = []
        self.result = None
        self.error = ""
        self.started = time.time()
        self.result_hint = ""
        self.finished = None
        self.cancelled = threading.Event()

    def log(self, line):
        line = str(line).rstrip()
        if line:
            self.lines.append(line[:2000])
            del self.lines[:-2000]

    def progress(self, note, percent=None):
        self.note = note
        if percent is not None:
            self.percent = max(0, min(100, int(percent)))
        self.log("· " + note)

    def run(self, command, cwd=None, env=None):
        """Run a command, copying its output into the log. Raises ValueError when it fails."""
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        process = subprocess.Popen([str(part) for part in command], cwd=cwd, env=env, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=flags)
        for raw in iter(process.stdout.readline, b""):
            for encoding in ("utf-8", "gbk"):
                try:
                    self.log(raw.decode(encoding))
                    break
                except UnicodeDecodeError:
                    continue
            if self.cancelled.is_set():
                process.kill()
        process.stdout.close()
        code = process.wait()
        if self.cancelled.is_set():
            raise ValueError("已取消。")
        if code:
            raise ValueError(f"命令没有成功（退出码 {code}），详见日志。")

    def view(self, since=0):
        return {"id": self.id, "kind": self.kind, "title": self.title, "status": self.status, "note": self.note,
                "percent": self.percent, "error": self.error, "result": self.result, "started": self.started,
                "finished": self.finished, "lines": self.lines[since:], "next": len(self.lines)}


class Jobs:
    def __init__(self, path=None):
        self.path = Path(path) if path else None
        self.items = {}
        self.lock = threading.Lock()

    def start(self, kind, title, work, *, done=None):
        """Run work(job) in a thread. work returns the result; done(job) runs after either outcome."""
        job = Job(kind, title)
        with self.lock:
            self.items[job.id] = job

        def runner():
            try:
                job.result = work(job)
                job.status = "done"
                job.note = "完成"
                job.percent = 100
            except ValueError as error:
                job.status, job.error = "failed", str(error)
                job.log("× " + job.error)
            except Exception as error:  # noqa: BLE001 - a job must always end with a sentence, not a dead thread
                job.status, job.error = "failed", f"出错了：{type(error).__name__}: {error}"
                job.log(traceback.format_exc())
            finally:
                job.finished = time.time()
                if done:
                    try:
                        done(job)
                    except Exception:  # noqa: BLE001
                        job.log(traceback.format_exc())
                self.save()

        threading.Thread(target=runner, name=f"job-{kind}", daemon=True).start()
        return job

    def get(self, job_id):
        job = self.items.get(job_id)
        if not job:
            raise ValueError("没有这个任务，可能是工作台重启过。")
        return job

    def recent(self, kind=None):
        jobs = sorted(self.items.values(), key=lambda job: job.started, reverse=True)
        return [{key: value for key, value in job.view().items() if key != "lines"}
                for job in jobs if kind is None or job.kind == kind][:KEEP]

    def running(self, kind=None):
        return [job for job in self.items.values() if job.status == "running" and (kind is None or job.kind == kind)]

    def save(self):
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_name(self.path.name + ".tmp")
            temporary.write_text(json.dumps(self.recent(), ensure_ascii=False, indent=1), encoding="utf-8")
            os.replace(temporary, self.path)
        except OSError:
            pass
