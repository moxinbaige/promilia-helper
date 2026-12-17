from dataclasses import replace
import cv2
import numpy as np

from commission_catalog import read_line, recognize
from engine import Case, Click, ClickMatch, Key, Pause, State, Task, Template
from routes_level import CHARACTER_DETAILS_ANCHORS, finish_at_exploration, wait_view


def template(name, rect, threshold=0.84, margin=14):
    return Template(f"assets/home/{name}.png", rect, threshold, margin)


TEMPLATES = {
    "home_field": template("home_field", (1745, 683, 1865, 709), 0.78, (15, 49)),
    "crop_harvest": template("crop_harvest", (1156, 552, 1250, 581), 0.83, 8),
    "crop_sow": template("crop_sow", (1156, 552, 1250, 581), 0.83, 8),
    "crop_water": template("crop_water", (1156, 552, 1250, 581), 0.83, 8),
    "crop_sprout": template("crop_sprout", (1300, 449, 1374, 475), 0.90, 10),
    "crop_sprout_flash": template("crop_sprout_flash", (1300, 449, 1374, 475), 0.90, 10),
    "cook_interact": template("cook_interact", (1202, 551, 1269, 581), 0.86, 8),
    "stone_interact": template("stone_interact", (1202, 551, 1287, 581), 0.86, 8),
    "craft_collect": template("craft_collect14", (1154, 551, 1249, 580), 0.87, (7, 7)),
    "craft_cook_list": template("craft_cook_list14", (1202, 600, 1270, 631), 0.76, (6, 7)),
    "craft_stone_list": template("craft_stone_list14", (1202, 600, 1289, 631), 0.86, (6, 7)),
    "craft_cook_active_middle": template("craft_cook_active_middle14", (1142, 597, 1271, 631), 0.90, (6, 7)),
    "cook_menu": template("cook_menu", (103, 208, 198, 243), 0.83),
    "stone_menu": template("stone_menu", (101, 208, 225, 243), 0.83),
    "cook_recipe": template("cook_recipe", (1266, 239, 1458, 273), 0.91),
    "stone_recipe": template("stone_recipe", (1266, 239, 1435, 273), 0.91),
    "craft_empty": template("craft_empty", (299, 573, 374, 611), 0.90),
    "craft_quantity": template("craft_quantity", (1453, 773, 1483, 801), 0.90, (10, 17)),
    "craft_start": template("craft_start", (1524, 849, 1634, 889), 0.90),
    "cook_queued": template("cook_queued", (213, 575, 291, 630), 0.86),
    "cook_ready": template("craft_cook_ready14", (303, 592, 412, 623), 0.88, (8, 8)),
    "cook_empty_second": template("craft_cook_empty_second14", (300, 664, 380, 700), 0.90, (8, 10)),
    "cook_queued_second": template("craft_cook_queued_second14", (212, 648, 293, 721), 0.86, (8, 8)),
    "stone_queued": template("stone_queued", (214, 561, 290, 628), 0.86),
    "home_close": template("home_close", (1846, 20, 1893, 62), 0.81),
    "pet_house_menu": template("pet_house_menu", (91, 27, 200, 61), 0.85),
    "pet_house_feed": template("pet_house_feed", (1500, 987, 1565, 1023), 0.88),
    "pet_house_feed_hover": template("pet_house_feed_hover29", (1500, 987, 1565, 1023), 0.88),
    "pet_house_feed_split": template("pet_house_feed_split", (1694, 989, 1748, 1021), 0.85, (16, 26)),
    "pet_house_close_hover": template("pet_house_close_hover", (1844, 20, 1892, 43), 0.84, 10),
    "pet_house_close_glow": template("pet_house_close_glow", (1844, 20, 1892, 43), 0.88, 10),
    "pet_house_next": template("pet_house_next", (1065, 489, 1105, 519), 0.80, 16),
    "pet_house_previous": template("pet_house_previous", (45, 488, 84, 517), 0.80, 16),
    "pet_house_key_left": template("pet_house_key_left", (48, 531, 74, 558), 0.87, 9),
    "pet_house_key_right": template("pet_house_key_right", (1080, 531, 1106, 558), 0.87, 9),
    "pet_roster_label": template("pet_roster_label", (110, 998, 257, 1030), 0.73, (12, 35)),
    "pet_low_level_one": template("pet_low_level_one", (1494, 192, 1531, 212), 0.88, 8),
    "pet_level_fraction_30": template("pet_level_fraction_30", (1511, 191, 1533, 213), 0.74, (21, 9)),
    "pet_level_fraction_50": template("pet_level_fraction_50", (1511, 191, 1533, 213), 0.74, (21, 9)),
    **{f"pet_level_digit_{n}": template(f"pet_level_digit_{n}", (0, 0, 13, 18))
       for n in (0, 1, 2, 3, 8, 9)},
    "pet_house_tutorial": template("pet_house_tutorial", (842, 169, 975, 205), 0.89, 15),
    "pet_pause_label": template("pet_pause_label", (1715, 60, 1749, 81), 0.88, 10),
    "pet_feed_menu": template("pet_feed_menu", (91, 27, 200, 61), 0.84),
    "pet_feed_menu_ice": Template("assets/home/pet_feed_menu_ice.png", (91, 27, 200, 61), 0.84, 14, shape_only=True),
    "pet_feed_button": template("pet_feed_button", (1520, 858, 1580, 895), 0.90),
    "pet_feed_button_hover": template("pet_feed_button_hover", (1520, 858, 1580, 895), 0.84, 10),
    "pet_feed_button_forest": template("pet_feed_button_forest", (1520, 858, 1580, 895), 0.88, 10),
    "pet_feed_button_text": Template("assets/home/pet_feed_button.png", (1520, 858, 1580, 895), 0.86, 10, shape_only=True),
    "pet_feed_confirm": template("pet_feed_confirm", (1493, 857, 1608, 896), 0.90),
    "pet_feed_confirm_hover": template("pet_feed_confirm_hover29", (1493, 857, 1608, 896), 0.88, 10),
    "pet_exp_panel": template("pet_exp_panel", (122, 112, 197, 137), 0.83),
    "pet_exp_fruit": template("pet_exp_fruit", (128, 167, 288, 235), 0.90),
    "pet_exp_fruit_100_icon": template("pet_exp_fruit_100_icon", (342, 163, 405, 221), 0.89, 10),
    "pet_exp_fruit_500": template("pet_exp_fruit_500", (673, 166, 733, 221), 0.88, 10),
    "pet_exp_fruit_2000": template("pet_exp_fruit_2000", (129, 307, 288, 366), 0.88),
    "pet_exp_fruit_5000": template("pet_exp_fruit_5000", (459, 307, 617, 366), 0.88),
    "pet_one_fruit": template("pet_one_fruit", (396, 154, 409, 169), 0.85, 7),
    "pet_one_fruit_wide": template("pet_one_fruit29", (388, 151, 416, 170), 0.88, 8),
    "pet_feed_gain100": template("pet_feed_gain10029", (1310, 317, 1382, 343), 0.87, (8, 12)),
    **{f"pet_feed_digit{n}": template(f"pet_feed_digit{n}", (0, 0, 30 if n else 28, 36))
       for n in (0, 1, 8, 9)},
    **{f"pet_feed_digit{name}": template(f"pet_feed_digit{name}", (0, 0, 30, 36))
       for name in ("1_gold", "1_wide", "9_gold", "9_video")},
    "pet_feed_back": template("pet_feed_back", (1846, 20, 1894, 62), 0.81),
    "pet_feed_back_hover": template("pet_feed_back_hover29", (1846, 20, 1894, 62), 0.83),
    "duel_menu": template("duel_menu", (48, 25, 200, 63), 0.84),
    "duel_start": template("duel_start", (910, 1009, 1017, 1041), 0.90),
    "duel_missing_team": template("duel_missing_team", (838, 1010, 1083, 1042), 0.87),
    "duel_first": template("duel_first", (876, 996, 1047, 1032), 0.89),
    "duel_battle": template("duel_battle", (1776, 16, 1897, 67), 0.79),
    "duel_defeat": template("duel_defeat", (720, 294, 1200, 361), 0.85, (12, 16)),
    "duel_exit": template("duel_exit", (754, 754, 846, 792), 0.87),
    "duel_victory": template("duel_victory", (1318, 122, 1586, 178), 0.82, (18, 15)),
}


