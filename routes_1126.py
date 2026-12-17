"""日常委托、游戏内自动战斗和宝箱结算。"""

from dataclasses import replace
from functools import lru_cache
import re
import unicodedata

import cv2
import numpy as np

from commission_board import ASSEMBLY_BOARD, REGIONAL_BOARD, card_case, close_board_cases
from commission_catalog import (
    STAGES, find_card, read_line, selected_stage as read_selected, team_stage, weapon_catalog_direction,
)
from engine import Case, Click, ClickMatch, ClickResolved, Drag, Guard, Key, Pause, ROOT, StaminaDepleted, State, Task, Template
from routes_login import EXPLORATION_ANCHORS


def template(name, rect, threshold=0.84, margin=14):
    return Template(f"assets/1126/{name}.png", rect, threshold, margin)


TEMPLATES = {
    "comm_world_esc": template("world_esc", (32, 26, 68, 60), 0.80, (12, 10)),
    "comm_pause": template("pause", (1668, 868, 1721, 895), 0.82, (25, 60)),
    "comm_list": template("list", (46, 23, 201, 61), 0.82),
    "comm_boss_tab": template("boss_tab", (916, 1015, 1021, 1045), 0.81),
    "comm_boss_active": template("boss_active", (949, 948, 987, 996), 0.80, (9, 8)),
    "comm_material_tab": template("material_tab", (545, 1015, 652, 1045), 0.81),
    "comm_material_active": template("boss_active", (579, 948, 617, 996), 0.80, (9, 8)),
    "comm_weapon_tab": template("weapon_tab", (1288, 1015, 1396, 1045), 0.83, (12, 10)),
    "comm_weapon_active": template("boss_active", (1323, 948, 1361, 996), 0.80, (9, 8)),
    "comm_silver_card": template("silver_card", (289, 624, 374, 647), 0.85, (30, 45)),
    "comm_crystal_card": template("crystal_card", (569, 681, 655, 704), 0.85, (30, 45)),
    "comm_refinement_card": template("refinement_card", (850, 592, 936, 615), 0.85, (30, 45)),
    "comm_stone_card": template("stone_card", (204, 639, 310, 665), 0.85, (780, 115)),
    "comm_thunder_card": template("thunder_card", (438, 696, 542, 719), 0.85, (370, 107)),
    "comm_forest_card": template("forest_card", (677, 605, 763, 630), 0.85, (510, 110)),
    "comm_elegy_card": template("elegy_card", (899, 675, 1008, 699), 0.85, (730, 115)),
    "comm_nightmare_card": template("nightmare_card", (573, 640, 662, 664), 0.85, (475, 115)),
    "comm_silver_selected": template("silver_selected", (1537, 322, 1693, 360), 0.85),
    "comm_crystal_selected": template("crystal_selected", (1537, 322, 1693, 360), 0.85),
    "comm_refinement_selected": template("refinement_selected", (1537, 322, 1693, 360), 0.85),
    "comm_stone_selected": template("stone_selected", (1516, 322, 1710, 360), 0.85),
    "comm_thunder_selected": template("thunder_selected", (1516, 322, 1710, 360), 0.87),
    "comm_forest_selected": template("forest_selected", (1537, 322, 1693, 360), 0.87),
    "comm_elegy_selected": template("elegy_selected", (1516, 322, 1710, 360), 0.85),
    "comm_nightmare_selected": template("nightmare_selected", (1537, 322, 1693, 360), 0.85),
    "comm_rank_rail": template("rank_rail", (1818, 382, 1857, 427), 0.80, 6),
    "comm_rank_locked_notice": template("rank_locked_notice", (872, 166, 991, 187), 0.80, 12),
    "comm_stage_locked": template("stage_locked", (1025, 538, 1053, 574), 0.83),
    "comm_reward_cost_30": template("reward_cost_30", (1555, 597, 1583, 615), 0.92, 4),
    "comm_reward_cost_40": template("reward_cost_40", (1555, 597, 1583, 615), 0.92, 4),
    "comm_stamina_suffix": template("stamina_suffix", (1710, 29, 1759, 51), 0.88, 7),
    "comm_stamina_tens_1": template("stamina_tens_1", (1689, 31, 1698, 50), 0.87, (6, 5)),
    "comm_stamina_tens_2": template("stamina_tens_2", (1684, 31, 1698, 50), 0.87, (6, 5)),
    "comm_solo": template("solo", (1700, 750, 1791, 782), 0.76),
    "comm_solo_hover": template("solo_hover", (1700, 750, 1791, 782), 0.80),
    "comm_team_header": template("team_header", (46, 23, 201, 61), 0.83),
    "comm_team_silver": template("team_silver", (277, 240, 447, 282), 0.84),
    "comm_team_crystal": template("team_crystal", (277, 240, 447, 282), 0.84),
    "comm_team_refinement": template("team_refinement", (277, 240, 447, 282), 0.84),
    "comm_team_stone": template("team_stone", (277, 240, 483, 282), 0.84),
    "comm_team_thunder": template("team_thunder", (273, 243, 486, 282), 0.84),
    "comm_team_forest": template("team_forest", (277, 240, 447, 282), 0.84),
    "comm_team_elegy": template("team_elegy", (277, 240, 483, 282), 0.84),
    "comm_team_nightmare": template("team_nightmare", (277, 240, 447, 282), 0.84),
    "comm_begin": template("begin", (1525, 886, 1630, 919), 0.79),
    "comm_begin_dim": template("begin_dim", (1525, 886, 1630, 919), 0.84),
    "comm_instance": template("instance", (40, 31, 77, 63), 0.78),
    "comm_timer": template("timer", (900, 154, 945, 177), 0.71, (6, 9)),
    "comm_auto_toggle": template("auto_toggle", (1841, 29, 1889, 65), 0.83, 13),
    "comm_auto_f1": Template("assets/1126/auto_f1.png", (1847, 89, 1879, 111), 0.83, 10, shape_only=True),
    "comm_auto_gear": template("auto_gear", (1784, 34, 1817, 66), 0.81, 15),
    "comm_auto_active": template("auto_active", (919, 895, 1025, 921), 0.78, 22),
    "comm_arena_goal": template("arena_goal", (28, 110, 115, 135), 0.75, 14),
    "comm_chest_prompt": template("chest_prompt", (1155, 552, 1287, 579), 0.83, (20, 44)),
    "comm_chest": template("chest", (404, 311, 506, 347), 0.88, 22),
    "comm_chest_stamina_suffix": template("chest_stamina_suffix", (1799, 38, 1845, 62), 0.87, 7),
    "comm_chest_cost_30": template("chest_cost_30", (947, 410, 1005, 435), 0.92, 7),
    "comm_chest_cost_60": template("chest_cost_60", (947, 410, 1005, 435), 0.92, 7),
    "comm_chest_cost_90": template("chest_cost_90", (947, 410, 1005, 435), 0.92, 7),
    "comm_multiplier_1": template("multiplier_1", (1208, 409, 1225, 437), 0.92, (2, 5)),
    "comm_multiplier_2": template("multiplier_2", (1208, 409, 1225, 437), 0.92, (2, 5)),
    "comm_multiplier_3": template("multiplier_3", (1208, 409, 1225, 437), 0.92, (2, 5)),
    "comm_multiplier_open": template("multiplier_open", (1318, 413, 1336, 429), 0.84, (4, 7)),
    "comm_multiplier_one_option": template("multiplier_one_option", (1190, 455, 1313, 478), 0.83, (6, 8)),
    "comm_multiplier_two_option": template("multiplier_two_option", (1190, 495, 1313, 518), 0.82, (6, 8)),
    "comm_multiplier_three_option": template("multiplier_three_option", (1190, 535, 1313, 558), 0.82, (6, 8)),
    "comm_claim": template("claim", (1347, 715, 1448, 741), 0.79),
    "comm_claim_hover": template("claim_hover", (1347, 715, 1448, 741), 0.82),
    "comm_result": template("result", (1125, 178, 1520, 222), 0.76, (35, 18)),
    "comm_result_chest": template("result_chest", (1149, 594, 1219, 616), 0.72, (10, 165)),
    "comm_return": template("return", (1254, 888, 1310, 915), 0.80, (16, 10)),
    "comm_back": template("back", (1846, 19, 1892, 59), 0.76),
    "comm_back_hover": template("back_hover", (1846, 19, 1892, 59), 0.83, 10),
    "comm_menu_close": template("menu_close", (1845, 17, 1894, 64), 0.75),
    "comm_menu_close_hover": template("menu_close_hover", (1845, 17, 1894, 64), 0.82, 10),
    "comm_refill_title": template("refill_title", (406, 313, 550, 339), 0.85, 25),
    "comm_refill_cancel": template("refill_cancel", (1072, 716, 1128, 739), 0.84, 22),
}

