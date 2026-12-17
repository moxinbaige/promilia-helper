from dataclasses import replace
from time import monotonic

import cv2
import numpy as np

from engine import Case, ClickMatch, Key, Pause, RouteError, State, Task, Template


def asset(name, rect, threshold=.85, margin=14, *, shape=False):
    return Template(f"assets/seed_hut/{name}.png", rect, threshold, margin, shape_only=shape)


TEMPLATES = {
    "seed_hut_entry": asset("entry", (1244, 1004, 1335, 1029), .83, (24, 18), shape=True),
    "seed_hut_title": asset("title", (101, 222, 217, 250), .86, (20, 26), shape=True),
    "seed_hut_manage": asset("manage", (1534, 961, 1628, 986), .73, (24, 18), shape=True),
    "seed_warehouse_title": asset("warehouse", (897, 301, 1021, 336), .88, (26, 20)),
    "seed_warehouse_add": asset("add", (1677, 901, 1717, 925), .66, (23, 20), shape=True),
    "seed_warehouse_minus": asset("slot_minus", (507, 417, 534, 437), .82),
}


WAREHOUSE = ("seed_warehouse_title", "seed_warehouse_add")
WAREHOUSE_SLOTS = tuple((column * 156, row * 144) for row in range(2) for column in range(6))
PANEL_ANCHORS = ("seed_warehouse_title", "seed_hut_title", "hub_title", "comm_pause", "seed_home_hud")


def wait_view(engine, condition, seconds):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        view = engine.snapshot()
        engine.protect(view)
        if condition(view):
            return view
        engine.wait(.15)
    return None


def sample_warehouse(view):
    title_x, title_y = view.measure("seed_warehouse_title").center
    dx, dy = title_x - 959, title_y - 318
    slot = TEMPLATES["seed_warehouse_minus"]
    full = True
    counts = []
    for col, row in WAREHOUSE_SLOTS:
        x, y = dx + col, dy + row
        minus_area = view.frame[414 + y:441 + y, 502 + x:540 + x]
        score = cv2.minMaxLoc(cv2.matchTemplate(minus_area, slot.image, cv2.TM_CCOEFF_NORMED))[1]
        full &= score >= slot.threshold
        counts.append(view.frame[505 + y:530 + y, 536 + x:603 + x].copy())
    return full, counts


def changed_counts(previous, current):
    for old, new in zip(previous, current):
        delta = cv2.cvtColor(cv2.absdiff(old, new), cv2.COLOR_BGR2GRAY)
        if np.count_nonzero(delta > 30) >= 24:
            return True
    return False


def enabled_add(view):
    x, y = view.measure("seed_warehouse_add").center
    blue, green, red = cv2.split(view.frame[y - 23:y + 23, x - 31:x + 31].astype(np.int16))
    return np.count_nonzero((red > 185) & (green > 145) & (red - blue > 70)) > 500


def settled_warehouse(engine, view):
    center = view.measure("seed_warehouse_title").center
    full, counts = sample_warehouse(view)

    def settled(latest):
        nonlocal center, full, counts
        if not latest.matches_all(WAREHOUSE):
            return False
        latest_center = latest.measure("seed_warehouse_title").center
        latest_full, latest_counts = sample_warehouse(latest)
        stable = center == latest_center and full == latest_full and not changed_counts(counts, latest_counts)
        center, full, counts = latest_center, latest_full, latest_counts
        return stable

    engine.wait(.35)
    latest = wait_view(engine, settled, 2.5)
    if latest is None:
        raise RouteError("种子仓库画面仍在变化，无法确认一键添加前的数量")
    return latest, full, counts


def close_to_exploration(engine, view):
    for index, anchor in enumerate(PANEL_ANCHORS[:-1]):
        if not view.has(anchor):
            continue
        engine.last_step = "关闭耕作小屋并返回家园探索"
        later = PANEL_ANCHORS[index + 1:]

        def returned(latest):
            return not latest.has(anchor) and any(latest.has(candidate) for candidate in later)

        engine.execute(Key("esc"), view)
        next_view = wait_view(engine, returned, 2.5)
        if next_view is None:
            current = engine.snapshot()
            engine.protect(current)
            if returned(current):
                next_view = current
            elif current.has(anchor):
                button = next((button for button in ("hub_close", "hub_close_hover") if current.has(button)), None)
                if button is not None:
                    engine.execute(ClickMatch(button), current)
                next_view = wait_view(engine, returned, 4)
        if next_view is None:
            raise RouteError("未能确认已关闭当前家园面板")
        view = next_view
    if not view.has("seed_home_hud"):
        raise RouteError("未能确认已返回家园探索")


def restock_warehouse(engine, view):
    engine.last_step = "一键添加种子"
    view, full, before = settled_warehouse(engine, view)
    if enabled_add(view):
        engine.execute(ClickMatch("seed_warehouse_add", dy=12), view)
        engine.wait(.65)

        def added(latest):
            return latest.matches_all(WAREHOUSE) and changed_counts(before, sample_warehouse(latest)[1])

        confirmed = wait_view(engine, added, 3.2)
        if confirmed is not None:
            view = confirmed
            result = "完成：已向耕作小屋种子仓库一键添加种子"
        else:
            view = wait_view(engine, lambda latest: latest.matches_all(WAREHOUSE), 2)
            if view is None:
                raise RouteError("一键添加后未能确认种子仓库")
            if not full or not sample_warehouse(view)[0]:
                raise RouteError("未能确认一键添加后的种子仓库数量变化")
            result = "完成：耕作小屋种子仓库已满"
    else:
        result = "完成：耕作小屋种子仓库已满" if full else "已退出：种子仓库当前无法一键添加种子"
    close_to_exploration(engine, view)
    return result


OPEN_PAUSE = Case(("seed_home_hud",), (Key("esc"), Pause(.7)), to="核对家园暂停菜单")
OPEN_HUB = Case(("comm_pause", "hub_menu"), (ClickMatch("hub_menu"), Pause(.8)), to="核对家园中枢")
OPEN_HUT = Case(("hub_title", "seed_hut_entry"), (ClickMatch("seed_hut_entry", dy=-38), Pause(.8)),
                to="核对耕作小屋")
OPEN_WAREHOUSE = Case(("seed_hut_title", "seed_hut_manage"),
                      (ClickMatch("seed_hut_manage", dy=-42), Pause(.8)), to="核对种子仓库")
RESTOCK = Case(WAREHOUSE, runner=restock_warehouse)


HUT_TASK = Task("home-seed-hut", "耕作小屋一键添加种子", "查找家园中枢", {
    "查找家园中枢": State((RESTOCK, OPEN_WAREHOUSE, OPEN_HUT, OPEN_HUB, OPEN_PAUSE)),
    "核对家园暂停菜单": State((OPEN_HUB, replace(OPEN_PAUSE, to="等待家园暂停菜单"))),
    "等待家园暂停菜单": State((OPEN_HUB,)),
    "核对家园中枢": State((OPEN_HUT, replace(OPEN_HUB, to="等待家园中枢"))),
    "等待家园中枢": State((OPEN_HUT,)),
    "核对耕作小屋": State((OPEN_WAREHOUSE, replace(OPEN_HUT, to="等待耕作小屋"))),
    "等待耕作小屋": State((OPEN_WAREHOUSE,)),
    "核对种子仓库": State((RESTOCK, replace(OPEN_WAREHOUSE, to="等待种子仓库"))),
    "等待种子仓库": State((RESTOCK,)),
}, timeout=75, hint="在家园中枢打开耕作小屋的种子仓库，执行一键添加。")

TASKS = (HUT_TASK,)
