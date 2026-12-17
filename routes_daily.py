from time import monotonic

import cv2

from engine import Case, Click, ClickMatch, Key, Pause, RouteError, Scroll, State, Task, Template
from commission_board import close_board_cases
from routes_1126 import COMMISSION_LIST_BACK
from routes_home import pet_roster_visible
from routes_login import EXPLORATION_ANCHORS


def asset(name, rect, threshold=0.84, margin=14):
    return Template(f"assets/daily/{name}.png", rect, threshold, margin)


CHESTS = {20: 798, 40: 1007, 60: 1218, 80: 1428, 100: 1638}
TEMPLATES = {
    "daily_hud": asset("hud", (1619, 22, 1658, 93), 0.78, 11),
    "daily_pause": asset("pause", (1646, 62, 1689, 108), 0.80, 10),
    "daily_selected": asset("selected", (785, 28, 871, 55), 0.91, 12),
    "daily_weekly": asset("weekly", (1051, 29, 1138, 55), 0.87, 12),
    "daily_full": asset("full", (367, 970, 475, 1021), 0.87, 9),
    "daily_claim": asset("claim", (1645, 166, 1714, 198), 0.83, (20, 740)),
    "daily_in_progress": asset("in_progress", (1646, 200, 1710, 229), 0.90, (18, 708)),
    "daily_claimed": asset("claimed", (1645, 446, 1711, 475), 0.90, (18, 440)),
    "daily_reward_title": asset("reward_title", (925, 354, 996, 391), 0.84, 12),
    "daily_reward_dismiss": asset("reward_dismiss", (864, 767, 1059, 799), 0.86, 16),
    "home_travel_button": asset("travel_button", (749, 967, 799, 1027), 0.79, 12),
    "home_world_button": asset("world_home_button", (229, 166, 262, 196), 0.85, (18, 18)),
    "home_travel_prompt": asset("travel_prompt", (882, 523, 1030, 546), 0.91, 8),
    "home_travel_confirm": asset("travel_confirm", (1232, 638, 1282, 660), 0.86, 8),
    "home_travel_arrived": asset("travel_arrived", (1740, 811, 1858, 845), 0.76, 9),
}
for points, x in CHESTS.items():
    TEMPLATES[f"daily_chest_{points}"] = asset(f"chest_{points}", (x - 26, 976, x + 26, 1020), 0.87, 10)
    TEMPLATES[f"daily_chest_ready_{points}"] = asset("milestone_badge", (x + 19, 972, x + 41, 994), 0.86, (5, 6))


DAILY_PAGE = ("daily_selected", "daily_weekly")
DAILY_REWARD = ("daily_reward_title", "daily_reward_dismiss")


def observe_daily(engine, predicate, timeout=4):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        view = engine.snapshot()
        engine.protect(view)
        if predicate(view):
            return view
        engine.wait(0.22)
    return None


def daily_page(engine):
    page = observe_daily(engine, lambda view: view.matches_all(DAILY_PAGE))
    if page is None:
        raise RouteError("未能确认日常活跃页面，已停止")
    return page


def same_claim(view, x, y, row):
    template = view.templates["daily_claim"]
    height, width = template.image.shape[:2]
    left, top = x - width // 2, y - height // 2
    button = view.frame[top - 4:top + height + 4, left - 4:left + width + 4]
    detail = view.frame[y - 17:y + 13, 1210:1490]
    claim_score = cv2.minMaxLoc(cv2.matchTemplate(button, template.image, cv2.TM_CCOEFF_NORMED))[1]
    text_score = cv2.matchTemplate(detail, row, cv2.TM_CCOEFF_NORMED)[0, 0]
    return claim_score >= template.threshold and text_score >= .86


def claim_daily_row(engine, view):
    x, y = view.measure("daily_claim").center
    row = view.frame[y - 17:y + 13, 1210:1490].copy()
    for offset in (0, 12):
        if not same_claim(view, x, y, row):
            return view
        engine.execute(Click(x + offset, y), view)
        engine.wait(.75)
        changed = observe_daily(engine, lambda latest: latest.matches_all(DAILY_PAGE)
                               and not same_claim(latest, x, y, row), timeout=2.4)
        if changed is not None:
            return changed
        view = daily_page(engine)
    return None


