import ctypes
import json
import os
from datetime import datetime
from pathlib import Path
from queue import Empty, Queue
import sqlite3
from subprocess import list2cmdline
import sys
from threading import Event, Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import webbrowser

from diagnostics import LOG_DIRECTORY, save_error_report
from engine import ROOT
from feedback_dialog import FeedbackDialog
from kibo_maps import DEFAULT_ARCHIVE, REGIONS
from kibo_records import export_sightings_csv, list_sightings
from run import (COMMISSION_GROUPS, DEFAULT_PET_LEVEL_LIMIT, WEEKLY_CATEGORY, WEEKLY_STOP_RESULTS,
                 registry, run_queue, user_tasks)
from routes_weekly import WEEKLY_IDS
from routes_kibo import TASK_ID as KIBO_TASK, with_settings as with_kibo_settings
from windows_io import AutomationStopped, input_requires_elevation, list_windows, preferred_window


BG, PANEL, INSET = "#0e1724", "#152234", "#101c2b"
BORDER, TEXT, MUTED = "#30435a", "#edf4fa", "#9fb3c8"
ACCENT, INK, WARN = "#75e1c7", "#102a29", "#f0bc83"
ALERT = "#ff7d82"
FONT = "Microsoft YaHei UI"
PREFERENCES = ROOT / "ui-settings.json"
BRANDING = ROOT / "assets" / "branding"
# Set to this project's CNB preview URL when its sponsor page is published.
SPONSOR_URL = ""
SPONSOR_PAGE = ROOT / "docs" / "sponsor.html"
STAMINA_ROW = "stamina-combat"
HOME_HUB_ROW = "home-hub"
HOME_SEED_TASK = "home-seed"
KIBO_MAPS = {"两张地图": tuple(REGIONS), **{title: (region,) for region, title in REGIONS.items()}}
STAGES = dict(stage for group in COMMISSION_GROUPS.values() for stage in group)
STAGE_GROUPS = {stage: group for group, options in COMMISSION_GROUPS.items() for stage, _ in options}
REWARD_OPTIONS = {"自动（按体力选最高）": None, "单倍": 1, "双倍": 2, "三倍": 3}
WEEKLY_HINT = "请填写挑战次数。开打前检查本周剩余次数和体力，选择最高已三星通关的难度进行自动战斗。每次结算消耗 40 体力。"
HIDDEN_TASK_HINTS = {"login", "character-level", "pet-level", "pet-duel", "daily"}
GROUPS = (
    ("登录", (("login", "游戏登录"),)),
    ("委托", ((STAMINA_ROW, "体力作战"),)),
    ("家园", ((HOME_HUB_ROW, "家园中枢"),)),
    ("养成与对决", (("character-level", "提升角色等级"), ("pet-level", "提升奇波等级"),
                   ("pet-duel", "燎焰 · 奇波对决"))),
    ("活跃奖励", (("daily", "日常活跃与宝箱"),)),
    ("探索", ((KIBO_TASK, "搜寻特殊奇波"),)),
)


