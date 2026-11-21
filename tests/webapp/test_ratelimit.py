"""C-14 on every chat turn: length cap, one turn every 3 seconds, 30 per session per hour."""

from webapp.ratelimit import (
    MAX_MESSAGE_CHARS,
    TURNS_PER_SESSION_PER_HOUR,
    RollingLimit,
    TurnLimiter,
    TurnRefusal,
)


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


def test_messages_over_1000_characters_are_refused():
    limiter = TurnLimiter(Clock())
    assert MAX_MESSAGE_CHARS == 1_000
    assert limiter.check("s", "x" * 1_001).refusal is TurnRefusal.TOO_LONG
    assert limiter.check("s", "x" * 1_000).ok


def test_one_turn_every_three_seconds():
    clock = Clock()
    limiter = TurnLimiter(clock)
    assert limiter.check("s", "hi").ok
    clock.now += 2
    too_fast = limiter.check("s", "again")
    assert too_fast.refusal is TurnRefusal.TOO_FAST and too_fast.retry_after >= 1
    clock.now += 1
    assert limiter.check("s", "again").ok
    assert limiter.check("other-session", "hi").ok


def test_thirty_turns_per_session_per_hour():
    clock = Clock()
    limiter = TurnLimiter(clock)
    results = []
    for _ in range(TURNS_PER_SESSION_PER_HOUR + 1):
        results.append(limiter.check("s", "hi"))
        clock.now += 3
    assert sum(r.ok for r in results) == 30
    assert results[-1].refusal is TurnRefusal.TOO_MANY
    clock.now += 3600
    assert limiter.check("s", "hi").ok


def test_refused_turns_are_not_counted():
    clock = Clock()
    limiter = TurnLimiter(clock)
    limiter.check("s", "hi")
    for _ in range(50):
        limiter.check("s", "too fast")  # all refused, none counted
    clock.now += 3
    assert limiter.check("s", "hi").ok


def test_rolling_limit():
    limit = RollingLimit(2, 10)
    assert limit.allow("k", 0) and limit.allow("k", 1) and not limit.allow("k", 2)
    assert limit.allow("k", 10.5)