def daily_milestone(engine, view, points):
    ready = f"daily_chest_ready_{points}"
    opened = f"daily_chest_{points}"
    for offset in (0, -11):
        if view.has(opened) and not view.has(ready):
            return view
        if not view.has(ready):
            return None
        engine.execute(Click(CHESTS[points] + offset, 997), view)
        engine.wait(.65)
        changed = observe_daily(engine, lambda latest: latest.matches_all(DAILY_REWARD)
                               or latest.matches_all(DAILY_PAGE + (opened,)) and not latest.has(ready), timeout=4)
        if changed is not None:
            if changed.matches_all(DAILY_REWARD):
                return close_milestone_reward(engine, changed, opened, ready)
            return changed
        view = daily_page(engine)
    return None


def close_milestone_reward(engine, view, opened, ready):
    for x in (960, 979):
        engine.execute(Click(x, 867), view)
        engine.wait(.65)
        page = observe_daily(engine, lambda latest: latest.matches_all(DAILY_PAGE + (opened,))
                             and not latest.has(ready), timeout=3)
        if page is not None:
            return page
        view = engine.snapshot()
        engine.protect(view)
        if not view.matches_all(DAILY_REWARD):
            return None
    raise RouteError("活跃宝箱奖励画面仍未关闭，已结束重试")


def collect_daily(engine, view):
    engine.execute(Scroll(1535, 607, 12), view)
    engine.wait(.65)
    view = daily_page(engine)
    row_count = 0
    rows_verified = True
    deadline = monotonic() + 58
    for _ in range(8):
        while view.has("daily_claim") and row_count < 24 and monotonic() < deadline:
            stable = daily_page(engine)
            if not stable.has("daily_claim"):
                view = stable
                break
            observed = claim_daily_row(engine, stable)
            if observed is None:
                rows_verified = False
                engine.log("日常条目点击后仍显示可领取，已停止重试。")
                view = daily_page(engine)
                break
            row_count += 1
            view = observed
        if view.has("daily_claim") or monotonic() >= deadline:
            rows_verified = False
            break
        before = view.frame[160:920, 1160:1620].copy()
        engine.execute(Scroll(1535, 607, -3), view)
        engine.wait(.65)
        view = daily_page(engine)
        if cv2.norm(before, view.frame[160:920, 1160:1620], cv2.NORM_L1) / before.size < 1.1:
            if not view.has("daily_claim"):
                break
    else:
        rows_verified = False

    chest_count = 0
    chests_verified = True
    for points in CHESTS:
        if not view.has(f"daily_chest_ready_{points}"):
            continue
        stable = daily_page(engine)
        if not stable.has(f"daily_chest_ready_{points}"):
            view = stable
            continue
        observed = daily_milestone(engine, stable, points)
        if observed is None:
            chests_verified = False
            engine.log(f"未确认 {points} 点活跃度宝箱已领取。")
            view = daily_page(engine)
            continue
        engine.log(f"已确认领取 {points} 点活跃度宝箱。")
        chest_count += 1
        view = observed

    summary = f"本次确认领取 {row_count} 项日常条目和 {chest_count} 个活跃宝箱"
    if not view.has("daily_full"):
        return f"部分完成：当前活跃度不足 100，{summary}"
    if rows_verified and chests_verified and all(view.has(f"daily_chest_{points}") for points in CHESTS):
        return f"完成：日常活跃度 100/100，5 档宝箱已开启。{summary}"
    return f"待确认：日常活跃度 100/100，仍有领取结果待核对。{summary}"


def close_commission(destination, retry=False):
    offset = {"dy": -8} if retry else {"dx": -7}
    return close_board_cases(destination, **offset)


def leave_commission_list(destination, retry=False):
    offset = {"dx": -11, "dy": -2} if retry else {"dy": -7}
    return tuple(Case(("comm_list", button), (ClickMatch(button, **offset), Pause(1.3)),
                      to=destination) for button in COMMISSION_LIST_BACK)


def commission_departure(next_actions):
    first_hub_close = close_commission("核对已关闭委托首页")
    retry_list = "复查委托列表返回"
    return {
        "核对已返回委托首页": State((*next_actions, *first_hub_close, *leave_commission_list(retry_list, retry=True))),
        retry_list: State((*next_actions, *first_hub_close)),
        "核对已关闭委托首页": State((*next_actions, *close_commission("确认已离开委托", retry=True))),
        "确认已离开委托": State(next_actions),
    }


