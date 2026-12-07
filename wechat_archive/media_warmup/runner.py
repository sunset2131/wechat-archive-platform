"""Drive one warm-up session and record what actually landed.

The runner owns every stop condition so the platform driver stays thin and so
the whole policy can be unit-tested with a fake client.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Iterable, Protocol

from ..logging import get_logger
from .plan import WarmupTarget

logger = get_logger(__name__)

DEFAULT_NO_PROGRESS_LIMIT = 12
DEFAULT_NO_PROGRESS_SECONDS = 90.0


class WarmupDriver(Protocol):
    """The minimum a client driver must do to make WeChat fetch an image."""

    def attach(self) -> bool: ...

    def open_conversation(self, name: str) -> bool: ...

    def open_gallery(self) -> bool: ...

    def open_first_image(self) -> bool: ...

    def step(self) -> bool: ...

    def foreground_ok(self) -> bool: ...

    def close(self) -> None: ...


@dataclass
class WarmupResult:
    attempted: int = 0
    harvested: list[str] = field(default_factory=list)
    stop_reason: str = "completed"
    duration_seconds: float = 0.0

    @property
    def harvested_count(self) -> int:
        return len(self.harvested)


@dataclass
class WarmupLimits:
    max_steps: int = 60
    max_minutes: float = 20.0
    no_progress_limit: int = DEFAULT_NO_PROGRESS_LIMIT
    no_progress_seconds: float = DEFAULT_NO_PROGRESS_SECONDS
    step_seconds: float = 1.2
    settle_seconds: float = 15.0


def run_warmup(
    targets: Iterable[WarmupTarget],
    driver: WarmupDriver,
    harvest: Callable[[], Iterable[str]],
    conversation_name: str,
    *,
    limits: WarmupLimits | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    should_stop: Callable[[], bool] | None = None,
) -> WarmupResult:
    """Open one conversation and walk its images until every target is fetched.

    ``harvest`` must persist whatever landed and return the digests that became
    available. Progress is measured only by those digests, never by clicks:
    clicking an expired image changes nothing and must count as a miss.
    """
    limits = limits or WarmupLimits()
    pending = {target.md5 for target in targets}
    result = WarmupResult()
    started = clock()

    def stop_requested() -> bool:
        return bool(should_stop and should_stop())

    try:
        if not driver.attach():
            result.stop_reason = "client_unavailable"
            return result
        if not driver.open_conversation(conversation_name):
            result.stop_reason = "conversation_not_found"
            return result
        if not driver.open_gallery():
            result.stop_reason = "gallery_not_found"
            return result
        if not driver.open_first_image():
            result.stop_reason = "viewer_not_found"
            return result

        sleep(limits.settle_seconds)
        landed = {digest.lower() for digest in harvest()}
        if landed & pending:
            result.harvested.extend(sorted(landed & pending))
            pending -= landed

        misses = 0
        last_progress = clock()
        while pending:
            if stop_requested():
                result.stop_reason = "interrupted"
                return result
            if result.attempted >= limits.max_steps:
                result.stop_reason = "step_limit"
                return result
            if (clock() - started) / 60 >= limits.max_minutes:
                result.stop_reason = "time_limit"
                return result
            if (clock() - last_progress) >= limits.no_progress_seconds:
                result.stop_reason = "no_progress_time"
                return result
            if not driver.foreground_ok():
                result.stop_reason = "foreground_lost"
                return result

            if not driver.step():
                result.stop_reason = "driver_step_failed"
                return result
            result.attempted += 1
            sleep(limits.step_seconds)
            landed = {digest.lower() for digest in harvest()}
            fresh = landed & pending
            if fresh:
                misses = 0
                last_progress = clock()
                result.harvested.extend(sorted(fresh))
                pending -= fresh
            else:
                misses += 1
                if misses >= limits.no_progress_limit:
                    result.stop_reason = "no_progress_steps"
                    return result
        result.stop_reason = "completed"
        return result
    finally:
        result.duration_seconds = round(clock() - started, 1)
        try:
            driver.close()
        except Exception:  # pragma: no cover - best effort cleanup
            logger.debug("关闭微信查看器失败", exc_info=False)
        logger.info(
            "图片补采结束：原因=%s 尝试=%s 命中=%s",
            result.stop_reason,
            result.attempted,
            result.harvested_count,
        )
