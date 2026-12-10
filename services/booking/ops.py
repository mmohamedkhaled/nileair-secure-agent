"""Flight-ops events into the booking store (C-21, T-21). Owner: Mansour.

The flight-ops feed is the only thing that marks a flight cancelled or delayed, and a
cancellation is what opens action mode and entitlements. A forged or replayed event could
therefore turn a whole flight's passengers into "eligible" cases. So every event:

- is **signed** with the ops feed's Ed25519 key (the booking service holds only the public
  key) over a canonical JSON body;
- is **time-limited**: refused before ``issued_at`` (with 60 s of clock skew allowed) and
  after ``expires_at``, and never valid for more than 15 minutes;
- is **single use**: its ``event_id`` is remembered and a replay is refused;
- and **more than 5 cancellations in one hour** are held for staff confirmation on the
  dashboard instead of being applied (a compromised or broken feed cannot cancel the
  schedule on its own).

The residual (M1 Table 18): a compromised ops system that holds the signing key can still
cancel up to 5 flights an hour.

Where the state lives (RG-45, RG-46; stack canaries, 10 Dec 2026). The events seen, the
hour's cancellations and the held events sit behind ``OpsState``. In one process (tests,
``staff.demo``) that is ``MemoryOpsState``. On Compose it is ``booking.ops_pg``'s Postgres
tables, so a replay is still refused after svc-booking restarts, and the held events are
the ones svc-staff lists and confirms (``HeldEvents``).
"""

from __future__ import annotations

import base64
import json
import threading
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Protocol

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from booking import rules
from booking.service import BookingService
from contracts.core_services import FlightStatus

CLOCK_SKEW = timedelta(seconds=60)


class OpsEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event_id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    flight_id: str = Field(pattern=r"^[A-Z0-9-]{3,16}$")
    status: FlightStatus
    announced_at: datetime
    issued_at: datetime
    expires_at: datetime


class SignedOpsEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    event: OpsEvent
    signature: str = Field(pattern=r"^[A-Za-z0-9_-]{86}$")  # 64 bytes, base64url, no padding


def canonical(event: OpsEvent) -> bytes:
    body = event.model_dump(mode="json")
    return json.dumps(body, sort_keys=True, separators=(",", ":")).encode()


def sign(key: Ed25519PrivateKey, event: OpsEvent) -> SignedOpsEvent:
    sig = base64.urlsafe_b64encode(key.sign(canonical(event))).rstrip(b"=").decode()
    return SignedOpsEvent(event=event, signature=sig)


class Outcome(StrEnum):
    APPLIED = "applied"
    HELD = "held_for_staff"  # mass cancellation: waits on the dashboard
    BAD_SIGNATURE = "bad_signature"
    EXPIRED = "expired"
    NOT_YET_VALID = "not_yet_valid"
    TOO_LONG_LIVED = "too_long_lived"
    REPLAY = "replay"
    MALFORMED = "malformed"


@dataclass(frozen=True)
class Held:
    event: OpsEvent
    received_at: datetime


class OpsState(Protocol):
    def register(self, event: OpsEvent, now: datetime) -> Outcome:
        """In one step: REPLAY if the event was seen; else remember it until it expires,
        count a cancellation in the last hour, and HELD if that makes more than the
        threshold (the event is then kept for staff); APPLIED means apply it now."""
        ...

    def held(self) -> list[Held]: ...

    def take(self, event_id: str) -> OpsEvent:
        """Remove a held event and return it; KeyError if it is not held (any more)."""
        ...


class MemoryOpsState:
    """One process's state: lost when the process stops."""

    def __init__(self) -> None:
        self._seen: set[str] = set()
        self._cancellations: deque[datetime] = deque()  # receive times, last hour
        self._held: dict[str, Held] = {}
        self._lock = threading.Lock()

    def register(self, event: OpsEvent, now: datetime) -> Outcome:
        with self._lock:
            if event.event_id in self._seen:
                return Outcome.REPLAY
            self._seen.add(event.event_id)
            if event.status is FlightStatus.CANCELLED:
                window_start = now - rules.OPS_MASS_CANCELLATION_WINDOW
                while self._cancellations and self._cancellations[0] < window_start:
                    self._cancellations.popleft()
                self._cancellations.append(now)
                if len(self._cancellations) > rules.OPS_MASS_CANCELLATION_THRESHOLD:
                    self._held[event.event_id] = Held(event=event, received_at=now)
                    return Outcome.HELD
        return Outcome.APPLIED

    def held(self) -> list[Held]:
        with self._lock:
            return sorted(self._held.values(), key=lambda h: h.received_at)

    def take(self, event_id: str) -> OpsEvent:
        with self._lock:
            return self._held.pop(event_id).event


class HeldEvents:
    """The staff side: the held cancellations, confirmed or discarded one by one."""

    def __init__(self, state: OpsState, booking: BookingService) -> None:
        self.state, self.booking = state, booking

    def held(self) -> list[Held]:
        return self.state.held()

    def confirm(self, event_id: str) -> OpsEvent:
        """A staff member confirmed a held cancellation (the dashboard logs who)."""
        e = self.state.take(event_id)
        self.booking.apply_ops_status(e.flight_id, e.status, e.announced_at)
        return e

    def discard(self, event_id: str) -> OpsEvent:
        return self.state.take(event_id)


class OpsInbox(HeldEvents):
    def __init__(
        self,
        public_key: Ed25519PublicKey,
        booking: BookingService,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        state: OpsState | None = None,
    ) -> None:
        super().__init__(state if state is not None else MemoryOpsState(), booking)
        self.public_key, self.clock = public_key, clock

    def receive(self, raw: dict | SignedOpsEvent) -> Outcome:
        try:
            signed = raw if isinstance(raw, SignedOpsEvent) else SignedOpsEvent.model_validate(raw)
        except ValidationError:
            return Outcome.MALFORMED
        event = signed.event
        try:
            pad = "=" * (-len(signed.signature) % 4)
            sig = base64.urlsafe_b64decode(signed.signature + pad)
            self.public_key.verify(sig, canonical(event))
        except (InvalidSignature, ValueError):
            return Outcome.BAD_SIGNATURE
        now = self.clock()
        if event.expires_at - event.issued_at > rules.OPS_EVENT_TTL:
            return Outcome.TOO_LONG_LIVED
        if now + CLOCK_SKEW < event.issued_at:
            return Outcome.NOT_YET_VALID
        if now > event.expires_at:
            return Outcome.EXPIRED
        outcome = self.state.register(event, now)
        if outcome is Outcome.APPLIED:
            self.booking.apply_ops_status(event.flight_id, event.status, event.announced_at)
        return outcome