RANKS = (1444, 1511, 1577, 1644, 1710, 1777)
# Weapon ranks are centered as a group. Missing early ranks shift the remaining nodes.
WEAPON_RANK_LAYOUTS = {
    1: ("comm_weapon_five_rank", (1472, 1538, 1605, 1672, 1738)),
    2: ("comm_weapon_rank", (1505, 1572, 1638, 1705)),
    4: ("comm_weapon_two_rank", (1572, 1638)),
}
for rank, x in enumerate(RANKS, start=1):
    TEMPLATES[f"comm_rank_selected_{rank}"] = template("rank_selected", (x - 18, 381, x + 18, 394), 0.82, 5)
    if rank > 1:
        TEMPLATES[f"comm_rank_locked_{rank}"] = template("rank_locked", (x - 11, 392, x + 11, 418), 0.86, 4)
for first, (prefix, ranks) in WEAPON_RANK_LAYOUTS.items():
    for rank, x in enumerate(ranks, start=first):
        TEMPLATES[f"{prefix}_selected_{rank}"] = template("rank_selected", (x - 18, 381, x + 18, 394), 0.82, 5)
        TEMPLATES[f"{prefix}_locked_{rank}"] = template("rank_locked", (x - 11, 392, x + 11, 418), 0.86, 4)