PET_WORLD_ANCHORS = tuple(
    (marker, "daily_hud", "login_world_pet")
    for marker in ("login_world_help", "level_character_world_icon")
)
OPEN_PET_HOUSE = tuple(
    Case(anchors, (Key("P"), Pause(1.7)), to="检查奇波快捷键")
    for anchors in PET_WORLD_ANCHORS
)
PET_TUTORIAL = Case(
    ("pet_house_menu", "pet_house_tutorial"),
    result="跳过：请先在游戏内完成奇波小屋引导",
)
PET_HOUSE_VISIBLE = Case(("pet_house_menu",), (Pause(1.2),), to="核对奇波小屋")
DEFAULT_PET_LEVEL_LIMIT = 19
PET_HOUSE_COUNT = 20
PET_HOUSE_TABS = (
    ("pet_house_key_right", "D", "pet_house_next"),
    ("pet_house_key_left", "A", "pet_house_previous"),
)
PET_HOUSE_SLOTS = tuple((x, y) for y in range(248, 833, 146) for x in range(168, 974, 161))
PET_FEED_MENUS = ("pet_feed_menu", "pet_feed_menu_ice")
PET_FEED_BACK_CONTROLS = ("pet_feed_back", "pet_feed_back_hover")
PET_FEED_OPEN_CONTROLS = ("pet_feed_button", "pet_feed_button_hover", "pet_feed_button_forest", "pet_feed_button_text")
PET_FEED_CONFIRM_CONTROLS = ("pet_feed_confirm", "pet_feed_confirm_hover")
PET_FRUIT_TILES = ((110, 153), (440, 153), (110, 287), (440, 287), (110, 463), (440, 463))
PET_EXP_FRUITS = (
    ("淡味星语果", ("pet_exp_fruit", "pet_exp_fruit_100_icon"), 100),
    ("微甜星语果", ("pet_exp_fruit_500",), 500),
    ("清甜星语果", ("pet_exp_fruit_2000",), 2000),
    ("甘甜星语果", ("pet_exp_fruit_5000",), 5000),
)
PET_FRUIT_MIN_STOCK = 200


