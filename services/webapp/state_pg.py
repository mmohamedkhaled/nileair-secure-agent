"""The web app's limits in Postgres (C-13, C-14, C-37). Owner: Khaled; 8 Dec 2026.

``PostgresRollingLimit`` has ``RollingLimit``'s methods and ``PostgresBackoff`` has
``Backoff``'s, on ``webapp_state`` (svc_webapp only). A restart of the web app therefore no
longer hands out a fresh quota of login-code emails (T-36) or clears a guesser's backoff
(T-1), and more than one web-app worker would share one count. Each check-and-count runs in
one transaction under an advisory lock for its scope and key, so two requests at once can
never both take the last slot.
"""

from __future__ import annotations

from collections.abc import Callable

import psycopg

from webapp.login import BACKOFF_FIRST_SECONDS, BACKOFF_MAX_SECONDS

Connect = Callable[[], psycopg.Connection]


class PostgresRollingLimit:
    """At most ``limit`` events per key in any rolling ``window_seconds``."""

    def __init__(self, connect: Connect, scope: str, limit: int, window_seconds: float) -> None:
        self._connect, self.scope = connect, scope
        self.limit, self.window_seconds = limit, window_seconds

    def _events(self, conn: psycopg.Connection, key: str, now: float) -> list[float]:
        conn.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"{self.scope}|{key}",))
        conn.execute(
            "DELETE FROM webapp_state.limit_events WHERE scope = %s AND key = %s AND at <= %s",
            (self.scope, key, now - self.window_seconds),
        )
        rows = conn.execute(
            "SELECT at FROM webapp_state.limit_events WHERE scope = %s AND key = %s ORDER BY at",
            (self.scope, key),
        ).fetchall()
        return [r[0] for r in rows]

    def _insert(self, conn: psycopg.Connection, key: str, now: float) -> None:
        conn.execute(
            "INSERT INTO webapp_state.limit_events (scope, key, at) VALUES (%s, %s, %s)",
            (self.scope, key, now),
        )

    def has_room(self, key: str, now: float) -> bool:
        with self._connect() as conn, conn.transaction():
            return len(self._events(conn, key, now)) < self.limit

    def record(self, key: str, now: float) -> None:
        with self._connect() as conn, conn.transaction():
            self._insert(conn, key, now)

    def allow(self, key: str, now: float) -> bool:
        """Check and, if there is room, count one event. Atomic across requests and workers."""
        with self._connect() as conn, conn.transaction():
            if len(self._events(conn, key, now)) >= self.limit:
                return False
            self._insert(conn, key, now)
            return True

    def free_at(self, key: str, now: float) -> float:
        """When the key next has room: ``now`` if it has room already."""
        with self._connect() as conn, conn.transaction():
            events = self._events(conn, key, now)
        if len(events) < self.limit:
            return now
        return events[0] + self.window_seconds


def postgres_limits(connect: Connect) -> Callable[[str, int, float], PostgresRollingLimit]:
    """The factory LoginService, TurnLimiter and GuestGate take as ``limits``."""
    return lambda scope, limit, window: PostgresRollingLimit(connect, scope, limit, window)


class PostgresBackoff:
    """Growing wait after failures, per key. Never a permanent block."""

    def __init__(self, connect: Connect) -> None:
        self._connect = connect

    def wait_seconds(self, key: str, now: float) -> float:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT until FROM webapp_state.backoff WHERE key = %s", (key,)
            ).fetchone()
            conn.execute(  # forget entries idle for an hour after their wait ended (DD-102)
                "DELETE FROM webapp_state.backoff WHERE until <= %s", (now - 3600,)
            )
        return max(0.0, (row[0] if row else 0.0) - now)

    def fail(self, key: str, now: float) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO webapp_state.backoff AS b (key, failures, until)
                VALUES (%(key)s, 1, %(now)s + %(first)s)
                ON CONFLICT (key) DO UPDATE SET
                  failures = b.failures + 1,
                  until = %(now)s + least(%(first)s * power(2, b.failures), %(max)s)
                """,
                {
                    "key": key,
                    "now": now,
                    "first": BACKOFF_FIRST_SECONDS,
                    "max": BACKOFF_MAX_SECONDS,
                },  # fmt: skip
            )

    def reset(self, key: str) -> None:
        with self._connect() as conn:
            conn.execute("DELETE FROM webapp_state.backoff WHERE key = %s", (key,))
