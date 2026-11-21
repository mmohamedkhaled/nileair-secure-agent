"""Which mode a logged-in passenger gets (C-13). Owner: Khaled.

Code, not the model, sets the mode. Action mode needs K3 to say the booking is eligible:
a cancelled or delayed flight, ticketed before the disruption was announced, checked in,
and not refunded or already rebooked (M1, R1). Mansour's K3 decides those rules; the web
app only asks. Anything else, including an error while asking, gives Q&A mode: when in
doubt, the session gets fewer tools, never more.
"""

from __future__ import annotations

import logging
from typing import Protocol

from contracts.core_services import CoreServices, Eligibility

logger = logging.getLogger(__name__)

NOT_ELIGIBLE = Eligibility(eligible=False, reason="not eligible")


class EligibilityChecker(Protocol):
    def check(self, pnr: str) -> Eligibility: ...


class FakeEligibility:
    """For tests and the demo until K3 lands: ``{pnr: case_id}`` for eligible bookings."""

    def __init__(self, eligible_cases: dict[str, str]) -> None:
        self._cases = dict(eligible_cases)

    def check(self, pnr: str) -> Eligibility:
        if pnr in self._cases:
            return Eligibility(eligible=True, case_id=self._cases[pnr], reason="eligible")
        return NOT_ELIGIBLE


class CoreServicesEligibility:
    """K3 adapter: ``CoreServices.check_eligibility``. Fails closed."""

    def __init__(self, core: CoreServices) -> None:
        self.core = core

    def check(self, pnr: str) -> Eligibility:
        try:
            result = self.core.check_eligibility(pnr)
        except Exception:  # K3 down or broken: Q&A mode, never action mode
            logger.warning("eligibility check failed")
            return NOT_ELIGIBLE
        if result.eligible and not result.case_id:
            return NOT_ELIGIBLE  # action mode is always bound to a case
        return result
