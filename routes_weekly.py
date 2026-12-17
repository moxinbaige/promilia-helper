"""Weekly echo commissions with live allowance and single-claim settlement."""

from dataclasses import replace
import re
import unicodedata

import cv2
import numpy as np

from commission_board import ASSEMBLY_BOARD, REGIONAL_BOARD, card_case
from commission_catalog import read_line, recognize, text_regions
from engine import Case, Click, ClickMatch, ClickResolved, Key, Pause, State, Task, Template
from routes_1126 import (
    CHEST_RESULT, COMMISSION_LIST_BACK, RESULT_PAGE, exploration_cases,
    native_battle_states, read_stamina, result_exit_states,
)
from routes_login import EXPLORATION_ANCHORS


def asset(name, rect, threshold=.86, margin=12):
    return Template(f"assets/weekly/{name}.png", rect, threshold, margin)


TEMPLATES = {
    "weekly_title": asset("title", (90, 26, 196, 58), .85),
    "weekly_list_allowance": asset("list_allowance", (1384, 28, 1518, 53), .81, (24, 8)),
    "weekly_list_denominator": asset("list_denominator", (1535, 30, 1557, 53), .81, (28, 5)),
    "weekly_list_cost": asset("list_cost", (1523, 610, 1564, 632), .87, 7),
    "weekly_solo": asset("solo", (1700, 855, 1788, 885), .81, 10),
    "weekly_card_darkflame": asset("card_darkflame", (194, 986, 260, 1008), .86, (590, 12)),
    "weekly_card_dualwing": asset("card_dualwing", (496, 986, 583, 1008), .83, (54, 12)),
    "weekly_card_disaster": asset("card_disaster", (825, 984, 882, 1007), .83, (54, 12)),
    "weekly_selected_darkflame": asset("selected_darkflame", (1547, 272, 1677, 314), .86),
    "weekly_rank_rail": asset("rank_rail", (1822, 369, 1858, 411), .86, 7),
    "weekly_team_darkflame": asset("team_darkflame", (266, 240, 398, 285), .85),
    "weekly_chest_allowance": asset("chest_allowance", (1452, 37, 1585, 65), .86),
    "weekly_chest_denominator": asset("chest_denominator", (1604, 39, 1626, 63), .84, 5),
    "weekly_chest_cost": asset("chest_cost", (948, 407, 1007, 436), .90, 7),
}
RANK_X = (1453, 1520, 1586, 1653, 1719, 1786)
for rank, x in enumerate(RANK_X, 1):
    TEMPLATES[f"weekly_rank_active_{rank}"] = asset("rank_ring", (x - 23, 372, x - 13, 407), .87, 4)
    if rank > 1:
        TEMPLATES[f"weekly_rank_locked_{rank}"] = asset("rank_locked", (x - 8, 376, x + 10, 402), .88, 4)

WEEKLY_LIST = ("weekly_title", "weekly_list_allowance")
WEEKLY_CHEST = ("comm_chest", "weekly_chest_allowance")
WEEKLY_UNIT_COST = 40
WEEKLY_EXHAUSTED = "周本次数不足：本周剩余次数为 0/3"
WEEKLY_NO_STAMINA = "体力不足：往厄残影单次结算需要 40 点原初之流"
WEEKLY_UNKNOWN_RESOURCES = "周本无法继续：未能确认本周剩余次数、原初之流或结算消耗"
WEEKLY_NO_AUTO = "周本无法继续：所选关卡没有已三星通关的难度，游戏内自动战斗尚未解锁"
WEEKLY_OPTIONS = (
    ("weekly_darkflame", "暗焰兽"),
    ("weekly_dualwing", "双翼之舞"),
    ("weekly_disaster", "灾陨者"),
)
WEEKLY_IDS = frozenset(key for key, _ in WEEKLY_OPTIONS)
WEEKLY_CARD_CONTROLS = {
    "暗焰兽": "weekly_card_darkflame",
    "双翼之舞": "weekly_card_dualwing",
    "灾陨者": "weekly_card_disaster",
}


