"""Follow the route supplied by the user's local map bundle."""

from math import atan2, degrees, dist, isfinite
from time import monotonic
import unicodedata

from commission_catalog import text_regions
from engine import CameraMove, Click, Drag, Key, Keys, RouteError, Scroll
from kibo_maps import METERS_PER_PIXEL, REGIONS
from kibo_records import record_sighting
from kibo_vision import KiboVision
from routes_login import EXPLORATION_ANCHORS


def position(value):
    return value.x, value.y


def signed_angle(target, heading):
    return (target - heading + 180) % 360 - 180


def bearing(origin, target):
    return degrees(atan2(target[0] - origin[0], origin[1] - target[1])) % 360


def is_world(view):
    return any(view.matches_all(anchors) for anchors in EXPLORATION_ANCHORS)


def bounds(value, lower, upper):
    return min(upper, max(lower, value))


def ocr(view, region):
    return [(unicodedata.normalize("NFKC", text).replace(" ", ""), rect)
            for text, rect in text_regions(view, region)]


def normalized_title(text):
    return "".join(character for character in text if character.isalnum())


def locate_text(view, region, accepted):
    titles = {normalized_title(name) for name in accepted}
    matches = [rect for name, rect in ocr(view, region) if normalized_title(name) in titles]
    if len(matches) == 1:
        left, top, right, bottom = matches[0]
        return (left + right) // 2, (top + bottom) // 2
    return None


def visible_map(view):
    return (any("地图" in text for text, _ in ocr(view, (10, 12, 440, 103)))
            or locate_text(view, (1630, 949, 1919, 1079), {"世界地图"}) is not None)


def mount_hint(view):
    labels = {name for name, _ in ocr(view, (1575, 546, 1908, 1009))}
    if any("轮盘" in name and "骑乘" in name for name in labels):
        return "foot"
    if any("起飞" in name for name in labels):
        return "ground"
    if any(word in name for name in labels for word in ("退出骑乘", "飞行中", "下降")):
        return "flying"
    return None


def project(point, first, second):
    dx, dy = second[0] - first[0], second[1] - first[1]
    denominator = dx * dx + dy * dy
    fraction = bounds(((point[0] - first[0]) * dx + (point[1] - first[1]) * dy) / denominator,
                      0, 1) if denominator else 0
    nearest = first[0] + fraction * dx, first[1] + fraction * dy
    return fraction, dist(point, nearest)


def route_visits(segment):
    """Insert recorded ascent/descent cues at their locations along the existing path."""
    points = [position(waypoint) for waypoint in segment.waypoints]
    visits = {index: [] for index in range(len(points) - 1)}
    minimum = 0
    for cue in segment.actions:
        if not visits:
            break
        fits = [(project(position(cue), points[index], points[index + 1]), index)
                for index in range(minimum, len(points) - 1)]
        (fraction, distance), index = min(fits, key=lambda candidate: candidate[0][1])
        if distance * METERS_PER_PIXEL[segment.region] <= 75:
            visits[index].append((fraction, cue))
            minimum = index
    if not points:
        return
    yield points[0], None, segment.waypoints[0].scan
    for index, point in enumerate(points[1:]):
        for _, cue in sorted(visits[index], key=lambda item: item[0]):
            yield position(cue), cue, False
        yield point, None, segment.waypoints[index + 1].scan


