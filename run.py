import argparse
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from dataclasses import replace
from pathlib import Path
import sys
from traceback import format_exception

import cv2
import numpy as np

from diagnostics import LOG_DIRECTORY, log_line, save_error_report, save_run_log
from engine import Case, Click, Engine, Key, RouteError, StaminaDepleted, State, Task, Vision, encode_image, validate
from kibo_maps import DEFAULT_ARCHIVE, REGIONS
import commission_board
import routes_daily
import routes_duel
import routes_home
import routes_hub
import routes_1126
import routes_kibo
import routes_level
import routes_login
import routes_seed
import routes_seed_hut
import routes_weekly
from startup import wait_for_game_window
from windows_io import (AutomationStopped, ForegroundWindowInput, WindowCapture, WindowInput,
                        cancelled, list_windows, select_window)


HOME_ENTRY = "home-enter"
DEFAULT_PET_LEVEL_LIMIT = routes_home.DEFAULT_PET_LEVEL_LIMIT
COMMISSION_GROUPS = {
    label: tuple((task.id, task.name.rsplit(" · ", 1)[-1]) for task in routes_1126.TASKS
                 if task.id in routes_1126.COMMISSION_IDS and task.id.startswith(f"{prefix}_"))
    for prefix, label in (("material", "基础材料"), ("boss", "首领挑战"), ("weapon", "武备获取"))
}
WEEKLY_CATEGORY = "往厄残影（周本）"
COMMISSION_GROUPS[WEEKLY_CATEGORY] = routes_weekly.WEEKLY_OPTIONS
COMMISSION_TASK_IDS = routes_1126.COMMISSION_IDS | routes_weekly.WEEKLY_IDS
WEEKLY_STOP_RESULTS = ("周本次数不足", "周本无法继续")
HOME_TASKS = {
    "home-plot": "用 WASD 走到田地旁。出现收获、播种或浇水提示后，助手会继续。",
    "home-craft": "用 WASD 走到烹饪锅或共鸣石台旁，或直接打开工作台并选好对应配方。",
}


def registry():
    templates, tasks = dict(commission_board.TEMPLATES), {}
    guards = []
    for module in (routes_login, routes_daily, routes_home, routes_hub, routes_seed, routes_seed_hut, routes_1126,
                   routes_weekly, routes_level, routes_duel, routes_kibo):
        for name, template in module.TEMPLATES.items():
            if name in templates:
                raise ValueError(f"模板名称重复：{name}")
            templates[name] = template
        for task in module.TASKS:
            if task.id in tasks:
                raise ValueError(f"任务名称重复：{task.id}")
            tasks[task.id] = task
        guards.extend(getattr(module, "GUARDS", ()))
    validate(templates, tasks, tuple(guards))
    return templates, tasks, tuple(guards)


def user_tasks(tasks):
    return {name: task for name, task in tasks.items() if name not in (HOME_ENTRY, routes_seed_hut.HUT_TASK.id)}


def is_ready(task, vision):
    if task.id == "login" and routes_login.gift_visible(vision):
        return True
    return any(not (case.result or "").startswith("未完成") and case.matches(vision)
               for case in task.states[task.start].cases)


def show_tasks(tasks):
    for name, task in tasks.items():
        print(f"{name:<18} {task.name}")
        if task.hint:
            print(f"{'':18} {task.hint}")


def show_frame(vision, tasks):
    matches = [name for name in vision.templates if vision.has(name)]
    if matches:
        print("已识别画面：")
        for name in matches:
            match = vision.measure(name)
            print(f"  {name:<31} {match.score:.3f} {match.center}")
    else:
        print("当前画面未命中任务模板。")
    available = [task for task in user_tasks(tasks).values() if is_ready(task, vision)]
    if available:
        print("可从当前画面开始的任务：")
        show_tasks({task.id: task for task in available})


def probe(method):
    template, action = ("daily_hud", Key("F5")) if method == "key" else ("daily_pause", Click(1667, 45))
    return Task("probe", f"验证后台{('按键' if method == 'key' else '点击')}", "等待起始界面", {
        "等待起始界面": State((Case((template,), (action,), to="等待日常活跃"),), timeout=8),
        "等待日常活跃": State((Case(("daily_selected",), result="完成：已看到日常活跃页"),), timeout=9),
    }, timeout=19)


def probe_cancellation(hwnd):
    foreground = ctypes.WinDLL("user32").GetForegroundWindow
    foreground.restype = wintypes.HWND

    def check():
        if foreground() == hwnd:
            raise RouteError("测试期间游戏处于前台，请把其他窗口放到游戏前面再试")
        return cancelled()

    return check


