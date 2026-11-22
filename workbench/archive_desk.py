"""Find a finalized version by its exported file or Feishu link."""

from pathlib import Path
import tkinter as tk
from tkinter import ttk

from . import archive, segments


class ArchiveDesk:
    def __init__(self, app):
        self.app = app
        self.window = tk.Toplevel(app.root)
        self.window.title("交付归档")
        self.window.geometry("950x650")
        self.window.minsize(740, 490)
        self.window.transient(app.root)
        panel = app.panel(self.window)
        panel.pack(fill="both", expand=True)
        search = ttk.Frame(panel)
        search.pack(fill="x", pady=(0, 8))
        app.label(search, "飞书链接、成片路径或版本号").pack(side="left", padx=(0, 7))
        self.query = ttk.Entry(search)
        self.query.pack(side="left", expand=True, fill="x", padx=(0, 6))
        self.query.bind("<Return>", self.refresh)
        app.button(search, "查找定稿", self.refresh, primary=True, managed=False).pack(side="right")
        top = ttk.Frame(panel)
        top.pack(fill="x")
        self.table = app.table(top, ("name", "state", "shots"), (525, 92, 100), ("草稿版本", "交付", "计次镜头"), 5)
        self.table.bind("<<TreeviewSelect>>", self.show_record)
        self.details = tk.Text(panel, wrap="word", state="disabled", height=12, padx=8, pady=6)
        self.details.pack(fill="both", expand=True, pady=(8, 6))
        controls = ttk.Frame(panel)
        controls.pack(fill="x")
        for label, action in (
            ("打开审核稿", lambda: self.open_snapshot("审核稿.json")),
            ("打开制作清单", lambda: self.open_snapshot("制作清单.json")),
            ("打开本地成片", lambda: self.open_snapshot()),
            ("打开飞书成片", self.open_feishu),
        ):
            app.button(controls, label, action, managed=False).pack(side="left", padx=(0, 6))
        self.refresh()

    def current(self):
        selected = self.table.selection()
        return self.by_id[selected[0]] if selected else None

    def refresh(self, *_):
        records = list(archive.entries())
        self.counts = archive.usage_counts(records)
        self.by_id = {record["version"]: record for record in records}
        self.table.delete(*self.table.get_children())
        for record in archive.search(records, self.query.get()):
            status = "已交付" if record["deliveries"] else "待交付"
            self.table.insert("", "end", iid=record["version"],
                              values=(record["draft"]["name"], status, len(record["shots"])))
        if rows := self.table.get_children():
            self.table.selection_set(rows[0])
        self.show_record()

    def show_record(self, *_):
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        if record := self.current():
            lines = [f"版本 {record['version']}"]
            for script in record["copy"]["records"]:
                lines.append(f"审核稿 {script['title']}")
            for shot in record["shots"]:
                positions = "、".join(str(item["line"]) for item in shot["uses"])
                lines.append(
                    f"第 {positions} 句 · 本版计 1 次 · 累计 {self.counts[shot['id']]} 次\n"
                    f"{Path(shot['source']).name}  {segments.timecode(shot['start_ms'])}–{segments.timecode(shot['end_ms'])}"
                )
                for use in shot["uses"]:
                    lines.append(f"第 {use['line']} 句实际使用至 {segments.timecode(use['used_end_ms'])}")
            self.details.insert("1.0", "\n\n".join(lines))
        else:
            self.details.insert("1.0", "没有找到对应的定稿。")
        self.details.configure(state="disabled")

    def open_snapshot(self, name=None):
        if record := self.current():
            video = Path(record["export_path"])
            self.app.open_file(video.with_name(name) if name else video)

    def open_feishu(self):
        if (record := self.current()) and record["deliveries"]:
            receipt = next(reversed(record["deliveries"].values()))
            if receipt.get("url"):
                self.app.open_file(receipt["url"])
