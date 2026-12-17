"""Capture the game window with WGC and direct input to that window."""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
from ctypes import wintypes as win
from dataclasses import dataclass, replace
from pathlib import PureWindowsPath
import math
import os
import sys
import threading
import time

import numpy as np

from engine import FrameGeometryChanged


GAME_EXE = "AzurPromilia.exe"
GAME_WINDOW_CLASSES = {"UnityWndClass", "UnrealWindow"}
FRAME_MAX_AGE = 0.75
MIN_FRAME_INTERVAL = 0.04
RESIZE_SETTLE = 0.12
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TOKEN_INTEGRITY_LEVEL = 25
ERROR_ACCESS_DENIED = 5


class WindowUnavailable(RuntimeError):
    """The target cannot be observed or acted on safely."""


class WindowResolutionChanged(WindowUnavailable, FrameGeometryChanged):
    """The action was rejected before dispatch because its frame size is outdated."""


class WindowInputDenied(WindowUnavailable):
    """Windows rejected a window message with ERROR_ACCESS_DENIED."""


class AutomationStopped(RuntimeError):
    """The user requested a stop."""


@dataclass(frozen=True)
class Window:
    hwnd: int
    pid: int
    title: str
    exe: str
    width: int = 0
    height: int = 0
    minimized: bool = False
    thread_id: int = 0
    class_name: str = ""
    owner: int = 0


_ENUM_PROC = ctypes.WINFUNCTYPE(win.BOOL, win.HWND, win.LPARAM)
_user = ctypes.WinDLL("user32", use_last_error=True)
_kernel = ctypes.WinDLL("kernel32", use_last_error=True)
_dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
_advapi = ctypes.WinDLL("advapi32", use_last_error=True)


class _SidAndAttributes(ctypes.Structure):
    _fields_ = (("sid", ctypes.c_void_p), ("attributes", win.DWORD))


class _MouseEvent(ctypes.Structure):
    _fields_ = (("x", win.LONG), ("y", win.LONG), ("data", win.DWORD),
                ("flags", win.DWORD), ("time", win.DWORD), ("extra", ctypes.c_size_t))


class _KeyEvent(ctypes.Structure):
    _fields_ = (("vk", win.WORD), ("scan", win.WORD), ("flags", win.DWORD),
                ("time", win.DWORD), ("extra", ctypes.c_size_t))


class _InputEventData(ctypes.Union):
    _fields_ = (("mouse", _MouseEvent), ("key", _KeyEvent))


class _InputEvent(ctypes.Structure):
    _fields_ = (("kind", win.DWORD), ("data", _InputEventData))


def _bind(dll, name, result, *args):
    func = getattr(dll, name)
    func.restype = result
    func.argtypes = args
    return func


_enum_windows = _bind(_user, "EnumWindows", win.BOOL, _ENUM_PROC, win.LPARAM)
_window_text = _bind(_user, "GetWindowTextW", ctypes.c_int, win.HWND, win.LPWSTR, ctypes.c_int)
_window_class = _bind(_user, "GetClassNameW", ctypes.c_int, win.HWND, win.LPWSTR, ctypes.c_int)
_window_pid = _bind(_user, "GetWindowThreadProcessId", win.DWORD, win.HWND, ctypes.POINTER(win.DWORD))
_get_window = _bind(_user, "GetWindow", win.HWND, win.HWND, win.UINT)
_is_visible = _bind(_user, "IsWindowVisible", win.BOOL, win.HWND)
_is_iconic = _bind(_user, "IsIconic", win.BOOL, win.HWND)
_get_client_rect = _bind(_user, "GetClientRect", win.BOOL, win.HWND, ctypes.POINTER(win.RECT))
_get_window_rect = _bind(_user, "GetWindowRect", win.BOOL, win.HWND, ctypes.POINTER(win.RECT))
_client_to_screen = _bind(_user, "ClientToScreen", win.BOOL, win.HWND, ctypes.POINTER(win.POINT))
_physical_to_logical = _bind(_user, "PhysicalToLogicalPointForPerMonitorDPI", win.BOOL,
                             win.HWND, ctypes.POINTER(win.POINT))
