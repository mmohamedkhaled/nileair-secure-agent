"""Server-side sessions and device IDs. Owner: Khaled.

The browser holds only random IDs, in HttpOnly, SameSite=Strict cookies. Everything else
(the PNR now; the mode and the K1 token from Task 7) stays on the server in the session
record. Task 7 adds modes, eligibility and token minting.
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass

SESSION_COOKIE = "nileair_session"
DEVICE_COOKIE = "nileair_device"
SESSION_TTL_SECONDS = 30 * 60  # matches the K1 token's 30-minute expiry


def new_id() -> str:
    """A random, unguessable ID (256 bits)."""
    return secrets.token_urlsafe(32)


@dataclass
class Session:
    session_id: str
    pnr: str | None
    expires_at: float


class SessionStore:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._sessions: dict[str, Session] = {}

    def create(self, pnr: str | None) -> Session:
        session = Session(new_id(), pnr, self.clock() + SESSION_TTL_SECONDS)
        self._sessions[session.session_id] = session
        return session

    def get(self, session_id: str | None) -> Session | None:
        session = self._sessions.get(session_id or "")
        if session is None or self.clock() >= session.expires_at:
            self._sessions.pop(session_id or "", None)
            return None
        return session