def pet_house_controls_visible(vision):
    # The title still matches while dimmed by the tutorial overlay.
    x, y = vision.measure("pet_house_menu").center
    title = vision.frame[y - 17:y + 17, x - 50:x + 50]
    return (title.max(axis=2) > 220).mean() >= 0.08


def pet_roster_visible(view):
    return (view.has("pet_house_menu") and pet_house_controls_visible(view)
            and (view.has("pet_roster_label") or pet_feed_control(view) is not None))


def pet_house_number(view):
    if not pet_roster_visible(view) or not view.has("pet_roster_label"):
        return None
    x, y = view.measure("pet_roster_label").center
    number = read_line(view, (x - 70, y - 16, x - 32, y + 15))
    if len(number) == 2 and number.isascii() and number.isdecimal() and 1 <= int(number) <= PET_HOUSE_COUNT:
        return int(number)
    return None


def change_pet_house(engine, view, number, direction):
    keycap, key, arrow = PET_HOUSE_TABS[direction]
    for control, action in ((keycap, Key(key)), (arrow, ClickMatch(arrow))):
        if not view.has(control):
            continue
        engine.execute(action, view)
        changed = wait_view(engine, lambda v: pet_house_number(v) not in (None, number), 3)
        if changed is not None:
            new_number = pet_house_number(changed)
            # The number updates before the new house's cards and feed controls finish loading.
            engine.wait(.65)
            settled = wait_view(engine, lambda v: pet_house_number(v) == new_number, 4)
            if settled is not None:
                return settled
        view = wait_view(engine, lambda v: pet_house_number(v) == number, 2, "当前奇波小屋编号")
    return None


def pet_occupied(view, x, y):
    badge = view.frame[y - 8:y + 8, x - 19:x + 45]
    return (badge.max(axis=2) < 130).mean() > 0.24


def pet_selection(view):
    return cv2.cvtColor(view.frame[152:216, 1270:1560], cv2.COLOR_BGR2GRAY)


def pet_similarity(left, right):
    return cv2.matchTemplate(left, right, cv2.TM_CCOEFF_NORMED)[0, 0]


def pet_feed_control(view):
    return next((key for key in ("pet_house_feed_split", "pet_house_feed", "pet_house_feed_hover")
                 if view.has(key)), None)


def pet_number_glyph(mask):
    ys, xs = np.where(mask)
    if xs.size == 0:
        return None
    cropped = mask[ys.min():ys.max() + 1, xs.min():xs.max() + 1]
    return cv2.resize(cropped.astype(np.uint8) * 255, (12, 18), interpolation=cv2.INTER_LINEAR)


def number_text(text):
    return int(text) if text.isascii() and text.isdecimal() else None


