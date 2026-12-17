from functools import lru_cache
from time import monotonic

import cv2
import numpy as np

from commission_catalog import read_line
from engine import ROOT, Case, Click, ClickMatch, Drag, Key, Pause, RouteError, Scroll, State, Task, Template


def asset(name, rect, threshold=0.88, margin=8):
    return Template(f"assets/level/{name}.png", rect, threshold, margin)


TEMPLATES = {
    "level_character_header": asset("character_header", (45, 22, 151, 64), 0.82),
    "level_character_header_bright": asset("character_header_bright", (47, 28, 147, 60), 0.89),
    "level_character_header_dark": asset("character_header_dark", (47, 28, 147, 60), 0.88),
    "level_character_cap_prefix": asset("character_cap_prefix", (1445, 662, 1545, 684), 0.85, 18),
    "level_character_cap_suffix": asset("character_cap_suffix", (1563, 663, 1657, 683), 0.87, 18),
    "level_character_add_all": asset("character_add_all", (1521, 587, 1606, 617), 0.90),
    "level_character_basic_exp": asset("character_basic_exp", (1333, 665, 1411, 737), 0.88),
    "level_character_basic_selected": asset("character_basic_selected", (1338, 675, 1410, 730), 0.87),
    "level_character_one_selected": asset("character_one_selected", (1391, 653, 1408, 668), 0.89, 3),
    "level_character_remove_all": asset("character_remove_all", (1519, 588, 1607, 616), 0.90),
    "level_character_stat_preview": asset("character_stat_preview", (1658, 424, 1683, 545), 0.89, 4),
    "level_character_stat_preview_dark": asset("character_stat_preview_dark", (1658, 424, 1683, 545), 0.88, 4),
    "level_character_cost": asset("character_cost", (1394, 830, 1459, 861), 0.91, 3),
    "level_character_coin": asset("character_coin", (1394, 830, 1426, 860), 0.84, 5),
    **{f"level_character_cost_digit_{n}": asset(f"character_cost_digit_{n}", (0, 0, 11, 17))
       for n in (0, 2)},
    "level_character_confirm": asset("character_confirm", (1602, 825, 1670, 861), 0.875),
    "level_character_success": asset("character_success", (829, 573, 1093, 616), 0.82, 16),
    "level_character_success_dark": asset("character_success_dark", (808, 508, 1120, 570), 0.79, (32, 20)),
    "level_character_result": asset("character_result", (902, 343, 1018, 378), 0.88, 22),
    "level_character_result_attributes": asset("character_result_attributes", (916, 472, 1004, 499), 0.88, 14),
    "level_character_details": asset("character_details", (45, 22, 151, 64), 0.82),
    "level_character_details_live": asset("character_details_live", (47, 26, 150, 61), 0.90),
    "level_character_details_dark": asset("character_details_dark", (47, 28, 148, 60), 0.88),
    "level_character_crisis_notice": Template("assets/level/character_crisis_notice.png",
                                             (102, 622, 224, 642), .80, (12, 10), shape_only=True),
    "level_character_more": asset("character_more", (1677, 680, 1756, 700), 0.88),
    "level_character_plus": asset("character_plus", (1737, 370, 1769, 399), 0.87),
    "level_character_world_icon": asset("character_world_icon", (1841, 34, 1868, 57), 0.84),
    "level_character_pause_label": asset("character_pause_label", (1779, 61, 1812, 81), 0.87),
}


HEADER = "level_character_header"
EMPTY = "level_character_add_all"
MATERIAL = "level_character_basic_exp"
CONFIRM = "level_character_confirm"
CHARACTER_DETAILS_ANCHORS = tuple(
    (title, "level_character_more", "level_character_plus")
    for title in ("level_character_details", "level_character_details_live", "level_character_details_dark")
)
WORLD_ANCHORS = (
    ("login_world_help", "login_world_pet"),
    ("login_world_help", "daily_hud"),
    ("login_world_help", "level_character_world_icon"),
    ("login_world_pet", "daily_hud", "level_character_world_icon"),
)
ROSTER_BOTTOM = 998
ROSTER_SPACING = 88
ROSTER_X = 82
CRISIS_NOTICE = "level_character_crisis_notice"
RING_ANGLE = np.linspace(0, 2 * np.pi, 96, endpoint=False)
RING_ANGLE = RING_ANGLE[np.abs(np.sin(RING_ANGLE)) < .94]
TOP_ARC = np.deg2rad(np.linspace(-122, -58, 43))
CAP = ("level_character_cap_prefix", "level_character_cap_suffix")
UNSELECTED = (EMPTY, MATERIAL, CONFIRM)
UPGRADE_HEADERS = (HEADER, "level_character_header_bright", "level_character_header_dark")
CHARACTER_UPGRADE_ANCHORS = tuple((header, *controls) for header in UPGRADE_HEADERS
                                  for controls in ((CONFIRM,), CAP))
