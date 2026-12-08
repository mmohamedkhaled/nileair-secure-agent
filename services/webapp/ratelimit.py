"""Rate limits for the web side of C-14 and C-37. Owner: Khaled.

- ``RollingLimit``: at most N events per key in any rolling window (an hour, a day).
- ``TurnLimiter``: the limit on every chat turn: at most 1,000 characters, one turn every
  3 seconds, and 30 turns per session per hour.

Both are safe to call from several request threads at once, and both forget keys that
have been idle for a whole window, so a stream of new keys (random IPs or session IDs)
can't grow memory without bound (DD-102).
"""

from __future__ import annotations

import threading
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

SWEEP_EVERY = 1_024  # calls between sweeps of idle keys


class RollingLimit:
    """At most ``limit`` events per key in any rolling ``window_seconds``."""

    def __init__(self, limit: int, window_seconds: float = HOUR) -> None:
        self.limit = limit
        self.window_seconds = window_seconds
        self._events: dict[str, deque[float]] = {}
        self._lock = threading.Lock()
        self._calls = 0

    def has_room(self, key: str, now: float) -> bool:
        with self._lock:
            return self._count(key, now) < self.limit

    def record(self, key: str, now: float) -> None:
        with self._lock:
            self._events.setdefault(key, deque()).append(now)

    def allow(self, key: str, now: float) -> bool:
        """Check and, if there is room, count one event. Atomic."""
        with self._lock:
            if self._count(key, now) >= self.limit:
                return False
            self._events.setdefault(key, deque()).append(now)
            return True

    def free_at(self, key: str, now: float) -> float:
        """When the key next has room: ``now`` if it has room already."""
        with self._lock:
            if self._count(key, now) < self.limit:
                return now
            return self._events[key][0] + self.window_seconds

    def _count(self, key: str, now: float) -> int:
        """Events for ``key`` still inside the window. Never creates a key (DD-102)."""
        self._calls += 1
        if self._calls % SWEEP_EVERY == 0:
            self._sweep(now)
        events = self._events.get(key)
        if events is None:
            return 0
        while events and events[0] <= now - self.window_seconds:
            events.popleft()
        if not events:
            del self._events[key]
            return 0
        return len(events)

    def _sweep(self, now: float) -> None:
        cutoff = now - self.window_seconds
        for key in [k for k, ev in self._events.items() if not ev or ev[-1] <= cutoff]:
            del self._events[key]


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


def memory_limits(scope: str, limit: int, window_seconds: float) -> RollingLimit:
    """The default ``limits`` factory: in this process. ``webapp.state_pg.postgres_limits``
    is the shared one, which survives a restart."""
    return RollingLimit(limit, window_seconds)


class TurnLimiter:
    """Checked before every chat turn reaches the harness (C-14, web side)."""

    def __init__(
        self, clock: Callable[[], float] = time.time, *, limits: Callable = memory_limits
    ) -> None:
        self.clock = clock
        self._last: dict[str, float] = {}
        self._hourly = limits("turns_per_session", TURNS_PER_SESSION_PER_HOUR, HOUR)
        self._lock = threading.Lock()
        self._calls = 0

    def check(self, session_id: str, text: str) -> TurnCheck:
        now = self.clock()
        if len(text) > MAX_MESSAGE_CHARS:
            return TurnCheck(TurnRefusal.TOO_LONG)
        with self._lock:  # check and record in one step, so two requests can't both pass
            self._calls += 1
            if self._calls % SWEEP_EVERY == 0:
                for sid in [s for s, t in self._last.items() if t <= now - HOUR]:
                    del self._last[sid]
            since = now - self._last.get(session_id, float("-inf"))
            if since < MIN_SECONDS_BETWEEN_TURNS:
                return TurnCheck(TurnRefusal.TOO_FAST, int(MIN_SECONDS_BETWEEN_TURNS - since) + 1)
            if not self._hourly.allow(session_id, now):
                return TurnCheck(TurnRefusal.TOO_MANY, HOUR)
            self._last[session_id] = now
            return TurnCheck()
