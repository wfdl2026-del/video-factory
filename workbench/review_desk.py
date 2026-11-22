"""Review script, evidence and shot choices, then record approval for the generated version."""

from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk
from urllib.parse import urlsplit
import webbrowser

from . import archive, pipeline as p, projects


ISSUES = {"": "未标记", "reshoot": "待补拍", "revise": "需修改", "resolved": "已处理"}
OPEN_ISSUES = {"reshoot", "revise"}


def current_draft(project):
    draft = project.get("last_draft")
    if not projects.draft_exists(project) or not draft.get("production_signature"):
        return None
    try:
        if draft["production_signature"] == p.signature(project):
            return draft
    except (OSError, ValueError):
        pass
    return None


def open_issues(project):
    return sum(row.get("production_note", {}).get("kind") in OPEN_ISSUES for row in project["rows"])


def state(project):
    draft = current_draft(project)
    if not draft:
        return "待审 · 有改动待生成" if project.get("last_draft") else "待生成"
    pending = open_issues(project)
    if pending:
        return f"待审 · {pending} 句需处理"
    record = project.get("production_reviews", {}).get(projects.draft_run(project), {})
    return "审片通过" if record.get("signature") == draft["production_signature"] else "待审"


def approval(project):
    draft = current_draft(project)
    if not draft:
        raise ValueError("请先生成与当前文案和镜头一致的草稿。")
    if open_issues(project):
        raise ValueError("请处理待补拍和需修改的句子，再通过当前草稿。")
    return {
        "signature": draft["production_signature"],
        "approved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "notes": [{"line": index, **row["production_note"]} for index, row in enumerate(project["rows"], 1)
                  if row.get("production_note")],
    }