CHARACTER_RESULT_ANCHORS = ("level_character_result", "level_character_result_attributes")
PREVIEW = ("level_character_remove_all", "level_character_coin", CONFIRM)
STAT_PREVIEW_CONTROLS = ("level_character_stat_preview", "level_character_stat_preview_dark")
LEVEL_NUMBER_BOX = (1524, 296, 1603, 340)


def wait_view(engine, predicate, seconds, name=None):
    end = monotonic() + seconds
    while monotonic() < end:
        view = engine.snapshot()
        engine.protect(view)
        if predicate(view):
            return view
        engine.wait(0.20)
    if name is not None:
        raise RouteError(f"未确认{name}，已停止")
    return None


def character_details(view):
    return any(view.matches_all(group) for group in CHARACTER_DETAILS_ANCHORS)


def character_upgrade(view):
    return any(view.has(header) for header in UPGRADE_HEADERS)


def character_preview(view):
    return view.matches_all(PREVIEW) and any(view.has(control) for control in STAT_PREVIEW_CONTROLS)


def roster_rows(view):
    if view.has(CRISIS_NOTICE):
        return ()
    top, left = 82, 30
    area = cv2.cvtColor(view.frame[top:1014, left:130], cv2.COLOR_BGR2GRAY)
    circles = cv2.HoughCircles(cv2.GaussianBlur(area, (5, 5), 1), cv2.HOUGH_GRADIENT,
                               1, 54, param1=85, param2=18, minRadius=26, maxRadius=41)
    if circles is None:
        return ()
    centers = sorted(round(y) + top for x, y, _ in circles[0]
                     if 68 <= x + left <= 96 and 113 <= y + top <= ROSTER_BOTTOM - 28)
    if len(centers) < 2:
        return tuple(centers)
    # Portraits repeat at the same interval even when the list scrolls between rows.
    return tuple(y for y in centers if any(abs(abs(other - y) - ROSTER_SPACING) <= 13
                                           for other in centers))


def roster_visible(view):
    return character_details(view) and bool(roster_rows(view))


def wait_for_roster(engine, predicate, name):
    view = wait_view(engine, lambda candidate: predicate(candidate) or (
        character_details(candidate) and candidate.has(CRISIS_NOTICE)
    ), 4, name)
    if view.has(CRISIS_NOTICE):
        engine.log("等待危机讨伐提示消失，重新核对左侧角色列表")
        return wait_view(engine, predicate, 24, name)
    return view


def clipped_roster_row(view, y):
    if y + ROSTER_SPACING - 37 >= ROSTER_BOTTOM:
        return False
    top = y + ROSTER_SPACING - 43
    crop = view.frame[top:ROSTER_BOTTOM, 39:126]
    hue, saturation, light = cv2.split(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV))
    colored = ((saturation > 50) & (light > 123)
               & (((hue >= 9) & (hue <= 40)) | ((hue >= 94) & (hue <= 165))))
    kernel = np.ones((3, 3), np.uint8)
    outline = (cv2.dilate(colored.astype(np.uint8), kernel) > 0) & (
        cv2.dilate(cv2.Canny(crop, 40, 95), kernel) > 0)
    x = np.rint(ROSTER_X - 39 + 35 * np.cos(TOP_ARC)).astype(int)
    for center in range(39, 48):
        yy = np.rint(center + 34 * np.sin(TOP_ARC)).astype(int)
        visible = yy < outline.shape[0]
        if visible.sum() >= 20 and outline[yy[visible], x[visible]].mean() >= .72:
            return True
    return False


def portrait_image(view, y, margin=0):
    return cv2.cvtColor(view.frame[y - 15 - margin:y + 14 + margin, 66 - margin:98 + margin], cv2.COLOR_BGR2GRAY)


