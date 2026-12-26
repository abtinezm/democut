"""Who is watching the work this thread is doing, and may they stop it?

A render started from the command line needs neither: it blocks, and Ctrl+C
ends it. A render started by an AI client or the Studio needs both. Rather than
pass a callback through every function of two engines, the job says once
"this thread is watched", and the two places that matter look it up: the
renderers name their stages, and :func:`democut.ffmpeg.run` checks for a
cancellation while a child process runs.

Without a watcher every function here does nothing.
"""

from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Callable, Iterator, Optional

_LOCAL = threading.local()


class Cancelled(RuntimeError):
    """The watcher asked for the work to stop. Not a failure."""

    def __init__(self, reason: str = "cancelled"):
        super().__init__(reason)
        self.reason = reason


class Activity(object):
    """One watched piece of work. ``report(share, message)`` gets 0 to 1."""

    def __init__(self, report: Optional[Callable[[float, str], None]] = None,
                 cancelled: Optional[Callable[[], bool]] = None,
                 tick: Optional[Callable[[], None]] = None):
        self._report = report
        self._cancelled = cancelled
        self._tick = tick
        self._low, self._high = 0.0, 1.0
        self.share = 0.0
        self.message = ""

    def check(self) -> None:
        if self._tick:
            self._tick()
        if self._cancelled and self._cancelled():
            raise Cancelled()

    def report(self, share: float, message: str) -> None:
        # Never backwards: MCP requires it, and a bar that retreats is a lie.
        self.share = max(self.share, min(1.0, max(0.0, share)))
        self.message = message
        if self._report:
            self._report(self.share, message)


def current() -> Optional[Activity]:
    return getattr(_LOCAL, "activity", None)


@contextmanager
def watching(activity: Activity) -> Iterator[Activity]:
    previous = current()
    _LOCAL.activity = activity
    try:
        yield activity
    finally:
        _LOCAL.activity = previous


def lent(work: Callable) -> Callable:
    """The same work, for another thread: watched by whoever watches this one."""
    activity = current()

    def watched(*given):
        if activity is None:
            return work(*given)
        with watching(activity):
            return work(*given)
    return watched


def stage(low: float, high: float, message: str) -> None:
    """The work enters a stage that goes from ``low`` to ``high`` of the whole."""
    activity = current()
    if activity:
        activity.check()
        activity._low, activity._high = low, high
        activity.report(low, message)


def within(share: float, message: str) -> None:
    """Progress inside the current stage, 0 to 1."""
    activity = current()
    if activity:
        activity.report(activity._low + (activity._high - activity._low)
                        * min(1.0, max(0.0, share)), message)