RESULT_PAGE = ("comm_result", "comm_return")
CHEST_RESULT = RESULT_PAGE + ("comm_result_chest",)
PRIOR_RESULT_EXIT = "此前委托 · 结算画面稳定后返回"
COMMISSION_LIST_BACK = ("comm_back", "comm_back_hover")
STAMINA_RESULT = "体力不足：原初之流少于单倍结算所需的 30 点"
MULTIPLIER_OPTIONS = ("comm_multiplier_one_option", "comm_multiplier_two_option", "comm_multiplier_three_option")
STAMINA_BAND = (0, 0, 0, 1, 1, 1, 2, 2, 2, 3)


def exploration_cases(*args, **kwargs):
    return tuple(Case(anchors, *args, **kwargs) for anchors in EXPLORATION_ANCHORS)


GUARDS = (
    Guard(("comm_refill_title", "comm_refill_cancel"), ClickMatch("comm_refill_cancel"),
          "检测到恢复原初之流界面", stop_type=StaminaDepleted),
    Guard(("comm_refill_title",), Click(1099, 729), "检测到恢复原初之流界面", stop_type=StaminaDepleted),
)


def stamina_below_thirty(vision):
    x, y = vision.measure("comm_stamina_suffix").center
    slash = x - 24
    pixels = vision.frame[y - 8:y + 9, slash - 46:slash]
    white = (pixels.min(axis=2) > 180) & (np.ptp(pixels, axis=2) < 40)
    columns = np.flatnonzero(white.any(axis=0))
    if not columns.size:
        return False
    glyphs = np.split(columns, np.flatnonzero(np.diff(columns) > 1) + 1)
    if not all(3 <= len(glyph) <= 13 and white[:, glyph].any(axis=1).sum() >= 12 for glyph in glyphs):
        return False
    if len(glyphs) == 1:
        return True
    return len(glyphs) == 2 and (vision.has("comm_stamina_tens_1") or vision.has("comm_stamina_tens_2"))


@lru_cache(maxsize=1)
def stamina_digits():
    path = ROOT / "assets" / "1126" / "stamina_digits.png"
    pixels = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE)
    return np.split(pixels, 9, axis=1)


