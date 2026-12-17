"""Wait for the game window, optionally opening a configured Windows shortcut or executable."""

import ctypes
from ctypes import wintypes
import math
import os
from pathlib import Path
from time import monotonic, sleep

from windows_io import (
    GAME_EXE, AutomationStopped, Window, WindowUnavailable, list_windows, preferred_window, select_window,
)


class _ProcessEntry(ctypes.Structure):
    _fields_ = (
        ("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
        ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
        ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
        ("name", wintypes.WCHAR * 260),
    )


def _game_process_running() -> bool:
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    snapshot = kernel.CreateToolhelp32Snapshot
    snapshot.argtypes = (wintypes.DWORD, wintypes.DWORD)
    snapshot.restype = wintypes.HANDLE
    first, following = kernel.Process32FirstW, kernel.Process32NextW
    for step in (first, following):
        step.argtypes = (wintypes.HANDLE, ctypes.POINTER(_ProcessEntry))
        step.restype = wintypes.BOOL
    close = kernel.CloseHandle
    close.argtypes = (wintypes.HANDLE,)
    close.restype = wintypes.BOOL

    processes = snapshot(0x00000002, 0)  # TH32CS_SNAPPROCESS
    if processes == ctypes.c_void_p(-1).value:
        raise WindowUnavailable("无法读取 Windows 进程列表，无法确认游戏是否已在启动。")
    try:
        process = _ProcessEntry(size=ctypes.sizeof(_ProcessEntry))
        if not first(processes, ctypes.byref(process)):
            raise WindowUnavailable("无法读取 Windows 进程列表，无法确认游戏是否已在启动。")
        while process.name.casefold() != GAME_EXE.casefold():
            if not following(processes, ctypes.byref(process)):
                return False
        return True
    finally:
        close(processes)


def _open_configured(path, log):
    try:
        launch_file = Path(path).expanduser().resolve(strict=True)
    except (OSError, RuntimeError, ValueError) as exc:
        raise WindowUnavailable(f"找不到配置的游戏启动文件：{path}") from exc
    if launch_file.suffix.casefold() not in {".exe", ".lnk"} or not launch_file.is_file():
        raise WindowUnavailable("请选择存在的游戏启动程序（.exe）或快捷方式（.lnk）。")
    try:
        if launch_file.suffix.casefold() == ".lnk":
            os.startfile(str(launch_file), "open")
        else:
            os.startfile(str(launch_file), "open", "", str(launch_file.parent))
    except OSError as exc:
        if getattr(exc, "winerror", None) == 1223:
            raise WindowUnavailable("Windows 启动请求已取消。") from exc
        raise WindowUnavailable(f"无法打开已配置的游戏启动文件：{exc}") from exc
    log(f"已打开 {launch_file.name}，等待游戏客户端。若出现启动器，请在其中选择开始游戏。")


def wait_for_game_window(launch_path, stop_requested, log, timeout=90) -> Window:
    """Open the configured file at most once when no game process is running."""
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("等待游戏窗口的时限必须大于 0。")

    deadline = monotonic() + timeout
    startup_seen = False
    observed = None
    last_status = None
    waiting_status = f"等待 {GAME_EXE} 游戏窗口。"
    while True:
        if stop_requested():
            raise AutomationStopped("已停止等待游戏窗口。")
        if monotonic() >= deadline:
            raise WindowUnavailable(f"等待游戏窗口超时。{last_status or waiting_status}")

        windows = list_windows()
        if windows:
            startup_seen = True
            usable = [window for window in windows if min(window.width, window.height) >= 320]
            selected = preferred_window(usable)
            if selected is None:
                observed = None
                if all(window.minimized for window in windows):
                    status = "游戏窗口已最小化，请恢复窗口。"
                elif len(usable) > 1:
                    status = "检测到多个游戏窗口，请关闭多余窗口或停止后手动选择。"
                else:
                    status = "检测到游戏窗口，正在等候主窗口。"
            else:
                identity = (selected.hwnd, selected.pid, selected.thread_id)
                if identity == observed:
                    try:
                        current = select_window(selected.hwnd)
                    except WindowUnavailable:
                        observed = None
                    else:
                        if (current.hwnd, current.pid, current.thread_id) == identity:
                            return current
                        observed = None
                else:
                    observed = identity
                status = "正在确认游戏主窗口。"
        else:
            observed = None
            if not startup_seen:
                startup_seen = True
                if _game_process_running():
                    waiting_status = f"检测到 {GAME_EXE} 正在运行，等待游戏主窗口。"
                elif launch_path:
                    if stop_requested():
                        raise AutomationStopped("已停止等待游戏窗口。")
                    _open_configured(launch_path, log)
                else:
                    waiting_status = "未配置游戏启动文件。请手动打开游戏，助手会继续等待窗口。"
            status = waiting_status

        if status != last_status:
            log(status)
            last_status = status
        sleep(min(0.35, max(0, deadline - monotonic())))
