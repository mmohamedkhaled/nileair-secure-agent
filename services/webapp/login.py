"""Login by PNR plus a one-time code (C-13), with abuse handling (C-37). Owner: Khaled.

The rules, all enforced here in code:
- A 6-digit code is sent only to the booking's email and expires after 10 minutes.
- Codes are stored as an HMAC (never in plain text) and compared in constant time.
- One active code per PNR: requesting a new code replaces the old one. Codes are single use.
- Each device gets 3 attempts per code (DD-48). An attacker's wrong guesses therefore can't
  kill the code the real passenger is about to use on their own device (T-36).
- After a failed attempt, the device and its IP address must wait before trying again. The
  wait starts at 2 seconds and doubles, up to 15 minutes. There is no hard lockout of a PNR.
- At most 5 code emails per PNR per hour, and 20 code requests per IP per hour.
- Every code request gets the same answer, whether or not the PNR exists, so the form
  can't be used to discover valid PNRs.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from webapp.bookings import BookingDirectory
from webapp.code_sender import CodeSender

logger = logging.getLogger(__name__)

CODE_DIGITS = 6
CODE_TTL_SECONDS = 10 * 60
ATTEMPTS_PER_CODE_PER_DEVICE = 3
CODE_EMAILS_PER_PNR_PER_HOUR = 5
CODE_REQUESTS_PER_IP_PER_HOUR = 20
BACKOFF_FIRST_SECONDS = 2
BACKOFF_MAX_SECONDS = 15 * 60
HOUR = 60 * 60

_PNR = re.compile(r"^[A-Z0-9]{6}$")
_CODE = re.compile(rf"^\d{{{CODE_DIGITS}}}$")


def normalise_pnr(pnr: str) -> str | None:
    """Upper-case and trim a typed PNR; None if it can't be one."""
    pnr = pnr.strip().upper()
    return pnr if _PNR.fullmatch(pnr) else None


class RequestOutcome(StrEnum):
    SENT = "sent"
    NOT_SENT = "not_sent"  # unknown PNR, a limit reached, or delivery failed: same answer


class VerifyOutcome(StrEnum):
    OK = "ok"
    WRONG = "wrong"  # wrong code: counts as an attempt
    NO_CODE = "no_code"  # no active code, expired, or used up on this device
    WAIT = "wait"  # backoff in force: nothing was checked


@dataclass(frozen=True)
class VerifyResult:
    outcome: VerifyOutcome
    pnr: str | None = None  # set only when outcome is OK
    retry_after: int = 0  # seconds to wait, when outcome is WAIT


@dataclass
class _ActiveCode:
    digest: bytes
    expires_at: float
    attempts: dict[str, int] = field(default_factory=dict)  # per device


class Backoff:
    """Growing wait after failures, per key (a device or an IP). Never a permanent block."""

    def __init__(self) -> None:
        self._failures: dict[str, int] = {}
        self._until: dict[str, float] = {}

    def wait_seconds(self, key: str, now: float) -> float:
        return max(0.0, self._until.get(key, 0.0) - now)

    def fail(self, key: str, now: float) -> None:
        n = self._failures.get(key, 0) + 1
        self._failures[key] = n
        self._until[key] = now + min(BACKOFF_FIRST_SECONDS * 2 ** (n - 1), BACKOFF_MAX_SECONDS)

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)
        self._until.pop(key, None)


class HourlyLimit:
    """At most ``limit`` events per key in any rolling hour."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        self._events: dict[str, deque[float]] = {}

    def allow(self, key: str, now: float) -> bool:
        events = self._events.setdefault(key, deque())
        while events and events[0] <= now - HOUR:
            events.popleft()
        if len(events) >= self.limit:
            return False
        events.append(now)
        return True


class LoginService:
    def __init__(
        self,
        bookings: BookingDirectory,
        sender: CodeSender,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.bookings = bookings
        self.sender = sender
        self.clock = clock
        # Codes live only in this process and for 10 minutes, so a random key made at start
        # is enough: no secret to configure, and a restart simply invalidates open codes.
        self._key = secrets.token_bytes(32)
        self._codes: dict[str, _ActiveCode] = {}
        self._backoff = Backoff()
        self._emails_per_pnr = HourlyLimit(CODE_EMAILS_PER_PNR_PER_HOUR)
        self._requests_per_ip = HourlyLimit(CODE_REQUESTS_PER_IP_PER_HOUR)

    def request_code(self, pnr_typed: str, ip: str) -> RequestOutcome:
        """Send a new code to the booking's email. The caller shows the same answer always."""
        now = self.clock()
        pnr = normalise_pnr(pnr_typed)
        if not self._requests_per_ip.allow(ip, now) or pnr is None:
            return RequestOutcome.NOT_SENT
        email = self.bookings.email_for(pnr)
        if email is None or not self._emails_per_pnr.allow(pnr, now):
            return RequestOutcome.NOT_SENT
        code = f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"
        try:
            self.sender.send_code(email, code)
        except Exception:  # Mailpit down: keep the old code, tell nobody which PNR failed
            logger.warning("login code delivery failed")
            return RequestOutcome.NOT_SENT
        self._codes[pnr] = _ActiveCode(self._digest(pnr, code), now + CODE_TTL_SECONDS)
        return RequestOutcome.SENT

    def verify(self, pnr_typed: str, code_typed: str, device: str, ip: str) -> VerifyResult:
        now = self.clock()
        device_key, ip_key = f"device:{device}", f"ip:{ip}"
        wait = max(
            self._backoff.wait_seconds(device_key, now), self._backoff.wait_seconds(ip_key, now)
        )
        if wait > 0:
            return VerifyResult(VerifyOutcome.WAIT, retry_after=int(wait) + 1)

        pnr = normalise_pnr(pnr_typed)
        active = self._codes.get(pnr) if pnr else None
        if active is None or now >= active.expires_at:
            self._fail(device_key, ip_key, now)
            return VerifyResult(VerifyOutcome.NO_CODE)
        if active.attempts.get(device, 0) >= ATTEMPTS_PER_CODE_PER_DEVICE:
            self._fail(device_key, ip_key, now)
            return VerifyResult(VerifyOutcome.NO_CODE)

        code = code_typed.strip()
        valid = _CODE.fullmatch(code) is not None
        # compare_digest takes the same time whether or not the codes match.
        if not (valid and hmac.compare_digest(active.digest, self._digest(pnr, code))):
            active.attempts[device] = active.attempts.get(device, 0) + 1
            self._fail(device_key, ip_key, now)
            return VerifyResult(VerifyOutcome.WRONG)

        del self._codes[pnr]  # single use
        self._backoff.reset(device_key)
        return VerifyResult(VerifyOutcome.OK, pnr=pnr)

    def _fail(self, device_key: str, ip_key: str, now: float) -> None:
        self._backoff.fail(device_key, now)
        self._backoff.fail(ip_key, now)

    def _digest(self, pnr: str, code: str) -> bytes:
        return hmac.new(self._key, f"{pnr}:{code}".encode(), hashlib.sha256).digest()