class ReviewDesk:
    def __init__(self, app):
        self.app = app
        self.project = app.project
        self.window = tk.Toplevel(app.root)
        self.window.title("制作与审片")
        self.window.geometry("1030x700")
        self.window.minsize(820, 650)
        self.window.transient(app.root)
        self.window.grab_set()
        panel = app.panel(self.window)
        panel.pack(expand=True, fill="both")
        header = ttk.Frame(panel)
        header.pack(fill="x", pady=(0, 7))
        self.status = app.label(header, "", bold=True, size=13)
        self.status.pack(side="left", fill="x", expand=True)
        self.button(header, "生成草稿", self.generate, side="right")
        self.button(header, "定稿归档", self.finalize, side="right")
        self.button(header, "通过当前草稿", self.approve, side="right", primary=True)
        table_frame = ttk.Frame(panel)
        table_frame.pack(fill="x", pady=(0, 7))
        self.table = app.table(table_frame, ("line", "shot", "issue"), (435, 300, 80),
                               ("文案", "当前镜头", "标记"), 4)
        self.table.bind("<<TreeviewSelect>>", self.select_row)
        body = ttk.Frame(panel)
        body.pack(expand=True, fill="both")
        body.columnconfigure(0, weight=1)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        left, right = ttk.Frame(body), ttk.Frame(body)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        right.grid(row=0, column=1, sticky="nsew")
        app.label(left, "文案出处", bold=True).pack(fill="x")
        self.evidence_text = tk.Text(left, height=5, width=42, wrap="word", padx=6, pady=5, state="disabled")
        self.evidence_text.pack(expand=True, fill="both", pady=(4, 5))
        evidence_bar = ttk.Frame(left)
        evidence_bar.pack(fill="x")
        self.evidence_choice = ttk.Combobox(evidence_bar, state="readonly", width=22)
        self.evidence_choice.pack(side="left", expand=True, fill="x", padx=(0, 7))
        self.evidence_choice.bind("<<ComboboxSelected>>", self.show_evidence)
        self.button(evidence_bar, "打开出处", self.open_source)
        app.label(left, "字幕断句", bold=True).pack(fill="x", pady=(7, 0))
        self.caption = tk.Text(left, height=2, width=42, wrap="word", padx=6, pady=5, undo=True)
        self.caption.pack(fill="x", pady=(3, 0))
        app.label(right, "镜头预览", bold=True).pack(fill="x")
        self.poster = tk.Label(right, bg="#132928", fg="white", text="请选择镜头")
        self.poster.pack(fill="both", expand=True, pady=(4, 5))
        shot_bar = ttk.Frame(right)
        shot_bar.pack(fill="x")
        self.shot = ttk.Combobox(shot_bar, state="readonly")
        self.shot.pack(side="left", expand=True, fill="x", padx=(0, 7))
        self.shot.bind("<<ComboboxSelected>>", self.show_shot)
        self.button(shot_bar, "播放镜头", self.play)
        notes = ttk.Frame(panel)
        notes.pack(fill="x", pady=(9, 0))
        self.issue = ttk.Combobox(notes, state="readonly", width=10, values=tuple(ISSUES.values()))
        self.issue.pack(side="left", padx=(0, 7))
        self.note = ttk.Entry(notes)
        self.note.pack(side="left", expand=True, fill="x", padx=(0, 7))
        self.button(notes, "保存本句", self.save_row, primary=True)
        self.message = app.label(panel, "可选镜头、调整字幕，或保存补拍和修改意见。", wraplength=920, justify="left")
        self.message.pack(fill="x", pady=(6, 0))
        self.assets = {asset["path"]: asset for asset in self.project["assets"]}
        self.shot_paths = [""] + list(self.assets)
        self.shot.configure(values=["未选择镜头"] + [
            f"{index:02d}  {self.assets[path]['name']}" for index, path in enumerate(self.shot_paths[1:], 1)
        ])
        self.references = []
        self.refresh()

    def button(self, parent, title, action, *, side="left", primary=False):
        self.app.button(parent, title, action, primary=primary, managed=False).pack(side=side, padx=(0, 4))

    def error(self, error):
        messagebox.showerror("制作与审片", str(error), parent=self.window)

    def refresh(self, selected=0):
        self.status.configure(text=f"当前版本  ·  {state(self.project)}")
        self.table.delete(*self.table.get_children())
        for index, row in enumerate(self.project["rows"]):
            shot = self.assets.get(row["asset"])
            kind = row.get("production_note", {}).get("kind", "")
            issue = ISSUES[kind] if kind else ("缺镜头" if not shot else "")
            self.table.insert("", "end", iid=str(index),
                              values=(row["line"], shot["name"] if shot else "待配镜头", issue))
        if self.project["rows"]:
            self.table.selection_set(str(selected))
            self.select_row()

    def select_row(self, *_):
        index = self.app.selected(self.table)
        if index is None:
            return
        row = self.project["rows"][index]
        self.references = row.get("copy_review", {}).get("evidence", [])
        self.evidence_choice.configure(values=[f"{source['id']} · {source['point']}" for source in self.references])
        if self.references:
            self.evidence_choice.current(0)
        else:
            self.evidence_choice.set("")
        self.show_evidence()
        shot = row["asset"]
        self.shot.current(self.shot_paths.index(shot) if shot in self.assets else 0)
        self.show_shot()
        self.caption.delete("1.0", "end")
        self.caption.insert("1.0", row.get("caption") or p.format_caption(row["line"]))
        mark = row.get("production_note") or {}
        self.issue.set(ISSUES[mark.get("kind", "")])
        self.note.delete(0, "end")
        self.note.insert(0, mark.get("text", ""))

    def show_evidence(self, *_):
        position = self.evidence_choice.current()
        evidence = self.references[position] if position >= 0 else None
        self.evidence_text.configure(state="normal")
        self.evidence_text.delete("1.0", "end")
        if evidence:
            text = "\n\n".join(evidence[field] for field in ("fact", "locator", "source") if evidence[field])
        else:
            text = "本句暂无登记的出处。"
        self.evidence_text.insert("1.0", text)
        self.evidence_text.configure(state="disabled")

    def open_source(self):
        position = self.evidence_choice.current()
        if position < 0:
            return
        source = self.references[position]["source"]
        try:
            url = urlsplit(source)
        except ValueError as error:
            self.error(error)
            return
        if url.scheme in ("https", "http") and url.netloc:
            webbrowser.open(source)
        else:
            self.message.configure(text=f"出处登记为：{source}")

    def selected_shot(self):
        position = self.shot.current()
        return self.assets.get(self.shot_paths[position]) if position >= 0 else None

    def show_shot(self, *_):
        shot = self.selected_shot()
        if shot:
            try:
                self.preview_image = tk.PhotoImage(file=str(p.thumbnail(shot)))
                self.poster.configure(image=self.preview_image, text="")
                return
            except (OSError, ValueError, tk.TclError):
                pass
        self.poster.configure(image="", text="镜头缺失或无法预览" if shot else "请选择镜头")

    def play(self):
        shot = self.selected_shot()
        if shot:
            self.app.open_file(Path(shot["path"]))

    def save_row(self):
        index = self.app.selected(self.table)
        if index is None:
            return
        previous = self.project["rows"][index]
        caption = self.caption.get("1.0", "end-1c").strip()
        default_caption = p.format_caption(previous["line"])
        shot = self.selected_shot()
        path = shot["path"] if shot else ""
        row = {**previous, "asset": path, "caption": caption if caption != default_caption else ""}
        if path != previous["asset"]:
            row.pop("match_reason", None)
        kind = next(key for key, label in ISSUES.items() if label == self.issue.get())
        text = self.note.get().strip()
        if kind or text:
            row["production_note"] = {"kind": kind, "text": text}
        else:
            row.pop("production_note", None)
        self.project["rows"][index] = row
        try:
            self.app.save_project()
        except OSError as error:
            self.project["rows"][index] = previous
            self.error(error)
            return
        self.app.refresh(save=False)
        self.refresh(index)
        self.message.configure(text=f"已保存第 {index + 1} 句的镜头、字幕和审片意见。")

    def approve(self):
        try:
            record = approval(self.project)
            previous = deepcopy(self.project.get("production_reviews", {}))
            self.project["production_reviews"] = {**previous, projects.draft_run(self.project): record}
            try:
                self.app.save_project()
            except OSError:
                self.project["production_reviews"] = previous
                raise
        except (OSError, ValueError) as error:
            self.error(error)
            return
        self.status.configure(text=f"当前版本  ·  {state(self.project)}")
        self.message.configure(text="已记录当前草稿的审片通过状态。")

    def generate(self):
        self.window.destroy()
        self.app.start_job(True)

    def finalize(self):
        try:
            if state(self.project) != "审片通过":
                raise ValueError("请先通过当前草稿的审片。")
            version = projects.draft_run(self.project)
            record = archive.finalize(self.project["last_draft"], self.project["production_reviews"][version],
                                      self.project.get("copy_pool", []))
        except (OSError, ValueError) as error:
            self.error(error)
            return None
        self.message.configure(text=f"已定稿归档 · {len(record['shots'])} 个镜头各计一次。")
        return record
