"""Server-side sessions and device IDs. Owner: Khaled.

The browser holds only random IDs, in HttpOnly, SameSite=Strict cookies. Everything else
stays on the server in the session record: the mode, the case, and the K1 token, which is
never sent to the browser, never logged (it is left out of the record's repr) and never
placed in the model's context (C-30).
"""

from __future__ import annotations

import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from contracts.token import Mode
from harness.loop import CaseSession
from webapp.rebooking import FlightOption
from webapp.tokens import tools_for

SESSION_COOKIE = "nileair_session"
DEVICE_COOKIE = "nileair_device"
SESSION_TTL_SECONDS = 30 * 60  # matches the K1 token's 30-minute expiry


def new_id() -> str:
    """A random, unguessable ID (256 bits)."""
    return secrets.token_urlsafe(32)


@dataclass
class Session:
    session_id: str
    mode: Mode
    expires_at: float
    guest: bool  # True for a guest (no login); False for a logged-in passenger
    token: str = field(default="", repr=False)  # never printed or logged
    pnr: str | None = None
    case_id: str | None = None
    passenger_name: str | None = field(default=None, repr=False)
    # The latest structured search_flights result: the only flights a passenger can
    # confirm (C-17, DD-83). Kept on the server, never taken from the model's text.
    flight_options: tuple[FlightOption, ...] = ()
    # The passenger ticked "Email me a copy": only then does the token list send_email.
    email_ok: bool = False

    def for_harness(self) -> CaseSession:
        """What the harness needs: the mode and case, plus values it must redact."""
        return CaseSession(
            session_id=self.session_id,
            mode=self.mode,
            allowed_tools=tools_for(self.mode, email_ok=self.email_ok),
            case_id=self.case_id,
            pnr=self.pnr,
            passenger_name=self.passenger_name,
        )


class SessionStore:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._sessions: dict[str, Session] = {}
        self._created = 0

    def create(
        self,
        *,
        mode: Mode,
        guest: bool,
        mint: Callable[[str], str],
        pnr: str | None = None,
        case_id: str | None = None,
        passenger_name: str | None = None,
    ) -> Session:
        """Create a session; ``mint(session_id)`` returns its K1 token."""
        self._created += 1
        if self._created % 256 == 0:  # forget expired sessions now and then (DD-102)
            now = self.clock()
            for sid in [s for s, rec in self._sessions.items() if now >= rec.expires_at]:
                self._sessions.pop(sid, None)
        session_id = new_id()
        session = Session(
            session_id=session_id,
            mode=mode,
            expires_at=self.clock() + SESSION_TTL_SECONDS,
            guest=guest,
            token=mint(session_id),
            pnr=pnr,
            case_id=case_id,
            passenger_name=passenger_name,
        )
        self._sessions[session_id] = session
        return session

    def get(self, session_id: str | None) -> Session | None:
        session = self._sessions.get(session_id or "")
        if session is None or self.clock() >= session.expires_at:
            self._sessions.pop(session_id or "", None)
            return None
        return session

    def end(self, session_id: str) -> None:
        """Log out: the session and its token are gone from the server at once."""
        self._sessions.pop(session_id, None)
