import json
from pathlib import Path
from queue import Empty, Queue
import re
from threading import Event, Thread
import tkinter as tk
from tkinter import ttk

from . import archive, delivery, jianying_export, pipeline as p


def load_checkpoint():
    path = p.STATE / "batch-delivery.json"
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if not isinstance(state, dict) or not isinstance(state.get("jobs"), list):
        raise ValueError("批量交付记录格式无效。")
    return {} if state.get("finished") else state


class BatchDelivery:
    def __init__(self, workbench, saved):
        self.workbench = workbench
        self.drafts = delivery.available_drafts()
        self.jobs = {}
        self.running = False
        self.stop = Event()
        self.wait_stop = Event()
        self.closing = None
        self.events = Queue()

        self.window = window = tk.Toplevel(workbench.root)
        window.title("批量交付")
        window.transient(workbench.root)
        x = max(0, workbench.root.winfo_rootx() + 30)
        y = max(0, workbench.root.winfo_rooty() + 70)
        window.geometry(f"860x510+{x}+{y}")
        window.minsize(730, 445)
        window.protocol("WM_DELETE_WINDOW", self.close)
        panel = workbench.panel(window)
        panel.pack(fill="both", expand=True, padx=12, pady=12)
        workbench.label(panel, "飞书文件夹链接或 ID", bold=True).pack(fill="x")
        self.target = tk.StringVar(value=saved.get("target", workbench.project.get("feishu_folder", "")))
        self.target_input = ttk.Entry(panel, textvariable=self.target)
        self.target_input.pack(fill="x", pady=(3, 10))

        picker = tk.Frame(panel, bg=panel.cget("bg"))
        picker.pack(fill="x", pady=(0, 6))
        workbench.label(picker, "工作台草稿", bold=True).pack(side="left", padx=(0, 8))
        self.draft_picker = ttk.Combobox(picker, values=[draft["name"] for draft in self.drafts], state="readonly")
        self.draft_picker.pack(side="left", fill="x", expand=True)
        if self.drafts:
            self.draft_picker.current(0)
        self.add_button = workbench.button(picker, "加入队列", self.add, managed=False)
        self.add_button.pack(side="right", padx=(8, 0))

        self.table = workbench.table(panel, ("order", "draft", "state"), (52, 465, 180), ("顺序", "剪映草稿", "交付状态"), 6)
        self.table.column("order", stretch=False)
        self.table.column("draft", stretch=True)
        self.table.bind("<<TreeviewSelect>>", lambda _: self.refresh())
        self.status = tk.StringVar(value="按交付顺序加入草稿。逐条打开剪映，微调并保存后再开始批量交付。")
        workbench.label(panel, variable=self.status, wraplength=690, justify="left").pack(fill="x", pady=8)

        controls = tk.Frame(panel, bg=panel.cget("bg"))
        controls.pack(fill="x")
        self.open_button = workbench.button(controls, "在剪映打开", self.open_editor, managed=False)
        self.remove_button = workbench.button(controls, "移除", self.remove, managed=False)
        self.up_button = workbench.button(controls, "上移", self.move_up, managed=False)
        self.link_button = workbench.button(controls, "打开飞书成片", self.open_receipt, managed=False)
        self.stop_button = workbench.button(controls, "停止等待", self.request_stop, managed=False)
        self.start_button = workbench.button(controls, "批量导出并上传", self.start, primary=True, managed=False)
        for button in (self.open_button, self.remove_button, self.up_button, self.link_button):
            button.pack(side="left", padx=(0, 6))
        self.start_button.pack(side="right")
        self.stop_button.pack(side="right", padx=(0, 6))
        try:
            self.restore(saved)
        except (KeyError, OSError, TypeError, ValueError) as error:
            self.status.set(f"无法恢复批量交付记录。{error}")
        self.refresh()
        self.timer = window.after(100, self.poll)

    def restore(self, saved):
        if not saved.get("jobs"):
            return
        folder = None
        by_run = {Path(draft["output"]).name: draft for draft in self.drafts}
        jobs = {}
        for record in saved["jobs"]:
            key = record["run_id"]
            if key not in by_run or key in jobs:
                raise ValueError(f"队列草稿 {key} 无法匹配。")
            draft = by_run[key]
            job = {"draft": draft}
            if record.get("source"):
                if folder is None:
                    folder = delivery.folder_token(saved["target"])
                source = Path(record["source"]).resolve()
                base = delivery.export_file(draft)
                if (source.parent.parent != base.parent / "成片"
                        or not re.fullmatch(r"\d{8}-\d{6}-\d{6}", source.parent.name)
                        or not re.fullmatch(rf"{re.escape(base.stem)}-\d{{9}}\.mp4", source.name)):
                    raise ValueError(f"草稿 {key} 的成片路径无效。")
                job.update(source=source, submitted=bool(record.get("submitted")))
                receipt = delivery.receipt_for(source)
                if (receipt.get("file_token") and receipt.get("folder_token") == folder
                        and receipt.get("draft_run_id") == key and receipt.get("source") == str(source)):
                    job["receipt"] = receipt
            jobs[key] = job
        self.jobs = jobs
        for key, job in jobs.items():
            status = "已上传" if job.get("receipt") else "待续跑" if job.get("submitted") else "待交付"
            self.table.insert("", "end", iid=key, values=(0, job["draft"]["name"], status))
        self.status.set("已恢复上次队列。")

    def save_checkpoint(self, order, target, *, resume, finished=False):
        jobs = []
        for key in order:
            job = self.jobs[key]
            record = {"run_id": key}
            if job.get("source"):
                record.update(source=str(job["source"]), submitted=bool(job.get("submitted")))
            jobs.append(record)
        p.atomic_json(p.STATE / "batch-delivery.json", {
            "target": target, "resume": resume, "finished": finished, "jobs": jobs,
        })

    def selected(self):
        return next(iter(self.table.selection()), None)

    def refresh(self):
        selected = self.selected()
        job = self.jobs.get(selected, {})
        idle = not self.running
        pending = any(not item.get("receipt") for item in self.jobs.values())
        for index, handle in enumerate(self.table.get_children(), 1):
            self.table.set(handle, "order", index)
        for button, enabled in (
            (self.add_button, idle and bool(self.drafts)),
            (self.open_button, idle and bool(job)),
            (self.remove_button, idle and bool(job)),
            (self.up_button, idle and bool(job) and self.table.index(selected) > 0),
            (self.link_button, idle and bool(job.get("receipt", {}).get("url"))),
            (self.start_button, idle and pending),
            (self.stop_button, self.running and not self.wait_stop.is_set()),
        ):
            button.configure(state="normal" if enabled else "disabled")
        self.target_input.configure(state="normal" if idle and not any(job.get("source") for job in self.jobs.values()) else "disabled")
        self.draft_picker.configure(state="readonly" if idle else "disabled")

    def add(self):
        index = self.draft_picker.current()
        if index >= 0:
            self.add_draft(self.drafts[index])

    def add_draft(self, draft, *, target=None):
        if self.running:
            return
        if target:
            current = self.target.get().strip()
            try:
                if current and delivery.folder_token(current) != delivery.folder_token(target):
                    self.status.set("此项目和当前队列使用不同的飞书文件夹。请先完成当前队列。")
                    return
            except ValueError as error:
                self.status.set(str(error))
                return
            if not current:
                self.target.set(target)
        self.drafts = delivery.available_drafts()
        self.draft_picker.configure(values=[item["name"] for item in self.drafts])
        if draft["name"] in self.draft_picker["values"]:
            self.draft_picker.set(draft["name"])
        key = Path(draft["output"]).name
        if key not in self.jobs:
            self.jobs[key] = {"draft": draft}
            self.table.insert("", "end", iid=key, values=(0, draft["name"], "待交付"))
            self.save_queue()
        self.table.selection_set(key)
        self.table.see(key)
        self.refresh()

    def remove(self):
        key = self.selected()
        self.table.delete(key)
        del self.jobs[key]
        self.save_queue()
        self.refresh()

    def move_up(self):
        key = self.selected()
        self.table.move(key, "", self.table.index(key) - 1)
        self.save_queue()
        self.refresh()

    def save_queue(self):
        try:
            self.save_checkpoint(self.table.get_children(), self.target.get().strip(), resume=False)
        except OSError as error:
            self.status.set(f"无法保存队列。{error}")

    def open_receipt(self):
        self.workbench.open_file(self.jobs[self.selected()]["receipt"]["url"])

    def request_stop(self):
        self.stop.set()
        self.wait_stop.set()
        self.status.set("已请求停止。当前导出或上传结束后，队列会停下来。")
        self.refresh()

    def close(self, action=None):
        action = action or self.destroy
        if self.running:
            self.closing = action
            self.wait_stop.set()
            self.status.set("正在保存交付进度。到达可续跑的位置后将关闭。")
            self.refresh()
            return
        action()

    def destroy(self):
        if self.timer is not None:
            self.window.after_cancel(self.timer)
        self.window.destroy()
        self.workbench.batch_delivery = None

    def launch(self, target):
        self.stop.clear()
        self.wait_stop.clear()
        self.running = self.workbench.delivery_active = True
        self.refresh()
        Thread(target=target, daemon=True).start()

    def editor(self):
        if self.workbench.busy or self.workbench.delivery_active:
            self.status.set("请等待工作台当前操作结束。")
            return None
        executable = self.workbench.editor_executable()
        if not executable:
            self.status.set("找不到剪映专业版。")
        return executable

    def open_editor(self):
        executable = self.editor()
        if not executable:
            return
        draft = self.jobs[self.selected()]["draft"]
        self.status.set(f"正在打开「{draft['name']}」…")

        def task():
            try:
                jianying_export.open_draft(draft, executable, self.stop, self.progress)
                note = f"已打开「{draft['name']}」。请在剪映微调并保存。"
            except InterruptedError:
                note = "已停止打开草稿。"
            except Exception as error:
                note = str(error)
            self.events.put(("completed", note))

        self.launch(task)

    def progress(self, note):
        self.events.put(("progress", note))

    def start(self):
        order = self.table.get_children()
        pending = [key for key in order if not self.jobs[key].get("receipt")]
        if not pending:
            return
        executable = self.editor()
        if not executable:
            return
        try:
            target = self.target.get().strip()
            folder = delivery.folder_token(target)
            self.workbench.project["feishu_folder"] = target
            self.workbench.save_project()
            self.save_checkpoint(order, target, resume=True)
        except (ValueError, OSError) as error:
            self.status.set(str(error))
            return
        self.launch(lambda: self.run(order, pending, target, folder, executable))

    def run(self, order, pending, target, folder, executable):
        total = len(order)
        finished = False
        try:
            for key in pending:
                index = order.index(key) + 1
                job = self.jobs[key]
                draft = job["draft"]
                if self.wait_stop.is_set():
                    raise InterruptedError

                def progress(note):
                    self.progress(f"第 {index}/{total} 条 · {note}")

                def focus(editor_pid):
                    self.events.put(("focus", (editor_pid, f"导出-{draft['name']}")))

                def reserve(source):
                    job.update(source=source, submitted=False)
                    self.save_checkpoint(order, target, resume=True)

                def submitted():
                    job["submitted"] = True
                    self.save_checkpoint(order, target, resume=True)

                self.events.put(("row", (key, "正在交付")))
                if archive.read(draft):
                    def render_final(source, submit):
                        progress(f"正在打开「{draft['name']}」…")
                        jianying_export.open_draft(draft, executable, self.stop, progress)
                        _, promotions, editor_pid = delivery.render_video(
                            draft, self.stop, progress, on_render_started=focus, source=source,
                            on_submit=submit, wait_stop=self.wait_stop,
                        )
                        focus(editor_pid)
                        return promotions

                    receipt, _, _ = archive.deliver(draft, folder, self.wait_stop, progress, render=render_final)
                    self.events.put(("exported", (key, Path(receipt["source"]))))
                    self.events.put(("delivered", (key, receipt)))
                    continue
                if job.get("submitted"):
                    progress("正在接续上次提交的导出…")
                    source = delivery.complete_render(job["source"], self.wait_stop, progress)
                else:
                    progress(f"正在打开「{draft['name']}」…")
                    jianying_export.open_draft(draft, executable, self.stop, progress)
                    if self.wait_stop.is_set():
                        raise InterruptedError
                    source, _, editor_pid = delivery.render_video(
                        draft, self.stop, progress, on_render_started=focus, on_target=reserve,
                        on_submit=submitted, wait_stop=self.wait_stop,
                    )
                    focus(editor_pid)
                self.events.put(("exported", (key, source)))
                if self.wait_stop.is_set():
                    raise InterruptedError
                receipt = delivery.deliver(source, folder, self.wait_stop, progress, draft=draft)
                self.events.put(("delivered", (key, receipt)))
            finished = True
            message = f"{total} 条成片已按队列顺序上传。选择一条可打开飞书成片。"
        except InterruptedError:
            self.events.put(("row", (key, "待续跑")))
            message = f"第 {index}/{total} 条已暂停。可继续未完成的队列。"
        except Exception as error:
            self.events.put(("row", (key, "待重试")))
            message = f"第 {index}/{total} 条未完成。{error}"
        try:
            self.save_checkpoint(order, target, resume=self.closing is not None and not self.stop.is_set() and not finished,
                                 finished=finished)
        except OSError as error:
            message += f" 保存批量交付进度失败：{error}"
            self.events.put(("checkpoint_error", message))
        else:
            self.events.put(("completed", message))

    def poll(self):
        try:
            while True:
                event, data = self.events.get_nowait()
                if event == "progress":
                    self.status.set(data)
                elif event == "focus":
                    if not self.wait_stop.is_set():
                        pid, title = data
                        jianying_export.return_to_workbench(int(self.window.frame(), 0), pid, editor_title=title)
                elif event == "row":
                    key, state = data
                    self.table.set(key, "state", state)
                elif event == "exported":
                    key, source = data
                    self.jobs[key]["source"] = source
                    self.table.set(key, "state", "已导出，待上传")
                elif event == "delivered":
                    key, receipt = data
                    self.jobs[key]["receipt"] = receipt
                    self.table.set(key, "state", "已上传")
                elif event in ("completed", "checkpoint_error"):
                    self.running = self.workbench.delivery_active = False
                    self.status.set(data)
                    self.refresh()
                    closing, self.closing = self.closing, None
                    if closing and event == "completed":
                        self.timer = None
                        closing()
                        return
        except Empty:
            pass
        self.timer = self.window.after(100, self.poll)