_set_dpi = _bind(_user, "SetThreadDpiAwarenessContext", win.HANDLE, win.HANDLE)
_post_message = _bind(_user, "PostMessageW", win.BOOL, win.HWND, win.UINT, win.WPARAM, win.LPARAM)
_foreground = _bind(_user, "GetForegroundWindow", win.HWND)
_set_foreground = _bind(_user, "SetForegroundWindow", win.BOOL, win.HWND)
_get_cursor = _bind(_user, "GetCursorPos", win.BOOL, ctypes.POINTER(win.POINT))
_get_clip_cursor = _bind(_user, "GetClipCursor", win.BOOL, ctypes.POINTER(win.RECT))
_system_metrics = _bind(_user, "GetSystemMetrics", ctypes.c_int, ctypes.c_int)
_window_at_point = _bind(_user, "WindowFromPoint", win.HWND, win.POINT)
_ancestor = _bind(_user, "GetAncestor", win.HWND, win.HWND, win.UINT)
_send_input = _bind(_user, "SendInput", win.UINT, win.UINT, ctypes.POINTER(_InputEvent), ctypes.c_int)
_map_vk = _bind(_user, "MapVirtualKeyW", win.UINT, win.UINT, win.UINT)
_key_state = _bind(_user, "GetAsyncKeyState", ctypes.c_short, ctypes.c_int)
_open_process = _bind(_kernel, "OpenProcess", win.HANDLE, win.DWORD, win.BOOL, win.DWORD)
_close_handle = _bind(_kernel, "CloseHandle", win.BOOL, win.HANDLE)
_process_file = _bind(_kernel, "QueryFullProcessImageNameW", win.BOOL, win.HANDLE, win.DWORD,
                      win.LPWSTR, ctypes.POINTER(win.DWORD))
_open_process_token = _bind(_advapi, "OpenProcessToken", win.BOOL, win.HANDLE, win.DWORD, ctypes.POINTER(win.HANDLE))
_get_token_info = _bind(_advapi, "GetTokenInformation", win.BOOL, win.HANDLE, ctypes.c_int, ctypes.c_void_p,
                        win.DWORD, ctypes.POINTER(win.DWORD))
_valid_sid = _bind(_advapi, "IsValidSid", win.BOOL, ctypes.c_void_p)
_sid_authority_count = _bind(_advapi, "GetSidSubAuthorityCount", ctypes.POINTER(ctypes.c_ubyte), ctypes.c_void_p)
_sid_authority = _bind(_advapi, "GetSidSubAuthority", ctypes.POINTER(win.DWORD), ctypes.c_void_p, win.DWORD)
_dwm_attribute = _bind(_dwm, "DwmGetWindowAttribute", ctypes.c_long, win.HWND, win.DWORD,
                       ctypes.c_void_p, win.DWORD)