def stamina_multiplier(vision):
    """Read the affordable band from the amount immediately before /300."""
    x, y = vision.measure("comm_chest_stamina_suffix").center
    slash = x - 23
    roi = vision.frame[y - 9:y + 10, slash - 40:slash]
    mask = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY) > 127
    columns = np.flatnonzero(mask.sum(axis=0) >= 2)
    groups = np.split(columns, np.flatnonzero(np.diff(columns) > 1) + 1)
    glyphs = []
    for group in groups:
        if not group.size:
            continue
        rows = np.flatnonzero(mask[:, group].any(axis=1))
        if len(rows) >= 9 and 2 <= len(group) <= 13:
            glyphs.append(mask[rows[0]:rows[-1] + 1, group[0]:group[-1] + 1])
    if len(glyphs) == 1:
        return 0
    if len(glyphs) == 3:
        return 3
    if len(glyphs) != 2:
        return None
    tens = cv2.resize(glyphs[0].astype(np.uint8) * 255, (15, 21), interpolation=cv2.INTER_LINEAR)
    scores = [float(cv2.matchTemplate(tens, glyph, cv2.TM_CCOEFF_NORMED)[0, 0]) for glyph in stamina_digits()]
    most_likely = max(range(len(scores)), key=scores.__getitem__)
    band = STAMINA_BAND[most_likely + 1]
    conflicting = max(score for digit, score in enumerate(scores, 1) if STAMINA_BAND[digit] != band)
    if scores[most_likely] >= 0.68 and scores[most_likely] - conflicting >= 0.10:
        return band
    return None


def read_stamina(vision, suffix, *, half_height=16):
    x, y = vision.measure(suffix).center
    number_line = (x - 79, y - half_height, x + 25, y + half_height)
    text = unicodedata.normalize("NFKC", read_line(vision, number_line)).replace(" ", "")
    amount = re.fullmatch(r"(\d{1,3})/300", text)
    return int(amount[1]) if amount else None


def read_commission_stamina(vision):
    suffix = "comm_stamina_suffix"
    stock = read_stamina(vision, suffix)
    # The stage artwork is visible around the bar. Keep the digits inside it in the retry.
    return stock if stock is not None else read_stamina(vision, suffix, half_height=10)


def read_chest_stamina(vision):
    suffix = "comm_chest_stamina_suffix"
    if not vision.has(suffix):
        return None
    # The dark chest overlay can wash out the wider OCR crop around the stamina count.
    stock = read_stamina(vision, suffix, half_height=10)
    return stock if stock is not None else read_stamina(vision, suffix)


def chest_total_cost(vision):
    for cost in (30, 60, 90):
        if vision.has(f"comm_chest_cost_{cost}"):
            return cost
    for number_line in ((965, 412, 1014, 432), (967, 407, 1018, 435)):
        text = unicodedata.normalize("NFKC", read_line(vision, number_line)).replace(" ", "")
        amount = re.fullmatch(r"(40|80|120)\)?", text)
        if amount:
            return int(amount[1])
    return None


def chest_unit_cost(vision):
    multiplier = next((n for n in (1, 2, 3) if vision.has(f"comm_multiplier_{n}")), None)
    if multiplier is None:
        return None
    cost = chest_total_cost(vision)
    if cost is not None and cost in (30 * multiplier, 40 * multiplier):
        return cost // multiplier
    return None


def rank_states(selected, check_selected=None, category="material", min_rank=1, max_rank=6):
    states = {}
    rail = selected + ("comm_rank_rail",)
    first_rank, ranks, prefix = 1, RANKS, "comm_rank"
    if category == "weapon":
        first_rank = min_rank
        prefix, ranks = WEAPON_RANK_LAYOUTS[first_rank]
    rail_control = TEMPLATES["comm_rank_rail"]
    rail_center_x = (rail_control.rect[0] + rail_control.rect[2]) // 2
    for rank in range(min_rank, max_rank + 1):
        x = ranks[rank - first_rank]
        click = ClickMatch("comm_rank_rail", dx=x - rail_center_x) if category == "weapon" else Click(x, 404)
        choose = f"检查难度{rank}"
        confirm = f"确认难度{rank}"
        activated = Case(rail + (f"{prefix}_selected_{rank}",), to="检查单次体力", predicate=check_selected)
        locked = ()
        unavailable = ()
        if rank > min_rank:
            unlocked_rank = f"检查难度{rank - 1}"
            locked = (Case(rail + (f"{prefix}_locked_{rank}",), to=unlocked_rank, predicate=check_selected),)
            unavailable = (Case(rail + ("comm_rank_locked_notice",), to=unlocked_rank, predicate=check_selected),)
        states[choose] = State(locked + (activated, Case(rail, (click,), to=confirm,
                                                        predicate=check_selected)), timeout=12)
        states[confirm] = State((activated,) + locked + unavailable, timeout=10)
    return states


