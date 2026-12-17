"""Locate 燎焰's world portrait independently of the scenery behind it."""

from functools import lru_cache
import re

import cv2
import numpy as np

from commission_catalog import read_line
from engine import ROOT, RouteError


@lru_cache(maxsize=1)
def portrait_samples():
    samples = []
    for name in ("tracking_portrait", "tracking_portrait_day"):
        path = ROOT / "assets" / "duel" / f"{name}.png"
        try:
            picture = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
        except OSError as exc:
            raise RouteError(f"无法读取燎焰寻路模板：{path.name}") from exc
        if picture is None or picture.shape != (39, 35, 4):
            raise RouteError(f"燎焰寻路模板缺少有效的头像遮罩：{path.name}")
        gray = cv2.cvtColor(picture, cv2.COLOR_BGRA2GRAY)
        for scale in (1.0, .85, 1.15):
            portrait = cv2.resize(gray, None, fx=.5 * scale, fy=.5 * scale, interpolation=cv2.INTER_AREA)
            height, width = portrait.shape
            mask = cv2.resize(picture[:, :, 3], (width, height), interpolation=cv2.INTER_AREA)
            samples.append((portrait, (mask > 240).astype(np.uint8)))
    return tuple(samples)


@lru_cache(maxsize=1)
def tracked_opponent(vision):
    # The portrait can move from one side of the screen to the other as the camera turns.
    left, top = 240, 148
    region = cv2.cvtColor(vision.frame[top:948, left:1680], cv2.COLOR_BGR2GRAY)
    region = cv2.resize(region, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    candidates = []
    for portrait, mask in portrait_samples():
        scores = cv2.matchTemplate(region, portrait, cv2.TM_CCOEFF_NORMED, mask=mask)
        np.nan_to_num(scores, copy=False, nan=0.0, posinf=0.0, neginf=0.0)
        height, width = portrait.shape
        for _ in range(2):
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score < .74:
                break
            candidates.append((score, left + 2 * x + width, top + 2 * y + height))
            scores[max(0, y - 10):y + 11, max(0, x - 10):x + 11] = 0

    checked = []
    for _, x, y in sorted(candidates, reverse=True):
        if any(abs(x - prior_x) + abs(y - prior_y) < 12 for prior_x, prior_y in checked):
            continue
        checked.append((x, y))
        # The distance label distinguishes the tracker from characters and HUD portraits.
        for first_row, last_row, height in ((22, 43, 32), (18, 45, 40)):
            label = read_line(vision, (x - 24, y + first_row, x + 30, y + last_row), height)
            distance = re.fullmatch(r"([1-9]\d{0,2})\s*m", label)
            if distance and int(distance[1]) <= 120:
                return (x, y), int(distance[1])
        if len(checked) >= 5:
            break
    return None