def pet_level_bounds(view):
    number = number_text(read_line(view, (1476, 191, 1513, 213)))
    if number is not None and 1 <= number <= 60:
        return number, number
    if view.has("pet_low_level_one"):
        return (1, 1)
    ratio = max(("pet_level_fraction_30", "pet_level_fraction_50"), key=lambda key: view.measure(key).score)
    if not view.has(ratio):
        return None
    x, y = view.measure(ratio).center
    gray = cv2.cvtColor(view.frame[y - 7:y + 8, x - 42:x - 11], cv2.COLOR_BGR2GRAY)
    if (gray < 145).mean() < .50:
        return None
    mask = gray > 165
    columns = np.flatnonzero(mask.any(axis=0))
    if columns.size < 5 or columns[-1] < 24:
        return None
    parts = np.split(columns, np.flatnonzero(np.diff(columns) > 1) + 1)
    if len(parts) not in (1, 2) or any(not 5 <= part.size <= 13 for part in parts):
        return None
    known = {
        n: pet_number_glyph(cv2.cvtColor(view.templates[f"pet_level_digit_{n}"].image,
                                       cv2.COLOR_BGR2GRAY) > 165)
        for n in (0, 1, 2, 3, 8, 9)
    }
    minimum = maximum = 0
    for i, part in enumerate(parts):
        shape = pet_number_glyph(mask[:, part])
        scores = sorted(((pet_similarity(shape, glyph), n) for n, glyph in known.items()), reverse=True)
        score, digit = scores[0]
        if score >= .76 and score - scores[1][0] >= .065 and (digit != 0 or i != 0):
            low = high = digit
        else:
            low, high = (1 if i == 0 else 0), 9
        minimum = 10 * minimum + low
        maximum = 10 * maximum + high
    return (minimum, maximum)


def pet_selected_fruits(view):
    return tuple(index for index, (x, y) in enumerate(PET_FRUIT_TILES)
                 if (view.frame[y + 3:y + 14, x + 95:x + 230].max(axis=2) < 92).mean() > .70)


def pet_feed_profile(view):
    return (any(view.has(name) for name in PET_FEED_MENUS) and not view.has("pet_exp_panel")
            and any(view.has(name) for name in (*PET_FEED_OPEN_CONTROLS, *PET_FEED_BACK_CONTROLS)))


def pet_open_fruit_control(view):
    if pet_feed_profile(view):
        return next((name for name in PET_FEED_OPEN_CONTROLS if view.has(name)), None)
    return None


def pet_back_control(view):
    return next((name for name in PET_FEED_BACK_CONTROLS if view.has(name)), None)


def pet_confirm_control(view):
    return next((name for name in PET_FEED_CONFIRM_CONTROLS if view.has(name)), None)


def pet_feed_name(view):
    return cv2.cvtColor(view.frame[223:257, 1412:1555], cv2.COLOR_BGR2GRAY)


def pet_level_mask(pixels, preview=False):
    blue, green, red = np.moveaxis(pixels.astype(np.int16), 2, 0)
    if preview:
        return (red >= 125) & (red - blue >= 45) & (green - blue >= 30)
    return (red < 168) & (blue - red >= 12)


def pet_feed_level(view, preview=False):
    mask = pet_level_mask(view.frame[215:253, 1304:1380], preview)
    ys, xs = np.where(mask)
    if not xs.size:
        return None
    width = int(np.ptp(xs)) + 1
    height = int(np.ptp(ys)) + 1
    if not 8 <= width <= 66 or not 21 <= height <= 35:
        return None
    return width, pet_number_glyph(mask)


def pet_feed_level_number(view, preview=False):
    area = view.frame[215:253, 1304:1367]
    pixels = pet_level_mask(area, preview)
    if pixels.sum() >= 16:
        number = number_text(read_line(view, (1304, 215, 1367, 253)))
        if number is not None and 1 <= number <= 60:
            return number
    mask = pet_level_mask(view.frame[215:253, 1304:1380], preview)
    columns = np.flatnonzero(mask.sum(axis=0) >= 2)
    if not columns.size or pet_feed_level(view, preview) is None:
        return None
    parts = np.split(columns, np.flatnonzero(np.diff(columns) > 1) + 1)
    if len(parts) > 2:
        return None
    refs = {}
    for n, suffixes in ((0, ("",)), (1, ("", "_gold", "_wide")),
                        (8, ("",)), (9, ("", "_gold", "_video"))):
        variants = []
        for suffix in suffixes:
            source = view.templates[f"pet_feed_digit{n}{suffix}"].image
            pixels = pet_level_mask(source, suffix == "_gold")
            populated = np.flatnonzero(pixels.sum(axis=0) >= 2)
            if populated.size:
                variants.append(pet_number_glyph(pixels[:, populated]))
        refs[n] = variants
    value = 0
    for part in parts:
        glyph = pet_number_glyph(mask[:, part])
        scores = sorted(((max(pet_similarity(glyph, ref) for ref in variants), n)
                         for n, variants in refs.items() if variants), reverse=True)
        score, digit = scores[0]
        if score < .82 or score - scores[1][0] < .08:
            return None
        value = 10 * value + digit
    return value or None


