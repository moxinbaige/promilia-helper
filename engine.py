from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from time import monotonic, sleep
from typing import Callable

import cv2
import numpy as np


SIZE = (1920, 1080)
ROOT = Path(__file__).resolve().parent


class RouteError(RuntimeError):
    pass


class StaminaDepleted(RouteError):
    pass


class FrameGeometryChanged(RouteError):
    pass


@dataclass(frozen=True)
class Template:
    path: str
    rect: tuple[int, int, int, int]
    threshold: float = 0.84
    margin: int | tuple[int, int] = 14
    shape_only: bool = False

    @cached_property
    def image(self) -> np.ndarray:
        path = ROOT / self.path
        image = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        x1, y1, x2, y2 = self.rect
        if image is None or image.shape[:2] != (y2 - y1, x2 - x1):
            raise ValueError(f"模板尺寸与标注不符：{path}")
        if max(image.std(axis=(0, 1))) < 4:
            raise ValueError(f"模板缺少可辨识的细节：{path}")
        return bright_details(image) if self.shape_only else image


def bright_details(image):
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return np.maximum(gray - cv2.GaussianBlur(gray, (0, 0), 2.0), 0)


@dataclass(frozen=True)
class Match:
    score: float
    center: tuple[int, int]


def content_bounds(frame: np.ndarray) -> tuple[int, int, int, int]:
    height, width = frame.shape[:2]
    expected_width = min(width, round(height * 16 / 9))
    expected_height = min(height, round(width * 9 / 16))
    x = (width - expected_width) // 2
    y = (height - expected_height) // 2

    def has_bars(pixels, pad, end):
        if pad < 12:
            return False
        upper = pixels[:pad - 3:4, ::4]
        lower = pixels[end + 3::4, ::4]
        upper_content = pixels[pad + 3:pad + 23:2, ::4]
        lower_content = pixels[end - 23:end - 3:2, ::4]
        return (all((bar.max(axis=2) > 12).mean() < .002 for bar in (upper, lower))
                and all((strip.max(axis=2) > 28).mean() > .10 for strip in (upper_content, lower_content)))

    if has_bars(frame, y, y + expected_height):
        return 0, y, width, expected_height
    if has_bars(frame.swapaxes(0, 1), x, x + expected_width):
        return x, 0, expected_width, height
    return 0, 0, width, height


