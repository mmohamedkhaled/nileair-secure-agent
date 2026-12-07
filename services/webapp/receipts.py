"""Receipt uploads in the web app (RG-01). Written by Ganna for Khaled's review.

The page posts the file; the web app takes the case and the disruption window from its own
server-side session and K3, and hands everything to intake. Nothing the browser sends can
name a case. Fixed messages only: no document text is ever shown back.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Protocol

from contracts.core_services import CoreServices, FlightStatus
from intake.limits import MAX_UPLOAD_BYTES
from intake.models import DisruptionWindow, SubmitOutcome, UploadStatus
from llm_client.redaction import Redacted

RECEIPTS_PATH = "/receipts"
MAX_RECEIPT_BODY_BYTES = MAX_UPLOAD_BYTES + 64 * 1024  # the file plus multipart overhead
WINDOW_DAYS = 2  # the 48-hour rebooking limit stands in for "until final arrival" (RG-10)

RECEIPT_MESSAGES = {
    "received": "Thanks, your receipt was received and checked.",
    "review": (
        "Thanks, your receipt was received. A member of NileAir staff will check it before it "
        "can be paid."
    ),
    "wrong_type": "Please upload a PDF, PNG or JPG file.",
    "too_large": "That file is too large (2 MB at most).",
    "too_many_pages": "That file has too many pages (3 at most).",
    "upload_limit": (
        "You have reached the limit of 5 receipts for this case. Please ask NileAir staff for help."
    ),
    "unparseable": (
        "We couldn't read that file. Please upload a clearer copy, or ask NileAir staff."
    ),
    # The parser sandbox did not answer (R-05a): not the file's fault, and not counted.
    "parser_unavailable": (
        "We couldn't check your receipt just now. Please try again in a few minutes."
    ),
    "unavailable": (
        "We can't accept receipts right now. Please try again later, or ask NileAir staff."
    ),
    "login_needed": "Please log in with your booking reference to upload a receipt.",
}


class DisruptionWindows(Protocol):
    def window_for(self, pnr: str) -> DisruptionWindow | None: ...


class CoreServicesDisruptionWindows:
    """K3 adapter: from the earliest cancelled or delayed segment, for two days. Fails closed."""

    def __init__(self, core: CoreServices) -> None:
        self.core = core

    def window_for(self, pnr: str) -> DisruptionWindow | None:
        try:
            booking = self.core.get_booking(pnr)
        except Exception:  # noqa: BLE001 - K3 down or broken: no uploads, never a guess
            return None
        days: list[date] = [
            s.departs_at.date()
            for s in booking.segments
            if s.status in (FlightStatus.CANCELLED, FlightStatus.DELAYED)
        ]
        if not days:
            return None
        start = min(days)
        return DisruptionWindow(start, start + timedelta(days=WINDOW_DAYS))


@dataclass
class FakeDisruptionWindows:
    windows: dict[str, DisruptionWindow] = field(default_factory=dict)

    def window_for(self, pnr: str) -> DisruptionWindow | None:
        return self.windows.get(pnr)


class ReceiptIntake(Protocol):
    """What intake's ``ReceiptPipeline`` provides."""

    def submit_receipt(
        self,
        case_id: str,
        window: DisruptionWindow,
        content: bytes,
        known: dict[str, Redacted] | None,
    ) -> SubmitOutcome: ...


@dataclass(frozen=True)
class ReceiptCall:
    case_id: str
    window: DisruptionWindow
    content: bytes
    known: dict[str, Redacted] | None


@dataclass
class FakeReceiptIntake:
    outcome: SubmitOutcome = field(
        default_factory=lambda: SubmitOutcome(UploadStatus.FACT_CREATED, "U-fake", None, "F-fake")
    )
    calls: list[ReceiptCall] = field(default_factory=list)

    def submit_receipt(self, case_id, window, content, known) -> SubmitOutcome:
        self.calls.append(ReceiptCall(case_id, window, content, known))
        return self.outcome


def receipt_notice(outcome: SubmitOutcome) -> str:
    if outcome.status is UploadStatus.REJECTED:
        return RECEIPT_MESSAGES.get(str(outcome.reason), RECEIPT_MESSAGES["unparseable"])
    if outcome.status is UploadStatus.FACT_CREATED and not outcome.flags:
        return RECEIPT_MESSAGES["received"]
    return RECEIPT_MESSAGES["review"]
