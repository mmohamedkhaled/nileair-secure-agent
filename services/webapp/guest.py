"""Guest (Q&A) sessions: a self-hosted challenge and per-IP limits (C-14). Owner: Khaled.

Before a guest's first turn, the browser must solve a small proof-of-work puzzle: find a
number that, hashed with SHA-256 together with a server-issued challenge, starts with 16
zero bits (about 65,000 tries on average, a second or two in a browser). No third-party
CAPTCHA: no external service is allowed.

The challenge is signed with an HMAC, expires after 5 minutes and can be used once, so a
solution can't be forged, saved up or replayed.

What it does and doesn't do: it makes every guest session cost the client some work and
stops cheap scripted abuse, but native code solves it in milliseconds. The real cost
controls are the per-IP limits below, the 50,000-token guest budget and the all-guests
hourly ceiling in the harness (DD-58 to DD-61).
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable

from webapp.ratelimit import DAY, HOUR, memory_limits

POW_BITS = 16
CHALLENGE_TTL_SECONDS = 5 * 60
GUEST_SESSIONS_PER_IP_PER_HOUR = 5
GUEST_SESSIONS_PER_IP_PER_DAY = 20

_COUNTER = re.compile(r"^\d{1,12}$")


def leading_zero_bits(digest: bytes) -> int:
    value = int.from_bytes(digest, "big")
    return len(digest) * 8 - value.bit_length()


def solution_hash(challenge: str, counter: str) -> bytes:
    return hashlib.sha256(f"{challenge}:{counter}".encode()).digest()


class GuestGate:
    def __init__(
        self,
        clock: Callable[[], float] = time.time,
        bits: int = POW_BITS,
        *,
        limits: Callable = memory_limits,
    ) -> None:
        self.clock = clock
        self.bits = bits
        self._key = secrets.token_bytes(32)  # challenges live 5 minutes: a per-process key
        self._used: set[str] = set()  # nonces already used, so each challenge works once
        # The same nonces in the order they expire: every challenge lives exactly 5 minutes,
        # so the oldest is always first and pruning touches only expired ones (DD-102).
        self._expiry_order: deque[tuple[int, str]] = deque()
        self._lock = threading.Lock()  # check-and-record is one step: no parallel replay
        self._hourly = limits("guests_per_ip_hour", GUEST_SESSIONS_PER_IP_PER_HOUR, HOUR)
        self._daily = limits("guests_per_ip_day", GUEST_SESSIONS_PER_IP_PER_DAY, DAY)

    def new_challenge(self) -> str:
        expires = int(self.clock()) + CHALLENGE_TTL_SECONDS
        body = f"{secrets.token_hex(16)}.{expires}.{self.bits}"
        return f"{body}.{self._sign(body)}"

    def check_solution(self, challenge: str, counter: str) -> bool:
        """True once per genuine, unexpired, solved challenge."""
        parts = challenge.split(".")
        if len(parts) != 4 or not _COUNTER.fullmatch(counter):
            return False
        nonce, expires, bits, signature = parts
        body = f"{nonce}.{expires}.{bits}"
        if not hmac.compare_digest(signature, self._sign(body)):
            return False  # not issued by us, or tampered with (e.g. a lower difficulty)
        now = self.clock()
        if now >= int(expires):
            return False
        if leading_zero_bits(solution_hash(challenge, counter)) < int(bits):
            return False
        with self._lock:
            self._forget_expired(now)
            if nonce in self._used:
                return False
            self._used.add(nonce)
            self._expiry_order.append((int(expires), nonce))
        return True

    def allow_new_session(self, ip: str) -> bool:
        """5 guest sessions per IP per hour and 20 per day (DD-60)."""
        now = self.clock()
        if not (self._hourly.has_room(ip, now) and self._daily.has_room(ip, now)):
            return False
        self._hourly.record(ip, now)
        self._daily.record(ip, now)
        return True

    def _sign(self, body: str) -> str:
        return hmac.new(self._key, body.encode(), hashlib.sha256).hexdigest()

    def _forget_expired(self, now: float) -> None:
        while self._expiry_order and self._expiry_order[0][0] <= now:
            _, nonce = self._expiry_order.popleft()
            self._used.discard(nonce)
