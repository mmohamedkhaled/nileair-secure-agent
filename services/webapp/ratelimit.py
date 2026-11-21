"""Rate limits for the web side of C-14 and C-37. Owner: Khaled.

- ``RollingLimit``: at most N events per key in any rolling window (an hour, a day).
- ``TurnLimiter``: the limit on every chat turn: at most 1,000 characters, one turn every
  3 seconds, and 30 turns per session per hour.
"""

from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

HOUR = 60 * 60
DAY = 24 * HOUR

MAX_MESSAGE_CHARS = 1_000
MIN_SECONDS_BETWEEN_TURNS = 3
TURNS_PER_SESSION_PER_HOUR = 30


class RollingLimit:
    """At most ``limit`` events per key in any rolling ``window_seconds``."""

    def __init__(self, limit: int, window_seconds: float = HOUR) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._events: dict[str, deque[float]] = {}

    def has_room(self, key: str, now: float) -> bool:
        events = self._events.setdefault(key, deque())
        while events and events[0] <= now - self.window_seconds:
            events.popleft()
        return len(events) < self.limit

    def record(self, key: str, now: float) -> None:
        self._events.setdefault(key, deque()).append(now)

    def allow(self, key: str, now: float) -> bool:
        """Check and, if there is room, count one event."""
        if not self.has_room(key, now):
            return False
        self.record(key, now)
        return True


class TurnRefusal(StrEnum):
    TOO_LONG = "too_long"
    TOO_FAST = "too_fast"
    TOO_MANY = "too_many"


@dataclass(frozen=True)
class TurnCheck:
    refusal: TurnRefusal | None = None
    retry_after: int = 0

    @property
    def ok(self) -> bool:
        return self.refusal is None


class TurnLimiter:
    """Checked before every chat turn reaches the harness (C-14, web side)."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._last: dict[str, float] = {}
        self._hourly = RollingLimit(TURNS_PER_SESSION_PER_HOUR, HOUR)

    def check(self, session_id: str, text: str) -> TurnCheck:
        now = self.clock()
        if len(text) > MAX_MESSAGE_CHARS:
            return TurnCheck(TurnRefusal.TOO_LONG)
        since = now - self._last.get(session_id, float("-inf"))
        if since < MIN_SECONDS_BETWEEN_TURNS:
            return TurnCheck(TurnRefusal.TOO_FAST, int(MIN_SECONDS_BETWEEN_TURNS - since) + 1)
        if not self._hourly.allow(session_id, now):
            return TurnCheck(TurnRefusal.TOO_MANY, HOUR)
        self._last[session_id] = now
        return TurnCheck()
