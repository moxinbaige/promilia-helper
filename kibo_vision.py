"""Screenshot-only location and special Kibo sightings for the two route atlases."""

from dataclasses import dataclass
import json
from math import atan2, degrees, hypot
from pathlib import PurePosixPath

import cv2
import numpy as np

from engine import RouteError, SIZE


REGIONS = ("xysg", "fls")
ATLAS_SIZE = 8192
TILE_SIZE = 256
FINE, COARSE = 2, 8
MINIMAP_SIZE = 248
MINIMAP_CENTER = MINIMAP_SIZE / 2
MINIMAP_RADIUS = 103
MAP_SCALES = (.32, .40, .50, .62, .75, .88, 1.02, 1.17, 1.32, 1.48, 1.64)
MINIMAP_SCALES = (1.80, 1.94, 2.08, 2.22, 2.36, 2.50)


@dataclass(frozen=True)
class Fix:
    region: str
    x: float
    y: float
    scale: float              # atlas pixels represented by one normalized minimap pixel
    score: float
    heading: float | None    # clockwise degrees from north


@dataclass(frozen=True)
class Sighting:
    x: float
    y: float
    score: float
    estimated: bool


@dataclass(frozen=True)
class MapFix:
    region: str
    x: float
    y: float
    scale: float              # canonical screen pixels per atlas pixel
    score: float

    def world_to_screen(self, point):
        return (round(SIZE[0] / 2 + (point[0] - self.x) * self.scale),
                round(SIZE[1] / 2 + (point[1] - self.y) * self.scale))


def decode(data, flags):
    return cv2.imdecode(np.frombuffer(data, dtype=np.uint8), flags)


ring_angle = np.linspace(0, 2 * np.pi, 80, endpoint=False, dtype=np.float32)
ring_cos = np.cos(ring_angle)
ring_sin = np.sin(ring_angle)
yy, xx = np.ogrid[:MINIMAP_SIZE, :MINIMAP_SIZE]
MINIMAP_DISC = (xx - MINIMAP_CENTER) ** 2 + (yy - MINIMAP_CENTER) ** 2
TERRAIN_DISC = (MINIMAP_DISC < (MINIMAP_RADIUS - 6) ** 2) & (MINIMAP_DISC > 30 ** 2)


def calibrate_circle(view):
    """Choose a coherent rim in the normal upper-left HUD placement."""
    zoom_x = (SIZE[0] / SIZE[1]) / (view.content_width / view.content_height)
    gray = cv2.cvtColor(view.frame[:288, :310], cv2.COLOR_BGR2GRAY).astype(np.float32)
    placements = np.asarray([(x * scale, y, radius * scale, radius)
                             for scale in sorted({zoom_x, 1.0})
                             for x in range(124, 168, 3) for y in range(96, 139, 3)
                             for radius in range(72, 104, 3)], np.float32)
    centers_x, centers_y, widths, heights = (column[:, None] for column in placements.T)
    peak = cv2.remap(gray, centers_x + widths * ring_cos, centers_y + heights * ring_sin, cv2.INTER_LINEAR)
    neighbors = []
    for ratio in (.94, 1.06):
        neighbors.append(cv2.remap(gray, centers_x + widths * ratio * ring_cos,
                                   centers_y + heights * ratio * ring_sin, cv2.INTER_LINEAR))
    contrast = np.clip(peak - .5 * (neighbors[0] + neighbors[1]), -12, 24)
    # Ignore bright quest glyphs unless the ring is present in separated arcs.
    arcs = (contrast.reshape(-1, 4, 20) > 4).sum(axis=2)
    score = contrast.mean(axis=1) + .30 * np.minimum(arcs, 10).sum(axis=1)
    score[(arcs >= 5).sum(axis=1) < 3] = -1
    primary = None
    checked = []
    for index in np.argsort(score)[::-1]:
        if score[index] < 6.5:
            break
        circle = tuple(float(value) for value in placements[index])
        if any(max(abs(left - right) for left, right in zip(circle, tested)) < 5 for tested in checked):
            continue
        if primary is None:
            primary = circle
        checked.append(circle)
        if compass_shape(minimap_crop(view.frame, circle)) is not None:
            return circle
        if len(checked) == 12:
            break
    return primary