def same_portrait(view, y, portrait, threshold=.91):
    sample = portrait_image(view, y, margin=7)
    return float(cv2.matchTemplate(sample, portrait, cv2.TM_CCOEFF_NORMED).max()) >= threshold


def selected_portrait(view, y):
    if not character_details(view):
        return False
    region = view.frame[y - 55:y + 56, 25:140]
    saturation, light = cv2.split(cv2.cvtColor(region, cv2.COLOR_BGR2HSV))[1:]
    kernel = np.ones((3, 3), np.uint8)
    white = cv2.dilate(((saturation < 72) & (light > 195)).astype(np.uint8), kernel) > 0
    edges = cv2.dilate(cv2.Canny(cv2.cvtColor(region, cv2.COLOR_BGR2GRAY), 30, 75), kernel) > 0
    outline = white & edges
    for offset in (-6, -3, 0, 3, 6):
        x = np.rint(ROSTER_X - 25 + (42 + offset) * np.cos(RING_ANGLE)).astype(int)
        left = x < ROSTER_X - 25
        for center in range(48, 63, 2):
            yy = np.rint(center + (38 + offset) * np.sin(RING_ANGLE)).astype(int)
            if min(outline[yy[left], x[left]].mean(), outline[yy[~left], x[~left]].mean()) >= .66:
                return True
    return False


def choose_role(engine, view, y, portrait):
    for x in (ROSTER_X, ROSTER_X - 12):
        if view.has(CRISIS_NOTICE):
            return None
        if selected_portrait(view, y):
            return view
        if not character_details(view) or not same_portrait(view, y, portrait):
            return None
        engine.execute(Click(x, y), view)
        selected = wait_view(engine, lambda newest: selected_portrait(newest, y), 1.8)
        if selected is not None:
            return selected
        view = wait_view(engine, character_details, 3, "角色详情")
    return None


def roster_matches(view, portraits):
    return bool(portraits) and sum(same_portrait(view, y, face) for y, face in portraits) * 2 >= len(portraits)


def settled_roster(engine):
    portraits = ()

    def stable(view):
        nonlocal portraits
        rows = roster_rows(view) if character_details(view) else ()
        if not rows:
            portraits = ()
            return False
        if roster_matches(view, portraits):
            return True
        portraits = tuple((y, portrait_image(view, y)) for y in rows)
        return False

    # At the end of the list both wheel and drag can briefly displace the portraits before springing back.
    engine.wait(.8)
    return wait_for_roster(engine, stable, "滚动后稳定的角色列表")


def scroll_roster(engine, view, rows, direction, notches):
    if not rows:
        view = wait_for_roster(engine, roster_visible, "左侧角色名单")
        rows = roster_rows(view)
    portraits = tuple((y, portrait_image(view, y)) for y in rows)
    engine.execute(Scroll(90, 667, direction * notches), view)
    settled = settled_roster(engine)
    if not roster_matches(settled, portraits):
        return settled
    start, end = (795, 269) if direction < 0 else (303, 590)
    engine.execute(Drag(ROSTER_X, start, ROSTER_X, end, .35), settled)
    settled = settled_roster(engine)
    return None if roster_matches(settled, portraits) else settled


def finish_at_exploration(engine, anchors, name):
    def world(view):
        return any(view.matches_all(group) for group in anchors)

    view = wait_view(engine, lambda v: world(v) or v.has("comm_pause"), 8, name)
    if not world(view):
        engine.execute(Key("ESC"), view)
        wait_view(engine, world, 8, name)


def close_character(engine, view):
    engine.execute(Key("ESC"), view)
    still_open = wait_view(engine, lambda v: character_details(v) and v.has("home_close"), .8)
    if still_open is not None:
        engine.wait(.5)
        current = engine.snapshot()
        if character_details(current) and current.has("home_close"):
            engine.protect(current)
            engine.execute(ClickMatch("home_close"), current)
    finish_at_exploration(engine, WORLD_ANCHORS, "已退出角色界面")


def number_image(mask):
    ys, xs = np.where(mask)
    region = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return cv2.resize(region.astype(np.uint8) * 255, (15, 21), interpolation=cv2.INTER_LINEAR)


