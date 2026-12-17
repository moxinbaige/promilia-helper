"""Recognize the trial duel lineup editor and editable card slots."""

import cv2
import numpy as np

from engine import Template


ENTRY_CONTROL = "duel_lineup_edit"
SAVE_CONTROL = "duel_lineup_save"
SAVE_CONTROLS = (SAVE_CONTROL, "duel_lineup_save_hover")
BACK_CONTROL = "duel_lineup_back"
EDITOR = ("duel_menu", "duel_lineup_trial", BACK_CONTROL)
SLOT_X = (1171, 1379, 1586, 1793)
SLOTS = tuple((x, y) for y in (404, 700) for x in SLOT_X)
COST_COLUMNS = (63, 210, 357, 504)


def template(name, rect, threshold, margin=8, shape_only=False):
    return Template(f"assets/duel/{name}.png", rect, threshold, margin, shape_only=shape_only)


TEMPLATES = {
    ENTRY_CONTROL: template("lineup_edit", (1790, 1033, 1884, 1057), .80, shape_only=True),
    "duel_lineup_trial": template("lineup_trial", (1398, 197, 1547, 225), .85),
    SAVE_CONTROL: template("lineup_save", (1612, 932, 1726, 970), .83, shape_only=True),
    SAVE_CONTROLS[1]: template("lineup_save_hover", (1612, 932, 1726, 970), .83, shape_only=True),
    BACK_CONTROL: template("lineup_back", (1846, 17, 1893, 60), .83, shape_only=True),
    "duel_lineup_empty": template("lineup_empty", (1548, 672, 1623, 728), .87),
    "duel_lineup_occupied": template("lineup_occupied", (1231, 271, 1266, 304), .82),
    "duel_lineup_selected": template("lineup_selected", (592, 723, 631, 762), .78),
    "duel_lineup_cost_1": template("lineup_cost_1", (55, 221, 71, 243), .82),
    "duel_lineup_cost_2": template("lineup_cost_2", (55, 396, 71, 418), .82),
    "duel_lineup_cost_3": template("lineup_cost_3", (490, 222, 506, 244), .82),
    "duel_lineup_cost_4": template("lineup_cost_4", (200, 396, 216, 418), .82),
}


def score_at(vision, name, x, y, margin=10):
    template = vision.templates[name]
    badge = template.image
    height, width = badge.shape[:2]
    left, top = x - width // 2, y - height // 2
    region = vision.frame[top - margin:top + height + margin, left - margin:left + width + margin]
    return float(cv2.matchTemplate(region, badge, cv2.TM_CCOEFF_NORMED).max())


def empty_slots(vision):
    if not vision.matches_all(EDITOR):
        return None
    result = []
    for index, (x, y) in enumerate(SLOTS):
        empty = score_at(vision, "duel_lineup_empty", x, y) >= TEMPLATES["duel_lineup_empty"].threshold
        filled = (score_at(vision, "duel_lineup_occupied", x + 76, y - 116) >=
                  TEMPLATES["duel_lineup_occupied"].threshold)
        if empty == filled:
            return None
        if empty:
            result.append(index)
    return tuple(result)


def focused_empty_slot(vision, slots):
    def glowing_edge(strip):
        blue, green, red = np.moveaxis(strip.astype(np.int16), 2, 0)
        bright = (red > 235) & (green > 220) & (blue > 200) & (red > blue - 5)
        return bright.mean(axis=0).max() >= .70

    focused = []
    for index in slots:
        x, y = SLOTS[index]
        sides = vision.frame[y - 80:y + 80]
        if glowing_edge(sides[:, x - 105:x - 82]) and glowing_edge(sides[:, x + 82:x + 105]):
            focused.append(index)
    return focused[0] if len(focused) == 1 else None


def occupied_portraits(vision, slots):
    for index, (x, y) in enumerate(SLOTS):
        if index not in slots:
            portrait = cv2.cvtColor(vision.frame[y - 106:y + 53, x - 91:x + 90], cv2.COLOR_BGR2GRAY)
            # The cards in the lineup are larger than the same art in the roster.
            for scale in (.68, .72, .76):
                yield cv2.resize(portrait, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)


def duplicate_pet(vision, x, y, portraits):
    candidate = cv2.cvtColor(vision.frame[y - 38:y + 35, x - 39:x + 39], cv2.COLOR_BGR2GRAY)
    return any(cv2.matchTemplate(portrait, candidate, cv2.TM_CCOEFF_NORMED).max() >= .88
               for portrait in portraits)


def candidates(vision):
    slots = empty_slots(vision)
    if slots is None:
        return ()
    detected = []
    # Cost diamonds have a fixed column, but may move vertically when the left list scrolls.
    first_y, last_y = 161, 850
    for column in COST_COLUMNS:
        left = column - 25
        region = vision.frame[first_y:last_y, left:column + 25]
        for cost in (1, 2, 3, 4):
            template = vision.templates[f"duel_lineup_cost_{cost}"]
            badge = template.image
            height, width = badge.shape[:2]
            scores = cv2.matchTemplate(region, badge, cv2.TM_CCOEFF_NORMED)
            for y, x in zip(*(scores >= template.threshold).nonzero()):
                center_y, center_x = first_y + int(y) + height // 2, left + int(x) + width // 2
                if center_y + 64 < 890:
                    detected.append((float(scores[y, x]), cost, center_x, center_y))

    cards = []
    for _, cost, x, y in sorted(detected, reverse=True):
        if any(abs(x - prev_x) < 20 and abs(y - prev_y) < 22 for _, prev_x, prev_y in cards):
            continue
        cards.append((cost, x, y))
    selected = TEMPLATES["duel_lineup_selected"].threshold
    portraits = tuple(occupied_portraits(vision, slots))
    return tuple((x + 56, y + 60) for _, x, y in sorted(cards, key=lambda card: (card[0], card[2], card[1]))
                 if score_at(vision, "duel_lineup_selected", x + 106, y - 4, margin=15) < selected
                 and not duplicate_pet(vision, x + 56, y + 60, portraits))


def lineup_members_unchanged(before, after, slot_ids):
    if not before.matches_all(EDITOR) or not after.matches_all(EDITOR):
        return False
    for index in slot_ids:
        x, y = SLOTS[index]
        portrait = before.frame[y - 43:y + 36, x - 54:x + 53]
        region = after.frame[y - 58:y + 51, x - 70:x + 70]
        # Hovering a card can slightly enlarge its portrait without replacing it.
        copies = (portrait, *(cv2.resize(portrait, None, fx=scale, fy=scale) for scale in (.94, 1.06)))
        if all(cv2.matchTemplate(region, copy, cv2.TM_CCOEFF_NORMED).max() < .90 for copy in copies):
            return False
    return True