def pet_fruit_stock(view, slot):
    x, y = PET_FRUIT_TILES[slot]
    if slot >= 2:
        y += 2
    rect = x + 13, y + 84, x + 69, y + 103
    x1, y1, x2, y2 = rect
    badge = view.frame[y1:y2, x1:x2]
    gray = cv2.cvtColor(badge, cv2.COLOR_BGR2GRAY)
    # The inventory bar's translucent background changes with the scene.
    contrast = np.clip((gray.astype(np.float32) - 125) * 2.3, 0, 255).astype(np.uint8)
    enhanced = cv2.cvtColor(contrast, cv2.COLOR_GRAY2BGR)
    readings = tuple(number for word in (read_line(view, rect), read_line(view, rect, 40),
                                           recognize(enhanced, 32))
                     if word[:1] in ("x", "X", "×") and (number := number_text(word[1:])) is not None)
    if len(readings) >= 2 and all(n == readings[0] for n in readings):
        return readings[0]
    return None


def pet_one_selected_fruit(view, slot, experience):
    if pet_selected_fruits(view) != (slot,) or not view.has("pet_exp_panel"):
        return False
    x, y = PET_FRUIT_TILES[slot]
    quantity = read_line(view, (x + 278, y, x + 309, y + 23))
    if not quantity and slot == 0 and any(view.has(name) for name in ("pet_one_fruit", "pet_one_fruit_wide")):
        quantity = "1"
    gain = read_line(view, (1306, 319, 1390, 343))
    return quantity == "1" and (gain == f"+{experience}" or
                               (experience == 100 and view.has("pet_feed_gain100")))


def back_from_pet_feed(engine, view, destination, name):
    if destination(view):
        return view
    in_picker = view.has("pet_exp_panel")
    control = pet_back_control(view)
    if control is not None:
        engine.execute(ClickMatch(control), view)
    elif in_picker or pet_feed_profile(view):
        engine.execute(Key("ESC"), view)
    current = wait_view(engine, destination, 2)
    if current is not None:
        return current
    unchanged = wait_view(engine, lambda v: v.has("pet_exp_panel") if in_picker else pet_feed_profile(v), 1.2)
    if unchanged is not None:
        retry = pet_back_control(unchanged)
        if retry is not None:
            engine.execute(ClickMatch(retry, dx=-6), unchanged)
        elif control is not None:
            engine.execute(Key("ESC"), unchanged)
    return wait_view(engine, destination, 5, name)


def open_pet_feed_panel(engine, view, button, destination, starting_panel):
    for _ in range(2):
        control = button(view)
        if control is None:
            break
        engine.execute(ClickMatch(control), view)
        next_view = wait_view(engine, destination, 5)
        if next_view is not None:
            return next_view
        view = wait_view(engine, starting_panel, 2)
        if view is None:
            break
    return None


def feed_low_pet(engine, view, same_house, bounds, limit):
    profile = open_pet_feed_panel(engine, view, pet_feed_control, pet_feed_profile, same_house)
    if profile is None:
        return None
    subject = pet_feed_name(profile)
    initial_level = pet_feed_level_number(profile)
    if initial_level is None or not bounds[0] <= initial_level <= min(bounds[1], limit):
        return None

    def same_subject(candidate):
        return pet_similarity(subject, pet_feed_name(candidate)) >= .86

    def picker_ready(candidate):
        return (candidate.has("pet_exp_panel") and same_subject(candidate)
                and not pet_selected_fruits(candidate))

    picker = open_pet_feed_panel(engine, profile, pet_open_fruit_control, picker_ready, pet_feed_profile)
    if picker is None:
        return None
    engine.wait(.55)
    picker = wait_view(engine, picker_ready, 4, "未选择果实的奇波喂食面板")
    for index, (name, controls, experience) in enumerate(PET_EXP_FRUITS):
        control = next((candidate for candidate in controls if picker.has(candidate)), None)
        stock = pet_fruit_stock(picker, index) if control is not None else None
        if stock is None or stock <= PET_FRUIT_MIN_STOCK:
            continue

        def upgraded_preview(candidate):
            if not (same_subject(candidate) and pet_confirm_control(candidate)
                    and pet_one_selected_fruit(candidate, index, experience)):
                return False
            level = pet_feed_level_number(candidate, preview=True)
            return level is not None and level > initial_level

        engine.log(f"核对{name}库存 {stock} 个，预览喂食 1 个")
        engine.execute(ClickMatch(control), picker)
        engine.wait(.9)
        preview = wait_view(engine, upgraded_preview, 2.5)
        if preview is not None:
            expected = pet_feed_level_number(preview, preview=True)
            engine.wait(.45)
            preview = wait_view(engine, lambda v: upgraded_preview(v)
                                and pet_feed_level_number(v, preview=True) == expected, 2)
        if preview is not None:
            engine.execute(ClickMatch(pet_confirm_control(preview)), preview)
            wait_view(engine, lambda v: pet_feed_profile(v) and same_subject(v)
                      and pet_feed_level_number(v) == expected, 10, "同一只奇波的喂食升级结果")
            engine.log(f"已确认奇波使用 1 个{name}后由 {initial_level} 级升至 {expected} 级")
            return name

        current = wait_view(engine, lambda v: v.has("pet_exp_panel") or pet_feed_profile(v) or same_house(v),
                            3, "奇波喂食选材、详情或小屋")
        if picker_ready(current):
            picker = current
            continue
        profile = back_from_pet_feed(engine, current, lambda v: pet_feed_profile(v) or same_house(v),
                                     "奇波喂食详情或小屋")
        if same_house(profile):
            return None
        picker = open_pet_feed_panel(engine, profile, pet_open_fruit_control, picker_ready, pet_feed_profile)
        if picker is None:
            return None
        engine.wait(.55)
        picker = wait_view(engine, picker_ready, 4, "未选择果实的奇波喂食面板")
    return None


