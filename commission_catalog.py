"""Local text recognition for additional daily commission cards."""

from functools import lru_cache
from weakref import WeakKeyDictionary

import cv2
import numpy as np

from engine import ROOT


STAGES = (
    ("boss", "abyss", "吞噬之渊", 1, 6),
    ("boss", "scorch", "焚灼之域", 1, 6),
    ("weapon", "thunder", "苍雷之卫", 1, 5),
    ("weapon", "flame", "烈炎之佑", 1, 5),
    ("weapon", "evergreen", "常青之庇", 2, 5),
    ("weapon", "torrent", "湍流之守", 2, 5),
    ("weapon", "hills", "丘薮之陲", 2, 5),
    ("weapon", "wind", "长风之护", 4, 5),
    ("weapon", "stone", "厚岩之盾", 4, 5),
    ("weapon", "frost", "严寒之屏", 4, 5),
    ("weapon", "eclipse", "日月之捍", 4, 5),
    ("weapon", "blaze", "急炽之御", 4, 5),
)
CATALOG_NAMES = frozenset(title for _, _, title, _, _ in STAGES)
WEAPON_STAGE_ORDER = tuple(title for category, _, title, _, _ in STAGES if category == "weapon")
MODEL_DIR = ROOT / "assets" / "commission-ocr"
CARD_STRIP = (170, 570, 1180, 768)
CARD_EDGE_MARGIN = 60
SELECTED_TITLE = (1475, 311, 1750, 368)
TEAM_TITLE = (255, 222, 620, 293)
_line_cache = WeakKeyDictionary()
_region_cache = WeakKeyDictionary()


@lru_cache(maxsize=8)
def model(name, height, width):
    # OpenCV's DNN backend must not reuse a Net after its input shape changes.
    return cv2.dnn.readNetFromONNX(np.fromfile(MODEL_DIR / f"{name}.onnx", np.uint8))


@lru_cache(maxsize=1)
def characters():
    dictionary = (MODEL_DIR / "ppocrv5_dict.txt").read_text(encoding="utf-8-sig").splitlines()
    return ("", *dictionary, " ")


def recognize(image, height):
    width = max(16, round(image.shape[1] * height / image.shape[0]))
    resized = cv2.resize(image, (width, height), interpolation=cv2.INTER_LINEAR)
    net = model("rec", height, width)
    net.setInput(cv2.dnn.blobFromImage(resized, 1 / 127.5, mean=(127.5,) * 3))
    probabilities = net.forward()[0]
    indexes = probabilities.argmax(axis=1)
    text = []
    scores = []
    previous = 0
    for row, index in enumerate(indexes):
        if index and index != previous:
            text.append(characters()[int(index)])
            scores.append(float(probabilities[row, index]))
        previous = index
    if not scores or min(scores) < .60 or sum(scores) / len(scores) < .83:
        return ""
    return "".join(text).strip()


def read_line(vision, rect, height=32):
    lines = _line_cache.setdefault(vision, {})
    key = (rect, height)
    if key not in lines:
        x1, y1, x2, y2 = rect
        lines[key] = recognize(vision.frame[y1:y2, x1:x2], height)
    return lines[key]


def text_regions(vision, rect):
    regions = _region_cache.setdefault(vision, {})
    if rect in regions:
        return regions[rect]
    x1, y1, x2, y2 = rect
    area = vision.frame[y1:y2, x1:x2]
    width, height = (max(32, round(size / 32) * 32) for size in (area.shape[1], area.shape[0]))
    image = cv2.resize(area, (width, height)).astype(np.float32) / 255.0
    image = (image - np.float32([.485, .456, .406])) / np.float32([.229, .224, .225])
    net = model("det", height, width)
    net.setInput(image.transpose(2, 0, 1)[None, ...])
    prediction = net.forward()[0, 0]
    contours, _ = cv2.findContours((prediction >= .3).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    found = []
    for contour in contours:
        x, y, bw, bh = cv2.boundingRect(contour)
        if bw < 22 or not 6 <= bh <= 80 or not 1.3 < bw / bh < 18:
            continue
        if prediction[y:y + bh, x:x + bw].mean() < .65:
            continue
        horizontal = max(6, round(bh * .58))
        vertical = max(4, round(bh * .42))
        box = (
            x1 + max(0, round((x - horizontal) * area.shape[1] / width)),
            y1 + max(0, round((y - vertical) * area.shape[0] / height)),
            x1 + min(area.shape[1], round((x + bw + horizontal) * area.shape[1] / width)),
            y1 + min(area.shape[0], round((y + bh + vertical) * area.shape[0] / height)),
        )
        name = read_line(vision, box)
        if name not in CATALOG_NAMES:
            alternate = read_line(vision, box, height=48)
            if alternate in CATALOG_NAMES:
                name = alternate
        if name:
            found.append((name, box))
    regions[rect] = tuple(found)
    return regions[rect]


def find_card(vision, title, *, fully_visible=False):
    matches = [rect for name, rect in text_regions(vision, CARD_STRIP) if name == title]
    if len(matches) != 1:
        return None
    left, top, right, bottom = matches[0]
    x = (left + right) // 2
    if fully_visible and not CARD_STRIP[0] + CARD_EDGE_MARGIN <= x <= CARD_STRIP[2] - CARD_EDGE_MARGIN:
        return None
    return x, (top + bottom) // 2 - 46


def weapon_catalog_direction(vision, title):
    positions = {name: index for index, name in enumerate(WEAPON_STAGE_ORDER)}
    names = text_regions(vision, CARD_STRIP)
    for name, (left, _, right, _) in names:
        if name == title:
            center = (left + right) // 2
            if center < CARD_STRIP[0] + CARD_EDGE_MARGIN:
                return "earlier"
            if center > CARD_STRIP[2] - CARD_EDGE_MARGIN:
                return "later"
    visible = [positions[name] for name, _ in names if name in positions]
    if not visible:
        return None
    target = positions[title]
    if target < min(visible):
        return "earlier"
    if target > max(visible):
        return "later"
    return None


def selected_stage(vision, title):
    half_width = len(title) * 18 + 9
    if read_line(vision, (1614 - half_width, 319, 1614 + half_width, 359)) == title:
        return True
    return any(name == title for name, _ in text_regions(vision, SELECTED_TITLE))


def team_stage(vision, title):
    return any(name == title for name, _ in text_regions(vision, TEAM_TITLE))