@lru_cache(maxsize=1)
def character_number_templates():
    path = ROOT / "assets" / "1126" / "stamina_digits.png"
    sheet = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_GRAYSCALE)
    digits = {n: (img,) for n, img in enumerate(np.split(sheet, 9, axis=1), 1)}
    for n in (0, 2):
        r = cv2.cvtColor(TEMPLATES[f"level_character_cost_digit_{n}"].image, cv2.COLOR_BGR2GRAY)
        digits[n] = (*digits.get(n, ()), number_image(r < 130))
    return digits


def read_character_number(view, rect, foreground):
    x, y, r, b = rect
    mask = foreground(cv2.cvtColor(view.frame[y:b, x:r], cv2.COLOR_BGR2GRAY))
    cols = np.flatnonzero(mask.sum(axis=0) >= 2)
    if cols.size == 0:
        return None
    value = 0
    for part in np.split(cols, np.flatnonzero(np.diff(cols) > 1) + 1):
        char = mask[:, part]
        if part.size < 3 or char.any(axis=1).sum() < 8:
            return None
        image = number_image(char)
        scores = sorted(((max(cv2.matchTemplate(image, item, cv2.TM_CCOEFF_NORMED)[0, 0]
                              for item in variants), digit)
                         for digit, variants in character_number_templates().items()), reverse=True)
        score, digit = scores[0]
        if score < .70 or score - scores[1][0] < .08:
            return None
        value = 10 * value + digit
    return value


def read_numeric_text(view, rect):
    for height in (32, 48, 64):
        value = read_line(view, rect, height=height)
        if value.isascii() and value.isdecimal():
            return int(value)
    return None


def character_materials_verified(view, count):
    if not character_upgrade(view) or not view.matches_all(PREVIEW) or view.has(EMPTY):
        return False
    if count == 1 and view.matches_all(("level_character_one_selected", "level_character_cost")):
        return True
    quantity_box = (1371, 653, 1413, 673)
    price_box = (1428, 832, 1494, 854)
    quantity = read_character_number(view, quantity_box, lambda gray: gray > 186)
    price = read_character_number(view, price_box, lambda gray: gray < 125)
    return ((quantity == count or read_numeric_text(view, quantity_box) == count)
            and (price == 20 * count or read_numeric_text(view, price_box) == 20 * count))


def material_stock(view):
    rect = (1349, 741, 1393, 763)
    stock = read_character_number(view, rect, lambda gray: gray > 150)
    return stock if stock is not None else read_numeric_text(view, rect)


def add_character_material(engine, view, count):
    tile = MATERIAL if count == 1 else "level_character_basic_selected"
    for dx in (0, -8):
        if not view.has(tile):
            return None
        engine.execute(ClickMatch(tile, dx=dx), view)
        added = wait_view(engine, lambda candidate: character_materials_verified(candidate, count), 2.5)
        if added is not None:
            return added
        # Retry only while the UI still confirms the quantity before this click.
        view = wait_view(engine, lambda candidate: (
            character_upgrade(candidate) and candidate.matches_all(UNSELECTED)
            if count == 1 else character_materials_verified(candidate, count - 1)
        ), 1.2)
        if view is None:
            return None
    return None


def settled_material_preview(engine, count, starting_level):
    previous = None
    stable_since = 0

    def settled(view):
        nonlocal previous, stable_since
        gains_level = None
        if character_materials_verified(view, count):
            shown_level = read_numeric_text(view, LEVEL_NUMBER_BOX) if starting_level else None
            if shown_level is not None:
                if shown_level > starting_level:
                    gains_level = True
            elif character_preview(view):
                gains_level = True
            if (gains_level is None and shown_level in (None, starting_level)
                    and all(view.measure(control).score < .80 for control in STAT_PREVIEW_CONTROLS)):
                gains_level = False
        now = monotonic()
        if gains_level is not previous:
            previous, stable_since = gains_level, now
        return gains_level is not None and now - stable_since >= .8

    view = wait_view(engine, settled, 3.2)
    return view, previous


def coin_balance(view):
    box = (1693, 27, 1795, 53)
    values = {value for threshold in (165, 150)
              if (value := read_character_number(view, box, lambda gray: gray > threshold)) is not None}
    return values.pop() if len(values) == 1 else None


def upgrade_payment_verified(view, old_stock, old_coins, count):
    if old_stock is None or old_coins is None:
        return False
    if not character_upgrade(view) or not view.matches_all((EMPTY, CONFIRM)):
        return False
    if view.has("level_character_one_selected") or character_preview(view):
        return False
    return (material_stock(view) == old_stock - count
            and coin_balance(view) == old_coins - 20 * count)


