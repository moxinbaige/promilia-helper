from contextvars import ContextVar

import numpy as np

from engine import Case, Click, ClickMatch, Key, Pause, State, Task, Template
from routes_daily import close_commission, commission_departure, leave_commission_list
from routes_login import EXPLORATION_ANCHORS


def asset(name, rect, threshold=0.85, margin=14):
    return Template(f"assets/hub/{name}.png", rect, threshold, margin)


panel_close = asset("close", (1847, 20, 1890, 60), 0.83, 12)
TEMPLATES = {
    "hub_menu": asset("menu", (560, 965, 600, 1000), 0.86, (38, 28)),
    "hub_title": asset("title", (90, 27, 197, 57), 0.9),
    "hub_close": panel_close,
    "hub_close_hover": asset("close_hover", (1847, 20, 1890, 60), 0.84, 12),
    "hub_buildings_entry": asset("buildings_entry", (173, 737, 273, 765), 0.77, (20, 60)),
    "hub_buildings_title": asset("buildings_title", (90, 27, 197, 57), 0.9),
    "hub_buildings_claim": asset("buildings_claim", (53, 768, 146, 796), 0.84, (22, 35)),
    "hub_buildings_empty": asset("buildings_empty", (42, 820, 145, 918), 0.85, (22, 34)),
    "hub_buildings_back": asset("buildings_back", (1846, 19, 1892, 61), 0.85, 15),
    "hub_ranch_entry": asset("ranch_entry", (1620, 1003, 1714, 1028), 0.88, (20, 15)),
    "hub_ranch_title": asset("ranch_title", (98, 167, 161, 198), 0.88, (65, 142)),
    "hub_ranch_claim": asset("ranch_claim", (1350, 901, 1450, 926), 0.84, (25, 31)),
    "hub_ranch_empty": asset("ranch_empty", (1343, 958, 1439, 1025), 0.88, (24, 28)),
    "hub_ranch_close": panel_close,
    "hub_dining_entry": asset("dining_entry", (1370, 1003, 1460, 1028), 0.88, (20, 15)),
    "hub_dining_title": asset("dining_title", (79, 149, 198, 181), 0.89, (18, 25)),
    "hub_dining_meter": asset("dining_meter", (932, 217, 986, 259), 0.87, (15, 37)),
    "hub_dining_add": asset("dining_add", (1618, 970, 1663, 1001), 0.87, 17),
    "hub_dining_close": panel_close,
    "hub_reward": asset("reward", (901, 355, 1016, 385), 0.85, (15, 40)),
    "hub_reward_close": asset("reward_close", (1831, 269, 1881, 318), 0.86, (16, 43)),
    "hub_level": asset("level", (879, 366, 1044, 394), 0.87, (24, 37)),
    "hub_level_reward": asset("level_reward", (914, 546, 1008, 571), 0.85, (20, 33)),
}

reward = ("hub_reward", "hub_reward_close")
level = ("hub_level", "hub_level_reward")
dining_meter = ("hub_dining_title", "hub_dining_meter")
menu = ("comm_pause", "hub_menu")
open_hub = Case(menu, (ClickMatch("hub_menu"),), to="打开建筑管理")
open_menu = tuple(Case(anchors, (Key("esc"),), to="等待暂停菜单") for anchors in EXPLORATION_ANCHORS)
close_reward = (ClickMatch("hub_reward_close"), Pause(2.3))
close_level = (Click(1100, 844), Pause(1.0))


def close_panel(title, control, next_state, *anchors, absent=()):
    buttons = (control,) if control == "hub_buildings_back" else (control, "hub_close_hover")
    return tuple(
        Case((title, button, *anchors), (ClickMatch(button), Pause(0.9)), to=next_state,
             absent=("hub_reward", "hub_level", *absent))
        for button in buttons
    )


def collect(section, title, control, offset, leave, next_state):
    name = f"收取{section}"
    checked = f"核对{section}收获"
    retry = f"确认仍可收取{section}"
    retried = f"重试后核对{section}"
    confirmed_empty = f"复查{section}已空"
    after_reward = f"检查{section}升级提示"
    after_level = f"返回{section}"
    retry_reward = f"复查{section}收获弹窗"
    reward_retried = f"确认{section}收获弹窗已关闭"
    retry_level = f"复查{section}升级提示"
    level_retried = f"确认{section}升级提示已关闭"
    empty = control.replace("_claim", "_empty")
    ready = (title, control)
    action = (ClickMatch(control, *offset), Pause(1.5))
    overlays = (Case(reward, close_reward, to=after_reward), Case(level, close_level, to=after_level))
    back = close_panel(title, leave, next_state)
    after_reward_cases = (Case(level, close_level, to=after_level), *back,
                          Case(("hub_title",), to=next_state))
    after_level_cases = (Case(reward, close_reward, to=after_reward), *back,
                         Case(("hub_title",), to=next_state))
    still_empty = Case((title, empty), (Pause(2.2),), to=confirmed_empty, absent=(control,))
    accept_empty = close_panel(title, leave, next_state, empty, absent=(control,))
    return {
        name: State((still_empty, Case(ready, action, to=checked))),
        checked: State((
            *overlays, still_empty,
            Case(ready, (Pause(1.2),), to=retry),
        ), timeout=14),
        retry: State((*overlays, still_empty, Case(ready, action, to=retried))),
        retried: State((*overlays, still_empty)),
        confirmed_empty: State((*overlays, *accept_empty)),
        after_reward: State((*after_reward_cases, Case(reward, (Pause(0.7),), to=retry_reward))),
        retry_reward: State((*after_reward_cases, Case(reward, close_reward, to=reward_retried))),
        reward_retried: State(after_reward_cases),
        after_level: State((*after_level_cases, Case(level, (Pause(0.7),), to=retry_level))),
        retry_level: State((*after_level_cases, Case(level, close_level, to=level_retried))),
        level_retried: State(after_level_cases),
    }