def feed_from_pet_house(engine, view, number, limit):
    tried = []
    slots = tuple(slot for slot in PET_HOUSE_SLOTS if pet_occupied(view, *slot))

    def same_house(candidate):
        return pet_house_number(candidate) == number

    for slot in ((None, *reversed(slots)) if slots else ()):
        signature = pet_selection(view)
        if slot is not None:
            x, y = slot
            engine.execute(Click(x, y - 37), view)
            updated = wait_view(engine, lambda v: pet_feed_control(v)
                                and pet_similarity(signature, pet_selection(v)) < .95 and same_house(v), 1.5)
            view = updated or wait_view(engine, same_house, 3, f"第 {number:02d} 间奇波小屋")
            signature = pet_selection(view)
        bounds = pet_level_bounds(view)
        if (bounds is None or bounds[1] > limit or not pet_feed_control(view)
                or any(pet_similarity(signature, old) > .99 for old in tried)):
            continue
        tried.append(signature)
        engine.log("核对当前奇波等级，并检查库存充足的经验果是否可以升级")
        fruit = feed_low_pet(engine, view, same_house, bounds, limit)
        if fruit is not None:
            feeding = wait_view(engine, pet_feed_profile, 5, "奇波喂食")
            return finish_pet_feed(engine, feeding, fruit), view
        view = wait_view(engine, lambda v: same_house(v) or pet_feed_profile(v) or v.has("pet_exp_panel"),
                         5, "奇波小屋或喂食界面")
        if view.has("pet_exp_panel"):
            view = back_from_pet_feed(engine, view, lambda v: pet_feed_profile(v) or same_house(v),
                                      "奇波喂食详情或小屋")
        view = back_from_pet_feed(engine, view, same_house, f"第 {number:02d} 间奇波小屋")
    return None, view


def pet_roster(engine, view, limit=DEFAULT_PET_LEVEL_LIMIT):
    view = wait_view(engine, pet_house_number, 5, "奇波小屋编号")
    direction = 0 if any(pet_occupied(view, *slot) for slot in PET_HOUSE_SLOTS) else 1
    visited = set()
    attempted = set()
    while True:
        number = pet_house_number(view)
        if number not in visited:
            visited.add(number)
            engine.log(f"核对第 {number:02d} 间奇波小屋")
            result, view = feed_from_pet_house(engine, view, number, limit)
            if result is not None:
                return result
            engine.log(f"第 {number:02d} 间小屋无符合条件的奇波")
        if len(visited) == PET_HOUSE_COUNT:
            break
        for next_direction in (direction, 1 - direction):
            edge = (number, next_direction)
            if edge in attempted:
                continue
            attempted.add(edge)
            changed = change_pet_house(engine, view, number, next_direction)
            if changed is not None:
                view = changed
                direction = next_direction
                break
        else:
            break
    close_pet_house(engine, view)
    return f"跳过：已检查 {len(visited)} 间小屋，未找到不超过 {limit} 级且可用库存超过 200 的经验果升级的奇波"


