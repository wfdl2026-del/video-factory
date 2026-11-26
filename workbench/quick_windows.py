"""Small windows on the home screen for staff who do not edit: the shot list, fixing sentences, publishing."""

from pathlib import Path
import tkinter as tk
from tkinter import messagebox, ttk

from PIL import Image, ImageTk

from . import publish, quick_video, shot_list, wording


WARN = "#b3261e"


def window(app, title, size):
    top = tk.Toplevel(app.root, bg="#edf2ef")
    top.title(title)
    top.transient(app.root)
    top.geometry(size)
    return top


def copy_to_clipboard(app, text, note):
    app.root.clipboard_clear()
    app.root.clipboard_append(text)
    app.home.status.set(note)


def scrolled(parent):
    """A vertically scrolling frame; returns (outer, inner)."""
    outer = tk.Frame(parent, bg="#ffffff")
    canvas = tk.Canvas(outer, bg="#ffffff", highlightthickness=0)
    bar = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview)
    inner = tk.Frame(canvas, bg="#ffffff")
    inner.bind("<Configure>", lambda _event: canvas.configure(scrollregion=canvas.bbox("all")))
    canvas.create_window((0, 0), window=inner, anchor="nw")
    canvas.configure(yscrollcommand=bar.set)
    canvas.bind("<Enter>", lambda _event: canvas.bind_all(
        "<MouseWheel>", lambda event: canvas.yview_scroll(int(-event.delta / 120), "units")))
    canvas.bind("<Leave>", lambda _event: canvas.unbind_all("<MouseWheel>"))
    bar.pack(side="right", fill="y")
    canvas.pack(side="left", fill="both", expand=True)
    return outer, inner


def thumbnail(path, width, height):
    """The picture scaled to fit inside width × height, so vertical footage does not make rows tall."""
    with Image.open(path) as picture:
        picture = picture.convert("RGB")
        picture.thumbnail((width, height))
        return ImageTk.PhotoImage(picture)


class ShotListWindow:
    """Shows the list for the current topic, copies it for a phone, or asks for a new one."""

    def __init__(self, app):
        self.app = app
        listing = app.project.get("shot_list")
        self.top = window(app, "拍摄清单", "620x640")
        panel = app.panel(self.top)
        panel.pack(fill="both", expand=True, padx=10, pady=10)
        app.label(panel, f"主题：{listing['topic']}", bold=True, wraplength=560, justify="left").pack(fill="x")
        current = shot_list.applies(listing, app.home.topic.get())
        app.label(panel, "照着清单拍，拍完导入素材再点「生成视频」。" if current else
                  "清单是按上面的主题写的。主题已改，生成视频时不会对照这份清单，可以重新生成。",
                  size=9, color="#516661" if current else WARN, wraplength=560, justify="left").pack(fill="x", pady=6)
        text = tk.Text(panel, wrap="char", height=22, font=("Microsoft YaHei UI", 10), relief="flat",
                       background="#f7faf8", padx=10, pady=8)
        text.insert("1.0", shot_list.text(listing))
        text.configure(state="disabled")
        text.pack(fill="both", expand=True, pady=(4, 10))
        row = tk.Frame(panel, bg="#ffffff")
        row.pack(fill="x")
        app.button(row, "复制清单（发到手机）", lambda: copy_to_clipboard(
            app, shot_list.text(listing), "拍摄清单已复制，可以粘贴到微信发给拍摄的同事。"),
            primary=True, managed=False).pack(side="left")
        app.button(row, "按当前主题重新生成", lambda: (self.top.destroy(), app.start_shot_list()),
                   managed=False).pack(side="left", padx=8)
        app.button(row, "关闭", self.top.destroy, managed=False).pack(side="right")