def weekly_remaining(vision, chest=False):
    label = "weekly_chest_allowance" if chest else "weekly_list_allowance"
    denominator = "weekly_chest_denominator" if chest else "weekly_list_denominator"
    if not vision.matches_all((label, denominator)):
        return None
    x, y = vision.measure(denominator).center
    if not chest:
        label_x, _ = vision.measure(label).center
        if not 86 <= x - label_x <= 107:
            return None
        # With the /3 glyph independently matched, OCR may read the slash as 1.
        for rect in ((x - 26, y - 16, x + 13, y + 13), (x - 29, y - 12, x + 17, y + 12)):
            if (count := allowance_count(read_line(vision, rect))) is not None:
                return count
        return None

    rect = (x - 30, y - 13, x + 14, y + 10)
    x1, y1, x2, y2 = rect
    area = vision.frame[y1:y2, x1:x2]
    width = round(area.shape[1] * 32 / area.shape[0])
    area = cv2.resize(area, (width, 32), interpolation=cv2.INTER_LINEAR)
    padding = (104 - width) // 2
    area = cv2.copyMakeBorder(area, 0, 0, padding, 104 - width - padding, cv2.BORDER_REPLICATE)
    return allowance_count(recognize(area, 32))


def allowance_count(text):
    text = unicodedata.normalize("NFKC", text).replace(" ", "").lstrip(":")
    match = re.fullmatch(r"([0-3])[/1]3", text)
    return int(match[1]) if match else None


def selected_weekly(vision, title):
    if title == "暗焰兽" and vision.has("weekly_selected_darkflame"):
        return True
    half_width = len(title) * 17 + 22
    return read_line(vision, (1614 - half_width, 270, 1614 + half_width, 316)) == title


def prepared_weekly(vision, title):
    if title == "暗焰兽" and vision.has("weekly_team_darkflame"):
        return True
    return any(name == title for name, _ in text_regions(vision, (251, 234, 570, 300)))


def weekly_card(vision, title):
    control = WEEKLY_CARD_CONTROLS[title]
    if vision.has(control):
        x, y = vision.measure(control).center
        return x, y - 40
    found = [rect for name, rect in text_regions(vision, (66, 971, 1030, 1015)) if name == title]
    if len(found) != 1:
        return None
    left, top, right, bottom = found[0]
    return (left + right) // 2, (top + bottom) // 2 - 40


def weekly_three_stars(vision):
    # The three objective stars are gold in cleared difficulties and gray before clearance.
    x = 1420
    for y in (456, 497, 538):
        hsv = cv2.cvtColor(vision.frame[y - 10:y + 11, x - 10:x + 11], cv2.COLOR_BGR2HSV)
        hue, saturation, value = cv2.split(hsv)
        if np.count_nonzero((hue >= 13) & (hue <= 43) & (saturation >= 100) & (value >= 145)) < 36:
            return False
    return True


def weekly_stamina(vision, chest=False):
    suffix = "comm_chest_stamina_suffix" if chest else "comm_stamina_suffix"
    if not vision.has(suffix):
        return None
    stamina = read_stamina(vision, suffix)
    if chest or stamina is not None:
        return stamina
    # The weekly list's narrow bar can be washed out by the area above and below it.
    x, y = vision.measure(suffix).center
    text = unicodedata.normalize("NFKC", read_line(vision, (x - 79, y - 10, x + 25, y + 10))).replace(" ", "")
    amount = re.fullmatch(r"(\d{1,3})/300", text)
    return int(amount[1]) if amount else None


def eligible(vision, chest=False):
    remaining = weekly_remaining(vision, chest)
    stamina = weekly_stamina(vision, chest)
    return remaining is not None and remaining > 0 and stamina is not None and stamina >= WEEKLY_UNIT_COST


def insufficient(vision, chest=False):
    stamina = weekly_stamina(vision, chest)
    return stamina is not None and stamina < WEEKLY_UNIT_COST


def weekly_exits(anchor, result, prefix=""):
    states = result_exit_states(anchor, result, prefix)
    for name, state in states.items():
        alternate = tuple(replace(case, when=tuple(
            item if item != "comm_list" else "weekly_title" for item in case.when
        ) + ("weekly_list_allowance",)) for case in state.cases if "comm_list" in case.when)
        if alternate:
            states[name] = replace(state, cases=state.cases + alternate)
    return states


def weekly_combat_states():
    states = native_battle_states()
    for name, state in states.items():
        cases = tuple(replace(case, result=case.result.replace("未完成：", "周本无法继续：", 1))
                      if case.result and case.result.startswith("未完成：") else case for case in state.cases)
        states[name] = replace(state, cases=cases)
    return states