def character_exit_screen(view):
    if view.matches_all(CHARACTER_RESULT_ANCHORS):
        return "result"
    if character_details(view):
        return "details"
    if character_upgrade(view) and view.has(EMPTY):
        return "upgrade"
    if any(view.matches_all(group) for group in WORLD_ANCHORS) or view.matches_all(
        ("login_world_help", "login_world_pet"),
    ):
        return "world"
    if view.has("comm_pause"):
        return "pause"
    return "unknown"


def leave_confirmed_upgrade(engine, view):
    terminal = ("result", "details", "world", "pause")
    if character_exit_screen(view) not in terminal:
        # Payment is visible briefly before the level-up animation and its modal.
        later = wait_view(engine, lambda v: character_exit_screen(v) in terminal, 2.6)
        view = later if later is not None else engine.snapshot()
    attempts = {}
    for _ in range(7):
        engine.protect(view)
        screen = character_exit_screen(view)
        if screen == "world":
            return
        attempt = attempts.get(screen, 0)
        attempts[screen] = attempt + 1
        if screen == "result" and attempt == 0:
            engine.log("已识别到等级提升与属性变化结算，关闭结果页")
            button = Click(1178, 817)
        elif screen in ("details", "upgrade") and attempt == 1 and view.has("home_close"):
            button = ClickMatch("home_close")
        elif attempt == 0 or (screen == "result" and attempt == 1):
            if screen == "unknown":
                engine.log("已确认升级，等待界面稳定后尝试一次 Esc 返回")
            button = Key("ESC")
        else:
            break
        engine.execute(button, view)
        # Require a verified destination before sending another input.
        changed = wait_view(engine, lambda v: character_exit_screen(v) not in (screen, "unknown"), 2.5)
        view = changed if changed is not None else engine.snapshot()
    raise RouteError("角色已升级，未确认返回探索界面")


def finish_existing_character_result(engine, view):
    leave_confirmed_upgrade(engine, view)
    return "完成：已关闭角色升级结算并返回探索"


def try_character_upgrade(engine, view):
    view = wait_view(engine, lambda v: character_upgrade(v) and
                     (v.matches_all(CAP) or v.matches_all(UNSELECTED)), 5)
    if view is None:
        engine.log("未识别到上限提示或完整的升级材料，检查下一位")
        return "material"
    if view.matches_all(CAP):
        engine.log("该角色受星识等级限制，检查下一位")
        return "cap"
    if not view.matches_all(UNSELECTED) or view.has("level_character_one_selected"):
        return "material"
    if view.has("level_character_remove_all"):
        return "material"
    current = view
    starting_level = read_numeric_text(view, LEVEL_NUMBER_BOX)
    count = 1
    preview = None
    deadline = monotonic() + 40
    while monotonic() < deadline:
        if add_character_material(engine, current, count) is None:
            break
        current, gains_level = settled_material_preview(engine, count, starting_level)
        if current is None:
            break
        if gains_level:
            preview = current
            break
        stock = material_stock(current)
        if stock is not None and count >= stock:
            break
        count += 1
    if preview is None:
        engine.log("基础经验材料数量、费用或等级提升未获确认，检查下一位")
        return "material"
    engine.log(f"已核对最少 {count} 份基础经验材料和 {20 * count} 游戏币")
    old_stock, old_coins = material_stock(preview), coin_balance(preview)
    engine.execute(ClickMatch(CONFIRM), preview)
    engine.log("已提交角色升级，等待成功提示或材料与余额结算")
    outcome = wait_view(engine, lambda v: v.has("level_character_success") or v.has("level_character_success_dark")
                        or v.matches_all(CHARACTER_RESULT_ANCHORS)
                        or upgrade_payment_verified(v, old_stock, old_coins, count),
                        12, "角色升级成功")
    if upgrade_payment_verified(outcome, old_stock, old_coins, count):
        engine.log("已核对材料和游戏币扣除，角色升级已结算")
    leave_confirmed_upgrade(engine, outcome)
    return f"完成：角色已升级，已使用 {count} 份基础经验材料和 {20 * count} 游戏币"


def open_character_upgrade(engine, view):
    for offset in (0, -5):
        engine.execute(ClickMatch("level_character_plus", dx=offset), view)
        opened = wait_view(engine, character_upgrade, 2.0)
        if opened is not None:
            return opened
        view = wait_view(engine, lambda v: character_upgrade(v) or character_details(v), 3)
        if view is None or character_upgrade(view):
            return view
    return None