def load_preferences():
    try:
        saved = json.loads(PREFERENCES.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    if isinstance(saved, list):
        saved = {"tasks": saved}
    if not isinstance(saved, dict):
        saved = {}
    selected = saved.get("tasks", ["daily"])
    if not isinstance(selected, list) or not all(isinstance(name, str) for name in selected):
        selected = ["daily"]
    count = saved.get("challenge_count", 1)
    launch_path = saved.get("launch_path", "")
    legacy_stage = next((name for name in selected if name in STAGES), None)
    task_ids = set(selected) - STAGES.keys() - {"commission_reward"}
    if legacy_stage:
        task_ids.add(STAMINA_ROW)
    if task_ids.intersection(("home-plot", "home-craft")):
        task_ids.difference_update(("home-plot", "home-craft"))
        task_ids.add(HOME_HUB_ROW)
    stage = saved.get("commission_stage")
    if stage == "commission_reward" and not legacy_stage:
        task_ids.discard(STAMINA_ROW)
    if not isinstance(stage, str) or stage not in STAGES:
        stage = legacy_stage or next(iter(STAGES))
    reward = saved.get("commission_reward")
    if not isinstance(reward, str) or reward not in REWARD_OPTIONS:
        reward = "单倍" if legacy_stage else next(iter(REWARD_OPTIONS))
    pet_limit = saved.get("pet_level_limit", DEFAULT_PET_LEVEL_LIMIT)
    if type(pet_limit) is not int or not 1 <= pet_limit <= DEFAULT_PET_LEVEL_LIMIT:
        pet_limit = DEFAULT_PET_LEVEL_LIMIT
    until_empty = STAGE_GROUPS[stage] != WEEKLY_CATEGORY and saved.get("until_stamina_empty") is True
    kibo_map = saved.get("kibo_map")
    if not isinstance(kibo_map, str) or kibo_map not in KIBO_MAPS:
        kibo_map = next(iter(KIBO_MAPS))
    archive = saved.get("kibo_archive")
    if not isinstance(archive, str) or not archive.strip():
        archive = str(DEFAULT_ARCHIVE)
    return (task_ids, count if type(count) is int and count > 0 else 1,
            until_empty, launch_path if isinstance(launch_path, str) else "",
            saved.get("input_mode") != "background", stage, reward, pet_limit, saved.get("home_buy_seeds") is True,
            kibo_map, archive)


def label(parent, text="", *, size=10, color=TEXT, bg=PANEL, bold=False, **kwargs):
    return tk.Label(parent, text=text, bg=bg, fg=color, justify="left", anchor="w",
                    font=(FONT, size, "bold" if bold else "normal"), **kwargs)


def panel(parent):
    return tk.Frame(parent, bg=PANEL, highlightthickness=1, highlightbackground=BORDER)


def show_gui_error(root, error, step):
    try:
        report = save_error_report(error, task="星原日常助手", step=step, directory=LOG_DIRECTORY)
    except Exception as save_error:
        report = None
        location = f"保存错误报告失败：{save_error}"
    else:
        location = f"错误报告已保存至 {report.directory}"
    messagebox.showerror("星原日常助手", f"{step}失败：{error}\n\n{location}", parent=root)
    return report


class AssistantApp:
    def __init__(self, root):
        self.root = root
        self.templates, self.tasks, self.guards = registry()
        self.available = user_tasks(self.tasks)
        self.events = Queue()
        self.stop_requested = Event()
        self.running = self.closing = False
        self.windows = ()
        self.window_override = None
        self.variables = {}
        self.rows = {}
        self.sequence = ()
        self.weekly_warning = None
        self.latest_error_id = None
        self.feedback_dialog = None
        self.kibo_records_window = None
        self.focused_task = "daily"
        (self.saved_tasks, count, until_empty, launch_path, foreground_input, stage, reward, pet_limit,
         buy_seeds, kibo_map, kibo_archive) = load_preferences()
        self.challenge_count = tk.StringVar(root, str(count))
        self.until_empty = tk.BooleanVar(root, until_empty)
        self.launch_path = tk.StringVar(root, launch_path)
        self.foreground_input = tk.BooleanVar(root, foreground_input)
        self.commission_category = tk.StringVar(root, STAGE_GROUPS[stage])
        self.commission_stage = tk.StringVar(root, STAGES[stage])
        self.reward_choice = tk.StringVar(root, reward)
        self.weekly_reward = tk.StringVar(root, "单倍")
        self.pet_level_limit = tk.StringVar(root, str(pet_limit))
        self.buy_seeds = tk.BooleanVar(root, buy_seeds)
        self.kibo_map = tk.StringVar(root, kibo_map)
        self.kibo_archive = tk.StringVar(root, kibo_archive)

        root.title("星原日常助手")
        icon = BRANDING / "promilia-helper.ico"
        if icon.is_file():
            root.iconbitmap(str(icon))
        root.geometry("1100x748")
        root.minsize(940, 705)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.style_widgets()
        self.build_header()
        self.build_content()
        self.build_footer()
        self.show_task(next(iter(self.selected_ids()), "daily"))
        self.update_selection()
        self.poll_windows()
        root.after(60, self.receive)

    def style_widgets(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        self.unchecked = tk.PhotoImage(width=15, height=15)
        self.unchecked.put(BORDER, to=(0, 0, 15, 15))
        self.unchecked.put(INSET, to=(1, 1, 14, 14))
        self.checked = tk.PhotoImage(width=15, height=15)
        self.checked.put(ACCENT, to=(0, 0, 15, 15))
        for x, y in ((3, 7), (4, 8), (5, 9), (6, 8), (7, 7), (8, 6), (9, 5), (10, 4)):
            self.checked.put(INK, to=(x, y, x + 2, y + 2))
        style.element_create("Queue.indicator", "image", self.unchecked, ("selected", self.checked))
        style.layout("Queue.TCheckbutton", [
            ("Checkbutton.padding", {"sticky": "nswe", "children": [
                ("Queue.indicator", {"side": "left", "sticky": ""}),
                ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
                    ("Checkbutton.label", {"sticky": "w"}),
                ]}),
            ]}),
        ])
        style.configure("Queue.TCheckbutton", background=PANEL, foreground=TEXT, font=(FONT, 10),
                        padding=(9, 5), focuscolor=ACCENT)
        style.map("Queue.TCheckbutton", background=[("active", "#1e3045")], foreground=[("disabled", MUTED)])
        style.configure("Quiet.TButton", font=(FONT, 9), background=INSET, foreground=TEXT,
                        bordercolor=BORDER, darkcolor=INSET, lightcolor=INSET, padding=(9, 5), focuscolor=ACCENT)
        style.map("Quiet.TButton", background=[("active", "#263c53")], foreground=[("disabled", MUTED)])
        style.configure("Start.TButton", font=(FONT, 11, "bold"), background=ACCENT, foreground=INK,
                        bordercolor=ACCENT, darkcolor=ACCENT, lightcolor=ACCENT, padding=(21, 10), focuscolor=INK)
        style.map("Start.TButton", background=[("disabled", "#284d52"), ("active", "#a1f3df")],
                  foreground=[("disabled", "#b3d1d0")])
        style.configure("Stop.TButton", font=(FONT, 11), background=INSET, foreground=TEXT,
                        bordercolor=BORDER, darkcolor=INSET, lightcolor=INSET, padding=(18, 10), focuscolor=ACCENT)
        style.map("Stop.TButton", background=[("active", "#263c53")], foreground=[("disabled", MUTED)])
        style.configure("Window.TCombobox", font=(FONT, 10), padding=(7, 5), selectforeground=TEXT,
                        selectbackground=INSET, bordercolor=BORDER, lightcolor=INSET,
                        darkcolor=INSET, arrowcolor=MUTED, background=PANEL)
        style.map("Window.TCombobox", fieldbackground=[("readonly", INSET), ("disabled", INSET)],
                  foreground=[("readonly", TEXT), ("disabled", MUTED)])
        style.configure("Count.TSpinbox", padding=(6, 4), fieldbackground=INSET, foreground=TEXT,
                        background=PANEL, bordercolor=BORDER, lightcolor=INSET, darkcolor=INSET,
                        arrowcolor=MUTED, insertcolor=TEXT)
        style.map("Count.TSpinbox", foreground=[("disabled", MUTED)], fieldbackground=[("disabled", INSET)])
        style.configure("Launch.TEntry", padding=(6, 4), fieldbackground=INSET, foreground=TEXT,
                        bordercolor=BORDER, lightcolor=INSET, darkcolor=INSET, insertcolor=TEXT)
        self.root.option_add("*TCombobox*Listbox.background", INSET)
        self.root.option_add("*TCombobox*Listbox.foreground", TEXT)
        self.root.option_add("*TCombobox*Listbox.font", (FONT, 10))
        style.configure("Run.Horizontal.TProgressbar", background=ACCENT, troughcolor=INSET,
                        lightcolor=ACCENT, darkcolor=ACCENT, bordercolor=INSET, thickness=6)
        style.configure("Log.Vertical.TScrollbar", background=BORDER, troughcolor=INSET, bordercolor=INSET,
                        lightcolor=BORDER, darkcolor=BORDER, arrowcolor=MUTED, arrowsize=10)
        style.map("Log.Vertical.TScrollbar", background=[("active", "#4d6278")])

    def build_header(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=26, pady=(22, 16))
        logo = BRANDING / "promilia-helper-header.png"
        if logo.is_file():
            self.header_logo = tk.PhotoImage(master=self.root, file=str(logo))
            tk.Label(header, image=self.header_logo, bg=BG, borderwidth=0, highlightthickness=0).pack(
                side="left", padx=(0, 12))
        titles = tk.Frame(header, bg=BG)
        titles.pack(side="left")
        label(titles, "星原日常助手", size=19, bold=True, bg=BG).pack(anchor="w")
        label(titles, "蓝色星原：旅谣", size=9, color=MUTED, bg=BG).pack(anchor="w", pady=(1, 0))
        self.connection = label(header, "●  未检测到游戏", color=MUTED, bg=BG)
        self.connection.pack(side="right")
        self.sponsor_button = ttk.Button(header, text="支持开发", style="Quiet.TButton",
                                         command=self.open_sponsor)
        self.sponsor_button.pack(side="right", padx=(0, 14))

    def build_content(self):
        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=26)
        body.columnconfigure(0, minsize=310)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        task_panel = panel(body)
        task_panel.grid(row=0, column=0, sticky="nsew", padx=(0, 16))
        task_header = tk.Frame(task_panel, bg=PANEL)
        task_header.pack(fill="x", padx=17, pady=(13, 5))
        label(task_header, "任务列表", size=13, bold=True).pack(side="left")
        self.clear_selection = ttk.Button(task_header, text="清空", style="Quiet.TButton", command=self.clear_tasks)
        self.clear_selection.pack(side="right")

        task_list = tk.Frame(task_panel, bg=PANEL)
        task_list.pack(fill="both", expand=True, padx=(0, 5), pady=(0, 6))
        self.task_canvas = tk.Canvas(task_list, bg=PANEL, highlightthickness=0, width=290, height=1)
        self.task_canvas.pack(side="left", fill="both", expand=True)
        task_scroll = ttk.Scrollbar(task_list, command=self.task_canvas.yview, style="Log.Vertical.TScrollbar")
        task_scroll.pack(side="right", fill="y")
        self.task_canvas.configure(yscrollcommand=task_scroll.set, yscrollincrement=1)
        task_rows = tk.Frame(self.task_canvas, bg=PANEL)
        rows_id = self.task_canvas.create_window(0, 0, anchor="nw", window=task_rows)
        task_rows.bind("<Configure>", lambda _: self.task_canvas.configure(scrollregion=self.task_canvas.bbox("all")))
        self.task_canvas.bind("<Configure>", lambda event: self.task_canvas.itemconfigure(rows_id, width=event.width))
        self.root.bind("<MouseWheel>", self.scroll_tasks, add="+")
        for group, entries in GROUPS:
            label(task_rows, group, size=9, color=MUTED, bold=True).pack(anchor="w", padx=20, pady=(8, 1))
            for name, title in entries:
                if name not in self.available and name != STAMINA_ROW:
                    continue
                self.add_task_row(task_rows, name, title, name in self.saved_tasks)

        workspace = tk.Frame(body, bg=BG)
        workspace.grid(row=0, column=1, sticky="nsew")
        device_panel = panel(workspace)
        device_panel.pack(fill="x")
        window_bar = tk.Frame(device_panel, bg=PANEL)
        window_bar.pack(fill="x", padx=17, pady=(13, 10))
        label(window_bar, "游戏窗口", size=12, bold=True).pack(side="left", padx=(0, 12))
        self.refresh_button = ttk.Button(window_bar, text="刷新", style="Quiet.TButton", command=self.refresh_windows)
        self.refresh_button.pack(side="right", padx=(9, 0))
        self.window_choice = ttk.Combobox(window_bar, style="Window.TCombobox", font=(FONT, 10), state="readonly")
        self.window_choice.pack(side="left", fill="x", expand=True)
        self.window_choice.bind("<<ComboboxSelected>>", self.choose_window)
        device_info = tk.Frame(device_panel, bg=PANEL)
        device_info.pack(fill="x", padx=17, pady=(0, 11))
        self.device_hint = label(device_info, size=9, color=MUTED)
        self.device_hint.pack(side="left", fill="x", expand=True)
        self.elevate_button = ttk.Button(device_info, text="以管理员身份重开", style="Quiet.TButton",
                                         command=self.reopen_as_admin)
        self.foreground_button = ttk.Checkbutton(device_panel, text="  操作时置前", variable=self.foreground_input,
                                                 style="Queue.TCheckbutton")
        self.foreground_button.pack(anchor="w", padx=15, pady=(0, 8))

        details = panel(workspace)
        details.pack(fill="x", pady=12)
        self.detail_title = label(details, size=12, bold=True)
        self.detail_title.pack(fill="x", padx=17, pady=(10, 3))
        self.detail_body = label(details, size=10, color=MUTED, wraplength=520)
        details.bind("<Configure>", lambda event: self.detail_body.configure(wraplength=max(280, event.width - 36)))
        self.launch_options = tk.Frame(details, bg=PANEL)
        label(self.launch_options, "游戏启动文件", color=MUTED, size=9).pack(side="left", padx=(0, 8))
        self.launch_button = ttk.Button(self.launch_options, text="选择文件", style="Quiet.TButton",
                                         command=self.choose_launch_file)
        self.launch_button.pack(side="right", padx=(8, 0))
        self.launch_field = ttk.Entry(self.launch_options, textvariable=self.launch_path,
                                       style="Launch.TEntry", font=(FONT, 9))
        self.launch_field.pack(side="left", fill="x", expand=True)
        self.commission_options = tk.Frame(details, bg=PANEL)
        stage_row = tk.Frame(self.commission_options, bg=PANEL)
        stage_row.pack(fill="x", pady=(0, 7))
        label(stage_row, "分类", color=MUTED, size=9).pack(side="left", padx=(0, 8))
        self.category_field = ttk.Combobox(stage_row, textvariable=self.commission_category,
                                            values=tuple(COMMISSION_GROUPS),
                                            style="Window.TCombobox", state="readonly", width=17)
        self.category_field.pack(side="left")
        self.category_field.bind("<<ComboboxSelected>>", lambda _: self.update_task_options())
        label(stage_row, "关卡", color=MUTED, size=9).pack(side="left", padx=(12, 8))
        self.stage_field = ttk.Combobox(stage_row, textvariable=self.commission_stage,
                                        style="Window.TCombobox", state="readonly", width=16)
        self.stage_field.pack(side="left")
        count_row = tk.Frame(self.commission_options, bg=PANEL)
        count_row.pack(fill="x")
        label(count_row, "奖励倍率", color=MUTED, size=9).pack(side="left", padx=(0, 8))
        self.reward_field = ttk.Combobox(count_row, textvariable=self.reward_choice, values=tuple(REWARD_OPTIONS),
                                         style="Window.TCombobox", state="readonly", width=15)
        self.reward_field.pack(side="left")
        label(count_row, "挑战次数", color=MUTED, size=9).pack(side="left", padx=(12, 8))
        self.count_field = ttk.Spinbox(count_row, textvariable=self.challenge_count,
                                      from_=1, to=9999, width=6, style="Count.TSpinbox", font=(FONT, 10))
        self.count_field.pack(side="left")
        self.until_empty_button = ttk.Checkbutton(count_row, text="  打到体力不足",
                                                  variable=self.until_empty, style="Queue.TCheckbutton",
                                                  command=self.update_task_options)
        self.until_empty_button.pack(side="left", padx=(12, 0))
        self.pet_options = tk.Frame(details, bg=PANEL)
        label(self.pet_options, "喂食前最高等级", color=MUTED, size=9).pack(side="left", padx=(0, 8))
        self.pet_level_field = ttk.Combobox(
            self.pet_options, textvariable=self.pet_level_limit,
            values=tuple(range(1, DEFAULT_PET_LEVEL_LIMIT + 1)), style="Window.TCombobox", state="readonly", width=5,
        )
        self.pet_level_field.pack(side="left")
        self.buy_seeds_button = ttk.Checkbutton(details, text="  购买并添加种子", variable=self.buy_seeds,
                                                style="Queue.TCheckbutton", command=self.save_selection)
        self.kibo_options = tk.Frame(details, bg=PANEL)
        map_row = tk.Frame(self.kibo_options, bg=PANEL)
        map_row.pack(fill="x", pady=(0, 7))
        label(map_row, "搜寻地图", color=MUTED, size=9).pack(side="left", padx=(0, 8))
        self.kibo_map_field = ttk.Combobox(map_row, textvariable=self.kibo_map, values=tuple(KIBO_MAPS),
                                          style="Window.TCombobox", state="readonly", width=16)
        self.kibo_map_field.pack(side="left")
        ttk.Button(map_row, text="查看坐标", style="Quiet.TButton", command=self.open_kibo_records).pack(side="right")
        archive_row = tk.Frame(self.kibo_options, bg=PANEL)
        archive_row.pack(fill="x")
        label(archive_row, "航线素材", color=MUTED, size=9).pack(side="left", padx=(0, 8))
        self.kibo_archive_button = ttk.Button(archive_row, text="选择 ZIP", style="Quiet.TButton",
                                               command=self.choose_kibo_archive)
        self.kibo_archive_button.pack(side="right", padx=(8, 0))
        ttk.Entry(archive_row, textvariable=self.kibo_archive, style="Launch.TEntry", state="readonly").pack(
            side="left", fill="x", expand=True)

        logs = panel(workspace)
        logs.pack(fill="both", expand=True)
        toolbar = tk.Frame(logs, bg=PANEL)
        toolbar.pack(fill="x", padx=17, pady=(11, 8))
        label(toolbar, "运行日志", size=12, bold=True).pack(side="left")
        ttk.Button(toolbar, text="打开记录", style="Quiet.TButton", command=self.open_logs).pack(side="right")
        ttk.Button(toolbar, text="错误反馈", style="Quiet.TButton",
                   command=self.open_feedback).pack(side="right", padx=(0, 8))
        log_area = tk.Frame(logs, bg=INSET)
        log_area.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        scrollbar = ttk.Scrollbar(log_area, style="Log.Vertical.TScrollbar")
        scrollbar.pack(side="right", fill="y")
        self.log = tk.Text(log_area, bg=INSET, fg=TEXT, font=(FONT, 9), state="disabled", wrap="word",
                           height=2, padx=11, pady=8, spacing3=5, relief="flat", highlightthickness=0,
                           yscrollcommand=scrollbar.set, selectbackground="#2d5260")
        self.log.pack(fill="both", expand=True)
        scrollbar.configure(command=self.log.yview)
        self.log.tag_configure("time", foreground=MUTED)
        self.log.tag_configure("success", foreground=ACCENT)
        self.log.tag_configure("warning", foreground=WARN)
        self.log.tag_configure("activity-warning", foreground=ALERT, font=(FONT, 9, "bold"))
        self.append_log("勾选任务后点击「开始执行」。任务按列表顺序运行。")

    def add_task_row(self, parent, name, title, selected):
        row = tk.Frame(parent, bg=PANEL)
        row.pack(fill="x", padx=9)
        if name == KIBO_TASK:
            note = label(row, "（正在开发中，不稳定）", size=9, color=MUTED)
            note.pack(side="bottom", fill="x", padx=(29, 6), pady=(0, 4))
            note.bind("<Button-1>", lambda _: self.show_task(name))
        variable = tk.BooleanVar(self.root, selected)
        self.variables[name] = variable
        check = ttk.Checkbutton(row, text=f"  {title}", variable=variable, style="Queue.TCheckbutton",
                                command=lambda: self.on_task_selection(name))
        check.pack(side="left", fill="x", expand=True)
        check.bind("<FocusIn>", lambda _: self.focus_task(name, row))
        status = label(row, "", size=9, color=MUTED)
        status.pack(side="right", padx=(2, 8))
        status.bind("<Button-1>", lambda _: self.show_task(name))
        self.rows[name] = check, status

    def scroll_tasks(self, event):
        widget = event.widget
        while widget is not None and widget is not self.task_canvas:
            widget = getattr(widget, "master", None)
        if widget is self.task_canvas:
            self.task_canvas.yview_scroll(-int(event.delta / 120) * 48, "units")

    def focus_task(self, name, row):
        self.show_task(name)
        bounds = self.task_canvas.bbox("all")
        if bounds is None or bounds[3] <= self.task_canvas.winfo_height():
            return
        top = self.task_canvas.canvasy(0)
        bottom = top + self.task_canvas.winfo_height()
        if row.winfo_y() < top:
            self.task_canvas.yview_moveto(row.winfo_y() / bounds[3])
        elif row.winfo_y() + row.winfo_height() > bottom:
            self.task_canvas.yview_moveto((row.winfo_y() + row.winfo_height() - self.task_canvas.winfo_height()) / bounds[3])

    def build_footer(self):
        footer = tk.Frame(self.root, bg=BG)
        footer.pack(fill="x", padx=26, pady=(15, 19))
        status = tk.Frame(footer, bg=BG)
        status.pack(side="left", fill="x", expand=True, padx=(0, 22))
        self.run_status = label(status, "准备就绪", bold=True, bg=BG)
        self.run_status.pack(fill="x")
        self.progress = ttk.Progressbar(status, maximum=1, style="Run.Horizontal.TProgressbar")
        self.progress.pack(fill="x", pady=(5, 2))
        self.count = label(status, "", color=MUTED, bg=BG, size=9)
        self.count.pack(fill="x")
        self.stop_button = ttk.Button(footer, text="停止", style="Stop.TButton", command=self.stop, state="disabled")
        self.stop_button.pack(side="right", padx=(9, 0))
        self.start_button = ttk.Button(footer, text="开始执行", style="Start.TButton", command=self.start)
        self.start_button.pack(side="right")

    def selected_ids(self):
        return tuple(name for name, value in self.variables.items() if value.get())

    def update_selection(self):
        selected = self.selected_ids()
        self.start_button.configure(state="normal" if selected and not self.running else "disabled")
        if not self.running:
            self.count.configure(text=f"已选 {len(selected)} 项 · Ctrl+Shift+F12 停止")
        self.update_task_options()

    def update_task_options(self):
        category = self.commission_category.get()
        weekly = category == WEEKLY_CATEGORY
        stage_names = tuple(title for _, title in COMMISSION_GROUPS[category])
        self.stage_field.configure(values=stage_names)
        if self.commission_stage.get() not in stage_names:
            self.commission_stage.set(stage_names[0])
        if self.focused_task == STAMINA_ROW:
            self.commission_options.pack(fill="x", padx=17, pady=(0, 10))
            self.detail_body.configure(text=WEEKLY_HINT if weekly else "")
        else:
            self.commission_options.pack_forget()
        if self.detail_body.cget("text"):
            self.detail_body.pack(after=self.detail_title, fill="x", padx=17, pady=(0, 12))
            self.detail_title.pack_configure(pady=(10, 3))
        else:
            self.detail_body.pack_forget()
            self.detail_title.pack_configure(pady=(10, 10))
        if weekly:
            self.until_empty.set(False)
        self.count_field.configure(state="normal" if not self.running and not self.until_empty.get() else "disabled")
        self.until_empty_button.configure(state="disabled" if self.running or weekly else "normal")
        for field in (self.category_field, self.stage_field):
            field.configure(state="disabled" if self.running else "readonly")
        self.reward_field.configure(state="disabled" if self.running or weekly else "readonly",
                                    textvariable=self.weekly_reward if weekly else self.reward_choice)
        if self.focused_task == "login":
            self.launch_options.pack(fill="x", padx=17, pady=(0, 10))
        else:
            self.launch_options.pack_forget()
        self.launch_field.configure(state="disabled" if self.running else "normal")
        self.launch_button.configure(state="disabled" if self.running else "normal")
        if self.focused_task == "pet-level":
            self.pet_options.pack(fill="x", padx=17, pady=(0, 10))
        else:
            self.pet_options.pack_forget()
        self.pet_level_field.configure(state="disabled" if self.running else "readonly")
        if self.focused_task == HOME_HUB_ROW:
            self.buy_seeds_button.pack(anchor="w", padx=15, pady=(0, 10))
        else:
            self.buy_seeds_button.pack_forget()
        self.buy_seeds_button.configure(state="disabled" if self.running else "normal")
        if self.focused_task == KIBO_TASK:
            self.kibo_options.pack(fill="x", padx=17, pady=(0, 10))
        else:
            self.kibo_options.pack_forget()
        self.kibo_map_field.configure(state="disabled" if self.running else "readonly")
        self.kibo_archive_button.configure(state="disabled" if self.running else "normal")

    def choose_kibo_archive(self):
        picked = filedialog.askopenfilename(parent=self.root, title="选择特殊奇波地图与航线 ZIP",
                                             initialdir=str(DEFAULT_ARCHIVE.parent),
                                             filetypes=(("ZIP 压缩包", "*.zip"),))
        if picked:
            self.kibo_archive.set(picked)
            self.save_selection()

    def choose_launch_file(self):
        current = self.launch_path.get().strip()
        index = self.window_choice.current()
        if not current and 0 <= index < len(self.windows):
            current = self.windows[index].exe
        picked = filedialog.askopenfilename(parent=self.root, title="选择游戏启动文件",
                                             initialdir=str(Path(current).parent) if current else str(ROOT),
                                             filetypes=(("游戏程序或快捷方式", "*.exe *.lnk"),))
        if picked:
            self.launch_path.set(picked)
            self.save_selection()

    def on_task_selection(self, name):
        self.show_task(name)
        self.update_selection()

    def clear_tasks(self):
        for value in self.variables.values():
            value.set(False)
        self.update_selection()

    def show_task(self, name):
        self.focused_task = name
        if name == STAMINA_ROW:
            title, hint = "体力作战", ""
        else:
            task = self.available[name]
            title = task.name
            hint = "" if name in HIDDEN_TASK_HINTS else task.hint
            if name == HOME_HUB_ROW:
                hint += ("\n勾选「购买并添加种子」后，购买 12 种常规种子的当日剩余限量，全部有货时约花费 8300 游戏币。"
                         "关店后打开耕作小屋，一键添加库存里的种子。")
        self.detail_title.configure(text=title)
        self.detail_body.configure(text=hint)
        self.update_task_options()

    def refresh_windows(self):
        error = None
        try:
            current = tuple(list_windows())
        except RuntimeError as exc:
            current = ()
            error = str(exc)
        if current != self.windows or not self.window_choice.get():
            self.windows = current
            values = tuple(f"{window.title or '蓝色星原：旅谣'} · {window.width} × {window.height}"
                           f" · {('已最小化' if window.minimized else hex(window.hwnd))}" for window in current)
            self.window_choice.configure(values=values, state="readonly" if current else "disabled")
            preferred = next((item for item in current if item.hwnd == self.window_override), None)
            if preferred is None:
                self.window_override = None
                preferred = preferred_window(current) or (current[0] if len(current) == 1 else None)
            if preferred is not None:
                self.window_choice.current(current.index(preferred))
            else:
                self.window_choice.set("请选择游戏窗口" if current else "未检测到游戏窗口")
        if error is None:
            self.show_connection()
        else:
            if self.connection.cget("text") != "●  无法检测游戏":
                self.append_log(error, "warning")
            self.connection.configure(text="●  无法检测游戏", fg=WARN)
            self.show_input_permissions(False)

    def choose_window(self, _event):
        index = self.window_choice.current()
        if 0 <= index < len(self.windows):
            self.window_override = self.windows[index].hwnd
        self.show_connection()

    def show_connection(self):
        index = self.window_choice.current()
        selected = self.windows[index] if 0 <= index < len(self.windows) else None
        ready = selected is not None and not selected.minimized
        needs_elevation = ready and input_requires_elevation(selected)
        wording = ("●  游戏已连接" if ready else "●  游戏已最小化" if selected else
                   "●  等待选择游戏窗口" if self.windows else "●  未检测到游戏")
        self.connection.configure(text="●  已连接 · 输入权限不足" if needs_elevation else wording,
                                  fg=WARN if needs_elevation else ACCENT if ready else MUTED)
        self.show_input_permissions(needs_elevation)

    def show_input_permissions(self, needs_elevation):
        if needs_elevation:
            self.device_hint.configure(text="游戏以较高权限运行，Windows 会拦截助手输入。", fg=WARN)
            self.elevate_button.pack(side="right", padx=(8, 0))
        else:
            self.device_hint.configure(text="保持游戏窗口未最小化。操作时置前可让游戏接收键鼠输入。", fg=MUTED)
            self.elevate_button.pack_forget()

    def reopen_as_admin(self):
        if self.running:
            return
        self.save_selection()
        interpreter = Path(sys.executable).with_name("pythonw.exe")
        arguments = list2cmdline([str(ROOT / "gui.py")])
        try:
            os.startfile(str(interpreter), "runas", arguments, str(ROOT))
        except OSError as exc:
            self.append_log(f"管理员启动未完成：{exc}", "warning")
            return
        self.root.destroy()

    def poll_windows(self):
        if not self.running and not self.closing:
            self.refresh_windows()
        self.root.after(2200, self.poll_windows)

    def append_log(self, message, tag=""):
        self.log.configure(state="normal")
        self.log.insert("end", f"{datetime.now():%H:%M:%S}  ", "time")
        self.log.insert("end", message + "\n", tag)
        self.log.configure(state="disabled")
        self.log.see("end")

    def read_challenge_count(self):
        try:
            count = int(self.challenge_count.get().strip())
        except ValueError:
            return None
        return count if count > 0 else None

    def save_selection(self):
        temporary = PREFERENCES.with_suffix(f".{os.getpid()}.tmp")
        try:
            saved = {"tasks": self.selected_ids(), "challenge_count": self.read_challenge_count() or 1,
                     "until_stamina_empty": self.commission_category.get() != WEEKLY_CATEGORY and self.until_empty.get(),
                     "launch_path": self.launch_path.get().strip(),
                     "input_mode": "foreground" if self.foreground_input.get() else "background",
                     "commission_stage": self.selected_stage(),
                     "commission_reward": self.reward_choice.get(),
                     "pet_level_limit": int(self.pet_level_limit.get()),
                     "home_buy_seeds": self.buy_seeds.get(), "kibo_map": self.kibo_map.get(),
                     "kibo_archive": self.kibo_archive.get()}
            temporary.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
            temporary.replace(PREFERENCES)
        except OSError as exc:
            self.append_log(f"无法保存任务选择：{exc}", "warning")

    def selected_stage(self):
        return next(stage for stage, title in COMMISSION_GROUPS[self.commission_category.get()]
                    if title == self.commission_stage.get())

    def start(self):
        selected_ids = self.selected_ids()
        if self.running or not selected_ids:
            return
        if KIBO_TASK in selected_ids:
            if not self.foreground_input.get() or not Path(self.kibo_archive.get()).is_file():
                self.show_task(KIBO_TASK)
                self.append_log("搜寻特殊奇波需要启用「操作时置前」，并选择可读取的地图与航线 ZIP。", "warning")
                return
        count = 1
        if STAMINA_ROW in selected_ids:
            weekly = self.commission_category.get() == WEEKLY_CATEGORY
            until_empty = not weekly and self.until_empty.get()
            count = None if until_empty else self.read_challenge_count()
            if count is None and not until_empty:
                self.append_log("请输入大于 0 的挑战次数。" if weekly else
                                "请输入大于 0 的挑战次数，或勾选「打到体力不足」。", "warning")
                if self.focused_task != STAMINA_ROW:
                    self.show_task(STAMINA_ROW)
                self.count_field.focus_set()
                return
        self.refresh_windows()
        index = self.window_choice.current()
        if self.windows and index < 0:
            self.append_log("检测到多个游戏窗口，请先选择要运行任务的窗口。", "warning")
            return
        window = self.windows[index] if 0 <= index < len(self.windows) else None
        if (window is None and selected_ids[0] != "login") or (window is not None and window.minimized):
            self.append_log("请先进入游戏，并保持游戏窗口未最小化。", "warning")
            return
        task_ids = [self.selected_stage() if name == STAMINA_ROW else name for name in selected_ids]
        if HOME_HUB_ROW in task_ids and self.buy_seeds.get():
            task_ids.insert(task_ids.index(HOME_HUB_ROW) + 1, HOME_SEED_TASK)
        self.sequence = tuple(with_kibo_settings(self.available[name], KIBO_MAPS[self.kibo_map.get()],
                                                 self.kibo_archive.get()) if name == KIBO_TASK
                              else self.available[name] for name in task_ids)
        self.save_selection()
        self.stop_requested.clear()
        self.weekly_warning = None
        self.running = True
        self.progress.configure(maximum=len(self.sequence), value=0)
        self.count.configure(text=f"0 / {len(self.sequence)} 项已处理 · Ctrl+Shift+F12 停止")
        startup_text = "正在启动"
        if window is None:
            startup_text = "等待游戏窗口"
        elif selected_ids[0] == "login":
            startup_text = "等待游戏画面或标题页"
        self.run_status.configure(text=startup_text)
        self.set_controls()
        for name, (_, status) in self.rows.items():
            status.configure(text="等待" if name in selected_ids else "", fg=MUTED)
        launch_path = self.launch_path.get().strip() or None
        Thread(target=self.execute_queue,
               args=(window.hwnd if window else None, count, launch_path, self.foreground_input.get(),
                     REWARD_OPTIONS[self.reward_choice.get()], int(self.pet_level_limit.get())), daemon=True).start()

    def execute_queue(self, hwnd, count, launch_path, foreground_input, reward_multiplier, pet_level_limit):
        current_task = None

        def log(message):
            # State names are useful in the GUI; template IDs remain in the CLI diagnostics.
            readable = message.split(" · ", 1)[0].strip() if message.startswith("  ") else message
            self.events.put(("log", readable))
            if current_task and current_task.id == "login" and message.startswith("  "):
                self.events.put(("login-status", readable))

        def progress(index, task, result):
            nonlocal current_task
            current_task = task if result is None else None
            self.events.put(("task", index, task, result))

        try:
            stop_result = run_queue(self.sequence, self.templates, self.tasks, self.guards, hwnd,
                                    self.stop_requested.is_set, log, progress, commission_count=count,
                                    launch_path=launch_path, foreground_input=foreground_input,
                                    reward_multiplier=reward_multiplier, pet_level_limit=pet_level_limit,
                                    on_error_report=lambda report: self.events.put(("error-report", report)))
        except (KeyboardInterrupt, AutomationStopped):
            finish = ("已停止", "已停止当前队列。", "warning")
        except Exception as exc:
            if current_task and current_task.id in WEEKLY_IDS:
                self.events.put(("weekly-warning", str(exc)))
            finish = ("运行中断", str(exc), "warning")
        else:
            if stop_result:
                message = "体力不足，委托已停止。" if stop_result.startswith("体力不足") else "周本条件未满足，队列已停止。"
                finish = ("队列结束", message, "warning")
            else:
                finish = ("队列结束", "选中的任务已处理。", "success")
        self.events.put(("finish", *finish))

    def receive(self):
        while True:
            try:
                kind, *payload = self.events.get_nowait()
            except Empty:
                break
            if kind == "log":
                message, = payload
                if message.startswith("日常活跃度未满"):
                    tag = "activity-warning"
                else:
                    tag = ("success" if message.startswith("完成") else
                           "warning" if message.startswith(("体力不足", *WEEKLY_STOP_RESULTS)) else "")
                self.append_log(message, tag)
            elif kind == "weekly-warning":
                self.weekly_warning = payload[0]
            elif kind == "error-report":
                report, = payload
                self.latest_error_id = report.id
                self.append_log("已保存本次错误报告，可在「错误反馈」中查看。", "warning")
                if self.feedback_dialog is not None and self.feedback_dialog.winfo_exists():
                    self.feedback_dialog.refresh(selected_id=report.id)
            elif kind == "login-status":
                if not self.stop_requested.is_set():
                    self.run_status.configure(text=payload[0])
            elif kind == "task":
                index, task, result = payload
                row_id = task.id
                if row_id in STAGES:
                    row_id = STAMINA_ROW
                elif row_id == HOME_SEED_TASK:
                    row_id = HOME_HUB_ROW
                row = self.rows[row_id][1]
                if result is None:
                    if not self.windows:
                        self.refresh_windows()
                        self.window_choice.configure(state="disabled")
                    row.configure(text="执行中", fg=ACCENT)
                    self.run_status.configure(text="等待游戏画面或标题页" if task.id == "login" else task.name)
                    self.show_task(row_id)
                else:
                    if task.id in WEEKLY_IDS and result.startswith(("体力不足", *WEEKLY_STOP_RESULTS)):
                        self.weekly_warning = f"{task.name}\n{result}"
                    completed = result.startswith("完成")
                    exited = result.startswith("已退出")
                    row.configure(text="完成" if completed else "已退出" if exited else "见日志",
                                  fg=ACCENT if completed or exited else WARN)
                    self.progress.configure(value=index + 1)
                    self.count.configure(text=f"{index + 1} / {len(self.sequence)} 项已处理 · Ctrl+Shift+F12 停止")
            elif kind == "finish":
                status, message, tag = payload
                self.running = False
                self.run_status.configure(text=status)
                for _, row in self.rows.values():
                    if row.cget("text") in ("执行中", "等待"):
                        row.configure(text="中断" if row.cget("text") == "执行中" else "未运行", fg=WARN)
                self.append_log(message, tag)
                if self.closing:
                    self.root.destroy()
                    return
                self.set_controls()
                if self.weekly_warning:
                    messagebox.showwarning("周本挑战", self.weekly_warning, parent=self.root)
                    self.weekly_warning = None
        self.root.after(60, self.receive)

    def set_controls(self):
        state = "disabled" if self.running else "normal"
        for check, _ in self.rows.values():
            check.configure(state=state)
        self.clear_selection.configure(state=state)
        self.refresh_button.configure(state=state)
        self.elevate_button.configure(state=state)
        self.foreground_button.configure(state=state)
        self.sponsor_button.configure(state=state)
        self.window_choice.configure(state="disabled" if self.running or not self.windows else "readonly")
        self.stop_button.configure(state="normal" if self.running else "disabled")
        self.start_button.configure(state="normal" if not self.running and self.selected_ids() else "disabled")
        self.update_task_options()

    def stop(self):
        if self.running and not self.stop_requested.is_set():
            self.stop_requested.set()
            self.run_status.configure(text="正在停止")
            self.stop_button.configure(state="disabled")

    def open_logs(self):
        try:
            LOG_DIRECTORY.mkdir(exist_ok=True)
            os.startfile(LOG_DIRECTORY)
        except OSError as exc:
            self.append_log(f"无法打开记录目录：{exc}", "warning")

    def open_kibo_records(self):
        window = self.kibo_records_window
        if window is not None and window.winfo_exists():
            window.lift()
            return
        window = self.kibo_records_window = tk.Toplevel(self.root)
        window.title("特殊奇波坐标")
        window.configure(bg=PANEL)
        window.geometry("780x420")
        window.transient(self.root)
        window.bind("<Escape>", lambda _: window.destroy())
        body = tk.Frame(window, bg=PANEL)
        body.pack(fill="both", expand=True, padx=14, pady=(14, 7))
        style = ttk.Style(window)
        style.configure("Kibo.Treeview", background=INSET, fieldbackground=INSET, foreground=TEXT,
                        rowheight=25, font=(FONT, 9))
        style.configure("Kibo.Treeview.Heading", background=PANEL, foreground=TEXT, font=(FONT, 9, "bold"))
        style.map("Kibo.Treeview", background=[("selected", "#2d5260")], foreground=[("selected", TEXT)])
        columns = ("北京时间", "地图", "地图 X", "地图 Y", "航段", "来源")
        table = ttk.Treeview(body, columns=columns, show="headings", selectmode="browse", style="Kibo.Treeview")
        for title, width in zip(columns, (155, 100, 75, 75, 112, 115), strict=True):
            table.heading(title, text=title)
            table.column(title, width=width, anchor="w", stretch=title in ("北京时间", "来源"))
        scrollbar = ttk.Scrollbar(body, orient="vertical", command=table.yview)
        scrollbar.pack(side="right", fill="y")
        table.configure(yscrollcommand=scrollbar.set)
        table.pack(side="left", fill="both", expand=True)
        footer = tk.Frame(window, bg=PANEL)
        footer.pack(fill="x", padx=14, pady=(0, 12))
        status = label(footer, color=MUTED, size=9)
        status.pack(side="left")

        def refresh():
            try:
                records = list_sightings()
            except (OSError, sqlite3.Error) as exc:
                status.configure(text=f"无法读取坐标记录：{exc}")
                return
            table.delete(*table.get_children())
            for item in records:
                table.insert("", "end", values=(item.time_bj, REGIONS.get(item.region, item.region),
                                                f"{item.x:.1f}", f"{item.y:.1f}", item.route, item.source))
            status.configure(text=f"{len(records)} 条记录 · 地图像素坐标" if records else "暂无特殊奇波记录")

        def export():
            path = filedialog.asksaveasfilename(parent=window, title="导出特殊奇波坐标", defaultextension=".csv",
                                                initialfile="特殊奇波坐标.csv", filetypes=(("CSV 表格", "*.csv"),))
            if path:
                try:
                    count = export_sightings_csv(path)
                except (OSError, sqlite3.Error, ValueError) as exc:
                    messagebox.showerror("导出特殊奇波坐标", str(exc), parent=window)
                else:
                    status.configure(text=f"已导出 {count} 条记录")

        ttk.Button(footer, text="导出 CSV", style="Quiet.TButton", command=export).pack(side="right")
        ttk.Button(footer, text="刷新", style="Quiet.TButton", command=refresh).pack(side="right", padx=8)
        refresh()

    def open_feedback(self):
        if self.feedback_dialog is not None and self.feedback_dialog.winfo_exists():
            self.feedback_dialog.refresh(selected_id=self.latest_error_id)
            self.feedback_dialog.lift()
            return
        self.feedback_dialog = FeedbackDialog(self.root, directory=LOG_DIRECTORY, selected_id=self.latest_error_id)

    def report_callback_exception(self, _error_type, error, traceback):
        report = show_gui_error(self.root, error.with_traceback(traceback), "界面操作")
        if report is not None:
            self.events.put(("error-report", report))

    def open_sponsor(self):
        if not SPONSOR_URL and not SPONSOR_PAGE.is_file():
            messagebox.showwarning("支持开发", "找不到赞赏页，请检查程序目录中的 docs/sponsor.html。", parent=self.root)
            return
        try:
            if webbrowser.open(SPONSOR_URL or SPONSOR_PAGE.as_uri(), new=2):
                return
        except (OSError, webbrowser.Error):
            pass
        messagebox.showwarning("支持开发", "未能启动默认浏览器。", parent=self.root)

    def close(self):
        self.save_selection()
        if self.running:
            self.closing = True
            self.stop()
        else:
            self.root.destroy()


def main():
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("moxinbaige.promilia-helper")
    root = tk.Tk()
    try:
        app = AssistantApp(root)
    except Exception as exc:
        root.withdraw()
        show_gui_error(root, exc, "启动助手")
        root.destroy()
        return
    root.report_callback_exception = app.report_callback_exception
    root.mainloop()


if __name__ == "__main__":
    main()