class RouteRunner:
    def __init__(self, engine, bundle, log):
        self.engine = engine
        self.bundle = bundle
        self.vision = KiboVision(bundle)
        self.log = log
        self.last_fix = None
        self.pending = ()
        self.last_scan = -float("inf")
        self.scan_slot = 0
        self.recorded = 0
        self.turn_gain = 12.
        self.heading_estimate = None

    def snapshot(self):
        self.engine.check_cancel()
        view = self.engine.snapshot()
        self.engine.protect(view)
        return view

    def wait_view(self, predicate, seconds):
        deadline = monotonic() + seconds
        while monotonic() < deadline:
            view = self.snapshot()
            if predicate(view):
                return view
            self.engine.wait(.25)
        return None

    def get_fix(self, region, seconds=3):
        deadline = monotonic() + seconds
        while monotonic() < deadline:
            view = self.snapshot()
            if is_world(view):
                fix = self.vision.locate(view, region, previous=self.last_fix)
                if fix is not None:
                    self.last_fix = fix
                    return view, fix
            self.engine.wait(.20)
        self.last_fix = None
        self.pending = ()
        raise RouteError("小地图定位丢失，已停止移动。请确认大世界的小地图完整可见。")

    def observe_sightings(self, view, fix, route):
        now = monotonic()
        sightings = self.vision.sightings(view, fix)
        for sighting in sightings:
            point = position(sighting)
            if not all(isfinite(value) and 0 <= value < 8192 for value in point):
                continue
            if any(same_region == fix.region and now - when <= 5 and
                   dist(point, previous) * METERS_PER_PIXEL[fix.region] <= 25
                   for same_region, when, previous in self.pending):
                found = record_sighting(fix.region, *point, route,
                                        source="小地图图标估算" if sighting.estimated else "小地图图标")
                if found is not None:
                    self.recorded += 1
                    self.log(f"发现特殊奇波 · {REGIONS[fix.region]} · X {found.x:.1f} / Y {found.y:.1f}")
        self.pending = tuple((fix.region, now, position(sighting)) for sighting in sightings)

    def scan(self, view, fix, route):
        self.observe_sightings(view, fix, route)
        if monotonic() - self.last_scan >= 4:
            self.engine.execute(Key(str(self.scan_slot + 1)), view)
            self.scan_slot = (self.scan_slot + 1) % 3
            self.last_scan = monotonic()
            self.engine.wait(.22)
            return self.get_fix(fix.region)
        return view, fix

    def ensure_mount(self, view, *, reset=False):
        self.heading_estimate = None
        hint = mount_hint(view)
        if hint == "foot" or (reset and hint is None):
            self.engine.execute(Key("space", 1.5), view)
            self.engine.wait(.9)
            view = self.wait_view(lambda frame: is_world(frame) and mount_hint(frame) in ("ground", "flying"), 9)
            if view is None:
                raise RouteError("无法确认传送后已重新骑乘。请确认已装备可飞行坐骑。")
            hint = mount_hint(view)
        if hint == "ground":
            self.engine.execute(Key("space", .85), view)
            self.engine.wait(.45)
            if self.wait_view(lambda frame: is_world(frame) and mount_hint(frame) == "flying", 5) is None:
                raise RouteError("已骑乘但无法确认起飞，请在开阔处骑上飞行坐骑。")
        return self.snapshot()

    def choose_region(self, view, region):
        menu = locate_text(view, (1630, 940, 1919, 1079), {"世界地图"})
        if menu is None:
            return None
        self.engine.execute(Click(*menu), view)
        self.engine.wait(1.0)
        target = None

        def find(frame):
            nonlocal target
            if visible_map(frame):
                target = locate_text(frame, (120, 120, 1790, 930), {REGIONS[region]})
            return target is not None

        selection = self.wait_view(find, 6)
        if selection is None:
            return None
        self.engine.execute(Click(*target), selection)
        self.engine.wait(1.5)
        return self.wait_view(visible_map, 5)

    def show_transfer(self, frame, region, point, around):
        previous = None
        for attempt in range(7):
            if frame is None or not visible_map(frame):
                return None
            registration = self.vision.register_map(frame, region, around=around)
            if registration is None and around is not None:
                registration = self.vision.register_map(frame, region)
            if registration is None:
                self.engine.wait(.5)
                frame = self.snapshot()
                continue
            px, py = self.vision.world_to_screen(registration, position(point))
            if 155 <= px <= 1260 and 125 <= py <= 955:
                return frame, px, py
            if previous is not None and dist(previous, (px, py)) < 35:
                self.engine.execute(Scroll(850, 530, -2), frame)
            else:
                dx = round(bounds(835 - px, -580, 580))
                dy = round(bounds(530 - py, -540, 540))
                left, top = 835 - dx // 2, 530 - dy // 2
                self.engine.execute(Drag(left, top, left + dx, top + dy, .42), frame)
                around = (registration.x - dx / registration.scale, registration.y - dy / registration.scale)
            previous = px, py
            self.engine.wait(.65)
            frame = self.snapshot()
        return None

    def approve_transfer(self, view, name):
        if not visible_map(view):
            return None
        landmark = name.split("·", 1)[0]
        if locate_text(view, (1450, 40, 1900, 180), {name, landmark}) is None:
            return None
        return locate_text(view, (1430, 947, 1890, 1040), {"传送"})

    def wait_landing(self, region, point):
        confirmations = 0
        snapped = None

        def landed(frame):
            nonlocal confirmations, snapped
            if is_world(frame):
                fix = self.vision.locate(frame, region, previous=snapped)
                if fix is not None and dist(position(fix), position(point)) * METERS_PER_PIXEL[region] <= 85:
                    snapped = fix
                    confirmations += 1
                    return confirmations >= 2
            confirmations = 0
            return False

        view = self.wait_view(landed, 75)
        if view is None:
            raise RouteError(f"传送后未能确认到达{point.name}附近，已停止移动。")
        self.last_fix = snapped
        return view, snapped

    def close_map(self):
        for _ in range(3):
            frame = self.snapshot()
            if is_world(frame) or not visible_map(frame):
                return
            self.engine.execute(Key("esc"), frame)
            self.engine.wait(.55)

    def teleport(self, view, origin, region, target):
        points = sorted(self.bundle.transfers(region), key=lambda point: dist(position(point), target))
        points = [point for point in points if point.kind != "sceneBorderTransfer" and
                  dist(position(point), target) * METERS_PER_PIXEL[region] <= 310]
        if not points:
            return None
        self.engine.last_step = f"寻找{REGIONS[region]}的传送点"
        self.engine.execute(Key("m"), view)
        map_view = self.wait_view(visible_map, 5)
        if map_view is None:
            return None
        crossing = origin is None or origin.region != region
        around = None if crossing else position(origin)
        submitted = False
        try:
            if crossing:
                map_view = self.choose_region(map_view, region)
            for point in points[:3]:
                identified = self.show_transfer(map_view, region, point, around)
                if identified is None:
                    break
                frame, x, y = identified
                self.engine.execute(Click(x, y), frame)
                candidate = None

                def panel(frame):
                    nonlocal candidate
                    candidate = self.approve_transfer(frame, point.name)
                    return candidate is not None

                confirmed = self.wait_view(panel, 3)
                if confirmed is not None:
                    self.log(f"传送至{REGIONS[region]} · {point.name}")
                    self.engine.last_step = f"确认传送至{point.name}"
                    submitted = True
                    self.engine.execute(Click(*candidate), confirmed)
                    self.last_fix, self.pending = None, ()
                    self.engine.wait(2.5)
                    return self.wait_landing(region, point)
                frame = self.snapshot()
                if not visible_map(frame):
                    break
                self.engine.execute(Key("esc"), frame)
                self.engine.wait(.55)
                map_view = self.snapshot()
                if is_world(map_view):
                    self.engine.execute(Key("m"), map_view)
                    map_view = self.wait_view(visible_map, 4)
                    if map_view is not None and crossing:
                        map_view = self.choose_region(map_view, region)
        finally:
            # Never dismiss a dialog we cannot identify.
            if not submitted:
                self.close_map()
        return None

    def align(self, view, fix, destination):
        aim = bearing(position(fix), destination)
        heading = fix.heading if fix.heading is not None else self.heading_estimate
        if heading is None:
            self.engine.execute(Key("w", .30), view)
            advanced, new = self.get_fix(fix.region)
            self.remember_heading(fix, new)
            return advanced, new, self.heading_estimate
        error = signed_angle(aim, heading)
        if abs(error) <= 12:
            return view, fix, heading
        turn = round(bounds(error * self.turn_gain, -185, 185))
        self.engine.execute(CameraMove(turn), view)
        self.engine.wait(.26)
        current, new = self.get_fix(fix.region)
        if new.heading is not None:
            changed = signed_angle(new.heading, heading)
            if abs(changed) >= 3 and changed * turn > 0:
                self.turn_gain = .7 * self.turn_gain + .3 * bounds(abs(turn / changed), 2, 35)
            self.heading_estimate = new.heading
        else:
            self.heading_estimate = (heading + turn / self.turn_gain) % 360
        return current, new, self.heading_estimate

    def remember_heading(self, old, new):
        if new.heading is not None:
            self.heading_estimate = new.heading
        elif dist(position(new), position(old)) * METERS_PER_PIXEL[new.region] >= 1.3:
            self.heading_estimate = bearing(position(old), position(new))

    def recover(self, view, fix, attempt):
        side = "d" if attempt == 1 else "a"
        self.log(f"{REGIONS[fix.region]}航线前进受阻，尝试后退、侧移和爬升（{attempt}/2）")
        self.engine.execute(Key("s", .35), view)
        view, fix = self.get_fix(fix.region)
        self.engine.execute(Keys((side, "space"), .65), view)
        self.engine.wait(.3)
        self.heading_estimate = None
        return self.get_fix(fix.region)

    def travel(self, view, fix, target, route, arrive_m, scan):
        unit = METERS_PER_PIXEL[fix.region]
        gap = lambda point: dist(position(point), target) * unit
        deadline = monotonic() + bounds(30 + gap(fix) / 5, 30, 135)
        best = gap(fix)
        last_progress = monotonic()
        recovery = 0
        while monotonic() < deadline:
            if gap(fix) <= arrive_m:
                self.observe_sightings(view, fix, route)
                return view, fix, True
            if scan:
                view, fix = self.scan(view, fix, route)
            else:
                self.observe_sightings(view, fix, route)
            view, fix, heading = self.align(view, fix, target)
            if gap(fix) > arrive_m and heading is not None and abs(signed_angle(bearing(position(fix), target), heading)) <= 17:
                seconds = bounds((gap(fix) - arrive_m / 2) / 22, .23, .85)
                if fix.heading is None:
                    seconds = min(seconds, .40)
                self.engine.execute(Key("w", seconds), view)
                old = fix
                view, fix = self.get_fix(fix.region)
                self.remember_heading(old, fix)
            if gap(fix) + 1.8 < best:
                best, last_progress = gap(fix), monotonic()
            if monotonic() - last_progress >= 7:
                recovery += 1
                if recovery > 2:
                    break
                view, fix = self.recover(view, fix, recovery)
                last_progress = monotonic()
        return view, fix, False

    def run(self, regions):
        self.engine.last_step = "确认探索界面和初始小地图位置"
        view = self.wait_view(is_world, 5)
        if view is None:
            raise RouteError("请从大世界画面开始，保持小地图可见并骑上飞行坐骑。")
        view, fix = self.get_fix(None, seconds=15)
        view = self.ensure_mount(view)
        finished = skipped = 0
        for region in regions:
            for segment in self.bundle.segments(region):
                start = position(segment.waypoints[0])
                self.engine.last_step = f"{REGIONS[region]} · {segment.name}"
                self.log(f"沿{REGIONS[region]}航线飞行 · {segment.name}")
                local = fix.region == region
                if not local or dist(position(fix), start) * METERS_PER_PIXEL[region] > 100:
                    transferred = self.teleport(view, fix, region, start)
                    if transferred is not None:
                        view, fix = transferred
                        view = self.ensure_mount(view, reset=True)
                        view, fix = self.get_fix(region)
                    else:
                        view, fix = self.get_fix(None)
                        if fix.region != region or dist(position(fix), start) * METERS_PER_PIXEL[region] > 210:
                            self.log(f"未确认到达{REGIONS[region]}航线起点，跳过 {segment.name}")
                            skipped += 1
                            continue
                for index, (target, altitude, scan) in enumerate(route_visits(segment), 1):
                    self.engine.last_step = f"{REGIONS[region]} · {segment.name} · 第 {index} 步"
                    view, fix, reached = self.travel(view, fix, target, segment.name, segment.arrive_m, scan)
                    if not reached:
                        self.log(f"无法到达{REGIONS[region]}航线目标，已尝试脱困，跳过 {segment.name} 的剩余航点")
                        skipped += 1
                        break
                    if altitude is not None:
                        key = "space" if altitude.key == "up" else "ctrl"
                        action = Key(key, altitude.seconds) if altitude.hover else Keys(("w", key), altitude.seconds)
                        self.engine.execute(action, view)
                        view, fix = self.get_fix(region)
                else:
                    finished += 1
        if not finished:
            raise RouteError(f"未能跑完所选航线。已跳过 {skipped} 段，记录 {self.recorded} 条特殊奇波坐标。")
        outcome = "部分完成" if skipped else "完成"
        return f"{outcome}：跑完 {finished} 段，跳过 {skipped} 段，新增 {self.recorded} 条特殊奇波坐标"


def run_route(engine, bundle, regions, *, log=None):
    if not callable(getattr(engine.device, "camera_move", None)):
        raise RouteError("自动跑图需要开启「操作时置前」以转动视角。")
    return RouteRunner(engine, bundle, log or engine.log).run(regions)
