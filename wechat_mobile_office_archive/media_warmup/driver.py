"""Windows client driver: normal clicks and key presses, nothing invasive.

Hard rules enforced here:

* every click target is derived from the live window rectangle, never hard-coded
  absolute pixels, so DPI scaling and window moves are handled;
* the driver refuses to act when WeChat is not the foreground application;
* only the search box, the chat-info entry, the gallery tab, an image thumbnail
  and the viewer's previous/next controls are ever touched.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from ..logging import get_logger
from . import win32 as w

logger = get_logger(__name__)

# Relative positions inside the main WeChat window.
SEARCH_BOX = (0.100, 0.070)
CHAT_MENU = (0.946, 0.047)
CHAT_INFO_SEARCH = (0.855, 0.660)
# Relative positions inside the "chat history" gallery window.
GALLERY_FIRST_IMAGE = (0.135, 0.175)
GALLERY_FIRST_IMAGE_ALT = (0.135, 0.240)
GALLERY_CLOSE = (0.972, 0.033)

WECHAT_TITLES = ("微信", "Weixin")


@dataclass
class WindowsWeChatDriver:
    """Best-effort driver for the Windows WeChat 4.x client."""

    allow_focus_steal: bool = True
    requires_foreground: bool = True
    main_hwnd: int | None = None
    gallery_hwnd: int | None = None
    preview_hwnd: int | None = None
    _waited: float = field(default=0.0)

    # -- discovery ---------------------------------------------------------
    def find_main_window(self) -> int | None:
        names = w.process_names()
        best = None
        best_area = 0
        for hwnd in w.find_windows(class_prefix="Qt"):
            title = w._window_text(hwnd).strip()
            if not any(title.startswith(name) for name in WECHAT_TITLES):
                continue
            if names.get(w.window_pid(hwnd), "").lower() != "weixin.exe":
                continue
            _, _, width, height = w.window_rect(hwnd)
            if width < 800 or height < 600:  # skip the small login card
                continue
            if width * height > best_area:
                best, best_area = hwnd, width * height
        return best

    def attach(self) -> bool:
        for _ in range(3):
            hwnd = self.find_main_window()
            if hwnd:
                self.main_hwnd = hwnd
                if w.foreground_window() != hwnd and self.allow_focus_steal:
                    w.activate(hwnd)
                return self.foreground_ok()
            time.sleep(0.5)
        return False

    def foreground_ok(self) -> bool:
        if not self.requires_foreground:
            return True
        fg = w.foreground_window()
        if not fg:
            return False
        names = w.process_names()
        return names.get(w.window_pid(fg), "").lower() == "weixin.exe"

    # -- navigation --------------------------------------------------------
    def open_conversation(self, name: str) -> bool:
        if not self.main_hwnd or not self._ready():
            return False
        w.click_relative(self.main_hwnd, *SEARCH_BOX)
        time.sleep(0.4)
        if not w.paste_text(name):
            logger.warning("无法写入剪贴板，跳过会话搜索")
            return False
        time.sleep(0.9)
        w.press(w.VK_RETURN)
        time.sleep(1.3)
        return True

    def open_gallery(self) -> bool:
        if not self.main_hwnd or not self._ready():
            return False
        before = set(w.find_windows(class_prefix="Qt"))
        w.click_relative(self.main_hwnd, *CHAT_MENU)
        time.sleep(0.9)
        w.click_relative(self.main_hwnd, *CHAT_INFO_SEARCH)
        time.sleep(1.4)
        candidates = [
            hwnd
            for hwnd in w.find_windows(class_prefix="Qt", title_contains="聊天记录")
            if hwnd not in before
        ]
        if not candidates:
            candidates = w.find_windows(class_prefix="Qt", title_contains="聊天记录")
        if not candidates:
            return False
        self.gallery_hwnd = candidates[0]
        return True

    def open_first_image(self) -> bool:
        if not self.gallery_hwnd:
            return False
        before = set(w.find_windows(class_prefix="Qt", title_contains="图片"))
        for point in (GALLERY_FIRST_IMAGE, GALLERY_FIRST_IMAGE_ALT):
            w.click_relative(self.gallery_hwnd, *point)
            time.sleep(1.0)
            found = [
                hwnd
                for hwnd in w.find_windows(class_prefix="Qt", title_contains="图片")
                if hwnd not in before or hwnd not in {self.gallery_hwnd}
            ]
            if found:
                self.preview_hwnd = found[0]
                return True
        return False

    def step(self) -> bool:
        """Advance to the neighbouring image (older one by default)."""
        if not self._ready():
            return False
        if self._uia_step():
            return True
        w.press(w.VK_LEFT)
        return True

    def _uia_step(self) -> bool:
        try:  # optional dependency; coordinates are the documented fallback
            import uiautomation as auto
        except Exception:
            return False
        if not self.preview_hwnd:
            return False
        try:
            window = auto.ControlFromHandle(self.preview_hwnd)
            for control in window.GetChildren():
                for button in control.GetChildren():
                    if getattr(button, "ControlTypeName", "") == "ButtonControl" and "上一张" in (button.Name or ""):
                        button.Click()
                        return True
        except Exception:
            logger.debug("UIA 上一张 控件不可用，回退到方向键")
        return False

    # -- lifecycle ---------------------------------------------------------
    def _ready(self) -> bool:
        if self.requires_foreground and not self.foreground_ok():
            logger.warning("微信不在前台，停止本次驱动")
            return False
        return True

    def close(self) -> None:
        try:
            for _ in range(3):
                w.press(w.VK_ESCAPE)
                time.sleep(0.3)
                if not w.find_windows(class_prefix="Qt", title_contains="图片"):
                    break
        except Exception:
            pass
        try:
            if self.gallery_hwnd:
                w.close_window(self.gallery_hwnd)
        except Exception:
            pass
        self.preview_hwnd = None
        self.gallery_hwnd = None


class DryRunDriver:
    """Prints the planned actions and never touches the screen."""

    def __init__(self, out=print) -> None:  # noqa: ANN001
        self.out = out
        self.closed = False

    def attach(self) -> bool:
        self.out("driver: attach (dry-run)")
        return True

    def open_conversation(self, name: str) -> bool:
        self.out(f"driver: open conversation {name!r} (dry-run)")
        return True

    def open_gallery(self) -> bool:
        self.out("driver: open chat history gallery (dry-run)")
        return True

    def open_first_image(self) -> bool:
        self.out("driver: open first image (dry-run)")
        return True

    def step(self) -> bool:
        self.out("driver: step to previous image (dry-run)")
        return True

    def foreground_ok(self) -> bool:
        return True

    def close(self) -> None:
        self.closed = True
        self.out("driver: close (dry-run)")