def minimap_crop(frame, circle):
    x, y, width, height = circle
    sx, sy = MINIMAP_RADIUS / width, MINIMAP_RADIUS / height
    transform = np.float32([[sx, 0, MINIMAP_CENTER - sx * x], [0, sy, MINIMAP_CENTER - sy * y]])
    return cv2.warpAffine(frame, transform, (MINIMAP_SIZE, MINIMAP_SIZE))


def compass_shape(minimap):
    center = int(MINIMAP_CENTER)
    half = 17
    glyph = minimap[center - half:center + half + 1, center - half:center + half + 1]
    hsv = cv2.cvtColor(glyph, cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(hsv, (12, 98, 164), (42, 255, 255))
    _, labels, regions, centers = cv2.connectedComponentsWithStats(gold)
    candidates = [(hypot(*(point - half)), index) for index, point in enumerate(centers[1:], 1)
                  if 18 <= regions[index, cv2.CC_STAT_AREA] <= 210
                  and 5 <= min(regions[index, 2:4]) <= max(regions[index, 2:4]) <= 22
                  and hypot(*(point - half)) < 10]
    if not candidates:
        return None
    component = min(candidates)[1]
    ys, xs = np.nonzero(labels == component)
    return np.column_stack([xs, ys]).astype(np.float32)


def compass_heading(minimap):
    shape = compass_shape(minimap)
    if shape is None:
        return None
    shape -= shape.mean(axis=0)
    _, singular, vectors = np.linalg.svd(shape, full_matrices=False)
    if singular[0] < singular[1] * 1.12:
        return None
    axis = vectors[0]
    distance = shape @ axis
    asymmetry = distance.max() + distance.min()
    if abs(asymmetry) <= .25:
        return None
    if asymmetry < 0:
        axis = -axis
    return degrees(atan2(float(axis[0]), -float(axis[1]))) % 360


def match_peaks(atlas, target, factor, *, mask=None, near=None, count=1, separation=64, centers=None):
    half_x, half_y = target.shape[1] / 2, target.shape[0] / 2
    left = top = 0
    right, bottom = atlas.shape[::-1]
    if near is not None:
        x, y, radius = (value / factor for value in near)
        left, top = max(0, int(x - radius - half_x)), max(0, int(y - radius - half_y))
        right, bottom = min(right, int(x + radius + half_x + 1)), min(bottom, int(y + radius + half_y + 1))
    source = atlas[top:bottom, left:right]
    if any(s < t for s, t in zip(source.shape, target.shape)) or target.std() < 4:
        return ()
    scores = cv2.matchTemplate(source, target, cv2.TM_CCOEFF_NORMED, mask=mask)
    scores[~np.isfinite(scores) | (scores > 1.001)] = -1
    if centers is not None:
        x0, y0 = left + int(half_x), top + int(half_y)
        height, width = scores.shape
        scores[centers[y0:y0 + height, x0:x0 + width] == 0] = -1
    matches = []
    for _ in range(count):
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < .25:
            break
        matches.append(((left + x + half_x) * factor, (top + y + half_y) * factor, score))
        cv2.circle(scores, (x, y), max(1, round(separation / factor)), -1, -1)
    return tuple(matches)


class KiboVision:
    def __init__(self, bundle):
        self.bundle = bundle
        self.maps = {}
        self.valid_centers = {}
        try:
            boundaries = json.loads(bundle.read("apmap/assets/game_boundary.json"))["regions"]
            self.boundaries = {region: np.asarray(boundaries[region], dtype=np.float32) for region in REGIONS}
            if any(poly.ndim != 2 or poly.shape[1] != 2 or len(poly) < 3 or
                   not np.isfinite(poly).all() or np.any((poly < 0) | (poly > ATLAS_SIZE))
                   for poly in self.boundaries.values()):
                raise ValueError("边界坐标无效")
        except (KeyError, TypeError, ValueError) as exc:
            raise RouteError("无法读取两张跑图地图的有效边界") from exc
        self.circle = self.view_size = self.last_view = self.minimap = None
        self.marker = decode(bundle.read("apmap/assets/special_kibo_minimap.png"), cv2.IMREAD_COLOR)
        if self.marker is None or any(not 16 <= dimension <= 100 for dimension in self.marker.shape[:2]):
            raise RouteError("无法读取特殊奇波小地图图标")
        # All matching is done at a common minimap size independent of client DPI.
        width, height = (round(side * MINIMAP_RADIUS / 123) for side in self.marker.shape[1::-1])
        self.marker = cv2.resize(self.marker, (width, height), interpolation=cv2.INTER_AREA)

    def atlas(self, region):
        if region in self.maps:
            return self.maps[region]
        canvases = {factor: np.zeros((ATLAS_SIZE // factor,) * 2, dtype=np.uint8) for factor in (FINE, COARSE)}
        prefix = f"apmap/maps/tiles/{region}/"
        seen = set()
        for source in self.bundle.members(prefix):
            if not source.startswith(prefix) or not source.endswith(".png"):
                continue
            try:
                column, row = (int(part) + 16 for part in PurePosixPath(source).stem.split("_"))
            except ValueError:
                continue
            if not (0 <= column < 32 and 0 <= row < 32):
                continue
            tile = decode(self.bundle.read(source), cv2.IMREAD_GRAYSCALE)
            if tile is None or tile.shape != (TILE_SIZE, TILE_SIZE):
                raise RouteError(f"奇波地图瓦片尺寸不符：{source}")
            seen.add((column, row))
            for factor, canvas in canvases.items():
                side = TILE_SIZE // factor
                left, top = column * side, row * side
                canvas[top:top + side, left:left + side] = cv2.resize(tile, (side, side), interpolation=cv2.INTER_AREA)
        if len(seen) != 32 * 32:
            raise RouteError(f"奇波地图 {region} 的瓦片不完整")
        limits = {}
        for factor, canvas in canvases.items():
            limit = np.zeros_like(canvas)
            points = np.round(self.boundaries[region] / factor).astype(np.int32)
            cv2.fillPoly(limit, [points], 1)
            limits[factor] = limit
        self.valid_centers[region] = limits
        self.maps[region] = canvases
        return canvases

    def read_minimap(self, view):
        if self.last_view is view:
            return self.minimap
        self.last_view = view
        size = (view.content_width, view.content_height)
        if self.view_size != size or self.circle is None:
            self.circle = calibrate_circle(view)
            self.view_size = size
        self.minimap = minimap_crop(view.frame, self.circle) if self.circle is not None else None
        return self.minimap

    def is_world(self, view):
        minimap = self.read_minimap(view)
        return minimap is not None and compass_shape(minimap) is not None

    @staticmethod
    def _minimap_peaks(image, mask, scale, atlas, factor, near=None, count=1, *, centers=None):
        side = round(MINIMAP_SIZE * scale / factor)
        target = cv2.resize(image, (side, side), interpolation=cv2.INTER_AREA)
        trimmed = cv2.resize(mask, (side, side), interpolation=cv2.INTER_NEAREST)
        if np.count_nonzero(trimmed) < side * side * .16:
            return ()
        return match_peaks(atlas, target, factor, mask=trimmed, near=near, count=count, centers=centers)

    def locate(self, view, region, previous=None):
        minimap = self.read_minimap(view)
        if minimap is None:
            return None
        image = cv2.cvtColor(minimap, cv2.COLOR_BGR2GRAY)
        heading = compass_heading(minimap)
        blue, green, red = cv2.split(minimap)
        overlay = ((np.minimum(np.minimum(blue, green), red) > 204) |
                   ((red > 214) & (green > 156) & (blue < 140)))
        mask = np.uint8(TERRAIN_DISC & (image > 43) & ~cv2.dilate(np.uint8(overlay), np.ones((5, 5), np.uint8)).astype(bool))
        if heading is None and np.count_nonzero(mask) < 7500:
            return None
        if previous is not None and region in (None, previous.region):
            fine = self.atlas(previous.region)[FINE]
            centers = self.valid_centers[previous.region][FINE]
            local = [(score, x, y, scale) for scale in (previous.scale * .96, previous.scale, previous.scale * 1.04)
                     for x, y, score in self._minimap_peaks(image, mask, scale, fine, FINE,
                                                          (previous.x, previous.y, 160), centers=centers)]
            if local:
                score, x, y, scale = max(local)
                if score >= .49 and hypot(x - previous.x, y - previous.y) <= 163:
                    return Fix(previous.region, x, y, scale, score, heading)
        candidates = []
        for name in (region,) if region else REGIONS:
            coarse = self.atlas(name)[COARSE]
            centers = self.valid_centers[name][COARSE]
            for scale in MINIMAP_SCALES:
                for x, y, score in self._minimap_peaks(image, mask, scale, coarse, COARSE, count=2, centers=centers):
                    candidates.append((score, name, x, y, scale))
        verified = []
        seen = []
        for _, name, x, y, scale in sorted(candidates, reverse=True):
            if any(old_name == name and hypot(old_x - x, old_y - y) < 56 for old_name, old_x, old_y in seen):
                continue
            seen.append((name, x, y))
            fine = self.atlas(name)[FINE]
            centers = self.valid_centers[name][FINE]
            for s in (scale * .94, scale, scale * 1.06):
                for px, py, score in self._minimap_peaks(image, mask, s, fine, FINE, (x, y, 34), centers=centers):
                    verified.append((score, name, px, py, s))
            if len(seen) == 5:
                break
        if not verified:
            self.circle = None
            return None
        score, name, x, y, scale = max(verified)
        competing = max((s for s, n, px, py, _ in verified if n != name or hypot(px - x, py - y) > 56), default=0)
        if score < .53 or score - competing < .047:
            self.circle = None
            return None
        return Fix(name, x, y, scale, score, heading)

    def sightings(self, view, fix):
        minimap = self.read_minimap(view)
        if minimap is None:
            return ()
        scores = cv2.matchTemplate(minimap, self.marker, cv2.TM_CCOEFF_NORMED)
        height, width = self.marker.shape[:2]
        sightings = []
        for _ in range(7):
            _, score, _, (x, y) = cv2.minMaxLoc(scores)
            if score < .51:
                break
            cv2.circle(scores, (x, y), max(3, width // 2), -1, -1)
            dx, dy = x + width / 2 - MINIMAP_CENTER, y + height / 2 - MINIMAP_CENTER
            distance = hypot(dx, dy)
            if distance > MINIMAP_RADIUS + 4:
                continue
            hsv = cv2.cvtColor(minimap[y:y + height, x:x + width], cv2.COLOR_BGR2HSV)
            purple = cv2.countNonZero(cv2.inRange(hsv, (113, 71, 120), (152, 255, 255)))
            gold = cv2.countNonZero(cv2.inRange(hsv, (5, 108, 145), (29, 255, 255)))
            if purple >= 22 and gold >= 5:
                px, py = fix.x + dx * fix.scale, fix.y + dy * fix.scale
                if 0 <= px < ATLAS_SIZE and 0 <= py < ATLAS_SIZE:
                    sightings.append(Sighting(px, py, score, distance > .86 * MINIMAP_RADIUS))
        return tuple(sightings)

    def register_map(self, view, region, around=None):
        gray = cv2.cvtColor(view.frame[237:843, 590:1330], cv2.COLOR_BGR2GRAY)
        canvases = self.atlas(region)
        # Use the map's central terrain and reject the top/bottom HUD and side panels.
        peaks = []
        for screen_scale in MAP_SCALES:
            goal = tuple(round(side / (screen_scale * COARSE)) for side in gray.shape[::-1])
            target = cv2.resize(gray, goal, interpolation=cv2.INTER_AREA)
            near = None if around is None else (around[0], around[1], 1650)
            for x, y, score in match_peaks(canvases[COARSE], target, COARSE, near=near, count=1):
                peaks.append((score, x, y, screen_scale))
        refined = []
        for _, x, y, screen_scale in sorted(peaks, reverse=True)[:4]:
            for ratio in (.91, .96, 1., 1.04, 1.09):
                scale = screen_scale * ratio
                goal = tuple(round(side / (scale * FINE)) for side in gray.shape[::-1])
                target = cv2.resize(gray, goal, interpolation=cv2.INTER_AREA)
                for px, py, score in match_peaks(canvases[FINE], target, FINE, near=(x, y, 65)):
                    refined.append((score, px, py, scale))
        if not refined:
            return None
        score, x, y, scale = max(refined)
        second = max((s for s, px, py, _ in refined if hypot(px - x, py - y) > 100), default=0)
        if score >= .51 and score - second >= .035:
            return MapFix(region, x, y, scale, score)
        return None

    @staticmethod
    def world_to_screen(map_fix, point):
        return map_fix.world_to_screen(point)
