"""Keyboard-only walker for an already-open WeChat image viewer.

Why this shape: opening the viewer is the only action that makes WeChat fetch an
original, and the viewer walks the conversation with the arrow keys. The walker
therefore never clicks anything. It cannot reach a call button, a send box or a
menu, which keeps an unattended run harmless.

Preconditions:
* the WeChat image viewer (``图片与视频``) is already open on the target chat;
* WeChat stays the foreground application; if focus is lost the walk stops.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Protocol

from ..logging import get_logger
from . import win32 as w
from .plan import WarmupTarget

logger = get_logger(__name__)

PREVIEW_KEYWORDS = ("图片", "视频")


def _preview_windows() -> list[int]:
    """The viewer title is "图片和视频" on some builds and "图片与视频" on others."""
    return [
        hwnd
        for hwnd in w.find_windows(class_prefix="Qt")
        if all(keyword in w._window_text(hwnd) for keyword in PREVIEW_KEYWORDS)
    ]


class ViewerWalker(Protocol):
    def attach(self) -> bool: ...
    def step(self) -> bool: ...
    def foreground_ok(self) -> bool: ...
    def close(self) -> None: ...


@dataclass
class WindowsViewerWalker:
    requires_foreground: bool = True
    preview_hwnd: int | None = None
    _closed: bool = field(default=False, init=False)

    def attach(self) -> bool:
        for _ in range(5):
            previews = _preview_windows()
            if previews:
                self.preview_hwnd = previews[0]
                return self.foreground_ok()
            time.sleep(0.4)
        return False

    def foreground_ok(self) -> bool:
        if not self.requires_foreground:
            return True
        fg = w.foreground_window()
        if not fg:
            return False
        return w.process_names().get(w.window_pid(fg), "").lower() == "weixin.exe"

    def _preview_is_foreground(self) -> bool:
        """Only the viewer itself may receive keys; anything else stops the walk."""
        return bool(self.preview_hwnd) and w.foreground_window() == self.preview_hwnd

    def step(self) -> bool:
        if not self.foreground_ok():
            return False
        if not _preview_windows():
            return False
        if not self._preview_is_foreground():
            # A video player or any other window took the keyboard. Do not steal
            # focus back: stop and let the operator decide.
            return False
        w.press(w.VK_LEFT)
        return True

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self.preview_hwnd and w.foreground_window() != self.preview_hwnd:
                return
            w.press(w.VK_ESCAPE)
        except Exception:  # pragma: no cover - best effort
            pass


@dataclass
class WalkResult:
    steps: int = 0
    harvested: list[str] = field(default_factory=list)
    stop_reason: str = "completed"
    duration_seconds: float = 0.0


def walk_viewer(
    targets: Iterable[WarmupTarget],
    walker: ViewerWalker,
    harvest: Callable[[], Iterable[str]],
    *,
    max_steps: int = 3000,
    max_minutes: float = 45.0,
    step_seconds: float = 0.45,
    harvest_every: int = 40,
    no_progress_seconds: float = 240.0,
    close_on_exit: bool = True,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    should_stop: Callable[[], bool] | None = None,
) -> WalkResult:
    pending = {target.md5 for target in targets}
    result = WalkResult()
    started = clock()
    last_progress = started
    if not walker.attach():
        result.stop_reason = "viewer_not_open"
        return result
    try:
        while pending:
            if should_stop and should_stop():
                result.stop_reason = "interrupted"
                return result
            if result.steps >= max_steps:
                result.stop_reason = "step_limit"
                return result
            if (clock() - started) / 60 >= max_minutes:
                result.stop_reason = "time_limit"
                return result
            if (clock() - last_progress) >= no_progress_seconds:
                result.stop_reason = "no_progress"
                return result
            if not walker.step():
                result.stop_reason = "viewer_lost"
                return result
            result.steps += 1
            sleep(step_seconds)
            if result.steps % max(1, harvest_every) == 0:
                logger.info("走查进度：%s 步，%s 秒，待补 %s 张", result.steps, int(clock() - started), len(pending))
                landed = {digest.lower() for digest in harvest()}
                fresh = landed & pending
                if fresh:
                    result.harvested.extend(sorted(fresh))
                    pending -= fresh
                    last_progress = clock()
                else:
                    logger.debug("查看器前进 %s 步，暂无新图片", result.steps)
        result.stop_reason = "completed"
        return result
    finally:
        result.duration_seconds = round(clock() - started, 1)
        try:
            if close_on_exit:
                walker.close()
        except Exception:  # pragma: no cover
            pass
        logger.info(
            "查看器走查结束：原因=%s 步数=%s 命中=%s",
            result.stop_reason,
            result.steps,
            len(result.harvested),
        )
