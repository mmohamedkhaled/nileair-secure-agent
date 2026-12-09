"""D3 conversation memory in Postgres (C-15, R-02). Owner: Khaled; Postgres version 8 Dec 2026.

Same methods as ``harness.memory.ConversationMemory``, on ``d3_memory.turns``. Every call is
one transaction that first declares its conversation (``nileair.case_id``); row-level
security then shows and accepts only that conversation's rows for svc_harness, so a query
that forgets its filter still cannot read or write another passenger's turns. It is a guard
against bugs, not a boundary against a compromised harness: the harness declares the key
itself and runs inside the web app, which holds every session's case anyway. The last
``MAX_TURNS`` turns are kept, as in memory. Built with svc_staff's connection it reads
transcripts and cannot write.
"""

from __future__ import annotations

from collections.abc import Callable

import psycopg

from harness.memory import MAX_TURNS, Turn
from llm_client.redaction import Redacted, redact_text


class PostgresConversationMemory:
    def __init__(self, connect: Callable[[], psycopg.Connection]) -> None:
        self._connect = connect  # dbkit.connect(Service.HARNESS), or STAFF to read only

    @staticmethod
    def _declare(conn: psycopg.Connection, key: str) -> None:
        conn.execute("SELECT set_config('nileair.case_id', %s, true)", (key,))

    def history(self, key: str) -> list[Turn]:
        """This conversation's turns, oldest first."""
        with self._connect() as conn, conn.transaction():
            self._declare(conn, key)
            rows = conn.execute(
                "SELECT passenger_text, passenger_redacted, agent_text, actions "
                "FROM d3_memory.turns WHERE key = %s ORDER BY seq DESC LIMIT %s",
                (key, MAX_TURNS),
            ).fetchall()
        return [Turn(*row) for row in reversed(rows)]

    def add(
        self,
        key: str,
        passenger_text: str,
        agent_text: str,
        known: dict[str, Redacted] | None = None,
        actions: str = "",
    ) -> Turn:
        """Store one finished turn. The oldest turn drops out once there are MAX_TURNS."""
        turn = Turn(
            passenger_text=passenger_text,
            passenger_redacted=redact_text(passenger_text, known),
            agent_text=agent_text,
            actions=actions,
        )
        with self._connect() as conn, conn.transaction():
            self._declare(conn, key)
            conn.execute(
                "INSERT INTO d3_memory.turns "
                "(key, passenger_text, passenger_redacted, agent_text, actions) "
                "VALUES (%s, %s, %s, %s, %s)",
                (key, turn.passenger_text, turn.passenger_redacted, turn.agent_text, turn.actions),
            )
            conn.execute(
                "DELETE FROM d3_memory.turns WHERE key = %s AND seq NOT IN ("
                "SELECT seq FROM d3_memory.turns WHERE key = %s ORDER BY seq DESC LIMIT %s)",
                (key, key, MAX_TURNS),
            )
        return turn

    def forget(self, key: str) -> None:
        """Drop a conversation entirely (an idle guest session, DD-102)."""
        with self._connect() as conn, conn.transaction():
            self._declare(conn, key)
            conn.execute("DELETE FROM d3_memory.turns WHERE key = %s", (key,))
