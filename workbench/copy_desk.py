"""Business inputs and copy review for the active Workbench project."""

from copy import deepcopy
from queue import Empty, Queue
from threading import Thread
import tkinter as tk
from tkinter import messagebox, ttk
from urllib.parse import urlsplit
import webbrowser

from . import copy_pool as pool, shot_labels


STATES = {"candidate": "候选", "returned": "退回待改", "approved": "审核通过"}
VERDICTS = {"supported": "有依据", "plain": "无承诺", "unsupported": "待修改"}


class CopyDesk:
    def __init__(self, app):
        self.app = app
        self.project = app.project
        self.record = None
        self.report = None
        self.running = False
        self.buttons = []
        self.window = tk.Toplevel(app.root)
        self.window.title("业务资料与文案池")
        self.window.geometry("1010x690")
        self.window.minsize(810, 620)
        self.window.transient(app.root)
        self.window.grab_set()
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.tabs = ttk.Notebook(self.window)
        self.tabs.pack(expand=True, fill="both", padx=12, pady=12)
        self.build_business()
        self.build_pool()

    def close(self):
        if not self.running:
            self.window.destroy()

    def error(self, error):
        messagebox.showerror("业务资料与文案池", str(error), parent=self.window)

    def button(self, parent, text, action, *, primary=False, side="left"):
        button = self.app.button(parent, text, action, primary=primary, managed=False)
        button.pack(side=side, padx=(0, 6))
        self.buttons.append(button)
        return button

    def build_business(self):
        frame = self.app.panel(self.tabs)
        self.tabs.add(frame, text="业务资料")
        business = pool.business_data(self.project)
        self.fields = {}
        for name, label in (("product", "产品信息（品牌、型号、适用场景）"), ("concerns", "客户顾虑")):
            self.app.label(frame, label, bold=True).pack(fill="x", pady=(0, 4))
            editor = tk.Text(frame, height=2, wrap="word", padx=6, pady=5, undo=True)
            editor.insert("1.0", business[name])
            editor.pack(fill="x", pady=(0, 10))
            self.fields[name] = editor
        self.app.label(frame, "卖点与依据", bold=True).pack(fill="x", pady=(0, 5))
        self.evidence_table = self.app.table(frame, ("point", "fact", "source"), (160, 300, 230),
                                             ("卖点", "可支持的事实", "出处与位置"), 6)
        self.evidence_table.bind("<Double-1>", lambda _: self.edit_evidence(self.evidence_selection()))
        controls = ttk.Frame(frame)
        controls.pack(fill="x", pady=(9, 0))
        self.button(controls, "新增卖点与依据", lambda: self.edit_evidence(None))
        self.button(controls, "编辑", lambda: self.edit_evidence(self.evidence_selection()))
        self.button(controls, "查看出处", lambda: self.show_source(self.evidence_selection()))
        self.button(controls, "保存业务资料", self.save_business, primary=True, side="right")
        self.business_note = self.app.label(frame, "")
        self.business_note.pack(fill="x", pady=(7, 0))
        self.refresh_evidence()

    def build_pool(self):
        frame = self.app.panel(self.tabs)
        self.tabs.add(frame, text="文案池")
        header = ttk.Frame(frame)
        header.pack(fill="x", pady=(0, 8))
        self.button(header, "Codex 生成候选", self.generate, primary=True)
        self.app.label(header, "生成会把已保存的业务资料和依据发送给 Codex。", size=9).pack(side="left")
        main = ttk.Panedwindow(frame, orient="horizontal")
        main.pack(expand=True, fill="both")
        left, right = ttk.Frame(main, width=240), ttk.Frame(main, width=630)
        main.add(left, weight=0)
        main.add(right, weight=1)
        self.records = self.app.table(left, ("title", "state"), (135, 65), ("稿件", "状态"), 9)
        self.records.bind("<<TreeviewSelect>>", self.select_record)
        self.title = ttk.Entry(right)
        self.title.pack(fill="x", pady=(0, 5))
        self.app.label(right, "一行一句。可在行尾关联依据，例如 [E01]。", size=9).pack(fill="x")
        self.editor = tk.Text(right, height=7, wrap="word", undo=True, padx=6, pady=5)
        self.editor.pack(fill="x", pady=(3, 6))
        ref_bar = ttk.Frame(right)
        ref_bar.pack(fill="x", pady=(0, 5))
        self.ref_choice = ttk.Combobox(ref_bar, state="readonly", width=24)
        self.ref_choice.pack(side="left", padx=(0, 6))
        self.button(ref_bar, "引用到当前句", self.insert_reference)
        self.button(ref_bar, "查看依据", lambda: self.show_source(self.selected_ref(), historic=True))
        self.reviews = self.app.table(right, ("line", "state", "reason"), (48, 70, 365),
                                      ("句", "核对结果", "说明"), 4)
        self.reviews.column("line", stretch=False)
        self.reviews.column("reason", stretch=True)
        self.reviews.bind("<<TreeviewSelect>>", self.locate_line)
        actions = ttk.Frame(frame)
        actions.pack(fill="x", pady=(8, 0))
        self.button(actions, "保存候选", lambda: self.save_version("candidate"))
        self.button(actions, "核对依据", self.review)
        self.button(actions, "退回修改", lambda: self.save_version("returned"))
        self.button(actions, "保存审核稿", lambda: self.save_version("approved"))
        self.button(actions, "带入镜头匹配", self.apply, primary=True, side="right")
        self.status = self.app.label(frame, "选择候选稿编辑，核对通过后保存审核稿。", wraplength=940, justify="left")
        self.status.pack(fill="x", pady=(7, 0))
        self.refresh_refs()
        self.refresh_records()

    def replace_project_value(self, key, value):
        previous = self.project.get(key)
        self.project[key] = value
        try:
            self.app.save_project()
        except OSError:
            if previous is None:
                self.project.pop(key, None)
            else:
                self.project[key] = previous
            raise

    def business_from_editor(self):
        return {**pool.business_data(self.project),
                **{key: editor.get("1.0", "end-1c").strip() for key, editor in self.fields.items()}}

    def save_business(self):
        try:
            self.replace_project_value("business", self.business_from_editor())
        except OSError as error:
            self.error(error)
        else:
            self.business_note.configure(text="已保存业务资料。")
            self.refresh_evidence()

    def evidence_selection(self):
        selection = self.evidence_table.selection()
        return selection[0] if selection else ""

    def refresh_evidence(self):
        self.evidence_table.delete(*self.evidence_table.get_children())
        for item in pool.business_data(self.project)["evidence"]:
            self.evidence_table.insert("", "end", iid=item["id"],
                                       values=(f"{item['id']} · {item['point']}", item["fact"], item["locator"] or item["source"]))
        if hasattr(self, "ref_choice"):
            self.refresh_refs()

    def edit_evidence(self, identifier):
        catalog = pool.sources(pool.business_data(self.project))
        if identifier == "":
            self.business_note.configure(text="请先选中一条卖点。")
            return
        item = catalog.get(identifier, {})
        dialog = tk.Toplevel(self.window)
        dialog.title("卖点与依据")
        dialog.transient(self.window)
        dialog.grab_set()
        panel = self.app.panel(dialog)
        panel.pack(expand=True, fill="both")
        fields = {}
        for key, label in (("point", "卖点"), ("fact", "资料直接支持的事实"),
                           ("source", "出处（网页链接、文件名或记录编号）"), ("locator", "出处位置（章节、页码或表格栏）")):
            self.app.label(panel, label).pack(fill="x", pady=(3, 1))
            entry = ttk.Entry(panel, width=72)
            entry.insert(0, item.get(key, ""))
            entry.pack(fill="x", pady=(0, 3))
            fields[key] = entry

        def close():
            dialog.destroy()
            self.window.grab_set()

        def save():
            try:
                self.save_evidence(identifier, {name: entry.get() for name, entry in fields.items()})
            except (OSError, ValueError) as error:
                messagebox.showerror("卖点与依据", str(error), parent=dialog)
                return
            close()

        self.app.button(panel, "保存依据", save, primary=True, managed=False).pack(anchor="e", pady=(8, 0))
        dialog.protocol("WM_DELETE_WINDOW", close)

    def save_evidence(self, identifier, fields):
        entry = {key: value.strip() for key, value in fields.items()}
        if not entry["point"]:
            raise ValueError("请填写卖点名称。")
        business = self.business_from_editor()
        if identifier is None:
            identifier = f"E{business['next_source']:02}"
            business["next_source"] += 1
            business["evidence"].append({"id": identifier, **entry})
        else:
            business["evidence"] = [{"id": identifier, **entry} if item["id"] == identifier else item
                                    for item in business["evidence"]]
        self.replace_project_value("business", business)
        self.refresh_evidence()
        self.evidence_table.selection_set(identifier)
        self.business_note.configure(text=f"已保存 {identifier}。")
        return identifier

    def source_for(self, identifier, historic):
        if historic and self.record and self.record["status"] == "approved" and identifier in self.record["evidence"]:
            return self.record["evidence"][identifier]
        return pool.sources(pool.business_data(self.project)).get(identifier)

    def show_source(self, identifier, *, historic=False):
        item = self.source_for(identifier, historic)
        if not item:
            self.error("请选择要查看的依据。")
            return
        dialog = tk.Toplevel(self.window)
        dialog.title(f"{item['id']} · {item['point']}")
        dialog.transient(self.window)
        panel = self.app.panel(dialog)
        panel.pack(expand=True, fill="both")
        details = tk.Text(panel, width=68, height=9, wrap="word", padx=8, pady=7)
        details.insert("1.0", f"可支持的事实\n{item['fact']}\n\n出处\n{item['source']}\n\n位置\n{item['locator']}")
        details.configure(state="disabled")
        details.pack(fill="both", expand=True)
        try:
            url = urlsplit(item["source"])
        except ValueError:
            return
        if url.scheme in ("https", "http") and url.netloc:
            self.app.button(panel, "打开原网页", lambda: webbrowser.open(item["source"]), managed=False).pack(
                anchor="e", pady=(8, 0))

    def refresh_refs(self):
        catalog = pool.sources(pool.business_data(self.project))
        if self.record and self.record["status"] == "approved":
            catalog.update(self.record["evidence"])
        values = [f"{key} · {item['point']}" for key, item in catalog.items()]
        self.ref_choice.configure(values=values)
        self.ref_choice.set(values[0] if values else "")

    def selected_ref(self):
        return self.ref_choice.get().split(" · ", 1)[0]

    def insert_reference(self):
        identifier = self.selected_ref()
        if not identifier:
            return
        index = self.editor.index("insert").split(".")[0]
        first, last = f"{index}.0", f"{index}.end"
        line = self.editor.get(first, last).strip()
        if not line:
            return
        try:
            parsed, = pool.parse_lines(line)
        except ValueError as error:
            self.error(error)
            return
        if identifier not in parsed["refs"]:
            parsed["refs"].append(identifier)
        self.editor.replace(first, last, pool.format_lines([parsed]))

    def read_editor(self):
        return pool.parse_lines(self.editor.get("1.0", "end-1c"))

    def refresh_records(self, select=None):
        records = self.project.get("copy_pool", [])
        self.records.delete(*self.records.get_children())
        for record in reversed(records):
            self.records.insert("", "end", iid=record["id"], values=(record["title"], STATES[record["status"]]))
        if records:
            self.records.selection_set(select or records[-1]["id"])
            self.select_record()

    def select_record(self, *_):
        if self.running:
            return
        selection = self.records.selection()
        if not selection:
            return
        record = next(item for item in self.project["copy_pool"] if item["id"] == selection[0])
        if self.record and self.record["id"] == record["id"]:
            return
        self.record, self.report = record, record.get("review")
        self.title.delete(0, "end")
        self.title.insert(0, record["title"])
        self.editor.delete("1.0", "end")
        self.editor.insert("1.0", pool.format_lines(record["lines"]))
        self.refresh_refs()
        self.show_review()
        status = STATES[record["status"]]
        if self.report and not pool.review_current(self.report, pool.business_data(self.project), record["lines"]):
            status += " · 依据已变更，请重新核对"
        self.status.configure(text=status)

    def show_review(self):
        self.reviews.delete(*self.reviews.get_children())
        if self.report:
            for index, result in enumerate(self.report["results"], 1):
                self.reviews.insert("", "end", iid=str(index),
                                    values=(index, VERDICTS[result["verdict"]], result["reason"]))

    def locate_line(self, *_):
        selection = self.reviews.selection()
        if not selection:
            return
        index = int(selection[0]) - 1
        if self.report:
            self.status.configure(text=self.report["results"][index]["reason"])
        lines = [i for i, line in enumerate(self.editor.get("1.0", "end-1c").splitlines(), 1) if line.strip()]
        if index < len(lines):
            visual = lines[index]
            self.editor.tag_remove("sel", "1.0", "end")
            self.editor.tag_add("sel", f"{visual}.0", f"{visual}.end")
            self.editor.mark_set("insert", f"{visual}.0")
            self.editor.see(f"{visual}.0")
            match = pool.REF_SUFFIX.search(self.editor.get(f"{visual}.0", f"{visual}.end"))
            if match:
                identifier = match[1].replace("，", ",").replace("、", ",").partition(",")[0].strip().upper()
                for option in self.ref_choice.cget("values"):
                    if option.startswith(identifier + " · "):
                        self.ref_choice.set(option)
                        break

    def append_records(self, records):
        self.replace_project_value("copy_pool", self.project.get("copy_pool", []) + records)
        self.refresh_records(records[0]["id"])

    def run_codex(self, job, complete, message):
        try:
            binary = shot_labels.executable()
        except ValueError as error:
            self.error(error)
            return
        self.running = True
        self.app.disable_buttons()
        self.tabs.tab(0, state="disabled")
        self.records.state(["disabled"])
        self.editor.configure(state="disabled")
        self.title.configure(state="disabled")
        for button in self.buttons:
            button.configure(state="disabled")
        self.status.configure(text=message)
        results = Queue()

        def task():
            try:
                results.put((job(binary), None))
            except Exception as error:
                results.put((None, str(error)))

        def done():
            try:
                value, error = results.get_nowait()
            except Empty:
                self.window.after(100, done)
                return
            self.running = False
            self.app.enable_buttons()
            self.tabs.tab(0, state="normal")
            self.records.state(["!disabled"])
            if self.record:
                self.records.selection_set(self.record["id"])
            self.editor.configure(state="normal")
            self.title.configure(state="normal")
            for button in self.buttons:
                button.configure(state="normal")
            try:
                if error:
                    raise ValueError(error)
                complete(value)
            except (OSError, ValueError) as failure:
                self.status.configure(text=str(failure).splitlines()[0])
                self.error(failure)

        Thread(target=task, daemon=True).start()
        self.window.after(100, done)

    def generate(self):
        business = pool.business_data(self.project)

        def complete(candidates):
            self.append_records([pool.version(item["title"], item["lines"], "candidate", business)
                                 for item in candidates])
            self.status.configure(text=f"已保存 {len(candidates)} 份候选稿。")

        self.run_codex(lambda binary: pool.generate(binary, business), complete, "Codex 正在根据业务资料写候选稿…")

    def review(self):
        try:
            lines = self.read_editor()
        except ValueError as error:
            self.error(error)
            return
        business = pool.business_data(self.project)

        def complete(report):
            self.report = report
            self.show_review()
            count = sum(item["verdict"] == "unsupported" for item in report["results"])
            self.status.configure(text=f"{count} 句需要修改。" if count else "逐句核对完成，可由人工确认并保存审核稿。")

        self.run_codex(lambda binary: pool.review(binary, business, lines), complete, "Codex 正在逐句核对引用依据…")

    def save_version(self, status):
        try:
            lines = self.read_editor()
            record = pool.version(self.title.get(), lines, status, pool.business_data(self.project), self.report,
                                  self.record["id"] if self.record else None)
            self.append_records([record])
        except (OSError, ValueError) as error:
            self.error(error)

    def apply(self):
        if self.running:
            return
        previous = deepcopy(self.project["rows"])
        try:
            if not self.record or self.read_editor() != self.record["lines"] or self.title.get().strip() != self.record["title"]:
                raise ValueError("请先保存当前编辑为审核稿，再带入镜头匹配。")
            pool.apply_approved(self.project, self.record)
            self.app.save_project()
        except (OSError, ValueError) as error:
            self.project["rows"] = previous
            self.error(error)
            return
        self.window.destroy()
        self.app.refresh(save=False)
        self.app.note.set(f"已带入审核稿「{self.record['title']}」。可直接按标签或用 Codex 匹配镜头。")