class Vision:
    def __init__(self, frame: np.ndarray, templates: dict[str, Template]):
        self.height, self.width = frame.shape[:2]
        if min(self.width, self.height) < 320:
            raise RouteError(f"客户区 {self.width}×{self.height} 过小，无法识别游戏界面")
        self.left, self.top, self.content_width, self.content_height = content_bounds(frame)
        content = frame[self.top:self.top + self.content_height, self.left:self.left + self.content_width]
        interpolation = cv2.INTER_AREA if self.content_width > SIZE[0] and self.content_height > SIZE[1] else cv2.INTER_LINEAR
        self.frame = content if (self.content_width, self.content_height) == SIZE else cv2.resize(content, SIZE, interpolation=interpolation)
        self.templates = templates
        self.matches: dict[str, Match] = {}

    def measure(self, name: str) -> Match:
        if name not in self.matches:
            template = self.templates[name]
            left, top, right, bottom = template.rect
            mx, my = template.margin if isinstance(template.margin, tuple) else (template.margin,) * 2
            x = max(0, left - mx)
            y = max(0, top - my)
            area = self.frame[y:min(SIZE[1], bottom + my), x:min(SIZE[0], right + mx)]
            if template.shape_only:
                area = bright_details(area)
            scores = cv2.matchTemplate(area, template.image, cv2.TM_CCOEFF_NORMED)
            _, score, _, (dx, dy) = cv2.minMaxLoc(scores)
            self.matches[name] = Match(score, (x + dx + (right - left) // 2, y + dy + (bottom - top) // 2))
        return self.matches[name]

    def has(self, name: str) -> bool:
        return self.measure(name).score >= self.templates[name].threshold

    def matches_all(self, names: tuple[str, ...]) -> bool:
        return all(self.has(name) for name in names)

    def client_point(self, point: tuple[int, int]) -> tuple[int, int]:
        x, y = point
        if not (0 <= x < SIZE[0] and 0 <= y < SIZE[1]):
            raise RouteError(f"输入位置超出客户区：{point}")
        return (self.left + x * self.content_width // SIZE[0],
                self.top + y * self.content_height // SIZE[1])


@dataclass(frozen=True)
class Click:
    x: int
    y: int
    button: str = "left"


@dataclass(frozen=True)
class ClickMatch:
    name: str
    dx: int = 0
    dy: int = 0
    modifiers: tuple[str, ...] = ()


@dataclass(frozen=True)
class ClickResolved:
    resolve: Callable[[Vision], tuple[int, int] | None]


@dataclass(frozen=True)
class Key:
    name: str
    seconds: float = 0.07


@dataclass(frozen=True)
class Keys:
    names: tuple[str, ...]
    seconds: float


@dataclass(frozen=True)
class CameraMove:
    dx: int
    dy: int = 0


@dataclass(frozen=True)
class Drag:
    x1: int
    y1: int
    x2: int
    y2: int
    seconds: float


@dataclass(frozen=True)
class DragMatch:
    name: str
    dx: int
    dy: int
    x2: int
    y2: int
    seconds: float


@dataclass(frozen=True)
class Scroll:
    x: int
    y: int
    notches: int


@dataclass(frozen=True)
class Pause:
    seconds: float


Action = Click | ClickMatch | ClickResolved | Key | Keys | CameraMove | Drag | DragMatch | Scroll | Pause


@dataclass(frozen=True)
class Guard:
    when: tuple[str, ...]
    action: Click | ClickMatch
    reason: str
    stop_type: type[RouteError] = RouteError


@dataclass(frozen=True)
class Case:
    when: tuple[str, ...]
    actions: tuple[Action, ...] = ()
    to: str | None = None
    result: str | None = None
    absent: tuple[str, ...] = ()
    predicate: Callable[[Vision], bool] | None = None
    runner: Callable[["Engine", Vision], str] | None = None

    def matches(self, vision: Vision) -> bool:
        return (vision.matches_all(self.when) and not any(vision.has(item) for item in self.absent)
                and (self.predicate is None or self.predicate(vision)))


@dataclass(frozen=True)
class State:
    cases: tuple[Case, ...]
    timeout: float = 15
    capture_timeout: float | None = None


@dataclass(frozen=True)
class Task:
    id: str
    name: str
    start: str
    states: dict[str, State]
    timeout: float = 180
    hint: str = ""


def validate(templates: dict[str, Template], tasks: dict[str, Task], guards: tuple[Guard, ...]):
    def check_names(names):
        for name in names:
            if name not in templates:
                raise ValueError(f"未定义模板：{name}")

    def check_actions(actions):
        for action in actions:
            if isinstance(action, (ClickMatch, DragMatch)):
                check_names((action.name,))

    for template in templates.values():
        x1, y1, x2, y2 = template.rect
        if not (0 <= x1 < x2 <= SIZE[0] and 0 <= y1 < y2 <= SIZE[1]):
            raise ValueError(f"模板标注超出 1920×1080：{template.path}")
        _ = template.image

    for guard in guards:
        if not guard.when:
            raise ValueError("全局拦截必须有画面条件")
        check_names(guard.when)
        check_actions((guard.action,))

    for task in tasks.values():
        if task.start not in task.states or task.timeout <= 0:
            raise ValueError(f"任务入口或超时无效：{task.id}")
        for name, state in task.states.items():
            if not state.cases or state.timeout <= 0 or (state.capture_timeout is not None and state.capture_timeout <= 0):
                raise ValueError(f"状态没有有效分支：{task.id}/{name}")
            for case in state.cases:
                if not case.when or sum(item is not None for item in (case.to, case.result, case.runner)) != 1:
                    raise ValueError(f"分支必须有画面条件和一个去向：{task.id}/{name}")
                if case.to is not None and case.to not in task.states:
                    raise ValueError(f"分支去向不存在：{task.id}/{name} → {case.to}")
                check_names(case.when + case.absent)
                check_actions(case.actions)


class Engine:
    def __init__(self, capture, device, templates, guards=(), cancelled=lambda: False, log=print,
                 recover_overlay=None):
        self.capture = capture
        self.device = device
        self.templates = templates
        self.guards = guards
        self.cancelled = cancelled
        self.log = log
        self.recover_overlay = recover_overlay
        self.last_frame = None
        self.last_step = None
        self.capture_timeout = None

    def check_cancel(self):
        if self.cancelled():
            raise KeyboardInterrupt

    def wait(self, seconds):
        deadline = monotonic() + seconds
        while (remaining := deadline - monotonic()) > 0:
            self.check_cancel()
            sleep(min(0.10, remaining))

    def snapshot(self, timeout=None):
        self.check_cancel()
        timeout = self.capture_timeout if timeout is None else timeout
        frame = self.capture.read() if timeout is None else self.capture.read(timeout=timeout)
        if self.last_frame is not None and self.last_frame.shape[:2] != frame.shape[:2]:
            height, width = frame.shape[:2]
            self.log(f"已适配游戏窗口 {width}×{height}")
        self.last_frame = frame
        return Vision(self.last_frame, self.templates)

    def execute(self, action, vision):
        self.check_cancel()
        if not isinstance(action, Pause) and hasattr(self.device, "expect_size"):
            self.device.expect_size((vision.width, vision.height))
        if isinstance(action, ClickMatch):
            if not vision.has(action.name):
                raise RouteError(f"点击控件已移出识别范围：{action.name}")
            x, y = vision.measure(action.name).center
            point = vision.client_point((x + action.dx, y + action.dy))
            if action.modifiers:
                with self.device.hold_keys(action.modifiers):
                    self.wait(0.18)
                    self.device.click(*point)
            else:
                self.device.click(*point)
        elif isinstance(action, Click):
            point = vision.client_point((action.x, action.y))
            if action.button == "left":
                self.device.click(*point)
            else:
                self.device.click(*point, button=action.button)
        elif isinstance(action, ClickResolved):
            point = action.resolve(vision)
            if point is None:
                raise RouteError("点击前已无法确认所选目标。")
            self.device.click(*vision.client_point(point))
        elif isinstance(action, Key):
            self.device.key(action.name, action.seconds)
        elif isinstance(action, Keys):
            self.device.keys(action.names, action.seconds)
        elif isinstance(action, CameraMove):
            move = getattr(self.device, "camera_move", None)
            if move is None:
                raise RouteError("当前输入模式无法转动游戏视角。")
            move(action.dx, action.dy)
        elif isinstance(action, Drag):
            start = vision.client_point((action.x1, action.y1))
            end = vision.client_point((action.x2, action.y2))
            self.device.drag(*start, *end, action.seconds)
        elif isinstance(action, DragMatch):
            if not vision.has(action.name):
                raise RouteError(f"拖拽起点已移出识别范围：{action.name}")
            x, y = vision.measure(action.name).center
            start = vision.client_point((x + action.dx, y + action.dy))
            end = vision.client_point((action.x2, action.y2))
            self.device.drag(*start, *end, action.seconds)
        elif isinstance(action, Scroll):
            self.device.scroll(*vision.client_point((action.x, action.y)), action.notches)
        elif isinstance(action, Pause):
            self.wait(action.seconds)
        else:
            raise TypeError(f"未知操作：{action!r}")

    def protect(self, vision):
        for guard in self.guards:
            if not vision.matches_all(guard.when):
                continue
            self.execute(guard.action, vision)
            deadline = monotonic() + 3
            missing = 0
            while monotonic() < deadline:
                self.wait(0.25)
                missing = 0 if self.snapshot().has(guard.when[0]) else missing + 1
                if missing >= 2:
                    raise guard.stop_type(f"{guard.reason}。已取消补充体力")
            raise RouteError(f"{guard.reason}。已发出关闭操作，弹窗仍在，已停止本次运行")

    def run(self, task: Task) -> str:
        deadline = monotonic() + task.timeout
        name = task.start
        previous_step = None
        self.log(f"开始 {task.name}")
        while monotonic() < deadline:
            self.last_step = name
            state = task.states[name]
            state_deadline = min(deadline, monotonic() + state.timeout)
            while (remaining := state_deadline - monotonic()) > 0:
                if state.capture_timeout is None:
                    vision = self.snapshot()
                else:
                    vision = self.snapshot(timeout=min(state.capture_timeout, remaining))
                try:
                    self.protect(vision)
                    if self.recover_overlay is not None and self.recover_overlay(self, vision):
                        state_deadline = min(deadline, monotonic() + state.timeout)
                        continue
                except FrameGeometryChanged:
                    continue
                case = next((case for case in state.cases if case.matches(vision)), None)
                if case is None:
                    self.wait(0.24)
                    continue
                step = (name, case.when)
                if step != previous_step:
                    self.log(f"  {name} · {', '.join(case.when)}")
                    previous_step = step
                try:
                    for index, action in enumerate(case.actions):
                        if index and not isinstance(action, Pause):
                            refreshed = self.snapshot()
                            if (refreshed.width, refreshed.height) != (vision.width, vision.height):
                                raise FrameGeometryChanged("输入步骤中游戏窗口改变了大小，已停止当前任务")
                            vision = refreshed
                            self.protect(vision)
                        self.execute(action, vision)
                except FrameGeometryChanged:
                    if index:
                        raise
                    continue
                if case.result is not None:
                    return case.result
                if case.runner is not None:
                    prepare = getattr(self.device, "prepare", None)
                    if prepare is not None:
                        try:
                            prepare((vision.width, vision.height))
                        except FrameGeometryChanged:
                            continue
                    return case.runner(self, vision)
                name = case.to
                self.wait(0.45)
                break
            else:
                raise RouteError(f"{task.name}未确认步骤「{name}」的画面，已停止")
        raise RouteError(f"{task.name}达到任务时限，已停止")


def encode_image(path: Path, frame: np.ndarray):
    path.parent.mkdir(parents=True, exist_ok=True)
    ok, data = cv2.imencode(".png", frame)
    if not ok:
        raise OSError("无法保存截图")
    data.tofile(path)
