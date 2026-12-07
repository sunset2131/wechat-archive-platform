"""Minimal Win32 helpers for the WeChat warm-up driver.

Everything here is read/click only: the module never injects code into WeChat,
never reads process memory, and never touches credentials. It is intentionally
isolated so the driver state machine can be tested without Windows.
"""

from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes

IS_WINDOWS = sys.platform == "win32"

VK_ESCAPE = 0x1B
VK_RETURN = 0x0D
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_LEFT = 0x25
VK_RIGHT = 0x27
VK_PRIOR = 0x21
VK_NEXT = 0x22
WM_CLOSE = 0x0010
SW_RESTORE = 9
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002


def _libraries():
    if not IS_WINDOWS:
        raise OSError("Win32 UI helpers are only available on Windows")
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    return user32, kernel32


if IS_WINDOWS:
    _user32, _kernel32 = _libraries()
    try:  # Coordinates must match physical pixels on scaled displays.
        _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:  # pragma: no cover - older Windows builds
        try:
            ctypes.WinDLL("shcore").SetProcessDpiAwareness(2)
        except Exception:
            pass


class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _PROCESS_ENTRY(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", wintypes.WCHAR * 260),
    ]


def _window_text(hwnd: int, *, class_name: bool = False) -> str:
    buffer = ctypes.create_unicode_buffer(512)
    if class_name:
        _user32.GetClassNameW(hwnd, buffer, 512)
    else:
        _user32.GetWindowTextW(hwnd, buffer, 512)
    return buffer.value


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    rect = _RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(rect))
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def is_visible(hwnd: int) -> bool:
    return bool(_user32.IsWindowVisible(hwnd))


def foreground_window() -> int:
    return int(_user32.GetForegroundWindow())


def activate(hwnd: int) -> bool:
    """Best-effort foreground switch; returns whether it succeeded."""
    current = foreground_window()
    if current == hwnd:
        return True
    thread_fg = _user32.GetWindowThreadProcessId(current, None)
    thread_me = _kernel32.GetCurrentThreadId()
    attached = False
    try:
        attached = bool(_user32.AttachThreadInput(thread_me, thread_fg, True))
        _user32.ShowWindow(hwnd, SW_RESTORE)
        _user32.BringWindowToTop(hwnd)
        _user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            _user32.AttachThreadInput(thread_me, thread_fg, False)
    time.sleep(0.2)
    return foreground_window() == hwnd


def top_level_windows() -> list[int]:
    handles: list[int] = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def _collect(hwnd, _lparam):  # noqa: ANN001
        handles.append(int(hwnd))
        return True

    _user32.EnumWindows(_collect, 0)
    return handles


def find_windows(*, class_prefix: str | None = None, title_contains: str | None = None) -> list[int]:
    matches = []
    for hwnd in top_level_windows():
        if not is_visible(hwnd):
            continue
        if class_prefix and not _window_text(hwnd, class_name=True).startswith(class_prefix):
            continue
        if title_contains and title_contains not in _window_text(hwnd):
            continue
        matches.append(hwnd)
    return matches


def process_names() -> dict[int, str]:
    snapshot = _kernel32.CreateToolhelp32Snapshot(0x00000002, 0)
    entry = _PROCESS_ENTRY()
    entry.dwSize = ctypes.sizeof(_PROCESS_ENTRY)
    names: dict[int, str] = {}
    try:
        while _kernel32.Process32NextW(snapshot, ctypes.byref(entry)):
            names[int(entry.th32ProcessID)] = entry.szExeFile
    finally:
        _kernel32.CloseHandle(snapshot)
    return names


def window_pid(hwnd: int) -> int:
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return int(pid.value)


def click(x: int, y: int) -> None:
    _user32.SetCursorPos(int(x), int(y))
    time.sleep(0.05)
    _user32.mouse_event(0x0002, 0, 0, 0, 0)
    time.sleep(0.03)
    _user32.mouse_event(0x0004, 0, 0, 0, 0)
    time.sleep(0.15)


def click_relative(hwnd: int, rx: float, ry: float) -> None:
    left, top, width, height = window_rect(hwnd)
    click(left + int(width * rx), top + int(height * ry))


def scroll_relative(hwnd: int, rx: float, ry: float, delta: int) -> None:
    left, top, width, height = window_rect(hwnd)
    _user32.SetCursorPos(left + int(width * rx), top + int(height * ry))
    time.sleep(0.05)
    _user32.mouse_event(0x0800, 0, 0, int(delta), 0)
    time.sleep(0.2)


def press(vk: int, *, modifiers: tuple[int, ...] = ()) -> None:
    for modifier in modifiers:
        _user32.keybd_event(modifier, 0, 0, 0)
    _user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.03)
    _user32.keybd_event(vk, 0, 2, 0)
    for modifier in reversed(modifiers):
        _user32.keybd_event(modifier, 0, 2, 0)
    time.sleep(0.1)


def _open_clipboard() -> bool:
    for _ in range(10):
        if _user32.OpenClipboard(0):
            return True
        time.sleep(0.05)
    return False


def set_clipboard_text(text: str) -> bool:
    if not _open_clipboard():
        return False
    try:
        _user32.EmptyClipboard()
        data = ctypes.create_unicode_buffer(text)
        size = ctypes.sizeof(data)
        handle = _kernel32.GlobalAlloc(GMEM_MOVEABLE, size)
        if not handle:
            return False
        pointer = _kernel32.GlobalLock(handle)
        ctypes.memmove(pointer, data, size)
        _kernel32.GlobalUnlock(handle)
        if not _user32.SetClipboardData(CF_UNICODETEXT, handle):
            _kernel32.GlobalFree(handle)
            return False
        return True
    finally:
        _user32.CloseClipboard()


def paste_text(text: str) -> bool:
    if not set_clipboard_text(text):
        return False
    press(0x56, modifiers=(VK_CONTROL,))  # V
    return True


def close_window(hwnd: int) -> None:
    _user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)


def resolve_conversation_hint(display_name: str) -> str:
    """Normalise a chat name for clipboard search (strip surrounding spaces)."""
    return display_name.strip()
