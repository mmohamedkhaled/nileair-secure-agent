"""Local adapters for the two K3 functions the web app needs beyond login. Owner: Khaled.

- ``RebookConfirmations``: records the passenger's confirmation click (C-17). K3 has
  ``record_rebook_confirmation(case_id, flight_id)``. The click only records; the agent's
  next rebook_passenger call goes through the gateway, which checks that the
  confirmation exists (DD-85).
- ``VoucherLedger``: reads a case's issued vouchers for the entitlement panel (C-2). K3
  has no "list this case's vouchers" method yet (request to Mansour), so only the fake
  exists for now.

Both are read from or written to NileAir's records, never from agent text.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from contracts.core_services import CoreServices, VoucherLine


class RebookConfirmations(Protocol):
    def record(self, case_id: str, flight_id: str, session_id: str) -> None: ...


class VoucherLedger(Protocol):
    def vouchers_for(self, case_id: str) -> list[VoucherLine]: ...


@dataclass
class FakeConfirmations:
    recorded: list[tuple[str, str]] = field(default_factory=list)
    sessions: list[str] = field(default_factory=list)

    def record(self, case_id: str, flight_id: str, session_id: str) -> None:
        self.recorded.append((case_id, flight_id))
        self.sessions.append(session_id)


class CoreServicesConfirmations:
    """K3 adapter: ``CoreServices.record_rebook_confirmation``."""

    def __init__(self, core: CoreServices) -> None:
        self.core = core

    def record(self, case_id: str, flight_id: str, session_id: str) -> None:
        """The session that clicked goes to K3 (RQ-26, R-M6a); K3 raises ValueError when it
        refuses, and the route shows "couldn't confirm"."""
        self.core.record_rebook_confirmation(case_id, flight_id, session_id)


@dataclass
class FakeLedger:
    lines: dict[str, list[VoucherLine]] = field(default_factory=dict)

    def vouchers_for(self, case_id: str) -> list[VoucherLine]:
        return list(self.lines.get(case_id, []))


class CoreServicesLedger:
    """K3 adapter: the entitlement panel reads ``CoreServices.list_vouchers`` (R-M6b)."""

    def __init__(self, core: CoreServices) -> None:
        self.core = core

    def vouchers_for(self, case_id: str) -> list[VoucherLine]:
        return self.core.list_vouchers(case_id)