def close_pet_house(engine, view):
    close_names = ("home_close", "pet_house_close_hover", "pet_house_close_glow")
    if view is None or not any(view.has(name) for name in close_names):
        view = wait_view(engine, lambda v: pet_roster_visible(v)
                         and any(v.has(name) for name in close_names), 4, "奇波小屋关闭按钮")
    close = next(name for name in close_names if view.has(name))
    engine.execute(ClickMatch(close, dy=0 if close == "home_close" else 8), view)
    engine.wait(.9)
    current = engine.snapshot()
    engine.protect(current)
    if pet_roster_visible(current):
        retry = next((name for name in close_names if current.has(name)), None)
        if retry:
            engine.execute(ClickMatch(retry, dx=-5, dy=0 if retry == "home_close" else 8), current)
    finish_at_exploration(engine, PET_WORLD_ANCHORS, "已退出奇波小屋")


def with_pet_level_limit(task, limit):
    if type(limit) is not int or not 1 <= limit <= DEFAULT_PET_LEVEL_LIMIT:
        raise ValueError(f"奇波等级上限需是 1 至 {DEFAULT_PET_LEVEL_LIMIT} 的整数")
    if task.id != "pet-level":
        return task
    states = task.states.copy()
    roster = states["核对奇波小屋"]
    states["核对奇波小屋"] = replace(roster, cases=tuple(
        replace(case, runner=lambda engine, view: pet_roster(engine, view, limit))
        if case.runner is pet_roster else case for case in roster.cases))
    return replace(task, states=states)


def leave_pet_feed(engine, view):
    if view.has("pet_exp_panel"):
        view = back_from_pet_feed(engine, view, pet_feed_profile, "奇波喂食选材已关闭")
    house = back_from_pet_feed(engine, view, pet_roster_visible, "奇波小屋")
    close_pet_house(engine, house)


def finish_pet_feed(engine, view, fruit):
    leave_pet_feed(engine, view)
    return f"完成：已核对喂食 1 个{fruit}后升级，并返回探索"


CRAFT_STATIONS = (
    Case(("home_field", "cook_interact"), (Key("F"),), to="确认烹饪配方", absent=("craft_collect",)),
    Case(("home_field", "craft_cook_active_middle"), (Key("F"),), to="确认烹饪配方"),
    Case(("home_field", "stone_interact"), (Key("F"),), to="确认制造配方", absent=("craft_collect",)),
)


