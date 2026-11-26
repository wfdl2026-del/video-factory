"""Simple entry screen and local playback for the generated video."""

import ctypes
from ctypes import wintypes
from pathlib import Path
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from . import quick_video, shot_list


SCREEN = "#172d2c"


class LocalPreview:
    def __init__(self, app, panel):
        self.app = app
        self.alias = f"WorkbenchNarration{id(self)}"
        self.audio_open = False
        self.job = None
        self.frames = []
        self.picture = None
        self.result = None
        self.position = 0
        self.canvas = tk.Canvas(panel, width=270, height=480, bg=SCREEN, highlightthickness=0)
        self.canvas.pack(expand=True)
        self.frame_item = self.canvas.create_image(135, 240)
        self.placeholder = self.canvas.create_text(135, 240, text="生成后在这里看片", fill="#c5d9d0",
                                                   font=("Microsoft YaHei UI", 12))
        toolbar = tk.Frame(panel, bg=panel.cget("bg"))
        toolbar.pack(fill="x", pady=(8, 0))
        self.play = app.button(toolbar, "播放", self.toggle, managed=False)
        self.play.pack(side="left")
        self.time = tk.StringVar(value="")
        app.label(toolbar, variable=self.time, color="#516661").pack(side="left", padx=12)
        self.play.configure(state="disabled")
        self.mci = ctypes.windll.winmm.mciSendStringW
        self.mci.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.UINT, wintypes.HWND)
        self.mci.restype = wintypes.DWORD

    def command(self, action):
        reply = ctypes.create_unicode_buffer(80)
        code = self.mci(action, reply, len(reply), None)
        if code:
            raise ValueError(f"无法播放旁白（Windows 音频错误 {code}）。成片仍可保存。")
        return reply.value

    def load(self, result):
        self.stop()
        if self.audio_open:
            self.command(f"close {self.alias}")
            self.audio_open = False
        self.result = result
        self.position = 0
        self.frames = sorted((Path(result["video"]).parent / "frames").glob("*.jpg")) if result else []
        self.play.configure(state="normal" if self.frames else "disabled")
        self.canvas.itemconfigure(self.placeholder, state="hidden" if self.frames else "normal")
        if self.frames:
            self.draw()
        else:
            self.canvas.itemconfigure(self.frame_item, image="")
            self.picture = None
            self.time.set("")

    def draw(self):
        number = min(len(self.frames) - 1, self.position * quick_video.PREVIEW_FPS // 1000)
        with Image.open(self.frames[number]) as frame:
            self.picture = ImageTk.PhotoImage(frame)
        self.canvas.itemconfigure(self.frame_item, image=self.picture)
        self.time.set(f"{self.position / 1000:.1f} / {self.result['duration']:.2f} 秒")

    def toggle(self):
        try:
            if self.job is not None:
                self.stop()
                return
            if not self.audio_open:
                audio = Path(self.result["video"]).with_name("旁白.wav")
                self.command(f'open "{audio}" type waveaudio alias {self.alias}')
                self.audio_open = True
                self.command(f"set {self.alias} time format milliseconds")
            if self.position >= round(self.result["duration"] * 1000) - 60:
                self.position = 0
            self.command(f"play {self.alias} from {self.position}")
            self.play.configure(text="暂停")
            self.job = self.canvas.after(50, self.advance)
        except (OSError, ValueError) as error:
            self.app.error(error)

    def advance(self):
        self.job = None
        try:
            if self.command(f"status {self.alias} mode") == "playing":
                self.position = int(self.command(f"status {self.alias} position"))
                self.draw()
                self.job = self.canvas.after(75, self.advance)
            else:
                self.position = round(self.result["duration"] * 1000)
                self.draw()
                self.play.configure(text="重播")
        except (OSError, ValueError) as error:
            self.play.configure(text="播放")
            self.app.error(error)

    def stop(self):
        if self.job is not None:
            self.canvas.after_cancel(self.job)
            self.job = None
            self.position = int(self.command(f"status {self.alias} position"))
            self.command(f"stop {self.alias}")
            self.play.configure(text="播放")


class QuickHome:
    def __init__(self, app, parent, colors):
        background, panel_color, dark, ink, muted = colors
        self.app = app
        self.frame = tk.Frame(parent, bg=background)
        self.frame.columnconfigure(0, weight=1)
        self.frame.rowconfigure(1, weight=1)
        self.topic = tk.StringVar()
        self.materials = tk.StringVar()
        self.names = tk.StringVar()
        self.status = tk.StringVar()
        self.result_note = tk.StringVar()
        self.shot_note = tk.StringVar()

        header = tk.Frame(self.frame, bg=dark, padx=24, pady=13)
        header.grid(row=0, column=0, sticky="ew")
        app.label(header, "视频工作台", bg=dark, color="white", bold=True, size=19).pack(side="left")
        app.button(header, "项目", app.open_projects, quiet=True).pack(side="right")
        app.button(header, "设置", app.open_quick_settings, quiet=True).pack(side="right", padx=8)

        body = tk.Frame(self.frame, bg=background)
        body.grid(row=1, column=0, sticky="nsew", padx=24, pady=15)
        body.columnconfigure(0, weight=5, minsize=350)
        body.columnconfigure(1, weight=6, minsize=460)
        body.rowconfigure(0, weight=1)
        form = app.panel(body)
        form.grid(row=0, column=0, sticky="nsew", padx=(0, 14))
        app.label(form, variable=app.title, size=16, bold=True).pack(fill="x", pady=(2, 22))
        app.label(form, "实拍素材", bold=True).pack(fill="x")
        app.button(form, "导入素材", app.choose_assets).pack(anchor="w", pady=(7, 4))
        app.label(form, variable=self.materials, size=9, color=muted).pack(fill="x", pady=(4, 2))
        app.label(form, variable=self.names, size=9, color=muted, justify="left", wraplength=365).pack(fill="x")
        ttk.Separator(form).pack(fill="x", pady=19)
        app.label(form, "这条视频想讲什么？", bold=True).pack(fill="x")
        self.entry = ttk.Entry(form, textvariable=self.topic)
        self.entry.pack(fill="x", pady=(7, 4))
        self.entry.bind("<Return>", lambda _event: app.start_quick_video())
        self.entry.bind("<FocusOut>", lambda _event: app.save_topic())
        app.label(form, "例如，拍清楚电钻怎么在木板上打孔。", size=9, color=muted).pack(fill="x")
        planning = tk.Frame(form, bg=panel_color)
        planning.pack(fill="x", pady=(12, 0))
        app.button(planning, "还没拍？先出拍摄清单", app.start_shot_list).pack(side="left")
        self.shot_link = app.button(planning, "查看清单", app.show_shot_list, quiet=True, managed=False)
        app.label(form, variable=self.shot_note, size=9, color=muted, wraplength=370, justify="left").pack(
            fill="x", pady=(4, 0))
        self.generate = app.button(form, "生成视频", app.start_quick_video, primary=True)
        self.generate.pack(fill="x", pady=(21, 8))
        app.label(form, variable=self.status, color=ink, size=9, wraplength=370, justify="left").pack(fill="x")

        results = app.panel(body)
        results.grid(row=0, column=1, sticky="nsew")
        app.label(results, "成片预览", bold=True, size=14).pack(fill="x", pady=(0, 5))
        # Preview on the left, what to do next on the right: nothing can be pushed below the window.
        content = tk.Frame(results, bg=panel_color)
        content.pack(fill="both", expand=True)
        viewer = tk.Frame(content, bg=panel_color)
        viewer.pack(side="left", anchor="n")
        self.player = LocalPreview(app, viewer)
        side = tk.Frame(content, bg=panel_color)
        side.pack(side="left", fill="both", expand=True, padx=(16, 0))
        app.label(side, variable=self.result_note, size=9, color=muted, wraplength=210,
                  justify="left").pack(fill="x", pady=(0, 10))
        self.actions = tk.Frame(side, bg=panel_color)
        app.button(self.actions, "导出发布包", app.export_quick_package, primary=True).pack(fill="x", pady=(0, 6))
        app.button(self.actions, "逐句修改", app.open_beat_editor).pack(fill="x", pady=(0, 6))
        self.reshoot = app.button(self.actions, "补拍清单", app.show_reshoot)
        self.more = tk.Frame(self.actions, bg=panel_color)
        self.more.pack(fill="x", pady=(10, 0))
        for label, action in (("在剪映中编辑", app.edit_quick_in_jianying), ("交付飞书", app.open_quick_delivery),
                              ("高级制作", app.show_advanced)):
            app.button(self.more, label, action).pack(fill="x", pady=(0, 6))
        self.topic.trace_add("write", lambda *_: self.sync_shot_list())

    def sync_assets(self):
        paths = [asset["name"] for asset in self.app.project["assets"] if not asset.get("quick_cut")]
        self.materials.set(f"已导入 {len(paths)} 段实拍" if paths else "可一次选择多个视频文件")
        self.names.set("\n".join(paths[:3]) + (f"\n另有 {len(paths) - 3} 段" if len(paths) > 3 else ""))

    def sync_shot_list(self):
        listing = self.app.project.get("shot_list")
        if not listing:
            self.shot_note.set("员工拍摄前先出一份清单，照着拍更容易一次成片。")
            self.shot_link.pack_forget()
            return
        current = shot_list.applies(listing, self.topic.get())
        self.shot_note.set(f"已有拍摄清单 {len(listing['items'])} 条" +
                           ("，生成时会逐条核对有没有拍到。" if current else "，但主题已改，生成时不会对照。"))
        self.shot_link.pack(side="left", padx=8)

    def sync_result(self):
        self.sync_shot_list()
        result = quick_video.existing_result(self.app.project)
        self.player.load(result)
        if result:
            headline = f"{result['title']} · {result['duration']:.2f} 秒"
            checked = shot_list.summary(result.get("checklist") or [])
            missing = result["missing"]
            if len(missing) > 60:
                missing = missing[:56] + "…（点「补拍清单」看全部）"
            warned = f"有 {len(result['wording'])} 处疑似违规说法，导出前会提示。" if result.get("wording") else ""
            self.result_note.set("\n".join(item for item in (headline, checked, missing, warned) if item))
            if quick_video.needs_reshoot(result):
                self.reshoot.pack(fill="x", pady=(0, 6), before=self.more)
            else:
                self.reshoot.pack_forget()
            self.actions.pack(fill="x")
        else:
            self.result_note.set("")
            self.actions.pack_forget()
