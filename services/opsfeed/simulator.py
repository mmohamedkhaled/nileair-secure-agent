"""Flight-ops feed simulator. Owner: Mansour.

Stands in for NileAir's operations system (E4 in the M1 context diagram). It produces
signed, time-limited status events (C-21) for scripted scenarios. All flights are
synthetic.

Scenarios:

- ``layla``: NA-417 Cairo-London on 6 Nov 2026 is cancelled (the M1 walk-through).
- ``storm``: eight cancellations inside one hour. The booking service applies the first
  five and holds the rest for staff confirmation (the dashboard's "Flight-ops events" page).
"""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from booking import rules
from booking.ops import OpsEvent, SignedOpsEvent, sign
from contracts.core_services import FlightStatus

LAYLA_FLIGHT = "NA417-20261106"
LAYLA_ANNOUNCED = datetime(2026, 11, 6, 4, 0, tzinfo=UTC)  # 06:00 Cairo time
STORM_FLIGHTS = tuple(f"NA{n}-20261106" for n in (501, 503, 505, 507, 509, 511, 513, 515))


def event(
    flight_id: str,
    status: FlightStatus,
    announced_at: datetime,
    now: datetime,
    ttl: timedelta = rules.OPS_EVENT_TTL,
) -> OpsEvent:
    return OpsEvent(
        event_id=f"ops-{secrets.token_hex(8)}",
        flight_id=flight_id,
        status=status,
        announced_at=announced_at,
        issued_at=now,
        expires_at=now + ttl,
    )


def scenario(
    name: str, key: Ed25519PrivateKey, clock: Callable[[], datetime] = lambda: datetime.now(UTC)
) -> list[SignedOpsEvent]:
    now = clock()
    if name == "layla":
        return [sign(key, event(LAYLA_FLIGHT, FlightStatus.CANCELLED, LAYLA_ANNOUNCED, now))]
    if name == "storm":
        return [sign(key, event(fid, FlightStatus.CANCELLED, now, now)) for fid in STORM_FLIGHTS]
    raise ValueError(f"unknown scenario {name!r}")