def result_exit_states(anchor, result, prefix=""):
    def step(name):
        return f"{prefix}{name}"

    close_menu = close_board_cases(step("确认返回大世界"), dx=-7)
    return_world = exploration_cases(result=result)
    close_pause = Case(("comm_pause",), (Key("esc"),), to=step("等待返回大世界"))
    back_from_list = tuple(
        Case(("comm_list", button), (ClickMatch(button, dy=-7), Pause(1.3)), to=step("关闭委托菜单"))
        for button in COMMISSION_LIST_BACK
    )
    leave_result = (*return_world, *close_menu, close_pause,
                    *back_from_list)
    return {
        step("结算画面稳定后返回"): State((
            Case(anchor, (ClickMatch("comm_return", dx=26), Pause(1.7)), to=step("离开委托页")),
        ), timeout=10),
        step("离开委托页"): State((*leave_result,
            Case(anchor, (ClickMatch("comm_return", dx=-28), Pause(1.7)), to=step("核对已退出结算")),
        ), timeout=52),
        step("核对已退出结算"): State(leave_result, timeout=52),
        step("关闭委托菜单"): State((
            *return_world, *close_menu, close_pause,
            *(Case(("comm_list", button), (ClickMatch(button, dx=-11, dy=-2), Pause(1.15)),
                   to=step("复查委托列表")) for button in COMMISSION_LIST_BACK),
        ), timeout=18),
        step("复查委托列表"): State((
            *return_world, *close_menu, close_pause,
            *(Case(("comm_list", button), (Key("esc"),), to=step("核对已退出委托列表"))
              for button in COMMISSION_LIST_BACK),
        ), timeout=18),
        step("核对已退出委托列表"): State((*return_world, *close_menu, close_pause), timeout=18),
        step("确认返回大世界"): State((
            *return_world, close_pause,
            *close_board_cases(step("等待返回大世界"), dy=-8),
        ), timeout=22),
        step("等待返回大世界"): State(return_world, timeout=22),
    }


def settlement_states(multiplier=1, unit_cost=30):
    chest = ("comm_chest", "comm_chest_stamina_suffix")
    cap = multiplier if multiplier is not None else 3

    def desired(count):
        def matches(vision):
            cost = unit_cost or chest_unit_cost(vision)
            if cost == 30:
                affordable = stamina_multiplier(vision)
            elif cost == 40:
                stock = read_chest_stamina(vision)
                affordable = None if stock is None else stock // cost
            else:
                return False
            return affordable is not None and min(cap, affordable) == count
        return matches

    shortfalls = {
        30: STAMINA_RESULT,
        40: "体力不足：原初之流少于单倍结算所需的 40 点",
        None: "体力不足：现有原初之流无法支付当前宝箱的单倍消耗",
    }
    exhausted = (Case(chest, result=shortfalls[unit_cost], predicate=desired(0)),)
    options = tuple(
        Case(chest + ("comm_multiplier_open", option), (ClickMatch(option),),
             to=f"确认{count}倍领取", predicate=desired(count))
        for count, option in enumerate(MULTIPLIER_OPTIONS[:cap], 1)
    )
    claims = {}
    open_dropdown = []
    for count in range(1, cap + 1):
        selected = f"comm_multiplier_{count}"
        charges = (f"comm_chest_cost_{30 * count}",) if unit_cost == 30 else ()
        affordable = desired(count)

        def verified_charge(vision, affordable=affordable):
            return affordable(vision) and (unit_cost in (None, 30) or chest_unit_cost(vision) == unit_cost)

        claims[count] = tuple(
            Case(chest + (selected, button) + charges, (ClickMatch(button),),
                 to="等候结算", absent=("comm_multiplier_open",), predicate=verified_charge)
            for button in ("comm_claim", "comm_claim_hover")
        )
        for current in range(1, 4):
            if current == count:
                continue
            open_dropdown.append(
                Case(chest + (f"comm_multiplier_{current}",), (Click(1326, 424),),
                     to="选择可负担倍率", absent=("comm_multiplier_open",), predicate=desired(count))
            )
    return {
        "宝箱倍率": State((Case(RESULT_PAGE, to=PRIOR_RESULT_EXIT),) + exhausted + options
                      + tuple(case for group in claims.values() for case in group) + tuple(open_dropdown), timeout=12),
        "选择可负担倍率": State(exhausted + options, timeout=6),
        **{f"确认{count}倍领取": State(exhausted + cases, timeout=6) for count, cases in claims.items()},
        "等候结算": State((
            Case(CHEST_RESULT, to="结算画面稳定后返回"),
        ), timeout=30),
        **result_exit_states(CHEST_RESULT, "完成：委托已结算，已返回大世界"),
        **result_exit_states(RESULT_PAGE, "已退出：此前的委托结算画面已关闭，已返回探索", "此前委托 · "),
    }