def weekly_task(task_id, title):
    def selected(vision):
        return selected_weekly(vision, title)

    def card(vision):
        return weekly_card(vision, title)

    def retry_card(vision):
        point = card(vision)
        return (point[0], point[1] - 20) if point is not None else None

    def verified(vision):
        return selected(vision) and weekly_three_stars(vision) and eligible(vision)

    allowance = WEEKLY_LIST + ("weekly_list_denominator",)
    list_resources = allowance + ("weekly_list_cost", "comm_stamina_suffix")
    chest_resources = WEEKLY_CHEST + ("weekly_chest_denominator", "weekly_chest_cost", "comm_chest_stamina_suffix")
    blocked = (
        ("没有次数 · ", WEEKLY_EXHAUSTED),
        ("缺少体力 · ", WEEKLY_NO_STAMINA),
        ("资源未识别 · ", WEEKLY_UNKNOWN_RESOURCES),
        ("没有三星 · ", WEEKLY_NO_AUTO),
        ("关卡不可用 · ", f"周本无法继续：当前往厄残影列表没有找到「{title}」"),
        ("此前周本 · ", "周本无法继续：已返回探索，请重新开始本次周本"),
    )
    quota = Case(allowance, to="没有次数 · 离开委托页", predicate=lambda v: weekly_remaining(v) == 0)
    low_stamina = Case(list_resources, to="缺少体力 · 离开委托页", predicate=insufficient)
    ready = (quota, low_stamina,
             Case(list_resources, to="选择周本关卡", predicate=eligible))
    current_catalog = Case(WEEKLY_LIST, (Pause(.85),), to="读取周本资源")
    select_weekly = card_case(REGIONAL_BOARD, "往厄残影", "确认周本已打开", (0, -50))
    switch_to_regional = (ClickMatch("comm_region_tab"), Pause(1.2))
    open_catalog = (
        current_catalog,
        select_weekly,
        Case(ASSEMBLY_BOARD, switch_to_regional, to="确认地区委托"),
        *(Case(("comm_list", button), (ClickMatch(button), Pause(1.2)), to="找到往厄残影")
          for button in COMMISSION_LIST_BACK),
    )
    pause = Case(("comm_pause",), (ClickMatch("comm_pause"), Pause(1.0)), to="等待委托首页")
    previous_result = Case(RESULT_PAGE, to="此前周本 · 结算画面稳定后返回")
    choose = (
        quota, low_stamina,
        Case(list_resources + ("weekly_rank_rail",), to="查看周本难度6", predicate=selected),
    )
    claim = (
        Case(WEEKLY_CHEST, result=WEEKLY_EXHAUSTED, predicate=lambda v: weekly_remaining(v, chest=True) == 0),
        Case(chest_resources, result=WEEKLY_NO_STAMINA, predicate=lambda v: insufficient(v, chest=True)),
        *(Case(chest_resources + (button,), (ClickMatch(button),), to="等候周本结算",
               absent=("comm_multiplier_1", "comm_multiplier_2", "comm_multiplier_3", "comm_multiplier_open"),
               predicate=lambda v: eligible(v, chest=True))
          for button in ("comm_claim", "comm_claim_hover")),
    )
    states = {
        **weekly_combat_states(),
        **weekly_exits(CHEST_RESULT, "完成：往厄残影已结算，已返回大世界"),
        **{name: value for prefix, result in blocked for name, value in
           weekly_exits(RESULT_PAGE, result, prefix).items()},
        "进入往厄残影": State(open_catalog + (
            Case(("daily_selected", "daily_weekly"), (Key("esc"), Pause(1.0)), to="等待退出日常活跃"),
            previous_result,
            Case(WEEKLY_CHEST, result="周本无法继续：已有往厄残影宝箱待结算，请先处理当前宝箱",
                 predicate=lambda v: weekly_remaining(v, chest=True) != 0),
            Case(WEEKLY_CHEST, result=WEEKLY_EXHAUSTED, predicate=lambda v: weekly_remaining(v, chest=True) == 0),
            Case(("comm_chest",), result="周本无法继续：已有委托宝箱待结算，请先处理当前宝箱"),
            Case(("comm_instance", "comm_arena_goal"), result="周本无法继续：请先完成当前挑战"),
            *(Case(("comm_team_header", button), (ClickMatch(button), Pause(1.2)), to="找到往厄残影")
              for button in COMMISSION_LIST_BACK),
            pause,
            *exploration_cases((Key("esc"), Pause(1.3)), to="周本Esc菜单"),
        ), timeout=15),
        "等待退出日常活跃": State(open_catalog + (pause,) +
            exploration_cases((Key("esc"), Pause(1.3)), to="周本Esc菜单"), timeout=15),
        "周本Esc菜单": State(open_catalog + (pause,) + tuple(
            Case(anchors + ("comm_world_esc",), (ClickMatch("comm_world_esc", modifiers=("alt",)),),
                 to="确认周本Esc菜单") for anchors in EXPLORATION_ANCHORS
        ), timeout=16),
        "确认周本Esc菜单": State(open_catalog + (pause,), timeout=16),
        "等待委托首页": State(open_catalog + (
            Case(("comm_pause",), (ClickMatch("comm_pause", dy=-7), Pause(1.2)), to="找到往厄残影"),
        ), timeout=15),
        "找到往厄残影": State(open_catalog, timeout=20),
        "确认地区委托": State((current_catalog, select_weekly,
            Case(ASSEMBLY_BOARD, switch_to_regional, to="等待地区委托"),
        ), timeout=18),
        "等待地区委托": State((current_catalog, select_weekly), timeout=18),
        "确认周本已打开": State((current_catalog,
            card_case(REGIONAL_BOARD, "往厄残影", "核对周本页面", (0, -106)),
        ), timeout=18),
        "核对周本页面": State((current_catalog,), timeout=18),
        "读取周本资源": State(ready + (
            Case(WEEKLY_LIST, (Pause(1.2),), to="复查周本资源"),
        ), timeout=15),
        "复查周本资源": State(ready + (
            Case(WEEKLY_LIST, to="资源未识别 · 离开委托页"),
        ), timeout=15),
        "选择周本关卡": State(choose + (
            Case(list_resources, (ClickResolved(card), Pause(1.0)), to="确认已选周本关卡",
                 predicate=lambda v: card(v) is not None),
            Case(list_resources, (Pause(1.25),), to="复查周本关卡"),
        ), timeout=15),
        "复查周本关卡": State(choose + (
            Case(list_resources, (ClickResolved(card), Pause(1.0)), to="确认已选周本关卡",
                 predicate=lambda v: card(v) is not None),
            Case(list_resources, to="关卡不可用 · 离开委托页"),
        ), timeout=15),
        "确认已选周本关卡": State(choose + (
            Case(list_resources, (ClickResolved(retry_card), Pause(1.0)), to="核对已选周本关卡",
                 predicate=lambda v: card(v) is not None),
        ), timeout=15),
        "核对已选周本关卡": State(choose, timeout=15),
        "确认周本小队": State(tuple(Case(("comm_team_header", button), (ClickMatch(button),), to="进入场地",
            predicate=lambda v: prepared_weekly(v, title)) for button in ("comm_begin", "comm_begin_dim")), timeout=20),
        "宝箱倍率": State(claim + (Case(WEEKLY_CHEST, (Pause(1.2),), to="复查周本宝箱"),), timeout=18),
        "复查周本宝箱": State(claim + (Case(WEEKLY_CHEST, result=WEEKLY_UNKNOWN_RESOURCES),), timeout=18),
        "等候周本结算": State((Case(CHEST_RESULT, to="结算画面稳定后返回"),), timeout=40),
    }
    for rank, x in enumerate(RANK_X, 1):
        stage = f"查看周本难度{rank}"
        verify = f"核对周本难度{rank}"
        retry = f"复查周本难度{rank}"
        next_rank = f"查看周本难度{rank - 1}" if rank > 1 else "没有三星 · 离开委托页"
        rail = WEEKLY_LIST + ("weekly_rank_rail",)
        active = rail + (f"weekly_rank_active_{rank}",)
        locked = ((Case(rail + (f"weekly_rank_locked_{rank}",), to=next_rank, predicate=selected),)
                  if rank > 1 else ())
        states[stage] = State(locked + (
            Case(active, (Pause(.55),), to=verify, predicate=selected),
            Case(rail, (Click(x, 390), Pause(.8)), to=verify, predicate=selected),
        ), timeout=15)
        checked = (quota, low_stamina) + locked + (
            Case(active + list_resources[2:] + ("weekly_solo",), (ClickMatch("weekly_solo"),),
                 to="确认周本小队", predicate=verified),
            Case(active + ("weekly_solo",), to=next_rank,
                 predicate=lambda v: selected(v) and not weekly_three_stars(v)),
        )
        states[verify] = State(checked + (
            Case(rail, (Click(x, 386), Pause(.8)), to=retry,
                 absent=(f"weekly_rank_active_{rank}",), predicate=selected),
        ), timeout=15)
        states[retry] = State(checked, timeout=15)
    return Task(task_id, f"往厄残影 · {title}", "进入往厄残影", states, timeout=570,
                hint="读取剩余次数和体力，选择最高已三星通关的难度，使用游戏内自动战斗并按单次 40 体力结算。")


TASKS = tuple(weekly_task(task_id, title) for task_id, title in WEEKLY_OPTIONS)