@contextmanager
def exclusive_run(hwnd):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateMutexW
    create.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    create.restype = wintypes.HANDLE
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL
    ctypes.set_last_error(0)
    handle = create(None, False, f"Local\\AzurPromiliaDaily-{hwnd:x}")
    error = ctypes.get_last_error()
    if not handle:
        raise ctypes.WinError(error)
    try:
        if error == 183:  # ERROR_ALREADY_EXISTS
            raise RouteError("另一份助手正在等待启动游戏" if hwnd == 0 else "此游戏窗口已有一个脚本正在运行")
        yield
    finally:
        close(handle)


def prepare_home(engine, task, entry):
    vision = engine.snapshot()
    engine.protect(vision)
    if is_ready(task, vision):
        engine.log("家园前置已满足，继续当前任务。")
        return task
    engine.log("检查家园前置操作")
    engine.log(engine.run(entry))
    engine.log(HOME_TASKS[task.id])
    states = {**task.states, task.start: replace(task.states[task.start], timeout=60)}
    return replace(task, states=states, timeout=task.timeout + 60)


def run_commission(engine, task, count):
    completed = 0
    while count is None or completed < count:
        suffix = " · 打到体力不足" if count is None else f" / {count} 次"
        engine.log(f"{task.name} · 第 {completed + 1}{suffix}")
        try:
            result = engine.run(task)
        except StaminaDepleted as exc:
            result = f"体力不足：{exc}"
        if result.startswith(("体力不足", *WEEKLY_STOP_RESULTS)):
            return f"{result}。已结算 {completed} 次"
        if result.startswith("已退出"):
            return result
        if not result.startswith("完成"):
            raise RouteError(f"{result}。已结算 {completed} 次")
        completed += 1
        engine.log(f"已成功结算第 {completed} 次委托")
    return f"完成：已结算 {completed} 次委托"