def with_reward_multiplier(task, multiplier):
    """Configure 1–3× or use the highest affordable multiplier with None."""
    if multiplier is not None and (type(multiplier) is not int or not 1 <= multiplier <= 3):
        raise ValueError("宝箱倍率需为自动、1 倍、2 倍或 3 倍")
    if "宝箱倍率" not in task.states:
        return task
    unit_cost = 40 if task.id.startswith("weapon_") else None if task.id == "commission_reward" else 30
    states = {name: value for name, value in task.states.items() if name not in settlement_states(3)}
    return replace(task, states={**states, **settlement_states(multiplier, unit_cost)})


def native_battle_states():
    active = ("comm_auto_active", "comm_auto_gear")
    settlement = (
        Case(("comm_chest",), to="宝箱倍率"),
        Case(("comm_result", "comm_return"),
             result="未完成：挑战已结束，未确认宝箱结算"),
    )
    initial_settlement = settlement + (
        Case(("comm_instance", "comm_chest_prompt"), (Key("f"),), to="宝箱倍率"),
    )
    already_active = tuple(Case(("comm_instance", name), to="等待自动战斗结算") for name in active)
    available = ("comm_instance", "comm_auto_toggle")
    activate = Case(available + ("comm_auto_f1",), (Key("f1"), Pause(1.4)), to="检查F1自动战斗", absent=active)
    alt_toggle = Case(available, (ClickMatch("comm_auto_toggle", modifiers=("alt",)),),
                      to="确认自动战斗已开启", absent=active)
    return {
        "进入场地": State(initial_settlement + already_active + (activate,
            Case(("comm_instance", "comm_arena_goal"), (Pause(3.0),), to="确认自动战斗入口"),
        ), timeout=65),
        "确认自动战斗入口": State(initial_settlement + already_active + (activate, alt_toggle,
            Case(("comm_instance", "comm_arena_goal"),
                 result="未完成：当前难度未检测到自动战斗按钮，请手动完成本场"),
        ), timeout=12),
        "检查F1自动战斗": State(settlement + already_active + (alt_toggle,), timeout=15),
        "确认自动战斗已开启": State(settlement + already_active, timeout=18),
        "等待自动战斗结算": State(settlement, timeout=395),
    }