def dining_task_checks():
    baseline = ContextVar("hub_dining_baseline", default=None)
    confirmed = ContextVar("hub_dining_confirmed", default=False)
    angles = np.deg2rad(np.arange(136, 397, 4))
    offset_x = np.round(np.outer(np.arange(47, 55), np.cos(angles))).astype(int)
    offset_y = np.round(np.outer(np.arange(47, 55), np.sin(angles))).astype(int)

    def arc_length(vision):
        x, y = vision.measure("hub_dining_meter").center
        blue, green, red = np.moveaxis(vision.frame[y + 4 + offset_y, x - 1 + offset_x], 2, 0)
        bright = (red > 200) & (green > 170) & (red.astype(int) - blue > 50)
        return int(np.any(bright, axis=0).sum())

    def remember(vision):
        baseline.set(arc_length(vision))
        confirmed.set(False)
        return True

    def grew(vision):
        before = baseline.get()
        result = before is not None and arc_length(vision) >= before + 3
        confirmed.set(result)
        return result

    return remember, grew, confirmed


remember_dining, dining_grew, dining_confirmed = dining_task_checks()
buildings_source = ("hub_title", "hub_buildings_entry")
buildings_open = Case(("hub_buildings_title", "hub_buildings_back"), to="收取建筑产出")
open_buildings = (ClickMatch("hub_buildings_entry"), Pause(1.2))
close_dining = close_panel("hub_dining_title", "hub_dining_close", "关闭家园中枢")
close_hub = close_panel("hub_title", "hub_close", "返回探索")
states = {
    **commission_departure((open_hub, *open_menu)),
    "检查家园中枢入口": State((
        open_hub,
        Case(("hub_title", "hub_buildings_entry"), to="打开建筑管理"),
        buildings_open,
        *close_panel("hub_ranch_title", "hub_ranch_close", "打开建筑管理"),
        *close_panel("hub_dining_title", "hub_dining_close", "打开建筑管理"),
        *leave_commission_list("核对已返回委托首页"),
        *close_commission("核对已关闭委托首页"),
        *open_menu,
    )),
    "等待探索或暂停菜单": State((open_hub, *open_menu)),
    "等待暂停菜单": State((open_hub,)),
    "打开建筑管理": State((
        buildings_open,
        Case(buildings_source, open_buildings, to="确认建筑管理已打开"),
    )),
    "确认建筑管理已打开": State((
        buildings_open,
        Case(buildings_source, (Pause(0.7),), to="复查建筑入口"),
    )),
    "复查建筑入口": State((buildings_open, Case(buildings_source, open_buildings, to="等待建筑管理"))),
    "等待建筑管理": State((buildings_open,)),
    "打开奇波牧场": State((
        Case(level, close_level, to="返回建筑产出"), Case(reward, close_reward, to="检查建筑产出升级提示"),
        Case(("hub_title", "hub_ranch_entry"), (ClickMatch("hub_ranch_entry", dy=-45),), to="收取牧场产出"),
    )),
    "打开奇波餐桌": State((
        Case(level, close_level, to="返回牧场产出"), Case(reward, close_reward, to="检查牧场产出升级提示"),
        Case(("hub_title", "hub_dining_entry"), (ClickMatch("hub_dining_entry", dy=-45),), to="一键添加餐桌食物"),
    )),
    "一键添加餐桌食物": State((
        Case((*dining_meter, "hub_dining_add"), (ClickMatch("hub_dining_add", dx=-7, dy=-12), Pause(2.0)),
             to="核对餐桌一键添加", predicate=remember_dining),
    )),
    "核对餐桌一键添加": State((
        Case(dining_meter, to="已确认餐桌饱腹值增加", predicate=dining_grew),
        Case(dining_meter, to="餐桌未确认饱腹值增加"),
    )),
    "已确认餐桌饱腹值增加": State(close_dining),
    "餐桌未确认饱腹值增加": State(close_dining),
    "关闭家园中枢": State(close_hub),
    "返回探索": State((
        Case(menu, (Key("esc"),), to="确认已返回探索"),
        *(Case(anchors, to="确认已返回探索") for anchors in EXPLORATION_ANCHORS),
    )),
    "确认已返回探索": State(tuple(
        Case(anchors, result="完成：已处理建筑、牧场和奇波餐桌，并返回探索界面",
             predicate=lambda _view: dining_confirmed.get())
        for anchors in EXPLORATION_ANCHORS
    ) + tuple(
        Case(anchors, result="部分完成：已检查建筑和牧场并返回探索，未确认餐桌饱腹值增加")
        for anchors in EXPLORATION_ANCHORS
    )),
    **collect("建筑产出", "hub_buildings_title", "hub_buildings_claim", (0, 91), "hub_buildings_back", "打开奇波牧场"),
    **collect("牧场产出", "hub_ranch_title", "hub_ranch_claim", (-9, 75), "hub_ranch_close", "打开奇波餐桌"),
}

TASKS = (
    Task("home-hub", "家园中枢（建筑、牧场、奇波餐桌）", "检查家园中枢入口", states, timeout=150,
         hint="从探索界面的 Esc 菜单打开家园中枢，收取建筑和牧场产出，为奇波餐桌一键添加食物。"),
)