def character_roster(engine, view):
    outcomes = []
    if character_upgrade(view):
        if view.matches_all(CAP):
            engine.log("当前角色受星识等级限制，返回角色列表")
        engine.execute(Key("ESC"), view)
        view = wait_view(engine, character_details, 8, "角色详情")
    engine.log("滚动角色列表到底部")
    for _ in range(12):
        scrolled = scroll_roster(engine, view, roster_rows(view), -1, 10)
        if scrolled is None:
            view = wait_for_roster(engine, roster_visible, "角色列表底部")
            rows = roster_rows(view)
            if not rows or clipped_roster_row(view, rows[-1]):
                raise RouteError("角色列表下方仍有未完整显示的头像，未能滚动到底部")
            break
        view = scrolled
    else:
        raise RouteError("多次滚动后仍未确认角色列表底部")

    engine.log("已确认角色列表底部，从最下方角色开始")
    checked = []
    for _ in range(12):
        rows = roster_rows(view)
        if not rows:
            view = wait_for_roster(engine, roster_visible, "左侧角色名单")
            rows = roster_rows(view)
        for y in reversed(rows):
            if view.has(CRISIS_NOTICE):
                break
            if any(same_portrait(view, y, face, .95) for face in checked):
                continue
            face = portrait_image(view, y)
            checked.append(face)
            selected = choose_role(engine, view, y, face)
            if selected is None:
                view = wait_view(engine, character_details, 4, "角色详情")
                continue
            upgrade = open_character_upgrade(engine, selected)
            if upgrade is None:
                engine.log("未确认升级面板已打开，检查上一位角色")
                view = wait_view(engine, character_details, 4, "角色详情")
                continue
            outcome = try_character_upgrade(engine, upgrade)
            if outcome.startswith("完成"):
                return outcome
            outcomes.append(outcome)
            back = wait_view(engine, lambda v: character_upgrade(v) or character_details(v), 4, "角色升级界面或详情")
            if character_details(back):
                view = back
            else:
                engine.execute(Key("ESC"), back)
                view = wait_view(engine, character_details, 8, "角色详情")
        if view.has(CRISIS_NOTICE):
            continue
        previous = scroll_roster(engine, view, roster_rows(view), 1, 3)
        if previous is None:
            view = wait_view(engine, character_details, 3, "角色详情")
            break
        view = previous
    close_character(engine, view)
    if outcomes and all(outcome == "cap" for outcome in outcomes):
        return "跳过：已核对的角色均受星识等级限制，已退出角色页"
    return "跳过：未找到可确认最低材料用量的角色升级，已退出角色页"


OPEN_UPGRADE = tuple(Case(anchors, runner=character_roster) for anchors in CHARACTER_DETAILS_ANCHORS)

STATES = {
    "识别所选角色的升级页": State((
        Case(CHARACTER_RESULT_ANCHORS, runner=finish_existing_character_result),
        *(Case(anchors, runner=character_roster) for anchors in CHARACTER_UPGRADE_ANCHORS),
        *OPEN_UPGRADE,
        Case(("comm_pause", "level_character_pause_label"),
             (ClickMatch("level_character_pause_label", dy=-29),), to="确认角色菜单已打开"),
        *(Case(anchors, (Key("C"), Pause(1.7)), to="检查角色快捷键")
          for anchors in WORLD_ANCHORS),
    )),
    "检查角色快捷键": State((
        *OPEN_UPGRADE,
        *(Case(anchors, (ClickMatch("level_character_world_icon", modifiers=("alt",)),), to="确认角色菜单已打开")
          for anchors in (("login_world_help", "level_character_world_icon"),
                          ("login_world_pet", "level_character_world_icon"))),
        *(Case(anchors, (Key("C"),), to="确认角色菜单已打开") for anchors in WORLD_ANCHORS),
    )),
    "确认角色菜单已打开": State(OPEN_UPGRADE),
}


TASKS = (Task(
    "character-level", "提升 1 次角色等级", "识别所选角色的升级页", STATES, timeout=48,
    hint="滚动到角色列表底部，从最下方的角色开始检查。基础经验材料逐个添加，确认最少用量、费用和升级预览后提交。",
),)
