import os
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from diagnostics import LOG_DIRECTORY, ErrorReport, export_report, list_reports


BG, PANEL, INSET = "#0e1724", "#152234", "#101c2b"
BORDER, TEXT, MUTED = "#30435a", "#edf4fa", "#9fb3c8"
ACCENT, INK = "#75e1c7", "#102a29"
FONT = "Microsoft YaHei UI"


class FeedbackDialog(tk.Toplevel):
    def __init__(self, parent, *, directory=LOG_DIRECTORY, selected_id=None):
        super().__init__(parent)
        self.title("错误反馈")
        self.configure(bg=BG)
        self.transient(parent)
        self.bind("<Escape>", lambda _: self.destroy())

        self.directory = directory
        self.reports: tuple[ErrorReport, ...] = ()
        self.selected: ErrorReport | None = None
        self.drafts: dict[str, str] = {}
        self.summary_text = ""
        self.status = tk.StringVar(self)

        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="both", expand=True, padx=20, pady=18)

        history = tk.Frame(outer, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        history.pack(side="left", fill="y", padx=(0, 12))
        history_header = tk.Frame(history, bg=PANEL)
        history_header.pack(fill="x", padx=10, pady=(9, 6))
        tk.Label(history_header, text="错误记录", bg=PANEL, fg=TEXT, font=(FONT, 10, "bold")).pack(side="left")
        ttk.Button(history_header, text="刷新", style="Quiet.TButton", command=self.refresh).pack(side="right")

        list_area = tk.Frame(history, bg=PANEL)
        list_area.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        list_scroll = ttk.Scrollbar(list_area, orient="vertical")
        list_scroll.pack(side="right", fill="y")
        self.history = tk.Listbox(list_area, width=30, bg=INSET, fg=TEXT, selectbackground=ACCENT,
                                  selectforeground=INK, highlightthickness=1, highlightbackground=BORDER,
                                  highlightcolor=ACCENT, exportselection=False, relief="flat", font=(FONT, 10),
                                  yscrollcommand=list_scroll.set)
        self.history.pack(side="left", fill="both", expand=True)
        self.history.bind("<<ListboxSelect>>", self.show_selection)
        list_scroll.configure(command=self.history.yview)

        details = tk.Frame(outer, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)
        details.pack(side="left", fill="both", expand=True)
        tk.Label(details, text="错误详情", bg=PANEL, fg=TEXT, font=(FONT, 10, "bold"),
                 anchor="w").pack(fill="x", padx=12, pady=(10, 5))
        summary_area = tk.Frame(details, bg=PANEL)
        summary_area.pack(fill="both", expand=True, padx=12)
        summary_scroll = ttk.Scrollbar(summary_area, orient="vertical")
        summary_scroll.pack(side="right", fill="y")
        self.summary = tk.Text(summary_area, width=1, height=6, wrap="word", state="disabled", bg=INSET,
                               fg=TEXT, highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT,
                               selectbackground=ACCENT, selectforeground=INK, relief="flat", font=(FONT, 10),
                               padx=9, pady=7, yscrollcommand=summary_scroll.set)
        self.summary.pack(side="left", fill="both", expand=True)
        summary_scroll.configure(command=self.summary.yview)

        actions = tk.Frame(details, bg=PANEL)
        actions.pack(fill="x", padx=12, pady=(8, 4))
        self.screenshot_button = ttk.Button(actions, text="打开截图", style="Quiet.TButton",
                                            command=lambda: self.open_file("screenshot_path"))
        self.log_button = ttk.Button(actions, text="打开日志", style="Quiet.TButton",
                                      command=lambda: self.open_file("log_path"))
        self.copy_button = ttk.Button(actions, text="复制摘要", style="Quiet.TButton", command=self.copy_summary)
        for button in (self.screenshot_button, self.log_button, self.copy_button):
            button.pack(side="left", padx=(0, 6))

        tk.Label(details, text="反馈备注（可选）", bg=PANEL, fg=TEXT, font=(FONT, 10),
                 anchor="w").pack(fill="x", padx=12, pady=(8, 4))
        self.notes = tk.Text(details, width=1, height=3, wrap="word", bg=INSET, fg=TEXT, insertbackground=TEXT,
                             highlightthickness=1, highlightbackground=BORDER, highlightcolor=ACCENT,
                             selectbackground=ACCENT, selectforeground=INK, relief="flat", font=(FONT, 10),
                             padx=9, pady=6)
        self.notes.pack(fill="x", padx=12)

        footer = tk.Frame(details, bg=PANEL)
        footer.pack(fill="x", padx=12, pady=(8, 10))
        self.export_button = ttk.Button(footer, text="导出反馈 ZIP", style="Quiet.TButton", command=self.export)
        self.export_button.pack(side="right")
        tk.Label(footer, textvariable=self.status, bg=PANEL, fg=MUTED, font=(FONT, 9),
                 anchor="w").pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.show_selection()
        self.refresh(selected_id)
        self.update_idletasks()
        available_width = self.winfo_screenwidth() - 48
        available_height = self.winfo_screenheight() - 96
        min_width = min(available_width, max(680, self.winfo_reqwidth()))
        min_height = min(available_height, max(440, self.winfo_reqheight()))
        self.minsize(min_width, min_height)
        self.geometry(f"{min(available_width, max(800, min_width))}x{min(available_height, max(510, min_height))}")

    def refresh(self, selected_id=None):
        previous_id = self.selected.id if self.selected else None
        try:
            reports = list_reports(self.directory)
        except OSError as error:
            messagebox.showerror("无法读取错误记录", str(error), parent=self)
            return

        self.reports = reports
        self.history.delete(0, tk.END)
        for report in reports:
            self.history.insert(tk.END, f"{report.created_at[5:]}  {report.task or '未知任务'}")

        index_by_id = {report.id: index for index, report in enumerate(reports)}
        if reports:
            index = index_by_id.get(selected_id, index_by_id.get(previous_id, 0))
            self.history.selection_set(index)
            self.history.activate(index)
            self.history.see(index)
        self.show_selection()

    def show_selection(self, _event=None):
        indexes = self.history.curselection()
        report = self.reports[indexes[0]] if indexes else None
        previous_id = self.selected.id if self.selected else None
        current_id = report.id if report else None
        if current_id != previous_id:
            if previous_id is not None:
                self.drafts[previous_id] = self.notes.get("1.0", "end-1c")
            self.notes.configure(state="normal")
            self.notes.delete("1.0", tk.END)
            self.notes.insert("1.0", self.drafts.get(current_id, ""))
            self.status.set("")

        self.selected = report
        has_screenshot = bool(report and report.screenshot_path and report.screenshot_path.is_file())
        has_log = bool(report and report.log_path.is_file())
        self.summary_text = ""
        if report:
            self.summary_text = "\n".join((
                f"记录时间　{report.created_at}",
                f"任务　{report.task or '未知'}",
                f"步骤　{report.step or '未知'}",
                f"截图　{'可用' if has_screenshot else '无可用截图'}",
                f"日志　{'可用' if has_log else '无可用日志'}",
                "",
                report.message,
            ))
        self.summary.configure(state="normal")
        self.summary.delete("1.0", tk.END)
        self.summary.insert("1.0", self.summary_text or "暂无错误记录。任务出错后会在这里显示。")
        self.summary.configure(state="disabled")
        self.notes.configure(state="normal" if report else "disabled")
        self.screenshot_button.configure(state="normal" if has_screenshot else "disabled")
        self.log_button.configure(state="normal" if has_log else "disabled")
        self.copy_button.configure(state="normal" if report else "disabled")
        self.export_button.configure(state="normal" if report else "disabled")

    def open_file(self, attribute):
        path = getattr(self.selected, attribute) if self.selected else None
        if path is None:
            return
        try:
            os.startfile(path)
        except OSError as error:
            messagebox.showerror("无法打开文件", str(error), parent=self)
            self.show_selection()

    def copy_summary(self):
        if self.selected:
            self.clipboard_clear()
            self.clipboard_append(self.summary_text)
            self.status.set("已复制错误摘要")

    def export(self):
        report = self.selected
        if report is None:
            return
        notes = self.notes.get("1.0", "end-1c")
        destination = filedialog.asksaveasfilename(parent=self, title="保存反馈 ZIP", defaultextension=".zip",
                                                   filetypes=(("ZIP 压缩包", "*.zip"),),
                                                   initialfile=f"星原日常助手-{report.id}.zip")
        if not destination:
            return
        try:
            export_report(report, Path(destination), notes)
        except (OSError, ValueError) as error:
            messagebox.showerror("导出反馈失败", str(error), parent=self)
            return
        self.status.set("反馈 ZIP 已保存")