TASKS = (
    Task(
        "home-plot", "家园田地（收获、播种、浇水）", "识别田地交互",
        {
            "识别田地交互": State((
                Case(("home_field", "crop_harvest"), (Key("F"),), to="收获后等候播种"),
                Case(("home_field", "crop_sow"), (Key("F"),), to="等候浇水提示"),
                Case(("home_field", "crop_water"), (Key("F"),), to="确认作物幼苗"),
            ), timeout=8),
            "收获后等候播种": State((
                Case(("home_field", "crop_sow"), (Key("F"),), to="等候浇水提示"),
            ), timeout=12),
            "等候浇水提示": State((
                Case(("home_field", "crop_water"), (Key("F"),), to="确认作物幼苗"),
            ), timeout=10),
            "确认作物幼苗": State((
                Case(
                    ("home_field", "crop_sprout"),
                    result="完成：田地已浇水，作物进入幼苗阶段",
                    absent=("crop_harvest", "crop_water"),
                ),
                Case(
                    ("home_field", "crop_sprout_flash"),
                    result="完成：田地已浇水，作物进入幼苗阶段",
                    absent=("crop_harvest", "crop_water"),
                ),
            ), timeout=12),
        },
        timeout=45,
        hint="用 WASD 走到田地旁，出现收获、播种或浇水提示后开始。重种前请备好并选中种子。",
    ),
    Task(
        "home-craft", "家园制造或烹饪一次", "识别家园工作台",
        {
            "识别家园工作台": State((
                Case(("cook_menu",), to="确认烹饪配方"),
                Case(("stone_menu",), to="确认制造配方"),
                *CRAFT_STATIONS,
                Case(("home_field", "craft_collect", "craft_cook_list"), (Key("F"),), to="确认已收取并显示工作台"),
                Case(("home_field", "craft_collect", "craft_stone_list"), (Key("F"),), to="确认已收取并显示工作台"),
            ), timeout=8),
            "确认已收取并显示工作台": State(CRAFT_STATIONS),
            "确认烹饪配方": State((
                Case(
                    ("cook_menu", "cook_recipe", "craft_empty", "craft_quantity", "craft_start"),
                    (ClickMatch("craft_start"),),
                    to="核对烹饪队列",
                ),
                Case(("cook_menu", "cook_queued"), result="跳过：小份波波饼已在第一生产槽"),
                Case(("cook_menu", "cook_recipe", "cook_ready", "cook_queued_second"),
                     result="跳过：第二烹饪槽已在生产"),
                Case(
                    ("cook_menu", "cook_recipe", "cook_ready", "cook_empty_second", "craft_quantity", "craft_start"),
                    (ClickMatch("craft_start"),),
                    to="核对第二烹饪槽",
                ),
            )),
            "确认制造配方": State((
                Case(
                    ("stone_menu", "stone_recipe", "craft_empty", "craft_quantity", "craft_start"),
                    (ClickMatch("craft_start"),),
                    to="核对制造队列",
                ),
                Case(("stone_menu", "stone_queued"), result="跳过：普通的星结卡已在第一生产槽"),
            )),
            "核对烹饪队列": State((
                Case(
                    ("cook_menu", "cook_queued", "home_close"), (ClickMatch("home_close"),),
                    to="确认已退出烹饪锅",
                ),
            ), timeout=6),
            "核对制造队列": State((
                Case(
                    ("stone_menu", "stone_queued", "home_close"), (ClickMatch("home_close"),),
                    to="确认已退出共鸣石台",
                ),
            ), timeout=6),
            "核对第二烹饪槽": State((
                Case(("cook_menu", "cook_queued_second", "home_close"), (ClickMatch("home_close"),),
                     to="确认已退出烹饪锅"),
            ), timeout=6),
            "确认已退出烹饪锅": State((
                Case(("home_field",), result="完成：1 份普通小份波波饼已加入生产队列"),
            ), timeout=6),
            "确认已退出共鸣石台": State((
                Case(("home_field",), result="完成：1 张普通的星结卡已加入生产队列"),
            ), timeout=6),
        },
        timeout=30,
        hint="走到烹饪锅或共鸣石台旁并显示交互提示。确认已选普通小份波波饼或普通星结卡，数量设为 1。工作台优先显示收取时先取出成品。",
    ),
    Task(
        "pet-level", "提升一次奇波等级", "识别选中的奇波",
        {
            "识别选中的奇波": State((
                PET_TUTORIAL,
                *(Case(("pet_exp_panel", control), (ClickMatch(control),), to="返回奇波喂食页")
                  for control in PET_FEED_BACK_CONTROLS),
                *(Case((menu, control), (ClickMatch(control),), to="等待奇波小屋",
                       absent=("pet_exp_panel",)) for menu in PET_FEED_MENUS for control in PET_FEED_BACK_CONTROLS),
                Case(("pet_exp_panel", "pet_exp_fruit"), (Key("ESC"),), to="返回奇波喂食页",
                     absent=PET_FEED_BACK_CONTROLS),
                *(Case((menu, button), (Key("ESC"),), to="等待奇波小屋",
                       absent=("pet_exp_panel", *PET_FEED_BACK_CONTROLS))
                  for menu in PET_FEED_MENUS for button in PET_FEED_OPEN_CONTROLS),
                PET_HOUSE_VISIBLE,
                *(Case(anchors, (Key("ESC"),), to="确认已关闭角色详情")
                  for anchors in CHARACTER_DETAILS_ANCHORS),
                Case(("comm_pause", "pet_pause_label"),
                     (ClickMatch("pet_pause_label", dy=-29),), to="等待奇波小屋"),
                *OPEN_PET_HOUSE,
            ), timeout=8),
            "确认已关闭角色详情": State(OPEN_PET_HOUSE, timeout=8),
            "检查奇波快捷键": State((
                PET_TUTORIAL,
                PET_HOUSE_VISIBLE,
                *(Case(anchors, (ClickMatch("login_world_pet", modifiers=("alt",)),), to="等待奇波小屋")
                  for anchors in PET_WORLD_ANCHORS),
            ), timeout=8),
            "等待奇波小屋": State((PET_TUTORIAL, PET_HOUSE_VISIBLE), timeout=8),
            "返回奇波喂食页": State((
                *(Case((menu, control), (ClickMatch(control),), to="等待奇波小屋", absent=("pet_exp_panel",))
                  for menu in PET_FEED_MENUS for control in PET_FEED_BACK_CONTROLS),
                *(Case((menu, button), (Key("ESC"),), to="等待奇波小屋",
                       absent=("pet_exp_panel", *PET_FEED_BACK_CONTROLS))
                  for menu in PET_FEED_MENUS for button in PET_FEED_OPEN_CONTROLS),
            ), timeout=8),
            "核对奇波小屋": State((
                PET_TUTORIAL,
                Case(("pet_house_menu",), predicate=pet_roster_visible, runner=pet_roster),
            ), timeout=8),
        },
        timeout=60,
        hint="可从探索、暂停菜单或角色详情打开奇波小屋。检查 20 级以下、符合等级设置的奇波。当前小屋没有合适的奇波时会翻页，只使用库存超过 200 且预览确认能升级的经验果。",
    ),
)
