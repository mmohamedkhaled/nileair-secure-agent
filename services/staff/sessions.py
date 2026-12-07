"""Staff sessions, login backoff and anti-forgery tokens. Owner: Mansour.

- Sessions live on the server; the browser holds only a random ID in an HttpOnly,
  SameSite=Strict, Secure cookie. A session ends after 8 hours (M1 Table 13) or 30 idle
  minutes, whichever comes first.
- Each session also has a public ``ref``, a second random ID that goes into audit rows, so
  the audit view never shows a value that would let someone take over a session.
- Failed logins back off per staff ID and per address (5 failures, then a 15-minute wait),
  never a permanent lockout that an attacker could use to keep a supervisor out.
- Every POST needs an anti-forgery token: an HMAC of the session ID (or, before login, of
  a pre-login cookie) under a per-process key.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from contracts.seed import StaffRole
from staff.accounts import StaffAccount

SESSION_COOKIE = "nileair_staff"
PRELOGIN_COOKIE = "nileair_staff_pre"
ABSOLUTE_TTL = 8 * 3600
IDLE_TTL = 30 * 60
MAX_FAILURES = 5
BACKOFF_SECONDS = 15 * 60
UNMASK_TTL = 15 * 60  # a supervisor's reason unmasks for 15 minutes


def new_id() -> str:
    return secrets.token_urlsafe(32)


@dataclass
class StaffSession:
    session_id: str = field(repr=False)
    ref: str
    staff_id: str
    name: str
    role: StaffRole
    created_at: float
    last_seen: float
    unmasked_cases: dict[str, float] = field(default_factory=dict)  # case_id -> until
    unmasked_audit_until: float = 0.0

    @property
    def supervisor(self) -> bool:
        return self.role is StaffRole.SUPERVISOR


class StaffSessions:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._sessions: dict[str, StaffSession] = {}
        self._lock = threading.Lock()

    def create(self, account: StaffAccount) -> StaffSession:
        now = self.clock()
        s = StaffSession(
            session_id=new_id(),
            ref=secrets.token_hex(6),
            staff_id=account.staff_id,
            name=account.name,
            role=account.role,
            created_at=now,
            last_seen=now,
        )
        with self._lock:
            self._sessions[s.session_id] = s
        return s

    def get(self, session_id: str | None) -> StaffSession | None:
        now = self.clock()
        with self._lock:
            s = self._sessions.get(session_id or "")
            if s is None:
                return None
            if now - s.created_at >= ABSOLUTE_TTL or now - s.last_seen >= IDLE_TTL:
                self._sessions.pop(s.session_id, None)
                return None
            s.last_seen = now
            return s

    def end(self, session_id: str) -> None:
        with self._lock:
            self._sessions.pop(session_id, None)


class LoginBackoff:
    """Per staff ID and per address: after 5 failures, wait 15 minutes. Success resets."""

    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self._fails: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def wait_seconds(self, *keys: str) -> int:
        now = self.clock()
        with self._lock:
            waits = []
            for k in keys:
                recent = [t for t in self._fails.get(k, []) if now - t < BACKOFF_SECONDS]
                self._fails[k] = recent
                if len(recent) >= MAX_FAILURES:
                    waits.append(int(BACKOFF_SECONDS - (now - recent[-MAX_FAILURES])) + 1)
            return max(waits, default=0)

    def failed(self, *keys: str) -> None:
        now = self.clock()
        with self._lock:
            for k in keys:
                self._fails.setdefault(k, []).append(now)

    def succeeded(self, *keys: str) -> None:
        with self._lock:
            for k in keys:
                self._fails.pop(k, None)


class Csrf:
    FIELD = "csrf_token"

    def __init__(self) -> None:
        self._key = secrets.token_bytes(32)

    def token(self, bound_to: str) -> str:
        return hmac.new(self._key, f"staff-csrf:{bound_to}".encode(), hashlib.sha256).hexdigest()

    def valid(self, bound_to: str | None, token: str | None) -> bool:
        return bool(bound_to and token) and hmac.compare_digest(self.token(bound_to), token)
