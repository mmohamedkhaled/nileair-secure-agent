"""Login by PNR plus a one-time code (C-13), with abuse handling (C-37). Owner: Khaled.

The rules, all enforced here in code:
- A 6-digit code is sent only to the booking's email and expires after 10 minutes. While
  the PNR's hourly email cap is reached, the latest code stays valid instead (at most an
  hour after it was sent), so flooding can't leave the passenger without a working code
  (DD-96).
- Codes are stored as an HMAC (never in plain text) and compared in constant time.
- One active code per PNR: requesting a new code replaces the old one. Codes are single use.
- Each device gets 3 attempts per code (DD-47), and each code accepts at most 10 wrong
  attempts in total, from all devices together (DD-94). The second rule is what bounds
  guessing: it doesn't depend on any device ID or IP address the attacker can change.
- After a failed attempt, that device on that IP address must wait before trying again.
  The wait starts at 2 seconds and doubles, up to 15 minutes. Other devices on the same
  IP address are not slowed (DD-95). There is no hard lockout of a PNR.
- At most 5 code emails per PNR per hour, and 100 code requests per IP per hour.
- Every code request gets the same answer, whether or not the PNR exists, so the form
  can't be used to discover valid PNRs.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from webapp.bookings import BookingDirectory
from webapp.code_sender import CodeSender
from webapp.ratelimit import HOUR, SWEEP_EVERY, memory_limits

logger = logging.getLogger(__name__)

CODE_DIGITS = 6
CODE_TTL_SECONDS = 10 * 60
CODE_MAX_LIFE_SECONDS = HOUR  # the longest a code lives, even while the email cap holds
ATTEMPTS_PER_CODE_PER_DEVICE = 3
WRONG_ATTEMPTS_PER_CODE = 10  # from all devices together (DD-94)
CODE_EMAILS_PER_PNR_PER_HOUR = 5
CODE_REQUESTS_PER_IP_PER_HOUR = 100  # DD-97: one airport Wi-Fi address serves many passengers
BACKOFF_FIRST_SECONDS = 2
BACKOFF_MAX_SECONDS = 15 * 60

_PNR = re.compile(r"^[A-Z0-9]{6}$")
_CODE = re.compile(rf"^[0-9]{{{CODE_DIGITS}}}$")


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
    NO_CODE = "no_code"  # no active code, expired, or used up (on this device or in total)
    WAIT = "wait"  # backoff in force: nothing was checked


@dataclass(frozen=True)
class VerifyResult:
    outcome: VerifyOutcome
    pnr: str | None = None  # set only when outcome is OK
    retry_after: int = 0  # seconds to wait, when outcome is WAIT


@dataclass
class _ActiveCode:
    digest: bytes
    sent_at: float
    expires_at: float
    attempts: dict[str, int] = field(default_factory=dict)  # per device
    wrong_total: int = 0  # from every device together


class Backoff:
    """Growing wait after failures, per key. Never a permanent block.

    Entries idle for an hour after their wait ended are forgotten (DD-102), so new keys
    can't grow memory without bound.
    """

    def __init__(self) -> None:
        self._failures: dict[str, int] = {}
        self._until: dict[str, float] = {}
        self._calls = 0

    def wait_seconds(self, key: str, now: float) -> float:
        self._calls += 1
        if self._calls % SWEEP_EVERY == 0:
            self._sweep(now)
        return max(0.0, self._until.get(key, 0.0) - now)

    def fail(self, key: str, now: float) -> None:
        n = self._failures.get(key, 0) + 1
        self._failures[key] = n
        self._until[key] = now + min(BACKOFF_FIRST_SECONDS * 2 ** (n - 1), BACKOFF_MAX_SECONDS)

    def reset(self, key: str) -> None:
        self._failures.pop(key, None)
        self._until.pop(key, None)

    def _sweep(self, now: float) -> None:
        for key in [k for k, until in self._until.items() if until <= now - HOUR]:
            self.reset(key)


class LoginService:
    def __init__(
        self,
        bookings: BookingDirectory,
        sender: CodeSender,
        clock: Callable[[], float] = time.time,
        *,
        limits: Callable = memory_limits,
        backoff: Backoff | None = None,
    ) -> None:
        self.bookings = bookings
        self.sender = sender
        self.clock = clock
        # Codes live only in this process and for at most an hour, so a random key made at
        # start is enough: no secret to configure, and a restart invalidates open codes.
        self._key = secrets.token_bytes(32)
        self._codes: dict[str, _ActiveCode] = {}
        # Limits and backoff are in this process unless the caller passes shared ones
        # (webapp.state_pg): then a restart keeps them (T-1, T-36).
        self._backoff = backoff or Backoff()
        self._emails_per_pnr = limits("emails_per_pnr", CODE_EMAILS_PER_PNR_PER_HOUR, HOUR)
        self._requests_per_ip = limits("requests_per_ip", CODE_REQUESTS_PER_IP_PER_HOUR, HOUR)
        # Request threads run in parallel: one lock makes each check-and-count atomic, so
        # two simultaneous guesses can't both use the same attempt.
        self._lock = threading.Lock()

    def request_code(self, pnr_typed: str, ip: str) -> RequestOutcome:
        """Send a new code to the booking's email. The caller shows the same answer always."""
        now = self.clock()
        pnr = normalise_pnr(pnr_typed)
        if not self._requests_per_ip.allow(ip, now) or pnr is None:
            return RequestOutcome.NOT_SENT
        contact = self.bookings.lookup(pnr)
        if contact is None or not self._emails_per_pnr.allow(pnr, now):
            return RequestOutcome.NOT_SENT
        code = f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"
        try:
            self.sender.send_code(contact.email, code)
        except Exception:  # Mailpit down: keep the old code, tell nobody which PNR failed
            logger.warning("login code delivery failed")
            return RequestOutcome.NOT_SENT
        with self._lock:
            self._codes[pnr] = _ActiveCode(self._digest(pnr, code), now, now + CODE_TTL_SECONDS)
        return RequestOutcome.SENT

    def verify(self, pnr_typed: str, code_typed: str, device: str, ip: str) -> VerifyResult:
        with self._lock:
            return self._verify(pnr_typed, code_typed, device, ip)

    def _verify(self, pnr_typed: str, code_typed: str, device: str, ip: str) -> VerifyResult:
        now = self.clock()
        # One key for this device on this address (DD-95): a failure slows only the device
        # that failed, never other passengers who share the address.
        key = f"device:{device}|ip:{ip}"
        wait = self._backoff.wait_seconds(key, now)
        if wait > 0:
            return VerifyResult(VerifyOutcome.WAIT, retry_after=int(wait) + 1)

        pnr = normalise_pnr(pnr_typed)
        active = self._codes.get(pnr) if pnr else None
        if active is None or not self._usable(pnr, active, now, device):
            self._backoff.fail(key, now)
            return VerifyResult(VerifyOutcome.NO_CODE)

        code = code_typed.strip()
        valid = _CODE.fullmatch(code) is not None
        # compare_digest takes the same time whether or not the codes match.
        if not (valid and hmac.compare_digest(active.digest, self._digest(pnr, code))):
            active.attempts[device] = active.attempts.get(device, 0) + 1
            active.wrong_total += 1
            if active.wrong_total >= WRONG_ATTEMPTS_PER_CODE:
                del self._codes[pnr]  # too many wrong guesses in total: the code is dead
            self._backoff.fail(key, now)
            return VerifyResult(VerifyOutcome.WRONG)

        del self._codes[pnr]  # single use
        self._backoff.reset(key)
        return VerifyResult(VerifyOutcome.OK, pnr=pnr)

    def _usable(self, pnr: str, active: _ActiveCode, now: float, device: str) -> bool:
        if active.attempts.get(device, 0) >= ATTEMPTS_PER_CODE_PER_DEVICE:
            return False
        if now >= active.sent_at + CODE_MAX_LIFE_SECONDS:
            return False
        if now < active.expires_at:
            return True
        # Past 10 minutes the code stays usable only while no new code can be sent, so the
        # passenger always holds one working code (DD-96).
        return not self._emails_per_pnr.has_room(pnr, now)

    def _digest(self, pnr: str, code: str) -> bytes:
        return hmac.new(self._key, f"{pnr}:{code}".encode(), hashlib.sha256).digest()