class ShotPicker:
    """Grid of every found segment; clicking one hands its id to choose()."""

    def __init__(self, app, candidates, thumbs, used, choose, current=None):
        # Segments from footage the video already uses come first; unrelated takes sink to the end.
        sources = {candidates[identifier]["source"]["path"] for identifier in used if identifier in candidates}
        candidates = dict(sorted(candidates.items(), key=lambda pair: pair[1]["source"]["path"] not in sources))
        self.top = window(app, "换一个镜头", "900x640")
        self.top.grab_set()
        app.label(self.top, "点一个画面换上。标「已用」的已经在其他句子里。", bg="#edf2ef", size=9,
                  color="#516661").pack(fill="x", padx=12, pady=(10, 4))
        outer, inner = scrolled(self.top)
        outer.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.pictures = []
        for index, (identifier, item) in enumerate(candidates.items()):
            cell = tk.Frame(inner, bg="#dcebe1" if identifier == current else "#ffffff", padx=6, pady=6,
                            cursor="hand2")
            cell.grid(row=index // 4, column=index % 4, sticky="n", padx=4, pady=4)
            if thumbs.get(identifier) and Path(thumbs[identifier]).is_file():
                picture = thumbnail(thumbs[identifier], 196, 150)
                self.pictures.append(picture)
                tk.Label(cell, image=picture, bg=cell.cget("bg")).pack()
            tag = "（已用）" if identifier in used and identifier != current else ""
            text = f"{item['phase']}·{item['action']}{tag}\n{item['description'][:36]}"
            tk.Label(cell, text=text, bg=cell.cget("bg"), wraplength=196, justify="left", anchor="w",
                     font=("Microsoft YaHei UI", 9)).pack(fill="x")
            for widget in (cell, *cell.winfo_children()):
                widget.bind("<Button-1>", lambda _event, value=identifier: (self.top.destroy(), choose(value)))


class BeatEditor:
    """Every sentence with its shot: change the words, switch the shot, remove or add a sentence."""

    def __init__(self, app, result):
        self.app = app
        self.result = result
        self.candidates, self.thumbs = quick_video.load_candidates(result)
        self.rows = [{"shot": item["shot"], "line": item["line"]} for item in result["plan"]
                     if item["shot"] in self.candidates]
        self.top = window(app, "逐句修改", "860x720")
        self.top.grab_set()
        app.label(self.top, "改字、换镜头或删掉一句，改完点「按修改重新生成」。没改的句子沿用原来的配音和画面。",
                  bg="#edf2ef", size=9, color="#516661", wraplength=820, justify="left").pack(
            fill="x", padx=12, pady=(10, 4))
        outer, self.list = scrolled(self.top)
        outer.pack(fill="both", expand=True, padx=10)
        bottom = tk.Frame(self.top, bg="#edf2ef")
        bottom.pack(fill="x", padx=10, pady=10)
        self.notes = tk.StringVar()
        tk.Label(bottom, textvariable=self.notes, bg="#edf2ef", fg=WARN, anchor="w", justify="left",
                 wraplength=820, font=("Microsoft YaHei UI", 9)).pack(fill="x", pady=(0, 8))
        app.button(bottom, "在末尾加一句", self.add, managed=False).pack(side="left")
        app.button(bottom, "按修改重新生成", self.submit, primary=True, managed=False).pack(side="right")
        app.button(bottom, "取消", self.top.destroy, managed=False).pack(side="right", padx=8)
        self.pictures = []
        self.texts = []
        self.draw()

    def collect(self):
        for row, text in zip(self.rows, self.texts):
            row["line"] = " ".join(text.get("1.0", "end").split())

    def draw(self):
        for child in self.list.winfo_children():
            child.destroy()
        self.pictures.clear()
        self.texts.clear()
        for index, row in enumerate(self.rows):
            item = self.candidates[row["shot"]]
            box = tk.Frame(self.list, bg="#ffffff", pady=8)
            box.grid(row=index, column=0, sticky="ew", padx=6)
            if self.thumbs.get(row["shot"]) and self.thumbs[row["shot"]].is_file():
                picture = thumbnail(self.thumbs[row["shot"]], 150, 110)
                self.pictures.append(picture)
                tk.Label(box, image=picture, bg="#ffffff").grid(row=0, column=0, rowspan=3, padx=(0, 10))
            limit = quick_video.shot_budget(self.candidates, row["shot"], index == 0)
            tk.Label(box, text=f"第 {index + 1} 句 · {item['phase']}·{item['action']} · 这个镜头约够读 {limit} 字",
                     bg="#ffffff", anchor="w", font=("Microsoft YaHei UI", 9, "bold")).grid(row=0, column=1, sticky="w")
            text = tk.Text(box, height=3, width=52, wrap="char", font=("Microsoft YaHei UI", 11),
                           relief="flat", background="#f7faf8", padx=6, pady=4)
            text.insert("1.0", row["line"])
            text.grid(row=1, column=1, sticky="ew", pady=4)
            text.bind("<KeyRelease>", lambda _event: self.check())
            self.texts.append(text)
            actions = tk.Frame(box, bg="#ffffff")
            actions.grid(row=2, column=1, sticky="w")
            for label, command in (("换镜头", lambda number=index: self.switch(number)),
                                   ("上移", lambda number=index: self.move(number, -1)),
                                   ("删除这句", lambda number=index: self.remove(number))):
                self.app.button(actions, label, command, managed=False).pack(side="left", padx=(0, 6))
        self.check()

    def check(self):
        self.collect()
        notes = quick_video.edit_notes(self.rows, self.candidates) if self.rows else ["至少保留一句。"]
        notes += wording.check_all((f"第 {number} 句", row["line"]) for number, row in enumerate(self.rows, 1))
        self.notes.set("\n".join(notes[:6]))

    def switch(self, number):
        self.collect()

        def choose(identifier):
            self.rows[number]["shot"] = identifier
            self.draw()

        ShotPicker(self.app, self.candidates, self.thumbs, {row["shot"] for row in self.rows}, choose,
                   self.rows[number]["shot"])

    def move(self, number, step):
        self.collect()
        if 0 <= number + step < len(self.rows):
            self.rows[number], self.rows[number + step] = self.rows[number + step], self.rows[number]
            self.draw()

    def remove(self, number):
        self.collect()
        if len(self.rows) <= 1:
            self.notes.set("至少保留一句。")
            return
        del self.rows[number]
        self.draw()

    def add(self):
        self.collect()

        def choose(identifier):
            self.rows.append({"shot": identifier, "line": self.candidates[identifier]["description"][:20]})
            self.draw()

        ShotPicker(self.app, self.candidates, self.thumbs, {row["shot"] for row in self.rows}, choose)

    def submit(self):
        self.collect()
        empty = [number for number, row in enumerate(self.rows, 1) if quick_video.spoken(row["line"]) < 2]
        if empty:
            self.notes.set(f"第 {empty[0]} 句还没写旁白。")
            return
        self.top.destroy()
        self.app.start_quick_remake([dict(row) for row in self.rows])


class ReshootWindow:
    """Everything still to film, as text the employee can send to whoever shoots."""

    def __init__(self, app, result):
        self.top = window(app, "补拍清单", "620x480")
        panel = app.panel(self.top)
        panel.pack(fill="both", expand=True, padx=10, pady=10)
        lines = [f"补拍：{result['title']}", ""]
        if result["missing"]:
            lines.append(result["missing"])
        unclear = shot_list.unclear(result.get("checklist") or [])
        if unclear:
            lines += ["", "拍到了但不够清楚，最好重拍："] + [f"- {line}" for line in unclear]
        lines += ["", "拍完导入素材，再点「生成视频」。"]
        content = "\n".join(lines)
        text = tk.Text(panel, wrap="char", height=16, font=("Microsoft YaHei UI", 10), relief="flat",
                       background="#f7faf8", padx=10, pady=8)
        text.insert("1.0", content)
        text.configure(state="disabled")
        text.pack(fill="both", expand=True, pady=(0, 10))
        row = tk.Frame(panel, bg="#ffffff")
        row.pack(fill="x")
        app.button(row, "复制（发到手机）", lambda: copy_to_clipboard(app, content, "补拍清单已复制。"),
                   primary=True, managed=False).pack(side="left")
        app.button(row, "关闭", self.top.destroy, managed=False).pack(side="right")


class PublishWindow:
    """After export: the folder, the risky wording, and each platform's text ready to copy."""

    def __init__(self, app, result, folder):
        self.top = window(app, "发布到各平台", "760x720")
        panel = app.panel(self.top)
        panel.pack(fill="both", expand=True, padx=10, pady=10)
        app.label(panel, f"发布包已导出：{folder}", bold=True, wraplength=700, justify="left").pack(fill="x")
        app.label(panel, "所有平台都用同一个 MP4。封面：抖音、快手、B站用竖版；小红书、视频号常用 3:4。",
                  size=9, color="#516661", wraplength=700, justify="left").pack(fill="x", pady=(4, 8))
        if result.get("wording"):
            app.label(panel, "发布前请改写这些疑似违规说法：\n" + "\n".join(result["wording"][:8]), size=9,
                      color=WARN, wraplength=700, justify="left").pack(fill="x", pady=(0, 8))
        copy = result.get("publish")
        if not copy:
            app.label(panel, result.get("publish_error") or "没有各平台文案，请重新生成视频。", color=WARN,
                      wraplength=700).pack(fill="x")
            return
        tabs = ttk.Notebook(panel)
        tabs.pack(fill="both", expand=True)
        for name in result["publish"]["platforms"]:
            page = tk.Frame(tabs, bg="#ffffff", padx=8, pady=8)
            tabs.add(page, text=name)
            text = tk.Text(page, wrap="char", height=14, font=("Microsoft YaHei UI", 10), relief="flat",
                           background="#f7faf8", padx=8, pady=6)
            text.insert("1.0", publish.platform_text(name, copy["platforms"][name]))
            text.pack(fill="both", expand=True)
            note = tk.StringVar()
            tk.Label(page, textvariable=note, bg="#ffffff", fg=WARN, anchor="w", wraplength=680, justify="left",
                     font=("Microsoft YaHei UI", 9)).pack(fill="x", pady=4)

            def recheck(_event=None, box=text, variable=note):
                found = wording.check(box.get("1.0", "end"))
                variable.set("疑似违规：" + "、".join(f"“{phrase}”" for phrase, _ in found) if found else "")

            text.bind("<KeyRelease>", recheck)
            recheck()
            app.button(page, f"复制{name}文案", lambda box=text, label=name: copy_to_clipboard(
                app, box.get("1.0", "end").strip(), f"{label}文案已复制。"), primary=True,
                managed=False).pack(anchor="w")
        row = tk.Frame(panel, bg="#ffffff")
        row.pack(fill="x", pady=(10, 0))
        app.button(row, "打开发布包文件夹", lambda: app.open_folder(folder), managed=False).pack(side="left")
        app.button(row, "关闭", self.top.destroy, managed=False).pack(side="right")


def confirm_wording(app, result):
    """Ask before exporting a video whose narration or copy contains risky wording."""
    found = result.get("wording") or []
    if not found:
        return True
    return messagebox.askyesno(
        "视频工作台", "发现疑似广告法禁用或平台限流的说法：\n\n" + "\n".join(found[:6])
        + ("\n…" if len(found) > 6 else "") + "\n\n旁白里的可以在「逐句修改」里改，标题文案可在导出后改。仍要导出吗？",
        parent=app.root)
