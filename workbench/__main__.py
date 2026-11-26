from copy import deepcopy
import hashlib
import importlib.util
import os
from pathlib import Path
from queue import Empty, Queue
import site
import subprocess
from threading import Event, Thread
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import (archive, batch, delivery, jianying_export, minimax_voice, pipeline as p, projects, publish, quick_video,
               quick_windows, segments, shot_labels, shot_list)
from .archive_desk import ArchiveDesk
from .copy_desk import CopyDesk
from .review_desk import ReviewDesk


DEPS = p.STATE / "deps"
if DEPS.is_dir():
    site.addsitedir(str(DEPS))

BG = "#edf2ef"
PANEL = "#ffffff"
DARK = "#142827"
INK = "#182c2a"
MUTED = "#516661"
LINE = "#dae5df"
ACCENT = "#daed83"
FONT = "Microsoft YaHei UI"


class Workbench:
    def __init__(self, root):
        self.root = root
        self.library = projects.Projects()
        self.project = self.library.entries[self.library.active]
        self.switching_project = False
        self.busy = False
        self.delivery_window = None
        self.delivery_draft = None
        self.delivery_active = False
        self.batch_delivery = None
        self.start_delivery = None
        self.events = Queue()
        self.prepared = self.last_result = None
        self.buttons = []
        self.draft_option = tk.StringVar(value=self.project.get("draft_root") or str(p.default_draft_root()))
        self.title = tk.StringVar(value=self.project["title"])
        self.voice_choice = tk.StringVar(value=p.VOICE_OPTIONS[p.voice_provider(self.project)])
        self.note = tk.StringVar(value="导入视频和文案开始。")
        self.summary = tk.StringVar()
        self.output_label = tk.StringVar(value="等待生成")
        saved = self.project.get("last_draft")
        if saved and Path(saved["draft"]).is_dir():
            self.last_result = saved
            self.output_label.set(f"上次草稿  ·  {saved['duration']:.2f} 秒")
        self.tags = tk.StringVar()
        self.only_segments = tk.BooleanVar(value=False)
        self.origin_note = tk.StringVar()
        self.visual_note = tk.StringVar()
        self.choice = tk.StringVar()
        self.match_note = tk.StringVar()
        self.create_styles()
        self.build()
        self.refresh(save=False)
        self.root.after(100, self.poll)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after_idle(self.resume_batch_delivery)

    def create_styles(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("Treeview", font=(FONT, 10), rowheight=35, borderwidth=0,
                        background=PANEL, foreground=INK, fieldbackground=PANEL)
        style.configure("Treeview.Heading", font=(FONT, 10, "bold"), relief="flat",
                        background="#e9f0eb", foreground=DARK, padding=7)
        style.map("Treeview", background=[("selected", "#dcebe1")], foreground=[("selected", DARK)])
        style.configure("TEntry", fieldbackground="#f7faf8", foreground=INK, padding=5)
        style.configure("TCombobox", fieldbackground="#f7faf8", foreground=INK, padding=5)

    def button(self, parent, text, action, *, primary=False, quiet=False, managed=True):
        bg, fg = (ACCENT, DARK) if primary else (("#29413d", "white") if quiet else ("#e9f2eb", DARK))
        button = tk.Button(
            parent, text=text, command=action, font=(FONT, 10, "bold"), cursor="hand2",
            background=bg, foreground=fg, activebackground="#c5dc8a", activeforeground=DARK,
            disabledforeground="#81908b", borderwidth=0, padx=13, pady=8, takefocus=True,
        )
        if managed:
            self.buttons.append(button)
        return button

    def label(self, parent, text="", *, variable=None, size=10, color=INK, bg=PANEL, bold=False, **kwargs):
        return tk.Label(parent, text=text, textvariable=variable, bg=bg, fg=color, anchor="w",
                        font=(FONT, size, "bold" if bold else "normal"), **kwargs)

    def panel(self, parent):
        return tk.Frame(parent, bg=PANEL, highlightbackground=LINE, highlightthickness=1, padx=16, pady=13)

    def table(self, parent, columns, sizes, labels, height, *, layout_row=None):
        box = tk.Frame(parent, bg=PANEL)
        tree = ttk.Treeview(box, columns=columns, show="headings", selectmode="browse", height=height)
        for col, width, label in zip(columns, sizes, labels):
            tree.heading(col, text=label, anchor="w")
            tree.column(col, width=width, minwidth=45, anchor="w", stretch=(col == columns[0]))
        bar = ttk.Scrollbar(box, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        bar.pack(side="right", fill="y")
        tree.pack(side="left", expand=True, fill="both")
        if layout_row is None:
            box.pack(fill="both", expand=True)
        else:
            box.grid(row=layout_row, column=0, sticky="nsew")
        return tree

    def build(self):
        from .quick_home import QuickHome

        root = self.root
        root.title("视频工作台")
        root.configure(bg=BG)
        root.geometry("1180x780")
        root.minsize(990, 690)
        root.option_add("*Font", (FONT, 10))
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        self.advanced = tk.Frame(root, bg=BG)
        self.build_advanced(self.advanced)
        self.home = QuickHome(self, root, (BG, PANEL, DARK, INK, MUTED))
        self.home.topic.set(self.project.get("quick_topic", ""))
        self.home.sync_result()
        self.show_home()

    def build_advanced(self, root):
        root.columnconfigure(0, weight=1)
        root.rowconfigure(2, weight=1)

        header = tk.Frame(root, bg=DARK, padx=24, pady=16)
        header.grid(row=0, column=0, sticky="ew")
        self.label(header, "视频工作台", size=22, color="white", bg=DARK, bold=True).pack(side="left")
        self.button(header, "返回首页", self.show_home, quiet=True).pack(side="left", padx=12)
        self.button(header, "项目列表", self.open_projects, quiet=True).pack(side="right")
        if (p.DEMO / "剪映素材").is_dir():
            self.button(header, "载入数控样片", self.demo, quiet=True).pack(side="right", padx=(8, 0))
        self.button(header, "批量交付", self.open_batch_delivery, quiet=True).pack(side="right", padx=(8, 0))
        self.button(header, "飞书交付", self.open_delivery, quiet=True).pack(side="right", padx=8)
        self.button(header, "导出并上传飞书", lambda: self.open_delivery(automatic=True), primary=True).pack(side="right")

        intro = tk.Frame(root, bg=BG)
        intro.grid(row=1, column=0, sticky="ew", padx=24, pady=(14, 12))
        self.label(intro, "项目名称", color=MUTED, bg=BG).pack(side="left", padx=(0, 9))
        self.project_name = ttk.Entry(intro, textvariable=self.title, width=24)
        self.project_name.pack(side="left")
        self.title.trace_add("write", self.rename)
        self.label(intro, variable=self.summary, color=MUTED, bg=BG).pack(side="left", padx=16)
        self.button(intro, "选择剪映草稿目录", self.pick_root).pack(side="right")

        body = tk.Frame(root, bg=BG)
        body.grid(row=2, column=0, sticky="nsew", padx=24)
        body.columnconfigure(0, weight=0, minsize=348)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)

        left = self.panel(body)
        left.grid(row=0, column=0, sticky="nsew", padx=(0, 12))
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)
        row = tk.Frame(left, bg=PANEL)
        row.grid(row=0, column=0, sticky="ew", pady=(0, 9))
        self.label(row, "素材库", size=16, bold=True).pack(side="left")
        self.button(row, "导入素材", self.choose_assets).pack(side="right")
        self.button(row, "片段区间", self.open_segment_editor).pack(side="right", padx=6)
        ttk.Checkbutton(row, text="仅片段", variable=self.only_segments,
                        command=lambda: self.refresh(save=False)).pack(side="left", padx=(6, 0))
        self.assets = self.table(left, ("file", "time"), (220, 56), ("素材", "时长"), 3, layout_row=1)
        self.assets.bind("<<TreeviewSelect>>", self.show_asset)

        preview = tk.Frame(left, bg="#132928", height=124, width=240)
        preview.grid(row=2, column=0, sticky="ew", pady=(9, 8))
        preview.pack_propagate(False)
        self.poster = tk.Label(preview, bg="#132928", fg="#b9ccc5", text="选中素材后查看预览")
        self.poster.pack(fill="both", expand=True)
        self.label(left, variable=self.origin_note, size=9, color=MUTED, wraplength=300, justify="left").grid(
            row=3, column=0, sticky="ew", pady=(0, 4))
        self.label(left, "镜头标签（用逗号隔开）", size=9, color=MUTED).grid(row=4, column=0, sticky="ew", pady=(0, 4))
        ttk.Entry(left, textvariable=self.tags).grid(row=5, column=0, sticky="ew")
        self.label(left, variable=self.visual_note, size=9, color=MUTED, wraplength=300, justify="left").grid(
            row=6, column=0, sticky="ew", pady=(5, 0))
        tools = tk.Frame(left, bg=PANEL)
        tools.grid(row=7, column=0, sticky="ew", pady=(7, 0))
        self.button(tools, "保存标签", self.save_tags).pack(side="left")
        self.button(tools, "Codex 识别", self.recognize_assets).pack(side="left", padx=6)
        self.button(tools, "播放素材", self.play_asset).pack(side="right")

        right = self.panel(body)
        right.grid(row=0, column=1, sticky="nsew")
        row = tk.Frame(right, bg=PANEL)
        row.pack(fill="x", pady=(0, 9))
        self.label(row, "文案与镜头", size=16, bold=True).pack(side="left")
        self.button(row, "业务资料与文案池", self.open_copy_desk).pack(side="right")
        self.button(row, "制作与审片", self.open_review_desk).pack(side="right", padx=7)
        self.button(row, "交付归档", lambda: ArchiveDesk(self)).pack(side="right")
        row = tk.Frame(right, bg=PANEL)
        row.pack(fill="x", pady=(0, 7))
        self.button(row, "Codex 匹配", self.match_visual, primary=True).pack(side="right")
        self.button(row, "按标签匹配", self.match).pack(side="right", padx=(7, 0))
        self.button(row, "编辑文案", self.edit_copy).pack(side="right", padx=7)
        self.button(row, "导入文案", self.choose_copy).pack(side="right")
        self.rows = self.table(right, ("copy", "shot"), (308, 170), ("旁白文案", "对应镜头"), 6)
        self.rows.bind("<<TreeviewSelect>>", self.show_row)
        selector = tk.Frame(right, bg=PANEL)
        selector.pack(fill="x", pady=(10, 0))
        self.label(selector, "所选句的镜头", color=MUTED).pack(side="left", padx=(0, 7))
        self.picker = ttk.Combobox(selector, state="readonly", textvariable=self.choice)
        self.picker.bind("<<ComboboxSelected>>", self.change_shot)
        self.picker.pack(side="left", expand=True, fill="x")
        self.label(right, variable=self.match_note, size=9, color=MUTED, wraplength=490, justify="left").pack(
            fill="x", pady=(7, 0))
        voice_row = tk.Frame(right, bg=PANEL)
        voice_row.pack(fill="x", pady=(9, 0))
        self.label(voice_row, "旁白音色", color=MUTED).pack(side="left", padx=(0, 7))
        self.voice_picker = ttk.Combobox(voice_row, state="readonly", width=25,
                                         values=tuple(p.VOICE_OPTIONS.values()), textvariable=self.voice_choice)
        self.voice_picker.bind("<<ComboboxSelected>>", self.change_voice)
        self.voice_picker.pack(side="left")
        self.button(voice_row, "配置 MiniMax Key", self.configure_minimax_key).pack(side="right")

        footer = tk.Frame(root, bg=DARK, padx=24, pady=13)
        footer.grid(row=3, column=0, sticky="ew", pady=(13, 0))
        self.label(footer, variable=self.output_label, bg=DARK, color="white", bold=True).pack(side="left")
        self.button(footer, "生成剪映草稿", lambda: self.start_job(True), primary=True).pack(side="right")
        self.button(footer, "生成旁白与字幕", lambda: self.start_job(False), quiet=True).pack(side="right", padx=8)
        self.button(footer, "试听旁白", self.listen, quiet=True).pack(side="right")
        self.button(footer, "打开剪映", self.open_editor, quiet=True).pack(side="right", padx=8)
        self.button(footer, "输出文件", self.open_output, quiet=True).pack(side="right")

        status = tk.Frame(root, bg=BG, padx=24, pady=6)
        status.grid(row=4, column=0, sticky="ew")
        self.status = self.label(status, variable=self.note, bg=BG, color=MUTED, size=9, wraplength=1060, justify="left")
        self.status.pack(fill="x")
        self.draft_label = self.label(status, variable=self.draft_option, bg=BG, color=MUTED, size=8)
        self.draft_label.pack(fill="x")

    def show_home(self):
        self.advanced.grid_remove()
        self.home.frame.grid(row=0, column=0, sticky="nsew")

    def show_advanced(self):
        self.save_topic()
        self.home.player.stop()
        self.home.frame.grid_remove()
        self.advanced.grid(row=0, column=0, sticky="nsew")

    def save_topic(self):
        if self.busy or self.switching_project:
            return
        topic = self.home.topic.get().strip()
        if topic != self.project.get("quick_topic", ""):
            self.project["quick_topic"] = topic
            self.save_project()

    def open_quick_settings(self):
        window = tk.Toplevel(self.root, bg=BG)
        window.title("设置")
        window.transient(self.root)
        window.grab_set()
        panel = self.panel(window)
        panel.pack(fill="both", expand=True, padx=10, pady=10)
        row = ttk.Frame(panel)
        row.pack(fill="x")
        self.label(row, "旁白音色").pack(side="left", padx=(0, 8))
        voice = ttk.Combobox(row, state="readonly", values=tuple(p.VOICE_OPTIONS.values()),
                             textvariable=self.voice_choice, width=26)
        voice.bind("<<ComboboxSelected>>", self.change_voice)
        voice.pack(side="left")
        self.button(panel, "配置 MiniMax Key", self.configure_minimax_key, managed=False).pack(anchor="w", pady=8)
        self.button(panel, "选择剪映草稿目录", self.pick_root, managed=False).pack(anchor="w")
        self.label(panel, variable=self.draft_option, color=MUTED, wraplength=400).pack(fill="x", pady=8)
        self.button(panel, "打开制作工具", lambda: (window.destroy(), self.show_advanced()),
                    managed=False).pack(anchor="w")

    def rename(self, *_):
        if self.busy or self.switching_project:
            return
        self.project["title"] = self.title.get().strip() or "短视频项目"
        self.save_project()

    def save_project(self):
        self.library.save()

    def switch_project(self, identifier):
        self.project = self.library.activate(identifier)
        if self.delivery_window and self.delivery_window.winfo_exists():
            self.delivery_window.destroy()
            self.start_delivery = None
        self.prepared = None
        self.switching_project = True
        try:
            self.title.set(self.project["title"])
            self.home.topic.set(self.project.get("quick_topic", ""))
            self.voice_choice.set(p.VOICE_OPTIONS[p.voice_provider(self.project)])
            self.draft_option.set(self.project.get("draft_root") or str(p.default_draft_root()))
        finally:
            self.switching_project = False
        self.last_result = self.project.get("last_draft") if projects.draft_exists(self.project) else None
        self.output_label.set(f"上次草稿  ·  {self.last_result['duration']:.2f} 秒" if self.last_result else "等待生成")
        self.assets.selection_remove(*self.assets.selection())
        self.rows.selection_remove(*self.rows.selection())
        self.refresh(save=False)
        self.home.sync_result()
        self.home.status.set("")
        self.note.set(f"已打开项目「{self.project['title']}」。")

    def open_projects(self):
        if self.busy or self.delivery_active:
            self.note.set("当前操作完成后可切换项目。")
            return
        window = tk.Toplevel(self.root, bg=BG)
        window.title("项目列表")
        window.geometry(f"820x490+{self.root.winfo_rootx() + 36}+{self.root.winfo_rooty() + 56}")
        window.minsize(690, 415)
        window.transient(self.root)
        window.grab_set()
        panel = self.panel(window)
        panel.pack(fill="both", expand=True, padx=12, pady=12)
        table = self.table(panel, ("title", "content", "state"), (315, 126, 125), ("项目名称", "已配镜头 / 文案", "交付状态"), 6)
        controls = tk.Frame(panel, bg=PANEL)
        controls.pack(fill="x", pady=(10, 0))
        info = tk.StringVar()
        self.label(panel, variable=info, color=MUTED, wraplength=720).pack(fill="x", pady=(10, 6))
        recover = tk.Frame(panel, bg=PANEL)
        recover.pack(fill="x")
        self.label(recover, "旧草稿", color=MUTED).pack(side="left", padx=(0, 8))
        draft_picker = ttk.Combobox(recover, state="readonly")
        draft_picker.pack(side="left", fill="x", expand=True)
        receipts = {}

        try:
            saved = batch.load_checkpoint()
        except (ValueError, OSError):
            saved = {}
        queued = {record["run_id"] for record in saved.get("jobs", ())}
        if self.batch_delivery:
            queued.update(self.batch_delivery.jobs)
        used = {projects.draft_run(record) for record in self.library.entries.values()}
        legacy = [draft for draft in delivery.available_drafts() if Path(draft["output"]).name not in used]
        draft_picker.configure(values=[draft["name"] for draft in legacy], state="readonly" if legacy else "disabled")
        if legacy:
            draft_picker.current(0)
        for identifier, record in self.library.entries.items():
            receipt = receipts[identifier] = (record.get("quick_delivery")
                                               or projects.latest_receipt(record.get("last_draft")))
            row_count = len(record["rows"])
            matches = sum(bool(row["asset"]) for row in record["rows"])
            run = projects.draft_run(record)
            state = ("已交付" if receipt else "已加入队列" if run in queued else "待交付" if projects.draft_exists(record)
                     else "已生成视频" if quick_video.existing_result(record) else "草稿缺失" if run else "编辑中")
            table.insert("", "end", iid=identifier, values=(record["title"], f"{matches} / {row_count}", state))

        def selected():
            return next(iter(table.selection()), self.library.active)

        def activate(identifier):
            try:
                self.switch_project(identifier)
            except OSError as error:
                messagebox.showerror("无法打开项目", str(error), parent=window)
            else:
                window.destroy()

        def add(record):
            try:
                identifier = self.library.add(record)
            except OSError as error:
                messagebox.showerror("无法保存项目", str(error), parent=window)
            else:
                activate(identifier)

        def new():
            title = simpledialog.askstring("新建项目", "输入项目名称。", parent=window)
            if title and title.strip():
                add(projects.new_project(title.strip(), self.project))

        def restore():
            index = draft_picker.current()
            if index < 0:
                return
            try:
                record = projects.restore_project(legacy[index], self.project)
            except (OSError, ValueError, KeyError) as error:
                messagebox.showerror("无法恢复旧草稿", str(error), parent=window)
            else:
                add(record)

        def queue():
            record = self.library.entries[selected()]
            if projects.draft_exists(record):
                window.destroy()
                self.open_batch_delivery(default_target=record.get("feishu_folder", ""))
                if self.batch_delivery:
                    self.batch_delivery.add_draft(record["last_draft"], target=record.get("feishu_folder"))

        def update_selection(_=None):
            key = selected()
            record = self.library.entries[key]
            info.set(record.get("last_draft", {}).get("name", "此项目尚未生成剪映草稿。"))
            link_button.configure(state="normal" if receipts[key] else "disabled")
            queue_button.configure(state="normal" if projects.draft_exists(record) and not receipts[key] else "disabled")

        self.button(controls, "打开项目", lambda: activate(selected()), primary=True, managed=False).pack(side="left")
        self.button(controls, "新建项目", new, managed=False).pack(side="left", padx=7)
        link_button = self.button(controls, "打开飞书成片", lambda: self.open_file(receipts[selected()]["url"]), managed=False)
        link_button.pack(side="right")
        queue_button = self.button(controls, "加入批量队列", queue, managed=False)
        queue_button.pack(side="right", padx=7)
        self.button(recover, "从旧草稿恢复", restore, managed=False).pack(side="right", padx=(8, 0))
        table.bind("<<TreeviewSelect>>", update_selection)
        table.bind("<Double-1>", lambda event: activate(selected()) if table.identify_row(event.y) else None)
        table.bind("<Return>", lambda _: activate(selected()))
        table.selection_set(self.library.active)
        table.focus(self.library.active)
        table.focus_set()
        update_selection()

    def change_voice(self, *_):
        provider = tuple(p.VOICE_OPTIONS)[self.voice_picker.current()]
        self.project["voice_provider"] = provider
        self.save_project()
        self.prepared = None
        self.note.set(f"旁白已选用 {p.VOICE_OPTIONS[provider]}。重新生成后即可试听。")

    def configure_minimax_key(self):
        value = simpledialog.askstring("配置 MiniMax Key", "输入 MiniMax 开放平台的语音 API Key。",
                                       show="●", parent=self.root)
        if value is None:
            return
        try:
            minimax_voice.save_key(value)
        except (ValueError, OSError) as error:
            self.error(error)
        except Exception:
            self.error("无法保存 MiniMax Key。请检查 Windows 凭据管理器。")
        else:
            self.prepared = None
            self.note.set("MiniMax Key 已保存在 Windows 凭据管理器。可以生成旁白与字幕。")

    def selected(self, tree):
        selection = tree.selection()
        return int(selection[0]) if selection else None

    def refresh(self, *, save=True):
        assets = self.project["assets"]
        rows = self.project["rows"]
        a, r = self.selected(self.assets), self.selected(self.rows)
        self.assets.delete(*self.assets.get_children())
        self.rows.delete(*self.rows.get_children())
        self.shot_paths = [""] + [asset["path"] for asset in assets]
        self.shot_labels = ["未选择镜头"] + [
            f"{i:02d}  {'原片 · ' if asset.get('source_only') else ''}{asset['name']}"
            for i, asset in enumerate(assets, 1)
        ]
        self.picker.configure(values=self.shot_labels)
        by_path = {asset["path"]: asset["name"] for asset in assets}
        visible = []
        for i, asset in enumerate(assets):
            if self.only_segments.get() and not asset.get("origin"):
                continue
            visible.append(i)
            name = f"原片 · {asset['name']}" if asset.get("source_only") else asset["name"]
            self.assets.insert("", "end", iid=str(i), values=(name, f"{asset['seconds']:.2f} 秒"))
        for i, row in enumerate(rows):
            self.rows.insert("", "end", iid=str(i), values=(row["line"], by_path.get(row["asset"], "待配镜头")))
        count = sum(row["asset"] in by_path for row in rows)
        self.summary.set(f"{len(assets)} 段素材  ·  {len(rows)} 句文案  ·  {count} 句已配镜头")
        if visible:
            self.assets.selection_set(str(a if a in visible else visible[0]))
        else:
            self.show_asset()
        if rows:
            self.rows.selection_set(str(min(r or 0, len(rows) - 1)))
        self.show_row()
        if save:
            self.save_project()
        self.home.sync_assets()

    def show_asset(self, *_):
        index = self.selected(self.assets)
        if index is None:
            self.tags.set("")
            self.origin_note.set("")
            self.visual_note.set("Codex 识别会发送素材的抽样画面。")
            self.poster.configure(image="", text="选中素材后查看预览")
            return
        asset = self.project["assets"][index]
        origin = asset.get("origin")
        self.origin_note.set(
            f"原片 {Path(origin['path']).name} · {segments.timecode(origin['start_ms'])}–{segments.timecode(origin['end_ms'])}"
            if origin else ("原片 · 可继续切段" if asset.get("source_only") else "可用「片段区间」从素材中切取镜头。")
        )
        visual = p.visual_labels(asset)
        self.tags.set(p.effective_tags(asset, visual))
        if asset.get("source_only"):
            self.visual_note.set("自动匹配使用已切的镜头片段。")
        elif asset["tags"] or asset.get("tags_reviewed"):
            self.visual_note.set("已保存手工标签")
        elif visual and visual["tags"]:
            self.visual_note.set(f"待复核｜{visual['description']}")
        elif visual:
            self.visual_note.set(f"请手填标签｜{visual['description'] or '画面无法确认'}")
        else:
            self.visual_note.set("Codex 识别会发送素材的抽样画面。")
        try:
            self.preview_image = tk.PhotoImage(file=str(p.thumbnail(asset)))
            self.poster.configure(image=self.preview_image, text="")
        except (OSError, ValueError, tk.TclError):
            self.poster.configure(image="", text="无法读取素材预览")

    def show_row(self, *_):
        index = self.selected(self.rows)
        row = self.project["rows"][index] if index is not None else {}
        path = row.get("asset", "")
        position = self.shot_paths.index(path) if path in self.shot_paths else 0
        self.choice.set(self.shot_labels[position])
        reason = row.get("match_reason")
        if reason:
            self.match_note.set(f"{'画面依据' if path else '素材缺口'}｜{reason}")
        else:
            self.match_note.set("Codex 匹配会发送文案和镜头描述。可逐句调整镜头。")

    def change_shot(self, *_):
        index = self.selected(self.rows)
        if self.busy or index is None:
            self.show_row()
            return
        chosen = self.picker.current()
        if chosen < 0:
            return
        row = self.project["rows"][index]
        row["asset"] = self.shot_paths[chosen]
        row.pop("match_reason", None)
        self.refresh()
        self.note.set(f"已更新第 {index + 1} 句的镜头。")

    def demo(self):
        try:
            sample = p.load_demo()
            project = projects.new_project(sample["title"], self.project) | sample
            self.switch_project(self.library.add(project))
            self.note.set("已载入五段实拍和五句文案。点「按标签匹配」查看对应镜头。")
        except (OSError, ValueError) as error:
            self.error(error)

    def choose_assets(self):
        paths = filedialog.askopenfilenames(title="导入视频素材", filetypes=[
            ("视频", " ".join("*" + suffix for suffix in sorted(p.VIDEO_TYPES))), ("全部文件", "*.*")])
        known = {asset["path"] for asset in self.project["assets"]}
        added, errors = 0, []
        for path in paths:
            try:
                asset = p.clip_info(path)
                if asset["path"] not in known:
                    self.project["assets"].append(asset)
                    known.add(asset["path"])
                    added += 1
            except (ValueError, OSError) as error:
                errors.append(str(error))
        if paths:
            self.refresh()
            self.note.set(f"导入 {added} 段新素材。可点「Codex 识别」生成镜头标签。")
            self.home.status.set("素材已就绪。填一句想讲什么，再点「生成视频」。" if self.project["assets"] else "")
        if errors:
            self.error("\n".join(errors))

    def open_segment_editor(self):
        index = self.selected(self.assets)
        if index is None or self.busy or self.delivery_active:
            self.note.set("请选择一段素材，或等待当前操作结束后再切段。")
            return
        asset = self.project["assets"][index]
        try:
            source = segments.original(asset)
        except (OSError, ValueError) as error:
            self.error(error)
            return
        dialog = tk.Toplevel(self.root, bg=PANEL)
        dialog.title("片段区间")
        dialog.transient(self.root)
        dialog.grab_set()
        panel = self.panel(dialog)
        panel.pack(fill="both", expand=True)
        panel.columnconfigure(1, weight=1)
        total = segments.duration_ms(source)
        origin = asset.get("origin")
        timing = (("开始", origin["start_ms"] if origin else 0),
                  ("结束", origin["end_ms"] if origin else min(4000, total)))
        self.label(panel, source["name"], bold=True, wraplength=440, justify="left").grid(
            row=0, column=0, columnspan=2, sticky="ew")
        self.label(panel, f"原片时长 {segments.timecode(total)}", size=9, color=MUTED).grid(
            row=1, column=0, columnspan=2, sticky="ew", pady=(4, 10))
        entries = []
        for row, (label, value) in enumerate(timing, 2):
            self.label(panel, label).grid(row=row, column=0, padx=(0, 12), pady=4)
            entry = ttk.Entry(panel, width=27)
            entry.insert(0, segments.timecode(value))
            entry.grid(row=row, column=1, sticky="ew", pady=4)
            entries.append(entry)
        status = self.label(panel, "输入秒数或时间码，预览后可保存到镜头库。", color=MUTED,
                            wraplength=440, justify="left")
        status.grid(row=4, column=0, columnspan=2, sticky="ew", pady=9)
        controls = tk.Frame(panel, bg=PANEL)
        controls.grid(row=5, column=0, columnspan=2, sticky="ew")
        buttons = []

        def submit(mode):
            try:
                start_ms, end_ms = segments.interval(source, entries[0].get(), entries[1].get())
            except ValueError as error:
                status.configure(text=str(error))
                return
            self.disable_buttons()
            for button in buttons:
                button.configure(state="disabled")
            status.configure(text="FFmpeg 正在准备这个区间…")
            results = Queue()

            def task():
                try:
                    results.put((segments.cut(source, start_ms, end_ms), ""))
                except Exception as error:
                    results.put((None, str(error)))

            def complete():
                try:
                    clip, error = results.get_nowait()
                except Empty:
                    dialog.after(100, complete)
                    return
                self.enable_buttons()
                for button in buttons:
                    button.configure(state="normal")
                if error:
                    status.configure(text=error)
                    return
                if mode == "preview":
                    self.open_file(clip["path"])
                    status.configure(text="已打开区间预览，可继续调整。")
                    return
                try:
                    self.store_segment(clip, index if mode == "replace" else None)
                except (OSError, ValueError) as error:
                    status.configure(text=str(error))
                    return
                dialog.destroy()

            Thread(target=task, daemon=True).start()
            dialog.after(100, complete)

        def action(label, mode, primary=False):
            button = self.button(controls, label, lambda: submit(mode), primary=primary, managed=False)
            button.pack(side="left", padx=(0, 7))
            buttons.append(button)

        action("预览区间", "preview")
        action("保存调整" if origin else "加入镜头库", "replace" if origin else "add", primary=True)
        if origin:
            action("另存为片段", "add")
        dialog.protocol("WM_DELETE_WINDOW", lambda: dialog.destroy() if not self.busy else None)

    def store_segment(self, clip, replacing=None):
        previous_assets, previous_rows = self.project["assets"], self.project["rows"]
        path = clip["path"]
        original = clip["origin"]["path"]
        position = next((i for i, asset in enumerate(previous_assets) if asset["path"] == path), None)
        assets = [{**asset, "source_only": True} if asset["path"] == original else asset
                  for asset in previous_assets]
        rows = previous_rows
        if replacing is not None and position != replacing:
            if position is not None:
                raise ValueError("镜头库已存在这个区间，可直接选用该片段。")
            old = assets[replacing]["path"]
            assets[replacing] = clip
            position = replacing
            rows = [{**row, "asset": path, "match_reason": ""} if row["asset"] == old else row
                    for row in previous_rows]
        elif position is None:
            position = len(assets)
            assets.append(clip)
        self.project["assets"], self.project["rows"] = assets, rows
        try:
            self.save_project()
        except OSError:
            self.project["assets"], self.project["rows"] = previous_assets, previous_rows
            raise
        self.refresh(save=False)
        self.assets.selection_set(str(position))
        self.assets.see(str(position))
        note = "已保存片段，可识别和匹配。"
        if replacing is not None and position == replacing and previous_assets[replacing]["path"] != path:
            note = "区间已更新，请复核使用该片段的文案，并重新识别标签。"
        self.note.set(note)

    def choose_copy(self):
        path = filedialog.askopenfilename(title="导入文案", filetypes=[("文案文本", "*.txt *.md"), ("全部文件", "*.*")])
        if path:
            try:
                self.set_copy(p.read_copy(path))
            except (ValueError, OSError) as error:
                self.error(error)

    def open_copy_desk(self):
        if self.busy or self.delivery_active:
            self.note.set("请等待当前操作结束后再打开文案池。")
            return None
        return CopyDesk(self)

    def open_review_desk(self):
        if self.busy or self.delivery_active:
            self.note.set("请等待当前操作结束后再审片。")
            return None
        return ReviewDesk(self)

    def edit_copy(self):
        dialog = tk.Toplevel(self.root, bg=PANEL)
        dialog.title("编辑旁白文案")
        dialog.geometry("650x440")
        dialog.transient(self.root)
        dialog.grab_set()
        self.label(dialog, "每行写一个镜头对应的旁白。", color=MUTED, padx=16, pady=11).pack(fill="x")
        editor = tk.Text(dialog, wrap="word", undo=True, bg="#f5f9f6", fg=INK, relief="flat", padx=10, pady=8)
        editor.pack(expand=True, fill="both", padx=16)
        editor.insert("1.0", "\n".join(row["line"] for row in self.project["rows"]))
        editor.focus_set()

        def save():
            try:
                self.set_copy(editor.get("1.0", "end-1c"))
                dialog.destroy()
            except ValueError as error:
                messagebox.showerror("无法保存", str(error), parent=dialog)

        tk.Button(dialog, text="保存文案", command=save, bg=ACCENT, fg=DARK, relief="flat", padx=14, pady=6).pack(
            side="right", padx=16, pady=12)

    def set_copy(self, text):
        p.apply_copy(self.project, text)
        self.refresh()
        self.note.set(f"已保存 {len(self.project['rows'])} 句文案。")

    def save_tags(self):
        index = self.selected(self.assets)
        if index is not None:
            asset = self.project["assets"][index]
            asset["tags"] = self.tags.get().strip()
            asset["tags_reviewed"] = True
            self.save_project()
            self.visual_note.set("已保存手工标签")
            self.note.set("镜头标签已保存。")

    def recognize_assets(self):
        if self.busy or self.delivery_active:
            self.note.set("请等待当前操作结束后再识别素材。")
            return
        pending = [asset.copy() for asset in self.project["assets"]
                   if not asset.get("source_only") and not asset["tags"]
                   and not asset.get("tags_reviewed") and not p.visual_labels(asset)]
        if not pending:
            self.note.set("当前没有待识别素材。可导入新素材，或直接匹配已标注的镜头。")
            return
        try:
            binary = shot_labels.executable()
        except ValueError as error:
            self.error(error)
            return
        self.visual_save_error = ""
        self.disable_buttons()
        self.note.set(f"正在为 {len(pending)} 段素材提取识别画面…")

        def task():
            try:
                for start in range(0, len(pending), shot_labels.BATCH_SIZE):
                    clips = pending[start:start + shot_labels.BATCH_SIZE]
                    self.events.put(("progress", f"Codex 正在识别第 {start + 1}–{start + len(clips)} 段，共 {len(pending)} 段…"))
                    self.events.put(("visual_labels", shot_labels.label(binary, clips)))
                self.events.put(("visual_done", len(pending)))
            except Exception as error:
                self.events.put(("visual_error", str(error)))

        Thread(target=task, daemon=True).start()

    def play_asset(self):
        index = self.selected(self.assets)
        if index is not None:
            self.open_file(self.project["assets"][index]["path"])

    def match(self):
        if not self.project["assets"] or not self.project["rows"]:
            self.note.set("需要先导入素材和文案。")
            return
        matched = p.auto_match(self.project)
        remaining = len(self.project["rows"]) - matched
        self.refresh()
        self.note.set(f"已匹配 {matched} 句，可逐句查看或调整。" if not remaining else
                      f"已匹配 {matched} 句，还有 {remaining} 句需要手动选片。")

    def match_visual(self):
        if self.busy or self.delivery_active:
            self.note.set("请等待当前操作结束后再匹配镜头。")
            return
        rows = self.project["rows"]
        if not rows or not self.project["assets"]:
            self.note.set("需要先导入素材和文案。")
            return
        lines = {index: row["line"] for index, row in enumerate(rows) if not row["asset"]}
        if not lines:
            self.note.set("文案均已有镜头。清除某句的现有选择后可重新匹配。")
            return
        candidates = shot_labels.matching_candidates(self.project["assets"])
        if not candidates:
            self.note.set("还没有带标签的素材。可先点「Codex 识别」或手填标签。")
            return
        try:
            binary = shot_labels.executable()
        except ValueError as error:
            self.error(error)
            return
        self.disable_buttons()
        self.note.set(f"Codex 正在为 {len(lines)} 句文案核对镜头…")

        def task():
            try:
                self.events.put(("visual_matches", shot_labels.match(binary, lines, candidates)))
            except Exception as error:
                self.events.put(("match_error", str(error)))

        Thread(target=task, daemon=True).start()

    def pick_root(self):
        current = Path(self.draft_option.get())
        path = filedialog.askdirectory(title="选择剪映的本地草稿目录",
                                       initialdir=str(current) if current.is_dir() else None)
        if path:
            self.draft_option.set(path)
            self.project["draft_root"] = path
            self.save_project()

    def start_job(self, make_draft):
        if self.busy:
            return
        project = deepcopy(self.project)
        root = Path(self.draft_option.get())
        try:
            stamp = p.signature(project)
            if make_draft and not root.is_dir():
                raise ValueError("剪映草稿目录还未建立，请先打开剪映，或选择实际的草稿目录。")
            if make_draft and importlib.util.find_spec("pyJianYingDraft") is None:
                raise ValueError("剪映草稿组件缺失，请通过「启动工作台.cmd」启动。")
        except (ValueError, OSError) as error:
            self.error(error)
            return
        self.last_result = None
        self.output_label.set("正在处理")
        self.disable_buttons()
        self.note.set("正在检查素材和文案…")
        previous = self.prepared

        def task():
            def progress(text):
                self.events.put(("progress", text))
            try:
                if (previous and previous[0] == stamp and previous[1]["audio"].is_file()
                        and (previous[1]["folder"] / "字幕.srt").is_file()
                        and (previous[1]["folder"] / "制作清单.json").is_file()):
                    prepared = previous[1]
                else:
                    prepared = p.prepare(project, progress, previous[1]["folder"] if previous else None)
                self.events.put(("prepared", (stamp, prepared)))
                result = p.export_draft(project, prepared, root, progress) if make_draft else None
                self.events.put(("success", (prepared, result)))
            except Exception as error:
                self.events.put(("error", str(error)))

        Thread(target=task, daemon=True).start()

    def start_quick_video(self):
        if self.busy or self.delivery_active:
            return
        topic = self.home.topic.get().strip()
        if not self.project["assets"]:
            self.home.status.set("请先导入实拍视频，可以一次选多个。")
            return
        if not topic or len(topic) > 240:
            self.home.status.set("请用一句话填写想讲的内容，最多 240 字。")
            self.home.entry.focus_set()
            return
        try:
            self.save_topic()
            self.home.player.stop()
        except (ValueError, OSError) as error:
            self.error(error)
            return
        project = deepcopy(self.project)
        self.disable_buttons()
        self.home.status.set("正在读取实拍素材…")

        def task():
            try:
                result, prepared = quick_video.make(project, topic, lambda note: self.events.put(("progress", note)))
                project.update(quick_result=result, quick_delivery={})
                self.events.put(("quick_success", (project, prepared)))
            except Exception as error:
                self.events.put(("quick_error", str(error)))

        Thread(target=task, daemon=True).start()

    def accept_quick_video(self, project, prepared):
        previous = self.project.copy()
        self.project.update(project)
        try:
            self.save_project()
        except OSError:
            self.project.clear()
            self.project.update(previous)
            raise
        self.prepared = (prepared["signature"], prepared)
        self.switching_project = True
        try:
            self.title.set(project["title"])
            self.voice_choice.set(p.VOICE_OPTIONS[p.voice_provider(project)])
        finally:
            self.switching_project = False
        self.refresh(save=False)
        self.home.sync_result()
        self.home.status.set(f"视频已生成，可以播放、逐句修改或导出发布包。旁白 · {prepared['voice']}")

    def start_shot_list(self):
        if self.busy or self.delivery_active:
            return
        topic = self.home.topic.get().strip()
        if not topic or len(topic) > 240:
            self.home.status.set("先在上面用一句话写这条视频想讲什么，再出拍摄清单。")
            self.home.entry.focus_set()
            return
        self.save_topic()
        self.disable_buttons()
        self.home.status.set("正在按主题写拍摄清单…")

        def task():
            try:
                self.events.put(("shot_list", shot_list.make(shot_labels.executable(), topic)))
            except Exception as error:
                self.events.put(("quick_error", str(error)))

        Thread(target=task, daemon=True).start()

    def show_shot_list(self):
        if self.project.get("shot_list"):
            quick_windows.ShotListWindow(self)

    def show_reshoot(self):
        result = quick_video.existing_result(self.project)
        if result and quick_video.needs_reshoot(result):
            quick_windows.ReshootWindow(self, result)

    def open_beat_editor(self):
        result = quick_video.existing_result(self.project)
        if not result or self.busy:
            return
        if not result.get("plan"):
            self.error("这条视频是旧版本生成的，没有逐句记录。请重新点「生成视频」后再逐句修改。")
            return
        try:
            self.home.player.stop()
            quick_windows.BeatEditor(self, result)
        except (OSError, ValueError) as error:
            self.error(error)

    def start_quick_remake(self, edits):
        result = quick_video.existing_result(self.project)
        if not result or self.busy or self.delivery_active:
            return
        project = deepcopy(self.project)
        self.disable_buttons()
        self.home.status.set("正在按修改重新生成…")

        def task():
            try:
                fresh, prepared = quick_video.remake(project, result, edits,
                                                     lambda note: self.events.put(("progress", note)))
                project.update(quick_result=fresh, quick_delivery={})
                self.events.put(("quick_success", (project, prepared)))
            except Exception as error:
                self.events.put(("quick_error", str(error)))

        Thread(target=task, daemon=True).start()

    def export_quick_package(self):
        result = quick_video.existing_result(self.project)
        if not result or self.busy:
            return
        if not result.get("cover_frame"):
            self.error("这条视频是旧版本生成的，没有封面和各平台文案。请重新点「生成视频」后再导出。")
            return
        if not quick_windows.confirm_wording(self, result):
            return
        parent = filedialog.askdirectory(title="选择发布包保存位置", mustexist=True)
        if not parent:
            return
        self.home.player.stop()
        self.disable_buttons()
        self.home.status.set("正在导出发布包…")

        def task():
            try:
                self.events.put(("quick_exported", (result, publish.export(result, parent))))
            except Exception as error:
                self.events.put(("quick_error", str(error)))

        Thread(target=task, daemon=True).start()

    def open_folder(self, folder):
        try:
            os.startfile(folder)
        except (AttributeError, OSError) as error:
            self.error(f"无法打开文件夹：{error}")

    def edit_quick_in_jianying(self):
        result = quick_video.existing_result(self.project)
        if not result or self.busy:
            return
        root = Path(self.draft_option.get())
        if not root.is_dir():
            self.error("请在设置中选择已安装剪映的草稿目录。")
            return
        project = deepcopy(self.project)
        self.home.player.stop()
        self.disable_buttons()
        self.home.status.set("正在准备剪映草稿…")

        def task():
            try:
                prepared = quick_video.prepared_result(project, result)
                draft = p.export_draft(project, prepared, root, lambda note: self.events.put(("progress", note)))
                self.events.put(("quick_draft", draft))
            except Exception as error:
                self.events.put(("quick_error", str(error)))

        Thread(target=task, daemon=True).start()

    def open_quick_delivery(self):
        result = quick_video.existing_result(self.project)
        if not result or self.busy or self.delivery_active:
            return
        value = simpledialog.askstring("交付飞书", "输入这条视频要上传到的飞书文件夹链接。",
                                       initialvalue=self.project.get("feishu_folder", ""), parent=self.root)
        if not value:
            return
        try:
            target = delivery.folder_token(value)
            self.project["feishu_folder"] = value.strip()
            self.save_project()
            self.home.player.stop()
        except (OSError, ValueError) as error:
            self.error(error)
            return
        self.disable_buttons()
        self.home.status.set("正在上传已预览的 MP4…")

        def task():
            try:
                video = Path(result["video"])
                receipt = delivery.receipt_for(video)
                if (receipt.get("folder_token") != target or not receipt.get("file_token")
                        or receipt.get("sha256") != p.file_hash(video)):
                    receipt = delivery.deliver(video, target, Event(),
                                               lambda note: self.events.put(("progress", note)),
                                               title=Path(quick_video.save_name(result)).stem)
                self.events.put(("quick_delivered", receipt))
            except Exception as error:
                self.events.put(("quick_error", str(error)))

        Thread(target=task, daemon=True).start()

    def poll(self):
        try:
            while True:
                event, payload = self.events.get_nowait()
                if event == "progress":
                    self.note.set(payload)
                    if not self.advanced.winfo_ismapped():
                        self.home.status.set(payload)
                elif event == "prepared":
                    self.prepared = payload
                elif event == "quick_success":
                    self.enable_buttons()
                    try:
                        self.accept_quick_video(*payload)
                    except (OSError, ValueError) as error:
                        self.error(error)
                elif event == "shot_list":
                    self.enable_buttons()
                    self.project["shot_list"] = payload
                    try:
                        self.save_project()
                    except OSError as error:
                        self.error(error)
                    self.home.sync_shot_list()
                    self.home.status.set(f"拍摄清单已写好，共 {len(payload['items'])} 条。可以复制发到手机。")
                    quick_windows.ShotListWindow(self)
                elif event == "quick_exported":
                    self.enable_buttons()
                    result, folder = payload
                    self.home.status.set(f"发布包已导出 · {folder.name}")
                    quick_windows.PublishWindow(self, result, folder)
                elif event == "quick_draft":
                    self.enable_buttons()
                    self.last_result = self.project["last_draft"] = payload
                    try:
                        self.save_project()
                    except OSError as error:
                        self.error(error)
                    else:
                        self.home.status.set("剪映草稿已生成，正在打开…")
                        self.open_editor()
                elif event == "quick_delivered":
                    self.enable_buttons()
                    self.project["quick_delivery"] = payload
                    try:
                        self.save_project()
                    except OSError as error:
                        self.error(error)
                    else:
                        self.home.status.set(f"飞书已交付 · {payload['name']}")
                elif event == "quick_error":
                    self.enable_buttons()
                    self.error(payload)
                elif event == "visual_labels":
                    assets = self.project["assets"]
                    self.project["assets"] = [
                        {**asset, "visual_labels": payload[asset["path"]]} if asset["path"] in payload else asset
                        for asset in assets
                    ]
                    try:
                        self.save_project()
                    except OSError as error:
                        self.project["assets"] = assets
                        self.visual_save_error = str(error)
                    self.show_asset()
                elif event == "visual_done":
                    self.enable_buttons()
                    if self.visual_save_error:
                        self.error(f"部分识别结果未能保存。{self.visual_save_error}")
                    else:
                        self.note.set(f"已识别 {payload} 段。可复核标签，或点「Codex 匹配」找对应镜头。")
                elif event == "visual_error":
                    self.enable_buttons()
                    self.error(f"镜头识别未完成。{self.visual_save_error or payload}")
                elif event == "visual_matches":
                    self.enable_buttons()
                    previous = self.project["rows"]
                    rows = previous.copy()
                    for index, (path, reason) in payload.items():
                        rows[index] = {**rows[index], "asset": path, "match_reason": reason}
                    self.project["rows"] = rows
                    try:
                        self.refresh()
                    except OSError as error:
                        self.project["rows"] = previous
                        self.refresh(save=False)
                        self.error(error)
                    else:
                        matched = sum(bool(path) for path, _ in payload.values())
                        remaining = len(payload) - matched
                        self.note.set(f"新增匹配 {matched} 句，{remaining} 句素材不足。请逐句核对依据。")
                elif event == "match_error":
                    self.enable_buttons()
                    self.error(f"镜头匹配未完成。{payload}")
                elif event == "success":
                    prepared, self.last_result = payload
                    duration = prepared["frames"] / p.FPS
                    holds = sum(bool(cut.freeze) for cut in prepared["cuts"])
                    tail = f"；{holds} 段素材补了片尾定格" if holds else ""
                    if self.last_result:
                        project = self.last_result
                        self.project["last_draft"] = project
                        self.save_project()
                        self.output_label.set(f"三轨草稿已生成  ·  {duration:.2f} 秒")
                        self.note.set(f"{project['name']}。点「打开剪映」进入草稿并人工微调{tail}。")
                        if project["warning"]:
                            self.note.set(f"草稿已写入。索引登记提示：{project['warning']}")
                    else:
                        self.output_label.set(f"旁白与字幕已生成  ·  {duration:.2f} 秒")
                        self.note.set(f"可试听 {prepared['voice']} 的旁白，字幕已按镜头时间生成{tail}。")
                    self.enable_buttons()
                elif event == "editor_opened":
                    result, promotions = payload
                    self.last_result = result
                    self.project["last_draft"] = result
                    try:
                        self.save_project()
                    except OSError as error:
                        self.error(error)
                    else:
                        summary = f"已关闭 {'、'.join(promotions)}。" if promotions else ""
                        self.note.set(f"已打开「{result['name']}」。{summary}请在剪映微调，完成后回来导出。")
                        self.home.status.set("已在剪映打开草稿。原 MP4 可在这里播放和保存。")
                    self.enable_buttons()
                elif event == "editor_error":
                    self.enable_buttons()
                    self.error(payload)
                else:
                    self.output_label.set("生成未完成")
                    self.enable_buttons()
                    self.error(payload)
        except Empty:
            pass
        self.root.after(100, self.poll)

    def disable_buttons(self):
        self.busy = True
        self.home.entry.configure(state="disabled")
        self.project_name.configure(state="disabled")
        self.voice_picker.configure(state="disabled")
        for button in self.buttons:
            if button.winfo_exists():
                button.configure(state="disabled")

    def enable_buttons(self):
        self.busy = False
        self.home.entry.configure(state="normal")
        self.project_name.configure(state="normal")
        self.voice_picker.configure(state="readonly")
        for button in self.buttons:
            if button.winfo_exists():
                button.configure(state="normal")

    def listen(self):
        if self.prepared:
            self.open_file(self.prepared[1]["audio"])
        else:
            self.note.set("请先生成旁白与字幕。")

    def open_output(self):
        if self.prepared:
            self.open_file(self.prepared[1]["folder"])
        elif self.project.get("last_draft"):
            self.open_file(self.project["last_draft"]["output"])
        else:
            self.note.set("生成旁白或草稿后即可查看输出文件。")

    def open_editor(self):
        if self.busy or self.delivery_active:
            self.note.set("请等待当前操作结束后再打开剪映。")
            return
        path = self.editor_executable()
        if not path:
            return
        result = deepcopy(self.last_result or self.project.get("last_draft"))
        if not result:
            try:
                subprocess.Popen([str(path)], cwd=path.parent)
            except OSError as error:
                self.error(error)
            return

        self.disable_buttons()
        self.note.set("正在打开当前工作台草稿…")

        def task():
            try:
                promotions = jianying_export.open_draft(
                    result, path, Event(), lambda note: self.events.put(("progress", note)))
                self.events.put(("editor_opened", (result, promotions)))
            except Exception as error:
                self.events.put(("editor_error", str(error)))

        Thread(target=task, daemon=True).start()

    def editor_executable(self):
        path = p.known_editor()
        if path:
            return path
        picked = filedialog.askopenfilename(
            title="请选择已安装的剪映程序 JianyingPro.exe",
            filetypes=[("剪映专业版", "JianyingPro.exe")], parent=self.root,
        )
        if not picked:
            self.note.set("请安装剪映专业版，或选择已安装的 JianyingPro.exe。")
            return None
        path = Path(picked).resolve()
        if path.name.casefold() != "jianyingpro.exe":
            self.error("请选择 JianyingPro.exe。")
            return None
        try:
            p.STATE.mkdir(parents=True, exist_ok=True)
            (p.STATE / "editor-path.txt").write_text(str(path), encoding="utf-8")
        except OSError as error:
            self.error(error)
            return None
        return path

    def resume_batch_delivery(self):
        try:
            saved = batch.load_checkpoint()
        except (OSError, ValueError) as error:
            self.note.set(f"无法读取批量交付记录。{error}")
            return
        if saved.get("resume"):
            self.open_batch_delivery(saved=saved)

    def open_batch_delivery(self, *, saved=None, default_target=None):
        if self.batch_delivery:
            self.batch_delivery.window.deiconify()
            self.batch_delivery.window.lift()
        elif self.delivery_active or self.busy:
            self.note.set("请等待当前工作台操作结束。")
        else:
            if saved is None:
                try:
                    saved = batch.load_checkpoint()
                except (OSError, ValueError) as error:
                    self.note.set(f"无法读取批量交付记录。{error}")
                    return
            if default_target is not None and not saved.get("jobs"):
                saved = {"target": default_target}
            self.batch_delivery = batch.BatchDelivery(self, saved)
            if saved.get("resume"):
                self.batch_delivery.start()

    def open_delivery(self, automatic=False):
        if self.batch_delivery and self.batch_delivery.running:
            self.open_batch_delivery()
            return
        draft = self.project.get("last_draft")
        try:
            finalized = archive.read(draft) if draft else None
        except (OSError, ValueError) as error:
            self.error(error)
            return
        if self.delivery_window and self.delivery_window.winfo_exists():
            if self.delivery_active or (draft, bool(finalized)) == self.delivery_draft:
                self.delivery_window.deiconify()
                self.delivery_window.lift()
                if automatic and not self.delivery_active:
                    self.start_delivery(True)
                return
            self.delivery_window.destroy()
        if not draft:
            self.note.set("先生成剪映草稿，再交付成片。")
            return
        try:
            base_path = delivery.export_file(draft)
            latest = projects.latest_receipt(draft)
            path = (Path(finalized["export_path"]) if finalized else
                    delivery.last_export_file(base_path, self.project.get("last_export") or latest.get("source")))
            receipt = delivery.receipt_for(path)
        except (OSError, ValueError) as error:
            self.error(error)
            return

        window = self.delivery_window = tk.Toplevel(self.root, bg=BG)
        self.delivery_draft = (draft, bool(finalized))
        window.title("飞书交付")
        window.transient(self.root)
        window.geometry(f"665x350+{max(0, self.root.winfo_rootx() + 30)}+{max(0, self.root.winfo_rooty() + 70)}")
        window.minsize(565, 315)
        panel = self.panel(window)
        panel.pack(fill="both", expand=True, padx=12, pady=12)
        target = tk.StringVar(value=self.project.get("feishu_folder", ""))
        export_title = tk.StringVar(value=path.stem)
        export_folder = tk.StringVar(value=str(path.parent))
        status = tk.StringVar(value=f"已上传 {receipt['name']}" if receipt else "在剪映完成微调后，点「导出并上传飞书」。")
        stop = Event()
        events = Queue()
        returned_to_workbench = False
        export_editor_pid = None
        export_dialog_title = f"导出-{draft['name']}"

        def add_input(label, value, readonly=False):
            self.label(panel, label, bold=True, size=9).pack(fill="x", pady=(5, 3))
            entry = ttk.Entry(panel, textvariable=value, state="readonly" if readonly else "normal")
            entry.pack(fill="x", pady=(0, 6))
            return entry

        add_input("剪映导出标题", export_title, True)
        add_input("剪映导出目录", export_folder, True)
        target_input = add_input("飞书文件夹链接或 ID", target)
        self.label(panel, variable=status, size=9, color=MUTED, wraplength=555, justify="left").pack(fill="x", pady=8)
        actions = tk.Frame(panel, bg=PANEL)
        actions.pack(side="bottom", fill="x", pady=(3, 0))

        def close_delivery():
            if self.delivery_active:
                stop.set()
                status.set("正在停止等待。剪映已开始的导出会在剪映中继续。")
            else:
                self.start_delivery = None
                window.destroy()

        def start(auto):
            nonlocal returned_to_workbench, export_editor_pid
            if self.delivery_active:
                return
            if self.busy:
                status.set("请等待当前工作台操作结束。")
                return
            if draft != self.project.get("last_draft"):
                status.set("已有新的剪映草稿。请重新打开「飞书交付」。")
                return
            try:
                if bool(archive.read(draft)) != bool(finalized):
                    status.set("当前草稿已定稿。请重新打开「飞书交付」以使用定稿成片目录。")
                    return
                token = delivery.folder_token(target.get())
                self.project["feishu_folder"] = target.get().strip()
                self.save_project()
            except (OSError, ValueError) as error:
                status.set(str(error))
                return
            self.delivery_active = True
            returned_to_workbench = False
            export_editor_pid = None
            stop.clear()
            target_input.configure(state="disabled")
            start_button.configure(state="disabled")
            retry_button.configure(state="disabled")
            open_button.configure(state="disabled")
            close_button.configure(text="停止等待")
            status.set("正在检查剪映导出文件…")

            def task():
                try:
                    def progress(text):
                        events.put(("progress", text))

                    def render(source=None, submitted=None):
                        render_observed = False

                        def render_started(editor_pid):
                            nonlocal render_observed
                            render_observed = True
                            events.put(("render_started", editor_pid))

                        rendered, promotions, editor_pid = delivery.render_video(
                            draft, stop, progress, on_render_started=render_started,
                            on_target=lambda path: events.put(("export_target", path)),
                            source=source, on_submit=submitted,
                        )
                        if not render_observed:
                            render_started(editor_pid)
                        events.put(("exported", rendered))
                        return rendered, promotions

                    if finalized:
                        result, promotions, reused = archive.deliver(
                            draft, token, stop, progress,
                            render=(lambda source, submit: render(source, submit)[1]) if auto else None,
                        )
                    else:
                        source, promotions = render() if auto else (path, ())
                        result = delivery.deliver(source, token, stop, progress, draft=draft)
                        reused = False
                    events.put(("done", (result, promotions, reused)))
                except InterruptedError:
                    events.put(("error", "已停止等待导出。"))
                except Exception as error:
                    events.put(("error", str(error)))

            Thread(target=task, daemon=True).start()

        def update():
            nonlocal receipt, path, returned_to_workbench, export_editor_pid
            try:
                while True:
                    kind, data = events.get_nowait()
                    if kind == "progress":
                        status.set(data)
                        continue
                    if kind == "render_started":
                        if not stop.is_set():
                            export_editor_pid = data
                            returned_to_workbench = jianying_export.return_to_workbench(
                                int(window.frame(), 0), export_editor_pid,
                            )
                            status.set("已切回工作台，正在等待剪映成片…" if returned_to_workbench else "剪映已开始导出，正在等待成片…")
                        continue
                    if kind == "export_target":
                        export_title.set(data.stem)
                        export_folder.set(str(data.parent))
                        continue
                    # Jianying can activate its completion window even after rendering in the background.
                    if kind in ("exported", "done") and export_editor_pid is not None and not stop.is_set():
                        jianying_export.return_to_workbench(
                            int(window.frame(), 0), export_editor_pid, editor_title=export_dialog_title,
                        )
                    if kind == "exported":
                        path = data
                        self.project["last_export"] = str(path)
                        self.save_project()
                        export_title.set(path.stem)
                        export_folder.set(str(path.parent))
                        continue
                    self.delivery_active = False
                    target_input.configure(state="normal")
                    start_button.configure(state="normal")
                    retry_button.configure(state="normal")
                    close_button.configure(text="关闭")
                    if kind == "done":
                        receipt, promotions, reused = data
                        summary = f"。已关闭 {'、'.join(promotions)}" if promotions else ""
                        status.set(f"{'已复用飞书回执' if reused else '已上传'} · {receipt['name']}{summary}")
                        prefix = "剪映开始导出后已切回工作台。" if returned_to_workbench else ""
                        self.note.set(f"{prefix}已沿用本版飞书成片。" if reused else
                                      f"{prefix}飞书交付成功，回执已保存在输出目录。")
                    else:
                        export_title.set(path.stem)
                        export_folder.set(str(path.parent))
                        status.set(data.splitlines()[0] or "飞书交付未完成。")
                        self.note.set(status.get())
                        if "\n" in data:
                            messagebox.showerror("飞书交付", data, parent=window)
                    window.lift()
                    open_button.configure(state="normal" if receipt.get("url") else "disabled")
            except Empty:
                pass
            window.after(100, update)

        self.start_delivery = start
        start_button = self.button(actions, "导出并上传飞书", lambda: start(True), primary=True, managed=False)
        start_button.pack(side="right")
        retry_button = self.button(actions, "上传已有成片", lambda: start(False), managed=False)
        retry_button.pack(side="right", padx=7)
        open_button = self.button(actions, "打开飞书成片", lambda: self.open_file(receipt["url"]), managed=False)
        open_button.pack(side="right", padx=7)
        open_button.configure(state="normal" if receipt.get("url") else "disabled")
        close_button = self.button(actions, "关闭", close_delivery, managed=False)
        close_button.pack(side="left")
        window.protocol("WM_DELETE_WINDOW", close_delivery)
        target_input.focus_set()
        window.after(100, update)
        if automatic:
            window.after_idle(lambda: start(True))

    def open_file(self, path):
        try:
            os.startfile(str(path))
        except OSError as error:
            self.error(error)

    def error(self, error):
        self.note.set(str(error).splitlines()[0])
        if not self.advanced.winfo_ismapped():
            self.home.status.set(self.note.get())
        messagebox.showerror("视频工作台", str(error), parent=self.root)

    def close(self):
        if self.busy:
            self.note.set("正在处理，请等待当前操作结束。")
            return
        if self.delivery_active:
            if self.batch_delivery and self.batch_delivery.running:
                self.batch_delivery.close(self.root.destroy)
                return
            self.delivery_window.lift()
            self.note.set("请先停止飞书交付，或等待上传完成。")
            return
        try:
            self.save_topic()
            self.home.player.stop()
        except (OSError, ValueError) as error:
            self.error(error)
            return
        self.root.destroy()


def main():
    import win32api
    import win32event
    import winerror

    workspace = hashlib.sha256(os.path.normcase(str(p.DATA_HOME)).encode()).hexdigest()[:16]
    name = f"Local\\VideoFactory.Workbench.{workspace}"
    wake = win32event.CreateEvent(None, False, False, name + ".Wake")
    instance = win32event.CreateMutex(None, False, name)
    already_running = win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS
    try:
        if already_running:
            win32event.SetEvent(wake)
            return
        root = tk.Tk()
        workbench = Workbench(root)
        requested = False

        def check_launch():
            nonlocal requested
            if win32event.WaitForSingleObject(wake, 0) == win32event.WAIT_OBJECT_0:
                requested = True
            if requested and not workbench.busy and not workbench.delivery_active:
                requested = False
                root.deiconify()
                root.lift()
                root.focus_force()
            root.after(200, check_launch)

        root.after(200, check_launch)
        root.mainloop()
    finally:
        instance.Close()
        wake.Close()


if __name__ == "__main__":
    main()
