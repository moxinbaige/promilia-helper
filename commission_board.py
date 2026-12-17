"""Stable tabs and readable card labels shared by commission entrances."""

import cv2

from engine import Case, ClickMatch, ClickResolved, Pause, Template, bright_details


TEMPLATES = {
    "comm_board_title": Template("assets/1126/board_title.png", (91, 27, 146, 57), .87, (14, 10), shape_only=True),
    "comm_board_close": Template("assets/1126/board_close.png", (1848, 22, 1891, 60), .81, (10, 8), shape_only=True),
    "weekly_hub_regional": Template("assets/weekly/hub_regional.png", (719, 1031, 846, 1058), .86, (20, 9)),
    "comm_region_tab": Template("assets/1126/board_region_tab.png", (718, 1030, 852, 1058), .87, (20, 9)),
    "duel_assembly_tab": Template("assets/duel/assembly_tab.png", (1040, 1028, 1159, 1061), .82, (18, 15)),
    "duel_assembly_selected": Template("assets/duel/assembly_selected.png", (1050, 1027, 1162, 1061), .83, (16, 12)),
    "comm_card": Template("assets/1126/card.png", (1208, 662, 1379, 718), .83, (105, 65)),
    "comm_card_hover": Template("assets/1126/card_hover.png", (1208, 662, 1379, 718), .85, (105, 65)),
    "weekly_hub_card": Template("assets/weekly/hub_card.png", (1564, 560, 1687, 597), .85, (100, 65)),
    "duel_center_card": Template("assets/duel/center_card.png", (1254, 273, 1441, 335), .84, (105, 65)),
    "duel_center_card_hover": Template("assets/duel/center_card_hover.png", (1254, 273, 1441, 335), .85, (105, 65)),
    "comm_board_daily_label": Template("assets/1126/board_daily_label.png", (1237, 671, 1353, 705),
                                       .82, (125, 105), shape_only=True),
    "comm_board_weekly_label": Template("assets/1126/board_weekly_label.png", (1512, 572, 1622, 609),
                                        .82, (125, 105), shape_only=True),
    "comm_board_duel_label": Template("assets/1126/board_duel_label.png", (1275, 292, 1434, 328),
                                      .84, (125, 105), shape_only=True),
}

REGIONAL_BOARD = ("weekly_hub_regional", "duel_assembly_tab")
ASSEMBLY_BOARD = ("comm_region_tab", "duel_assembly_selected")
HUB_CLOSE = ("comm_menu_close", "comm_menu_close_hover", "comm_board_close")
BOARD_SCREENS = (REGIONAL_BOARD, ASSEMBLY_BOARD, ("comm_board_title",), ("login_commission_title",))
CARD_TEMPLATES = {
    "日常委托": (("comm_card", "comm_card_hover"), "comm_board_daily_label"),
    "往厄残影": (("weekly_hub_card",), "comm_board_weekly_label"),
    "奇波对决中心": (("duel_center_card", "duel_center_card_hover"), "comm_board_duel_label"),
}


def card_paper_visible(vision, point):
    x, y = point
    if not (1000 <= x <= 1860 and 170 <= y <= 890):
        return False
    crop = vision.frame[y - 15:y + 15, x - 52:x + 52]
    low = crop.min(axis=2)
    high = crop.max(axis=2)
    return ((low > 162) & (high - low < 64)).mean() >= .46


def card_point(vision, label):
    controls, label_template = CARD_TEMPLATES[label]
    recognized = [vision.measure(name) for name in controls if vision.has(name)]
    # A label can match while the paper is still fading into view.
    for match in sorted(recognized, key=lambda item: -item.score):
        if card_paper_visible(vision, match.center):
            return match.center

    # The title stays usable even when the card moves within the board.
    template = vision.templates[label_template]
    left, top = 1000, 162
    board = bright_details(vision.frame[top:904, left:1875])
    scores = cv2.matchTemplate(board, template.image, cv2.TM_CCORR_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    height, width = template.image.shape
    center = (left + x + width // 2, top + y + height // 2)
    return center if score >= template.threshold and card_paper_visible(vision, center) else None


def card_case(anchors, label, destination, offset):
    def resolve(vision):
        point = card_point(vision, label)
        return None if point is None else (point[0] + offset[0], point[1] + offset[1])

    return Case(anchors, (ClickResolved(resolve), Pause(1.15)), to=destination,
                predicate=lambda vision: resolve(vision) is not None)


def close_board_cases(destination, **offset):
    return tuple(Case((*anchors, button), (ClickMatch(button, **offset), Pause(1.15)), to=destination)
                 for anchors in BOARD_SCREENS for button in HUB_CLOSE)