def commission_task(category, stage, title, min_rank=1, max_rank=6):
    stage_title = f"comm_{stage}_selected"
    stage_card = f"comm_{stage}_card"
    category_tab = f"comm_{category}_tab"
    category_active = f"comm_{category}_active"
    active_list = ("comm_list", category_active)
    known = category != "weapon" and stage_title in TEMPLATES
    unit_cost = 40 if category == "weapon" else 30
    selected = (*active_list, stage_title) if known else active_list
    team_ready = ("comm_team_header", f"comm_team_{stage}") if known else ("comm_team_header",)
    card_visible = (*active_list, stage_card) if known else active_list
    check_selected = check_team = check_card = None
    locked_stage = ()
    if known:
        primary_card = ClickMatch(stage_card, dy=-30)
        retry_card = ClickMatch(stage_card, dy=-92)
    else:
        def check_selected(vision):
            return read_selected(vision, title)

        def check_team(vision):
            return team_stage(vision, title)

        def recognized_card(vision):
            return find_card(vision, title, fully_visible=category == "weapon")

        def check_card(vision):
            return recognized_card(vision) is not None

        def card_target(vision, offset):
            found = recognized_card(vision)
            return (found[0], found[1] + offset) if found is not None else None

        def card_locked(vision):
            point = recognized_card(vision)
            if point is None:
                return False
            x, y = point
            # The OCR target is 46 px above the title, already within the card.
            area = vision.frame[y - 169:y - 59, x - 38:x + 38]
            marker = vision.templates["comm_stage_locked"]
            scores = cv2.matchTemplate(area, marker.image, cv2.TM_CCOEFF_NORMED)
            return float(scores.max()) >= marker.threshold

        primary_card = ClickResolved(lambda v: card_target(v, 0))
        retry_card = ClickResolved(lambda v: card_target(v, -52))
        locked_stage = (Case(active_list, result=f"未完成：{title}在当前账号尚未解锁",
                             predicate=card_locked),)

    selected_stage = Case(selected, to=f"检查难度{max_rank}", predicate=check_selected)
    choose_stage = (selected_stage, *locked_stage, Case(card_visible,
        (primary_card, Pause(1.0)), to="确认关卡", predicate=check_card))
    confirmed_category = Case(active_list, to="选择关卡")
    locate_stage = (
        confirmed_category,
        Case(("comm_list", category_tab), (ClickMatch(category_tab, dx=-12, dy=-8), Pause(1.2)),
             to="核对委托分类", absent=(category_active,)),
    )
    menu = card_case(REGIONAL_BOARD, "日常委托", "确认日常委托已打开", (60, 42))
    switch_to_regional = Case(ASSEMBLY_BOARD, (ClickMatch("comm_region_tab"), Pause(1.2)),
                              to="确认地区委托已切换")
    return_from_weekly = tuple(Case(("weekly_title", "weekly_list_allowance", button),
                                    (ClickMatch(button), Pause(1.2)), to="找到日常委托")
                               for button in COMMISSION_LIST_BACK)
    pause_logo = ClickMatch("comm_pause")
    open_commission = (*locate_stage, menu, switch_to_regional, *return_from_weekly)
    from_pause = Case(("comm_pause",), (pause_logo, Pause(1.0)), to="等待委托页")
    opened_pause = open_commission + (from_pause,)
    alt_click = ClickMatch("comm_world_esc", modifiers=("alt",))
    from_world = exploration_cases((Key("esc"), Pause(1.3)), to="等待Esc菜单")

    def low_stamina(vision):
        if check_selected is not None and not check_selected(vision):
            return False
        if unit_cost == 30:
            return stamina_below_thirty(vision)
        stock = read_commission_stamina(vision)
        return stock is not None and stock < unit_cost

    def can_challenge(vision):
        if check_selected is not None and not check_selected(vision):
            return False
        if unit_cost == 30:
            return True
        stock = read_commission_stamina(vision)
        return stock is not None and stock >= unit_cost

    cost_signature = (f"comm_reward_cost_{unit_cost}", "comm_stamina_suffix")
    states = {
        **settlement_states(unit_cost=unit_cost),
        **native_battle_states(),
        **rank_states(selected, check_selected, category, min_rank, max_rank),
        "进入委托": State(open_commission + (
            Case(("daily_selected", "daily_weekly"), (Key("esc"), Pause(1.0)), to="等待退出日常活跃"),
            Case(("comm_chest",), result="未完成：已有委托宝箱待结算，请先处理当前宝箱"),
            Case(("comm_instance", "comm_arena_goal"),
                 result="未完成：已有挑战正在进行，请完成当前挑战后启动指定关卡"),
            Case(RESULT_PAGE, to=PRIOR_RESULT_EXIT),
            *(Case(("comm_team_header", button), (ClickMatch(button),), to="找到日常委托")
              for button in COMMISSION_LIST_BACK),
            from_pause,
            *from_world,
        ), timeout=10),
        "等待退出日常活跃": State(opened_pause + from_world, timeout=15),
        "等待Esc菜单": State(opened_pause + tuple(
            Case(anchors + ("comm_world_esc",), (alt_click,), to="确认Esc菜单")
            for anchors in EXPLORATION_ANCHORS
        ), timeout=15),
        "确认Esc菜单": State(opened_pause, timeout=15),
        "等待委托页": State(open_commission + (
            Case(("comm_pause",), (pause_logo,), to="找到日常委托"),
        ), timeout=12),
        "找到日常委托": State(open_commission, timeout=22),
        "确认地区委托已切换": State((*locate_stage, menu,
            Case(ASSEMBLY_BOARD, (ClickMatch("comm_region_tab"), Pause(1.2)), to="等待地区委托"),
        ), timeout=15),
        "等待地区委托": State((*locate_stage, menu), timeout=18),
        "确认日常委托已打开": State((*locate_stage,
            card_case(REGIONAL_BOARD, "日常委托", "选择委托分类", (105, 61)),
        ), timeout=18),
        "选择委托分类": State(locate_stage, timeout=20),
        "核对委托分类": State((confirmed_category,
            Case(("comm_list", category_tab), (ClickMatch(category_tab, dx=19), Pause(1.2)),
                 to="确认委托分类已切换", absent=(category_active,)),
        ), timeout=12),
        "确认委托分类已切换": State((confirmed_category,), timeout=12),
        "选择关卡": State(choose_stage, timeout=20),
        "确认关卡": State((selected_stage, *locked_stage, Case(card_visible, (retry_card,),
                                             to="核对已选关卡", predicate=check_card)), timeout=10),
        "核对已选关卡": State((selected_stage,), timeout=10),
        "检查单次体力": State((
            Case(selected + cost_signature,
                 result=STAMINA_RESULT if unit_cost == 30 else "体力不足：原初之流少于单倍结算所需的 40 点",
                 predicate=low_stamina),
            *(Case(selected + (button,) + (cost_signature if unit_cost == 40 else ()),
                   (ClickMatch(button),), to="确认小队", predicate=can_challenge)
              for button in ("comm_solo", "comm_solo_hover")),
        ), timeout=10),
        "确认小队": State(tuple(Case(team_ready + (button,), (ClickMatch(button),), to="进入场地",
                                    predicate=check_team)
                           for button in ("comm_begin", "comm_begin_dim")), timeout=16),
    }
    if category == "weapon":
        # Short, slow drags keep neighboring cards in view after the carousel settles.
        earlier = Drag(565, 690, 850, 690, .85)
        later = Drag(850, 690, 565, 690, .85)
        sweeps = (earlier,) * 5 + (later,) * 7
        sweep_names = ("选择关卡", *(f"查找关卡 · 第{n}次" for n in range(1, len(sweeps) + 1)))
        for current, following, fallback in zip(sweep_names, sweep_names[1:], sweeps):
            states[current] = State(choose_stage + (
                Case(active_list, (earlier, Pause(1.15)), to=following,
                     predicate=lambda v: weapon_catalog_direction(v, title) == "earlier"),
                Case(active_list, (later, Pause(1.15)), to=following,
                     predicate=lambda v: weapon_catalog_direction(v, title) == "later"),
                Case(active_list, (fallback, Pause(1.15)), to=following),
            ), timeout=12)
        states[sweep_names[-1]] = State(choose_stage + (
            Case(active_list, result=f"未完成：武备获取列表中未找到「{title}」"),
        ), timeout=12)
    elif category == "boss":
        earlier = Drag(350, 690, 1050, 690, .45)
        later = Drag(1050, 690, 350, 690, .45)
        sweeps = (earlier, later, later)
        sweep_names = ("选择关卡", *(f"查找关卡 · 第{n}次" for n in range(1, len(sweeps) + 1)))
        for current, following, action in zip(sweep_names, sweep_names[1:], sweeps):
            states[current] = State(choose_stage + (
                Case(active_list, (action, Pause(.8)), to=following),
            ), timeout=12)
        states[sweep_names[-1]] = State(choose_stage, timeout=12)
    label = {"material": "基础材料", "boss": "首领委托", "weapon": "武备获取"}[category]
    return Task(f"{category}_{stage}", f"{label} · {title}", "进入委托", states, timeout=500,
                hint="可从探索、Esc 菜单或委托页开始。选择最高已解锁难度，开启游戏内自动战斗，按可负担倍率结算。")


TASKS = (
    commission_task("material", "silver", "银光闪闪"),
    commission_task("material", "crystal", "结晶萃取"),
    commission_task("material", "refinement", "千锤百炼"),
    commission_task("boss", "stone", "无惧之战砧"),
    commission_task("boss", "thunder", "温和的雷鸣"),
    commission_task("boss", "forest", "林间幻梦"),
    commission_task("boss", "elegy", "凋零的挽歌"),
    commission_task("boss", "nightmare", "深巢梦魇"),
    *(commission_task(*stage) for stage in STAGES),
    Task("commission_reward", "委托 · 结算当前宝箱", "宝箱倍率", settlement_states(unit_cost=None),
         timeout=150, hint="从当前宝箱或委托结算画面开始。"),
)

COMMISSION_IDS = frozenset(task.id for task in TASKS if task.id != "commission_reward")