def run_queue(sequence, templates, tasks, guards, hwnd=None, stop_requested=None,
              log=print, progress=lambda index, task, result: None, probe_background=False,
              commission_count=1, launch_path=None, foreground_input=True, reward_multiplier=1,
              pet_level_limit=DEFAULT_PET_LEVEL_LIMIT, *, on_error_report=None):
    lines = []
    engine = None
    report = None
    task_name = ""
    step = "检查运行设置"
    stop = cancelled

    def should_stop():
        return (stop_requested is not None and stop_requested()) or stop()

    def record(message):
        lines.append(log_line(message))
        log(message)

    def notify(message):
        try:
            log(message)
        except Exception:
            pass

    try:
        sequence = tuple(sequence)
        if sequence:
            task_name = sequence[0].name
            lines.append(log_line("队列：" + "、".join(task.name for task in sequence)))
        if not foreground_input and any(task.id == routes_kibo.TASK_ID for task in sequence):
            raise RouteError("搜寻特殊奇波需使用「操作时置前」来转动游戏视角。")
        if commission_count is not None and (type(commission_count) is not int or commission_count < 1):
            raise RouteError("挑战次数需为大于 0 的整数")
        if commission_count is None and any(task.id in routes_weekly.WEEKLY_IDS for task in sequence):
            raise RouteError("往厄残影需指定挑战次数。命令行请使用 --challenge-count。")
        if type(pet_level_limit) is int and pet_level_limit == 20:
            pet_level_limit = DEFAULT_PET_LEVEL_LIMIT
        if type(pet_level_limit) is not int or not 1 <= pet_level_limit <= DEFAULT_PET_LEVEL_LIMIT:
            raise RouteError(f"奇波等级上限需为 1 至 {DEFAULT_PET_LEVEL_LIMIT}")
        step = "查找游戏窗口"
        if hwnd is None and sequence and sequence[0].id == "login":
            step = "启动游戏并等待窗口"
            with exclusive_run(0):
                window = wait_for_game_window(launch_path, should_stop, record, timeout=120)
        else:
            window = select_window(hwnd)
        record(f"游戏窗口 {window.width}×{window.height} · {window.title}")
        if probe_background:
            foreground_input = False
            stop = probe_cancellation(window.hwnd)
        record("操作时置前。首次键鼠操作会切到游戏窗口。" if foreground_input else
               "正在尝试后台输入。游戏无响应时，请勾选「操作时置前」。")

        step = "连接游戏窗口"
        with exclusive_run(window.hwnd), WindowCapture(window, stop_requested=should_stop) as capture:
            input_type = ForegroundWindowInput if foreground_input else WindowInput
            engine = Engine(capture, input_type(window, stop_requested=should_stop), templates, guards, should_stop,
                            record, recover_overlay=routes_login.recover_gift)
            stamina_result = None
            for index, task in enumerate(sequence):
                task_name = task.name
                step = "准备任务"
                engine.last_step = None
                engine.check_cancel()
                progress(index, task, None)
                engine.capture_timeout = 20 if task.id == "login" else None
                if task.id in HOME_TASKS:
                    task = prepare_home(engine, task, tasks[HOME_ENTRY])
                if task.id == "pet-level":
                    task = routes_home.with_pet_level_limit(task, pet_level_limit)
                is_commission = task.id in COMMISSION_TASK_IDS or task.id == "commission_reward"
                is_weekly = task.id in routes_weekly.WEEKLY_IDS
                if is_commission and stamina_result:
                    result = "体力不足：已停止本次队列的后续体力委托。"
                    record(result)
                    progress(index, task, result)
                    continue
                if is_commission and not is_weekly:
                    task = routes_1126.with_reward_multiplier(task, reward_multiplier)
                if task.id in COMMISSION_TASK_IDS:
                    result = run_commission(engine, task, commission_count)
                else:
                    try:
                        result = engine.run(task)
                    except StaminaDepleted as exc:
                        result = f"体力不足：{exc}"
                record(result)
                if task.id == "daily" and result.startswith("部分完成"):
                    record("日常活跃度未满。")
                progress(index, task, result)
                if result.startswith("体力不足"):
                    stamina_result = result
                if ((result.startswith("体力不足") or (is_weekly and result.startswith(WEEKLY_STOP_RESULTS)))
                        and engine.snapshot().has("comm_chest")):
                    record("宝箱仍在打开状态。已结束队列，保留当前结算画面。")
                    return result
            lines.append(log_line("队列结束。"))
            return stamina_result
    except (KeyboardInterrupt, AutomationStopped):
        lines.append(log_line("已停止当前队列。"))
        raise
    except Exception as error:
        try:
            report = save_error_report(error, task=task_name, step=getattr(engine, "last_step", None) or step,
                                       lines=lines, frame=getattr(engine, "last_frame", None),
                                       directory=LOG_DIRECTORY)
        except Exception as save_error:
            lines.extend((log_line(f"无法保存错误报告：{save_error}"), "".join(format_exception(error)).rstrip()))
            notify(f"无法保存错误报告：{save_error}")
        else:
            if on_error_report is None:
                notify(f"错误报告：{report.directory}")
            else:
                try:
                    on_error_report(report)
                except Exception:
                    pass
        raise
    finally:
        if report is None:
            try:
                save_run_log(lines, directory=LOG_DIRECTORY)
            except OSError as save_error:
                notify(f"无法保存运行日志：{save_error}")


def parse_args():
    parser = argparse.ArgumentParser(description="蓝色星原：旅谣 · Windows 日常任务脚本")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("tasks", help="列出任务和起始条件")
    sub.add_parser("windows", help="列出检测到的游戏窗口")
    sub.add_parser("validate", help="检查任务和截图模板的一致性")
    inspect = sub.add_parser("inspect", help="识别本地截图，无游戏输入")
    inspect.add_argument("image", type=Path)
    check = sub.add_parser("check", help="从游戏窗口截图并识别，无游戏输入")
    check.add_argument("--save", type=Path)
    test = sub.add_parser("probe", help="打开日常活跃页，验证后台输入")
    test.add_argument("--method", choices=("key", "mouse"), default="key")
    run = sub.add_parser("run", help="执行任务，默认领取日常活跃奖励")
    run.add_argument("--task", action="append", metavar="ID", help="按顺序执行，可重复指定此参数")
    run.add_argument("--then-daily", action="store_true", help="最后检查并领取日常活跃奖励")
    run.add_argument("--game-launcher", type=Path, help="游戏未打开时，供首项登录任务使用的 EXE 或快捷方式")
    run.add_argument("--reward-multiplier", choices=("auto", "1", "2", "3"), default="1",
                     help="委托领取倍率，auto 按当前体力选择最高倍率")
    run.add_argument("--pet-level-limit", type=int, default=DEFAULT_PET_LEVEL_LIMIT,
                     choices=range(1, 21), metavar=f"1–{DEFAULT_PET_LEVEL_LIMIT}",
                     help=f"奇波喂食前允许的最高等级（默认 {DEFAULT_PET_LEVEL_LIMIT}，旧设置 20 按此上限执行）")
    run.add_argument("--kibo-map", choices=("both", *REGIONS), default="both", help="搜寻特殊奇波使用的地图")
    run.add_argument("--kibo-archive", type=Path, default=DEFAULT_ARCHIVE, help="特殊奇波地图与航线 ZIP")
    input_mode = run.add_mutually_exclusive_group()
    input_mode.add_argument("--foreground", dest="foreground", action="store_true", default=True,
                            help="首次操作时切换到游戏窗口（默认）")
    input_mode.add_argument("--background", dest="foreground", action="store_false",
                            help="尝试向后台游戏窗口发送键鼠消息")
    limits = run.add_mutually_exclusive_group()
    limits.add_argument("--challenge-count", type=int, default=1, help="每项所选体力委托的挑战次数")
    limits.add_argument("--until-stamina-empty", action="store_true", help="日常委托挑战至体力不足")
    menu = sub.add_parser("menu", help="交互选择要执行的任务")
    for command in (check, test, run, menu):
        command.add_argument("--hwnd", type=lambda value: int(value, 0), help="游戏窗口句柄，例如 0x231E")
    return parser.parse_args()