daily_ready = Case(("daily_selected",), to="领取已完成条目")
daily_tab = Case(("daily_weekly",), (Click(826, 42),), to="等待日常页面")
daily_from_pause = Case(("daily_pause",), (ClickMatch("daily_pause", dy=-40),), to="等待日常页面")
daily_via_pause = tuple(Case(anchors, (Key("esc"), Pause(0.8)), to="等待活跃菜单入口")
                        for anchors in EXPLORATION_ANCHORS)
open_daily = (
    daily_ready, daily_tab, daily_from_pause,
    *(Case(anchors, (Key("F5"), Pause(0.8)), to="核对日常活跃快捷键")
      for anchors in (*EXPLORATION_ANCHORS, ("daily_hud",))),
)
close_pet_roster = tuple(
    Case(("pet_house_menu", button), (ClickMatch(button, dy=dy), Pause(0.8)),
         to="复查奇波小屋已关闭", predicate=pet_roster_visible)
    for button, dy in (("pet_house_close_hover", 8), ("pet_house_close_glow", 8), ("home_close", 0))
)
states = {
    **commission_departure(open_daily),
    "打开日常活跃": State((
        *close_commission("核对已关闭委托首页"),
        *leave_commission_list("核对已返回委托首页"),
        *close_pet_roster,
        *open_daily,
    )),
    "复查奇波小屋已关闭": State((
        *open_daily,
        *(Case(case.when, case.actions, to="返回探索后打开日常活跃", predicate=case.predicate)
          for case in close_pet_roster),
    )),
    "返回探索后打开日常活跃": State(open_daily),
    "核对日常活跃快捷键": State((daily_ready, daily_tab, daily_from_pause,
        *(Case(anchors, (Pause(0.8),), to="复查日常活跃快捷键") for anchors in EXPLORATION_ANCHORS),
    )),
    "复查日常活跃快捷键": State((daily_ready, daily_tab, daily_from_pause, *daily_via_pause)),
    "等待活跃菜单入口": State((daily_ready, daily_tab, daily_from_pause)),
    "等待日常页面": State((daily_ready,)),
    "领取已完成条目": State((Case(DAILY_PAGE, runner=collect_daily),)),
}


home_arrived = tuple(Case((name,), result="完成：已在家园探索界面")
                     for name in ("home_field", "home_travel_arrived"))
confirm_home = Case(("home_travel_prompt", "home_travel_confirm"), (ClickMatch("home_travel_confirm"),), to="等待进入家园")
world_home = ("login_world_help", "home_world_button")
open_pause = Case(world_home, (Key("ESC"), Pause(1.3)), to="等待家园入口")
open_home_from_pause = tuple(
    Case((anchor, "home_travel_button"), (ClickMatch("home_travel_button"),), to="等待家园确认")
    for anchor in ("daily_pause", "comm_pause")
)
recover_home = (
    *home_arrived, confirm_home, *open_home_from_pause, open_pause,
)

TASKS = (
    Task("daily", "日常活跃与宝箱", "打开日常活跃", states, timeout=95,
         hint="从探索、暂停菜单、日常委托列表或日常活跃页开始。"),
    Task("home-enter", "进入家园", "打开家园入口", {
        **commission_departure(recover_home),
        "打开家园入口": State((
            *close_commission("核对已关闭委托首页"),
            *leave_commission_list("核对已返回委托首页"),
            Case(("cook_menu", "home_close"), (ClickMatch("home_close"),), to="检查探索界面"),
            Case(("stone_menu", "home_close"), (ClickMatch("home_close"),), to="检查探索界面"),
            *recover_home,
        )),
        "检查探索界面": State(recover_home),
        "等待家园入口": State((
            *home_arrived,
            confirm_home,
            *open_home_from_pause,
            Case(world_home, (ClickMatch("home_world_button", modifiers=("alt",)),), to="等待家园确认"),
        )),
        "等待家园确认": State((confirm_home, *home_arrived)),
        "等待进入家园": State(home_arrived, timeout=40),
    }, timeout=85, hint="从大世界、暂停菜单或日常委托列表开始，传送到自己的家园。"),
)
