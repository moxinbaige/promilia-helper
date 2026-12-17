from time import monotonic

import cv2
import numpy as np

from engine import CameraMove, Case, Click, ClickMatch, Key, Keys, Pause, RouteError, Scroll, State, Task, Template, bright_details
from routes_login import EXPLORATION_ANCHORS
from routes_seed_hut import HUT_TASK


def asset(name, rect, threshold=.85, margin=14, *, shape=False):
    return Template(f"assets/seed/{name}.png", rect, threshold, margin, shape_only=shape)


TEMPLATES = {
    "seed_enter": asset("enter", (746, 1002, 802, 1029), .83, (15, 21), shape=True),
    "seed_leave": asset("leave", (724, 1001, 822, 1029), .81, (15, 21), shape=True),
    "seed_home_hud": asset("home_hud", (1747, 819, 1864, 842), .68, (26, 34), shape=True),
    "seed_leave_question": asset("leave_question", (879, 525, 1033, 549), .88, (22, 18)),
    "seed_dialog_confirm": asset("dialog_confirm", (1232, 637, 1286, 662), .82, (18, 24), shape=True),
    "seed_npc_far": asset("npc_far", (1321, 410, 1418, 435), .71, (850, 240), shape=True),
    "seed_npc_angle": asset("npc_angle", (1277, 411, 1372, 435), .71, (780, 240), shape=True),
    "seed_npc_center": asset("npc_center", (935, 380, 1015, 405), .68, (660, 240), shape=True),
    "seed_npc_mid": asset("npc_mid", (1095, 391, 1175, 418), .72, (710, 240), shape=True),
    "seed_npc_near": asset("npc_near", (914, 422, 1025, 451), .74, (660, 240), shape=True),
    "seed_npc_spawn": asset("npc_spawn", (1094, 397, 1209, 418), .76, (830, 240), shape=True),
    "seed_npc_turn": asset("npc_turn", (1003, 386, 1115, 414), .74, (830, 240), shape=True),
    "seed_npc_front": asset("npc_front", (900, 396, 1009, 423), .73, (830, 240), shape=True),
    "seed_interact": asset("interact", (1206, 552, 1300, 578), .85, (75, 65)),
    "seed_interact_key": asset("interact_key", (1077, 550, 1108, 583), .85, (20, 30), shape=True),
    "seed_shop": asset("shop", (346, 195, 552, 240), .89, (35, 34)),
    "seed_close": asset("close", (1849, 24, 1889, 59), .80, (16, 14), shape=True),
    "seed_batch_label": asset("batch_label", (530, 945, 611, 969), .82, (25, 23), shape=True),
    "seed_batch_on": asset("batch_on", (626, 943, 708, 971), .87, (23, 23)),
    "seed_selected": asset("selected", (97, 284, 133, 320), .80),
    "seed_max": asset("max", (1712, 864, 1743, 896), .77, (24, 24), shape=True),
    "seed_buy": asset("buy", (1595, 946, 1726, 975), .85, (26, 22)),
    "seed_obtained": asset("obtained", (923, 353, 996, 387), .82, shape=True),
    "seed_dismiss": asset("dismiss", (869, 767, 1054, 798), .85, (18, 18), shape=True),
    "seed_sold_out": asset("sold_out", (689, 361, 744, 383), .55, shape=True),
    "seed_stock_timer": asset("stock_timer", (555, 812, 590, 829), .60, shape=True),
}
PACKS = {
    "wheat": "金麦", "potato": "新月薯", "corn": "丰盈玉米", "carrot": "脆心红萝",
    "tomato": "红茄", "cabbage": "糖心包菜", "pepper": "狼椒", "melon": "水灵瓜",
    "pumpkin": "金沙南瓜", "pea": "派派", "flax": "月麻", "cotton": "云棉",
}
for index, pack in enumerate(PACKS):
    x, y = 164 + 179 * (index % 4), 421 + 211 * (index // 4)
    TEMPLATES[f"seed_pack_{pack}"] = asset(pack, (x - 33, y - 90, x + 67, y - 14), .82)
    slot = index + 7 if index < 5 else index - 1
    left = 100 + 179 * (slot % 4)
    top = (295 if index < 5 else 327) + 211 * (slot // 4)
    TEMPLATES[f"seed_title_{pack}"] = asset(f"title_{pack}", (left, top, left + 140, top + 25), .66, shape=True)
TEMPLATES["seed_pack_wheat_recommended"] = asset("wheat_recommended", (131, 331, 231, 407), .82)


SHOP = ("seed_shop", "seed_batch_label", "seed_close")
RECEIPT = ("seed_obtained", "seed_dismiss")
INTERACT = ("seed_interact", "seed_interact_key")
NPC_LABELS = ("seed_npc_spawn", "seed_npc_turn", "seed_npc_front", "seed_npc_near",
              "seed_npc_center", "seed_npc_mid", "seed_npc_angle", "seed_npc_far")
SHOP_SEARCH_TURNS = (120, 150, 180, -180, -150, -120, -120, -150, -180)


def observe(engine, predicate, timeout=5):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        view = engine.snapshot()
        engine.protect(view)
        if predicate(view):
            return view
        engine.wait(.18)
    return None


def checked_shop(engine):
    view = observe(engine, lambda view: view.matches_all(SHOP))
    if view is None:
        raise RouteError("未能确认栗栗花小铺界面")
    return view


def shop_heading(view):
    matches = []
    for name in NPC_LABELS:
        if not view.has(name):
            continue
        match = view.measure(name)
        x, y = match.center
        # The cyan shop label distinguishes the matching glyphs from background edges.
        blue, green, red = np.moveaxis(view.frame[y - 8:y + 8, x - 36:x + 36].astype(np.int16), 2, 0)
        cyan = (blue >= 186) & (green >= 170) & (red >= 125) & (blue - red >= 20) & (green - red >= 8)
        if cyan.mean() >= .06:
            matches.append(match)
    if matches:
        return max(matches, key=lambda match: match.score).center[0] - 960
    return None


def move_to_shop(engine, view):
    camera = callable(getattr(engine.device, "camera_move", None))
    search = iter(SHOP_SEARCH_TURNS)
    scanning = False
    walking_straight = False
    for _ in range(32):
        if view.matches_all(SHOP):
            return
        if not view.has("seed_home_hud"):
            break
        if view.matches_all(INTERACT):
            engine.execute(Key("f"), view)
            engine.wait(.55)
            if observe(engine, lambda latest: latest.matches_all(SHOP), timeout=4) is not None:
                return
            view = engine.snapshot()
            engine.protect(view)
            if view.matches_all(INTERACT):
                engine.execute(ClickMatch("seed_interact", modifiers=("alt",)), view)
                checked_shop(engine)
                return
            break
        error = shop_heading(view)
        if error is None and walking_straight:
            # The player's head can briefly cover the label just before the shop prompt appears.
            walking_straight = False
            action = Key("w", .18)
        elif error is None:
            if not camera:
                raise RouteError("当前视角未识别到栗栗花小铺。请启用「操作时置前」以转动视角搜索")
            turn = next(search, None)
            if turn is None:
                break
            if not scanning:
                engine.log("未看到栗栗花小铺，停下并转动视角搜索")
                scanning = True
            action = CameraMove(turn)
        else:
            if scanning:
                engine.log("已找到栗栗花小铺，朝店主靠近")
                scanning = False
            if camera and abs(error) > 70:
                action = CameraMove(max(-98, min(98, round(error * .25))))
                walking_straight = False
            elif abs(error) > 160:
                action = Keys(("w", "d" if error > 0 else "a"), .32)
                walking_straight = False
            else:
                action = Key("w", .32)
                walking_straight = abs(error) <= 70
        engine.execute(action, view)
        engine.wait(.23)
        view = engine.snapshot()
        engine.protect(view)
    raise RouteError("未能在家园入口附近确认栗栗花小铺的交互提示")


def move_and_buy(engine, view):
    engine.last_step = "寻找栗栗花小铺"
    move_to_shop(engine, view)
    purchase = buy_seeds(engine, checked_shop(engine))
    engine.log(purchase)
    restock = engine.run(HUT_TASK)
    if purchase.startswith(("部分完成", "待确认")):
        return f"{purchase}。{restock}"
    return restock


def score_patch(frame, rect, template):
    x1, y1, x2, y2 = rect
    image = frame[y1:y2, x1:x2]
    return cv2.minMaxLoc(cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED))[1]


def live_seed_packs(view):
    # The shop reorders cards after selling out. Locate the blue daily-limit badge
    # before matching the picture of a verified seed type at each card.
    blue, green, red = np.moveaxis(view.frame[381:932, 90:805].astype(np.int16), 2, 0)
    badges = np.uint8((blue >= 175) & (green >= 135) & (blue - green >= 7) &
                      (green - red >= 45) & (blue - red >= 95))
    badges = cv2.morphologyEx(badges, cv2.MORPH_CLOSE, np.ones((3, 4), dtype=np.uint8))
    _, _, regions, _ = cv2.connectedComponentsWithStats(badges, 8)
    packs = {}
    for left, top, width, height, _ in regions[1:]:
        if not (80 <= width <= 125 and 15 <= height <= 25):
            continue
        x, y = int(left) + 129, int(top) + 391
        rect = (x - 38, y - 97, x + 73, y - 7)
        scores = {pack: score_patch(view.frame, rect, TEMPLATES[f"seed_pack_{pack}"].image)
                  for pack in PACKS}
        scores["wheat"] = max(scores["wheat"], score_patch(
            view.frame, rect, TEMPLATES["seed_pack_wheat_recommended"].image))
        pack, runner_up = sorted(scores, key=scores.get, reverse=True)[:2]
        if scores[pack] >= TEMPLATES[f"seed_pack_{pack}"].threshold and scores[pack] - scores[runner_up] >= .045:
            packs[pack] = (x, y)
    return packs


def seed_stock(view):
    live = live_seed_packs(view)
    sold_out = set()
    sold_label = TEMPLATES["seed_sold_out"]
    timer = TEMPLATES["seed_stock_timer"]
    titles = {pack: TEMPLATES[f"seed_title_{pack}"] for pack in PACKS}
    details = bright_details(view.frame)
    for left in (100, 279, 458, 637):
        labels = cv2.matchTemplate(details[295:940, left + 43:left + 116],
                                   sold_label.image, cv2.TM_CCOEFF_NORMED)
        for _ in range(4):
            _, confidence, _, (_, offset) = cv2.minMaxLoc(labels)
            if confidence < sold_label.threshold:
                break
            labels[max(0, offset - 50):offset + 50] = 0
            y = 295 + offset
            if y - 72 < 279 or y + 50 > 940:
                continue
            # Daily-limit packs show a restock timer below the sold-out label.
            # The free single wheat seed can also be sold out and shares the product art.
            if score_patch(details, (left + 55, y + 22, left + 145, y + 50), timer.image) < timer.threshold:
                continue
            title_rect = (left - 6, y - 72, left + 147, y - 31)
            scores = {pack: score_patch(details, title_rect, title.image) for pack, title in titles.items()}
            pack, runner_up = sorted(scores, key=scores.get, reverse=True)[:2]
            if scores[pack] >= titles[pack].threshold and scores[pack] - scores[runner_up] >= .07:
                sold_out.add(pack)
    return live, sold_out.difference(live)


def selected_card(view, x, y):
    return score_patch(view.frame, (x - 71, y - 144, x - 25, y - 96),
                       TEMPLATES["seed_selected"].image) >= .80


def digits(image, *, minimum):
    # Counts on both the selected dark label and the blue limit badge use white text.
    mask = np.uint8((image.min(axis=2) >= minimum) & (np.ptp(image, axis=2) <= 94))
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    parts = sorted((x, y, width, height) for x, y, width, height, area in stats[1:]
                   if 2 <= width <= 15 and 6 <= height <= 22 and area >= 9)
    return [cv2.GaussianBlur(cv2.resize(mask[y:y + height, x:x + width].astype(np.float32), (12, 18)),
                             (3, 3), .8) for x, y, width, height in parts]


def card_at_limit(view, x, y):
    count = digits(view.frame[y - 130:y - 100, x + 48:x + 85], minimum=170)
    if not 0 < len(count) <= 2:
        return False
    for minimum in (155, 145, 130):
        quota = digits(view.frame[y - 7:y + 7, x + 42:x + 65], minimum=minimum)
        if len(quota) == len(count) and all(
            cv2.minMaxLoc(cv2.matchTemplate(cv2.copyMakeBorder(left, 1, 1, 1, 1, cv2.BORDER_CONSTANT),
                                           right, cv2.TM_CCOEFF_NORMED))[1] >= .55
            for left, right in zip(quota, count)
        ):
            return True
    return False


def add_seed_pack(engine, view, name, point):
    x, y = point
    engine.execute(Click(x + 16, y - 45), view)
    engine.wait(.4)
    selected = observe(engine, lambda latest: latest.matches_all(SHOP) and latest.has("seed_max")
                       and selected_card(latest, x, y))
    if selected is None:
        raise RouteError(f"未能确认已选中{name}种子")
    engine.execute(ClickMatch("seed_max"), selected)
    engine.wait(.4)
    confirmed = observe(engine, lambda latest: latest.matches_all(SHOP) and selected_card(latest, x, y)
                        and card_at_limit(latest, x, y))
    if confirmed is None:
        raise RouteError(f"未能确认{name}种子已选至当日限量，请检查金币余额")
    return confirmed


def reset_batch(engine, view):
    originally_on = view.has("seed_batch_on")
    if originally_on and view.has("seed_buy"):
        engine.execute(ClickMatch("seed_batch_on", dx=80), view)
        view = observe(engine, lambda latest: latest.matches_all(SHOP) and
                       not latest.has("seed_batch_on") and not latest.has("seed_buy"))
        if view is None:
            raise RouteError("未能清空栗栗花小铺已有的批量选购")
    if not view.has("seed_batch_on"):
        engine.execute(ClickMatch("seed_batch_label", dx=97), view)
        view = observe(engine, lambda latest: latest.matches_all(SHOP) and latest.has("seed_batch_on")
                       and not latest.has("seed_buy"))
        if view is None:
            raise RouteError("未能开启空的种子批量选购")
    return view, originally_on


def shop_grid(view):
    # Quest notices can animate over the left columns without scrolling the list.
    return view.frame[283:913:3, 470:805:4].copy()


def collect_seed_batch(engine, view, purchased):
    engine.last_step = "复查栗栗花小铺的常规种子" if purchased else "检查栗栗花小铺种子列表"
    engine.execute(Scroll(690, 700, 12), view)
    engine.wait(.55)
    view = checked_shop(engine)
    selected = set()
    sold_out = set()
    still_live = set()
    stationary_scrolls = 0
    for _ in range(12):
        while True:
            live, unavailable = seed_stock(view)
            sold_out.update(unavailable)
            still_live.update(purchased & live.keys())
            candidate = next((pack for pack in live if pack not in purchased and pack not in selected), None)
            if candidate is None:
                break
            name = PACKS[candidate]
            engine.last_step = f"选择{name}种子至当日限量"
            view = add_seed_pack(engine, view, name, live[candidate])
            selected.add(candidate)
        if len(selected | sold_out) == len(PACKS) or stationary_scrolls >= 2:
            return view, selected, sold_out, still_live
        previous = shop_grid(view)
        engine.execute(Scroll(690, 700, -2), view)
        engine.wait(.55)
        view = checked_shop(engine)
        if np.abs(shop_grid(view).astype(np.int16) - previous).mean() < 2.2:
            stationary_scrolls += 1
        else:
            stationary_scrolls = 0
    raise RouteError("种子商店翻页未完成，已保留画面供检查")


def submit_seed_batch(engine, selected):
    engine.last_step = "提交种子购买并等待获得提示"
    view = observe(engine, lambda latest: latest.matches_all(SHOP) and latest.has("seed_batch_on")
                   and latest.has("seed_buy"))
    if view is None:
        raise RouteError("全部购买按钮不可用，请检查金币余额和选购数量")
    x, y = view.measure("seed_buy").center
    blue, green, red = view.frame[y, x + 80]
    if not (red > 190 and green > 140 and int(red) - int(blue) > 65):
        raise RouteError("全部购买按钮当前不可用，请检查金币余额")
    engine.log(f"确认选中 {len(selected)} 种常规种子的当日剩余限量")
    engine.execute(ClickMatch("seed_buy"), view)
    result = observe(engine, lambda latest: latest.matches_all(RECEIPT), timeout=9)
    if result is None:
        raise RouteError("未确认种子购买结果，请检查金币余额和种子库存后再重试")
    x, y = result.measure("seed_dismiss").center
    engine.execute(Click(x, y + 45), result)
    engine.last_step = "等待商店刷新并确认批量选购已清空"
    view = observe(engine, lambda latest: latest.matches_all(SHOP) and latest.has("seed_batch_on")
                   and not latest.matches_all(RECEIPT) and not latest.has("seed_buy"))
    if view is None:
        raise RouteError("已收到购买回执，未能确认商店刷新，请检查种子库存")
    engine.log(f"已收到 {len(selected)} 种常规种子的购买回执，复查商店是否仍有剩余限量")
    return view


def buy_seeds(engine, view):
    engine.last_step = "确认栗栗花小铺批量购买"
    view, originally_on = reset_batch(engine, view)
    purchased = set()
    rechecked_empty = False
    while True:
        view, selected, sold_out, still_live = collect_seed_batch(engine, view, purchased)
        if selected:
            view = submit_seed_batch(engine, selected)
            purchased.update(selected)
            rechecked_empty = False
            continue
        if view.has("seed_buy"):
            raise RouteError("有未确认的种子选购项，已保留画面供检查")
        unresolved = (PACKS.keys() - purchased - sold_out) | still_live
        if not unresolved or rechecked_empty:
            break
        rechecked_empty = True
        engine.wait(.8)
        view = checked_shop(engine)
    if not originally_on and view.has("seed_batch_on"):
        engine.execute(ClickMatch("seed_batch_on", dx=80), view)
        view = checked_shop(engine)
    engine.last_step = "关闭栗栗花小铺"
    engine.execute(ClickMatch("seed_close"), view)
    if observe(engine, lambda latest: latest.has("seed_home_hud")) is None:
        raise RouteError("未确认已从栗栗花小铺返回家园")
    if unresolved:
        names = "、".join(name for key, name in PACKS.items() if key in unresolved)
        status = "部分完成" if purchased else "待确认"
        return f"{status}：本次已确认购买 {len(purchased)} 种常规种子，复查后仍待核对{names}"
    if purchased:
        return f"完成：已购买 {len(purchased)} 种常规种子的当日剩余限量，复查确认已购齐"
    return "已退出：栗栗花小铺的常规限量种子均已售罄"


def menu_click(button, destination, *, absent=()):
    return Case(("comm_pause", button), (ClickMatch(button, dy=-22), Pause(.8)),
                to=destination, absent=absent)


ENTER = menu_click("seed_enter", "确认进入家园", absent=("seed_leave",))
LEAVE = menu_click("seed_leave", "确认离开家园")
OUTSIDE = tuple(Case(anchors, (Key("esc"), Pause(.7)), to="识别家园出入口", absent=("seed_home_hud",))
                for anchors in EXPLORATION_ANCHORS)
OPEN_PAUSE = (Case(("seed_home_hud",), (Key("esc"), Pause(.7)), to="识别家园出入口"), *OUTSIDE)
ARRIVING = Case(("seed_home_hud",), runner=move_and_buy)
ENTER_PROMPT = Case(("home_travel_prompt", "seed_dialog_confirm"), (ClickMatch("seed_dialog_confirm"),),
                    to="等待家园内出生点")
LEAVE_PROMPT = Case(("seed_leave_question", "seed_dialog_confirm"), (ClickMatch("seed_dialog_confirm"),),
                    to="等待离开家园")

STATES = {
    "检查所在区域": State((ENTER_PROMPT, LEAVE_PROMPT, LEAVE, ENTER, *OPEN_PAUSE), timeout=30),
    "识别家园出入口": State((LEAVE, ENTER, *OPEN_PAUSE)),
    "确认离开家园": State((LEAVE_PROMPT, ENTER, *OUTSIDE, menu_click("seed_leave", "复查是否离开家园")),
                          timeout=45),
    "复查是否离开家园": State((LEAVE_PROMPT, ENTER, *OUTSIDE), timeout=45),
    "等待离开家园": State((ENTER, *OUTSIDE), timeout=45),
    "确认进入家园": State((ENTER_PROMPT, ARRIVING,
                          menu_click("seed_enter", "复查进入家园", absent=("seed_leave",))), timeout=45),
    "复查进入家园": State((ENTER_PROMPT, ARRIVING), timeout=45),
    "等待家园内出生点": State((ARRIVING,), timeout=50),
}

TASKS = (
    Task("home-seed", "家园购买并添加种子", "检查所在区域", STATES, timeout=180,
         hint="若已在家园，先离开再进入。在栗栗花小铺购买常规种子后，前往家园中枢的耕作小屋一键添加。"),
)