@contextmanager
def _physical_pixels():
    previous = _set_dpi(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    if not previous:
        raise WindowUnavailable("无法取得窗口的物理像素坐标。")
    try:
        yield
    finally:
        _set_dpi(previous)


def _identity(hwnd):
    pid = win.DWORD()
    thread_id = _window_pid(hwnd, ctypes.byref(pid))
    return pid.value, thread_id


def _check_identity(window):
    pid, thread_id = _identity(window.hwnd)
    if not pid or pid != window.pid or (window.thread_id and thread_id != window.thread_id):
        raise WindowUnavailable("游戏窗口已关闭或发生变化。")


def _exe(pid):
    handle = _open_process(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return ""
    try:
        size = win.DWORD(32768)
        filename = ctypes.create_unicode_buffer(size.value)
        if _process_file(handle, 0, filename, ctypes.byref(size)):
            return filename.value
        return ""
    finally:
        _close_handle(handle)


def _process_integrity(pid: int) -> int | None:
    process = _open_process(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not process:
        return None
    token = win.HANDLE()
    try:
        if not _open_process_token(process, TOKEN_QUERY, ctypes.byref(token)):
            return None
        length = win.DWORD()
        _get_token_info(token, TOKEN_INTEGRITY_LEVEL, None, 0, ctypes.byref(length))
        if length.value < ctypes.sizeof(_SidAndAttributes):
            return None
        label = ctypes.create_string_buffer(length.value)
        if not _get_token_info(token, TOKEN_INTEGRITY_LEVEL, label, len(label), ctypes.byref(length)):
            return None
        # TOKEN_MANDATORY_LABEL consists of a single SID_AND_ATTRIBUTES member.
        sid = _SidAndAttributes.from_buffer(label).sid
        if not sid or not _valid_sid(sid):
            return None
        count = _sid_authority_count(sid).contents.value
        return _sid_authority(sid, count - 1).contents.value if count else None
    finally:
        if token:
            _close_handle(token)
        _close_handle(process)


def input_requires_elevation(window: Window) -> bool:
    """Return true only if the bound window is verified to have a higher integrity level."""
    try:
        _check_identity(window)
        current = _process_integrity(os.getpid())
        target = _process_integrity(window.pid)
        _check_identity(window)
    except WindowUnavailable:
        return False
    return current is not None and target is not None and target > current


def _cloaked(hwnd):
    value = win.DWORD()
    return _dwm_attribute(hwnd, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value)) == 0 and bool(value.value)


def _client(hwnd):
    rectangle = win.RECT()
    origin = win.POINT()
    with _physical_pixels():
        if not _get_client_rect(hwnd, ctypes.byref(rectangle)) or not _client_to_screen(hwnd, ctypes.byref(origin)):
            raise WindowUnavailable("无法读取游戏窗口的客户区。")
    return origin.x, origin.y, rectangle.right - rectangle.left, rectangle.bottom - rectangle.top


def _check_window(window):
    _check_identity(window)
    if _is_iconic(window.hwnd) or not _is_visible(window.hwnd) or _cloaked(window.hwnd):
        raise WindowUnavailable("游戏窗口已最小化或隐藏，请保持窗口处于打开状态。")
    geometry = _client(window.hwnd)
    size = geometry[2:]
    if min(size) < 1 or max(size) > 32767:
        raise WindowUnavailable("游戏窗口客户区尺寸无效。")
    return geometry


def list_windows() -> list[Window]:
    """List visible top-level windows owned by the exact game executable."""
    candidates = []
    seen = {}

    @_ENUM_PROC
    def collect(hwnd, _):
        if not _is_visible(hwnd) or _cloaked(hwnd):
            return True
        pid, thread_id = _identity(hwnd)
        if not pid or not thread_id:
            return True
        if pid not in seen:
            seen[pid] = _exe(pid)
        exe = seen[pid]
        if PureWindowsPath(exe).name.casefold() != GAME_EXE.casefold():
            return True
        title = ctypes.create_unicode_buffer(1024)
        class_name = ctypes.create_unicode_buffer(256)
        _window_text(hwnd, title, len(title))
        _window_class(hwnd, class_name, len(class_name))
        try:
            _, _, width, height = _client(hwnd)
        except WindowUnavailable:
            return True
        if width > 0 and height > 0 and _identity(hwnd) == (pid, thread_id):
            candidates.append(Window(hwnd, pid, title.value, exe, width, height, bool(_is_iconic(hwnd)),
                                     thread_id, class_name.value, _get_window(hwnd, 4) or 0))  # GW_OWNER
        return True

    if not _enum_windows(collect, 0):
        raise WindowUnavailable("无法枚举 Windows 窗口。")
    return sorted(candidates, key=lambda window: (window.minimized, bool(window.owner),
                                                   window.class_name not in GAME_WINDOW_CLASSES, not window.title,
                                                   -window.width * window.height, window.hwnd))


def preferred_window(candidates) -> Window | None:
    """Choose an unambiguous usable window from verified game candidates."""
    roots = [window for window in candidates if not window.minimized and not window.owner]
    if len(roots) == 1:
        return roots[0]
    main = [window for window in roots if window.class_name in GAME_WINDOW_CLASSES]
    return main[0] if len(main) == 1 else None


def select_window(hwnd: int | None = None) -> Window:
    candidates = list_windows()
    if hwnd is not None:
        candidates = [window for window in candidates if window.hwnd == hwnd]
    if not candidates:
        raise WindowUnavailable(f"找不到可见的 {GAME_EXE} 游戏窗口。")
    window = candidates[0] if len(candidates) == 1 else preferred_window(candidates)
    if window is None:
        handles = "、".join(hex(window.hwnd) for window in candidates)
        raise WindowUnavailable(f"发现多个游戏窗口，请用 --hwnd 指定窗口句柄（{handles}）。")
    _, _, width, height = _check_window(window)
    if (width, height) != (window.width, window.height):
        window = replace(window, width=width, height=height)
    return window


def cancelled() -> bool:
    """Return whether Ctrl+Shift+F12 is pressed, without consuming keyboard input."""
    return all(_key_state(code) & 0x8000 for code in (0x11, 0x10, 0x7B))


def _check_stop(stop_requested):
    if stop_requested():
        raise AutomationStopped("已请求停止运行。")


def _wait(seconds, stop_requested):
    deadline = time.monotonic() + seconds
    while (remaining := deadline - time.monotonic()) > 0:
        _check_stop(stop_requested)
        time.sleep(min(remaining, 0.03))


def _crop_client(frame, hwnd, geometry):
    x, y, width, height = geometry
    frame_height, frame_width = frame.shape[:2]
    if (width, height) == (frame_width, frame_height):
        return frame
    bounds = win.RECT()
    with _physical_pixels():
        dwm_ok = _dwm_attribute(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(bounds), ctypes.sizeof(bounds)) == 0
        if not dwm_ok or (bounds.right - bounds.left, bounds.bottom - bounds.top) != (frame_width, frame_height):
            window_ok = _get_window_rect(hwnd, ctypes.byref(bounds))
            if not window_ok or (bounds.right - bounds.left, bounds.bottom - bounds.top) != (frame_width, frame_height):
                raise WindowUnavailable(f"WGC 帧 ({frame_width}×{frame_height}) 与窗口边界不一致。")
    left, top = x - bounds.left, y - bounds.top
    if left < 0 or top < 0 or left + width > frame_width or top + height > frame_height:
        raise WindowUnavailable("游戏客户区超出 WGC 捕获范围。")
    return np.ascontiguousarray(frame[top:top + height, left:left + width])


class WindowCapture:
    def __init__(self, window: Window, stop_requested=cancelled):
        self.window = window
        self.stop_requested = stop_requested
        self._condition = threading.Condition()
        self._latest = None
        self._failure = None
        self._control = None
        self._capture = None
        self._session_size = None

    def __enter__(self):
        _check_stop(self.stop_requested)
        self._start(_check_window(self.window)[2:])
        return self

    def _start(self, size):
        from windows_capture import WindowsCapture

        self._latest = None
        self._failure = None
        capture = WindowsCapture(cursor_capture=False, window_hwnd=self.window.hwnd)

        @capture.event
        def on_frame_arrived(frame, _control):
            now = time.monotonic()
            with self._condition:
                if self._latest is not None:
                    stamp, received, _image = self._latest
                    if stamp == frame.timespan or now - received < MIN_FRAME_INTERVAL:
                        return
                # Copy while the native mapped buffer is valid. WGC supplies BGRA.
                image = np.ascontiguousarray(frame.frame_buffer[:, :, :3])
                self._latest = (frame.timespan, now, image)
                self._condition.notify_all()

        @capture.event
        def on_closed():
            with self._condition:
                self._failure = "WGC 捕获会话已关闭。"
                self._condition.notify_all()

        try:
            self._control = capture.start_free_threaded()
        except Exception as exc:
            raise WindowUnavailable(f"无法启动游戏窗口的 WGC 捕获：{exc}") from exc
        self._capture = capture
        self._session_size = size

    def read(self, timeout=5.0) -> np.ndarray:
        """Return a recent BGR frame cropped to the game's native client pixels."""
        if self._control is None:
            raise WindowUnavailable("WGC 捕获会话尚未启动。")
        deadline = time.monotonic() + timeout
        issue = "WGC 没有提供新的游戏画面。"
        last_bad = None
        while True:
            _check_stop(self.stop_requested)
            geometry = _check_window(self.window)
            if geometry[2:] != self._session_size:
                if time.monotonic() + RESIZE_SETTLE >= deadline:
                    raise WindowUnavailable("窗口仍在调整大小，未取得尺寸稳定的游戏画面。")
                _wait(RESIZE_SETTLE, self.stop_requested)
                if _check_window(self.window)[2:] == geometry[2:]:
                    # The native pool drops its first frame on resize. Restarting lets a
                    # static window supply a new frame even when no further redraw occurs.
                    self._stop()
                    self._start(geometry[2:])
                    last_bad = None
                continue
            with self._condition:
                if self._failure:
                    raise WindowUnavailable(self._failure)
                latest = self._latest
                now = time.monotonic()
                if latest is not None and now - latest[1] <= FRAME_MAX_AGE and latest[0] != last_bad:
                    _, _, frame = latest
                else:
                    remaining = deadline - now
                    if remaining <= 0:
                        raise WindowUnavailable(issue)
                    self._condition.wait(min(remaining, 0.1))
                    continue
            try:
                image = _crop_client(frame, self.window.hwnd, geometry)
                if image[::8, ::8].max() <= 4:
                    raise WindowUnavailable("WGC 捕获的客户区为黑屏。")
            except WindowUnavailable as error:
                issue = str(error)
                last_bad = latest[0]
                continue
            if _check_window(self.window) == geometry:
                return image
            if time.monotonic() >= deadline:
                raise WindowUnavailable("窗口仍在调整大小，未取得尺寸稳定的游戏画面。")

    def _stop(self):
        control, self._control = self._control, None
        try:
            if control is not None and not control.is_finished():
                control.stop()
        finally:
            self._capture = None

    def __exit__(self, exc_type, _exc, _traceback):
        try:
            self._stop()
        except Exception:
            if exc_type is None:
                raise


_KEYS = {
    "backspace": 0x08, "tab": 0x09, "enter": 0x0D, "shift": 0x10, "ctrl": 0x11,
    "alt": 0x12, "escape": 0x1B, "esc": 0x1B, "space": 0x20,
    "pageup": 0x21, "pagedown": 0x22, "end": 0x23, "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "insert": 0x2D, "delete": 0x2E,
}
_KEYS.update({f"f{index}": 0x6F + index for index in range(1, 25)})


def _key_info(key):
    normalized = key.casefold()
    if len(normalized) == 1 and normalized.isascii() and normalized.isalnum():
        code = ord(normalized.upper())
    else:
        try:
            code = _KEYS[normalized]
        except KeyError:
            raise ValueError(f"不支持的按键：{key}") from None
    scan = _map_vk(code, 4)  # MAPVK_VK_TO_VSC_EX
    parameter = 1 | ((scan & 0xFF) << 16)
    if scan & 0xFF00:
        parameter |= 1 << 24
    return code, parameter


def _point(x, y):
    if not (-32768 <= x <= 32767 and -32768 <= y <= 32767):
        raise WindowUnavailable("鼠标坐标超出 Win32 消息范围。")
    return ((int(y) & 0xFFFF) << 16) | (int(x) & 0xFFFF)


def _logical_point(hwnd, x, y):
    point = win.POINT(x, y)
    if not _physical_to_logical(hwnd, ctypes.byref(point)):
        raise WindowUnavailable("无法将截图坐标转换到目标窗口的 DPI 坐标。")
    return point.x, point.y


def _seconds(value):
    if not math.isfinite(value) or value < 0:
        raise ValueError("按键或拖动时长必须为有限的非负数。")
    return value


class WindowInput:
    def __init__(self, window: Window, stop_requested=cancelled):
        self.window = window
        self.stop_requested = stop_requested
        _check_window(window)
        self._expected_size = None

    def expect_size(self, size: tuple[int, int]):
        """Reject the next action if its source frame no longer fits the client."""
        self._expected_size = size

    def prepare(self, size: tuple[int, int]):
        self.expect_size(size)
        self._ready()

    def _ready(self, *coordinates, gesture_size=None):
        _check_stop(self.stop_requested)
        geometry = _check_window(self.window)
        _, _, width, height = geometry
        current_size = (width, height)
        if gesture_size is not None and current_size != gesture_size:
            raise WindowUnavailable("窗口在拖动过程中改变尺寸，已中断拖动。")
        if self._expected_size is not None and current_size != self._expected_size:
            raise WindowResolutionChanged(f"游戏窗口尺寸已变为 {width}×{height}，请重新识别画面。")
        if any(not (0 <= x < width and 0 <= y < height) for x, y in coordinates):
            raise WindowUnavailable("输入坐标超出游戏客户区。")
        return geometry

    def _finish(self):
        _check_stop(self.stop_requested)
        _check_window(self.window)

    def _mouse_point(self, geometry, x, y, *, screen=False):
        left, top, _, _ = geometry
        logical_x, logical_y = _logical_point(self.window.hwnd, left + int(x), top + int(y))
        if screen:
            return _point(logical_x, logical_y)
        origin_x, origin_y = _logical_point(self.window.hwnd, left, top)
        return _point(logical_x - origin_x, logical_y - origin_y)

    def _post(self, message, wparam, lparam):
        _check_identity(self.window)
        if not _post_message(self.window.hwnd, message, wparam, lparam):
            code = ctypes.get_last_error()
            error = ctypes.WinError(code)
            if code == ERROR_ACCESS_DENIED:
                if input_requires_elevation(self.window):
                    raise WindowInputDenied("Windows 拒绝后台输入（错误 5）。游戏以高于助手的权限运行，请让两者以相同权限启动。") from error
                raise WindowInputDenied("Windows 拒绝后台输入（错误 5）。请检查游戏和助手的运行权限。") from error
            raise WindowUnavailable(f"向游戏窗口发送消息失败：{error}") from error

    def _release(self, messages):
        unwinding = sys.exc_info()[0] is not None
        last_error = None
        for message, wparam, lparam in messages:
            try:
                self._post(message, wparam, lparam)
            except WindowUnavailable as exc:
                last_error = exc
        if last_error and not unwinding:
            raise last_error

    def key(self, key: str, seconds=0.07):
        self.keys((key,), seconds)

    def keys(self, keys: tuple[str, ...], seconds=0.07):
        seconds = _seconds(seconds)
        with self.hold_keys(keys):
            _wait(seconds, self.stop_requested)
        self._finish()

    @contextmanager
    def hold_keys(self, keys):
        codes = dict.fromkeys(_key_info(key) for key in keys)
        self._ready()
        pressed = []
        try:
            for code, parameter in codes:
                alt = code == _KEYS["alt"]
                self._post(0x0104 if alt else 0x0100, code, parameter)
                pressed.append((0x0105 if alt else 0x0101, code, parameter))
            yield
        finally:
            self._release((message, code, parameter | 0xC0000000)
                          for message, code, parameter in reversed(pressed))

    def click(self, x, y, button="left"):
        if button == "left":
            self.drag(x, y, x, y, 0.055)
            return
        if button != "middle":
            raise ValueError(f"不支持的鼠标键：{button}")
        geometry = self._ready((x, y))
        point = self._mouse_point(geometry, x, y)
        self._post(0x0200, 0, point)  # WM_MOUSEMOVE
        self._post(0x0207, 0x10, point)  # WM_MBUTTONDOWN with MK_MBUTTON
        try:
            _wait(0.055, self.stop_requested)
        finally:
            self._release(((0x0208, 0, point),))
        self._finish()

    def drag(self, x1, y1, x2, y2, seconds):
        seconds = _seconds(seconds)
        geometry = self._ready((x1, y1), (x2, y2))
        gesture_size = geometry[2:]
        current = self._mouse_point(geometry, x1, y1)
        self._post(0x0200, 0, current)  # WM_MOUSEMOVE
        self._post(0x0201, 1, current)  # WM_LBUTTONDOWN with MK_LBUTTON
        try:
            if (x1, y1) == (x2, y2):
                _wait(seconds, self.stop_requested)
            else:
                segments = max(1, round(seconds / 0.03))
                started = time.monotonic()
                for index in range(1, segments + 1):
                    fraction = index / segments
                    _wait(max(0.0, started + seconds * fraction - time.monotonic()), self.stop_requested)
                    geometry = self._ready(gesture_size=gesture_size)
                    current = self._mouse_point(geometry, round(x1 + (x2 - x1) * fraction),
                                                round(y1 + (y2 - y1) * fraction))
                    self._post(0x0200, 1, current)
        finally:
            self._release(((0x0202, 0, current),))  # WM_LBUTTONUP
        self._finish()

    def scroll(self, x, y, notches):
        geometry = self._ready((x, y))
        delta = int(notches) * 120
        if not -32768 <= delta <= 32767:
            raise ValueError("滚轮幅度超出 Win32 消息范围。")
        self._post(0x020A, (delta & 0xFFFF) << 16, self._mouse_point(geometry, x, y, screen=True))


class ForegroundWindowInput(WindowInput):
    """Send desktop input only after the selected game has focus."""

    def __init__(self, window, stop_requested=cancelled):
        super().__init__(window, stop_requested)
        self._started = False

    def _verify_focus(self):
        if _foreground() != self.window.hwnd:
            raise WindowUnavailable("游戏失去前台焦点，本次交互已停止。")

    def _ready(self, *coordinates, gesture_size=None):
        geometry = super()._ready(*coordinates, gesture_size=gesture_size)
        if self._started:
            self._verify_focus()
            return geometry
        if input_requires_elevation(self.window):
            raise WindowInputDenied("游戏以较高权限运行，请以管理员身份重开助手。")
        needs_focus = _foreground() != self.window.hwnd
        if needs_focus:
            deadline = time.monotonic() + 2
            while _foreground() != self.window.hwnd and time.monotonic() < deadline:
                _check_stop(self.stop_requested)
                _check_window(self.window)
                _set_foreground(self.window.hwnd)
                _wait(0.20, self.stop_requested)
            if _foreground() != self.window.hwnd:
                raise WindowUnavailable("Windows 未能切换到游戏。请点击游戏窗口后重试。")
        self._verify_focus()
        self._started = True
        if needs_focus:
            raise FrameGeometryChanged("游戏已置前，重新确认画面。")
        return geometry

    def _send(self, event, *, release=False):
        if not release:
            _check_stop(self.stop_requested)
            self._verify_focus()
        if _send_input(1, ctypes.byref(event), ctypes.sizeof(event)) != 1:
            raise WindowInputDenied("Windows 拒绝发送前台键鼠输入。")

    def _mouse(self, flags, data=0, *, x=0, y=0, release=False):
        event = _InputEvent(0, _InputEventData(mouse=_MouseEvent(x=x, y=y, data=data & 0xFFFFFFFF, flags=flags)))
        self._send(event, release=release)

    def camera_move(self, dx: int, dy: int = 0):
        if type(dx) is not int or type(dy) is not int or max(abs(dx), abs(dy)) > 240:
            raise ValueError("视角调整需要在 -240 至 240 范围内的鼠标相对位移。")
        self._ready()
        if dx or dy:
            self._mouse(0x2001, x=dx, y=dy)  # MOVE | MOVE_NOCOALESCE

    def _key(self, code, parameter, *, release=False):
        scan = (parameter >> 16) & 0xFF
        flags = (0x0008 if scan else 0) | ((parameter >> 24) & 1)
        if release:
            flags |= 0x0002
        event = _InputEvent(1, _InputEventData(key=_KeyEvent(0 if scan else code, scan, flags)))
        self._send(event, release=release)

    def _move_cursor(self, geometry, x, y):
        left, top, _, _ = geometry
        point = win.POINT(left + x, top + y)
        with _physical_pixels():
            target = _window_at_point(point)
            if not target or _ancestor(target, 2) != self.window.hwnd:
                raise WindowUnavailable("目标位置被其他窗口遮挡，本次交互已停止。")
            clip = win.RECT()
            if not _get_clip_cursor(ctypes.byref(clip)):
                raise WindowUnavailable("无法读取鼠标可移动范围。")
            if not (clip.left <= point.x < clip.right and clip.top <= point.y < clip.bottom):
                raise WindowUnavailable("游戏锁定了鼠标。请先用 Esc 打开菜单，或按住 Alt 唤出鼠标。")
            # SendInput uses a normalized coordinate across all monitors.
            screen_x, screen_y, width, height = (_system_metrics(index) for index in (76, 77, 78, 79))
            if not (screen_x <= point.x < screen_x + width and screen_y <= point.y < screen_y + height):
                raise WindowUnavailable("按钮位置已超出显示范围。")
            absolute_x = ((point.x - screen_x) * 2 + 1) * 32768 // width
            absolute_y = ((point.y - screen_y) * 2 + 1) * 32768 // height
            current = win.POINT()
            for _ in range(3):
                self._mouse(0xC001, x=absolute_x, y=absolute_y)  # MOVE | VIRTUALDESK | ABSOLUTE
                for _ in range(6):
                    if not _get_cursor(ctypes.byref(current)):
                        raise WindowUnavailable("无法读取鼠标位置，本次交互已停止。")
                    if max(abs(current.x - point.x), abs(current.y - point.y)) <= 1:
                        return
                    _wait(0.02, self.stop_requested)
            raise WindowUnavailable("鼠标没有到达已识别的游戏按钮，本次交互已停止。")

    def _press_at(self, geometry, x, y, flags):
        self._move_cursor(geometry, x, y)
        # Give the game one update to register hover before pressing.
        _wait(0.065, self.stop_requested)
        if self._ready((x, y)) != geometry:
            raise FrameGeometryChanged("游戏窗口在点击前移动，重新确认画面。")
        with _physical_pixels():
            point = win.POINT()
            if not _get_cursor(ctypes.byref(point)):
                raise WindowUnavailable("无法读取鼠标位置，本次交互已停止。")
            expected_x, expected_y = geometry[0] + x, geometry[1] + y
            if max(abs(point.x - expected_x), abs(point.y - expected_y)) > 1:
                raise WindowUnavailable("鼠标在点击前已离开游戏按钮，本次交互已停止。")
            target = _window_at_point(point)
            if not target or _ancestor(target, 2) != self.window.hwnd:
                raise WindowUnavailable("目标位置被其他窗口遮挡，本次交互已停止。")
        self._mouse(flags)

    @contextmanager
    def hold_keys(self, keys):
        codes = dict.fromkeys(_key_info(key) for key in keys)
        self._ready()
        pressed = []
        try:
            for code, parameter in codes:
                self._key(code, parameter)
                pressed.append((code, parameter))
            yield
        finally:
            for code, parameter in reversed(pressed):
                self._key(code, parameter, release=True)

    def click(self, x, y, button="left"):
        if button == "left":
            self.drag(x, y, x, y, 0.09)
            return
        if button != "middle":
            raise ValueError(f"不支持的鼠标键：{button}")
        self._press_at(self._ready((x, y)), x, y, 0x0020)  # middle down
        try:
            _wait(0.055, self.stop_requested)
        finally:
            self._mouse(0x0040, release=True)

    def drag(self, x1, y1, x2, y2, seconds):
        seconds = _seconds(seconds)
        geometry = self._ready((x1, y1), (x2, y2))
        gesture_size = geometry[2:]
        self._press_at(geometry, x1, y1, 0x0002)  # left down
        try:
            if (x1, y1) == (x2, y2):
                _wait(seconds, self.stop_requested)
            else:
                steps = max(1, round(seconds / 0.03))
                for index in range(1, steps + 1):
                    _wait(seconds / steps, self.stop_requested)
                    part = index / steps
                    geometry = self._ready(gesture_size=gesture_size)
                    self._move_cursor(geometry, round(x1 + (x2 - x1) * part), round(y1 + (y2 - y1) * part))
        finally:
            self._mouse(0x0004, release=True)

    def scroll(self, x, y, notches):
        self._move_cursor(self._ready((x, y)), x, y)
        self._mouse(0x0800, int(notches) * 120)