def choose_task(tasks):
    print("选择任务前，请把游戏停在该任务的起始界面。\n")
    names = tuple(tasks)
    for index, task in enumerate(tasks.values(), 1):
        print(f"{index:>2}. {task.name} ({task.id})")
        if task.hint:
            print(f"    {task.hint}")
    choice = input("\n输入序号并回车，或直接回车退出 > ").strip()
    if not choice:
        return []
    if choice not in names:
        if not choice.isdecimal() or not 1 <= int(choice) <= len(names):
            raise RouteError("请输入列表中的任务序号或 ID")
        choice = names[int(choice) - 1]
    return [tasks[choice]]


def main():
    args = parse_args()
    if args.command == "windows":
        windows = list_windows()
        if not windows:
            print("当前未检测到游戏窗口。")
            return 1
        for window in windows:
            status = "最小化" if window.minimized else "打开"
            print(f"{hex(window.hwnd)} {window.width}×{window.height} {status} {window.title} (PID {window.pid})")
        return 0

    templates, tasks, guards = registry()
    selectable = user_tasks(tasks)
    if args.command == "tasks":
        show_tasks(selectable)
        return 0
    if args.command == "validate":
        print(f"校验通过，{len(tasks)} 个任务，{len(templates)} 幅模板，{len(guards)} 条弹窗拦截规则。")
        return 0
    if args.command == "inspect":
        image = cv2.imdecode(np.fromfile(args.image, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise RouteError("无法读取截图")
        show_frame(Vision(image, templates), tasks)
        return 0

    sequence = []
    if args.command == "menu":
        sequence = choose_task(selectable)
        if not sequence:
            return 0
    elif args.command == "probe":
        sequence = [probe(args.method)]
    elif args.command == "run":
        selected = args.task or ["daily"]
        if args.then_daily:
            selected = [name for name in selected if name != "daily"] + ["daily"]
        for name in dict.fromkeys(selected):
            if name not in selectable:
                raise RouteError(f"未知任务 {name}，用 tasks 查看任务 ID")
            task = selectable[name]
            if name == routes_kibo.TASK_ID:
                regions = tuple(REGIONS) if args.kibo_map == "both" else (args.kibo_map,)
                task = routes_kibo.with_settings(task, regions, args.kibo_archive)
            sequence.append(task)

    if args.command == "check":
        window = select_window(args.hwnd)
        print(f"游戏窗口 {hex(window.hwnd)} · {window.width}×{window.height} · {window.title}")
        with WindowCapture(window) as capture:
            image = capture.read()
            if args.save is not None:
                encode_image(args.save, image)
                print(f"截图已保存到 {args.save.resolve()}")
            show_frame(Vision(image, templates), tasks)
        return 0
    print("按 Ctrl+Shift+F12 停止。")
    count = None if getattr(args, "until_stamina_empty", False) else getattr(args, "challenge_count", 1)
    multiplier = getattr(args, "reward_multiplier", "1")
    run_queue(sequence, templates, tasks, guards, args.hwnd, probe_background=args.command == "probe",
              commission_count=count, launch_path=getattr(args, "game_launcher", None),
              foreground_input=getattr(args, "foreground", True),
              reward_multiplier=None if multiplier == "auto" else int(multiplier),
              pet_level_limit=getattr(args, "pet_level_limit", DEFAULT_PET_LEVEL_LIMIT))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (KeyboardInterrupt, AutomationStopped):
        print("已停止。", file=sys.stderr)
        sys.exit(130)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"运行结束：{error}", file=sys.stderr)
        sys.exit(1)
