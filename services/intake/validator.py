"""The validator (C-5): converts to USD and decides a fact's flags. Any flag = not payable.

No check drops a fact silently: every failure adds a flag, so the agent can tell the
passenger that a person is checking it, and staff can see why.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from contracts.case_facts import CaseFact, FactFlag
from contracts.tool_calls import ExpenseType
from intake.models import DisruptionWindow
from intake.rates import ReceiptPolicy
from intake.schema import Confidence, ReceiptExtraction

# The latest calendar date anywhere is UTC+14: a receipt dated after it was not bought yet.
LATEST_UTC_OFFSET = timedelta(hours=14)


def latest_date_at(moment: datetime) -> date:
    """The latest calendar date anywhere in the world at ``moment`` (round-2 test U3)."""
    return (moment.astimezone(UTC) + LATEST_UTC_OFFSET).date()


@dataclass(frozen=True)
class Validated:
    usd_cents: int
    flags: frozenset[FactFlag]


def cap_room(
    expense_type: ExpenseType,
    expense_date: date,
    payable: list[CaseFact],
    policy: ReceiptPolicy,
) -> int | None:
    """USD cents still payable for this type (per day, or per case for essentials).

    None for hotel receipts: they are never paid automatically, so a person decides.
    """
    same_day = sum(
        f.amount_cents
        for f in payable
        if f.expense_type is expense_type and f.expense_date == expense_date
    )
    if expense_type is ExpenseType.MEAL:
        return policy.meal_per_day - same_day
    if expense_type is ExpenseType.TRANSPORT:
        return policy.transport_per_day - same_day
    if expense_type is ExpenseType.OTHER_RECEIPTED:
        whole_case = sum(f.amount_cents for f in payable if f.expense_type is expense_type)
        return policy.other_receipted_per_case - whole_case
    return None


def validate(
    extraction: ReceiptExtraction,
    window: DisruptionWindow,
    payable_same_case: list[CaseFact],
    policy: ReceiptPolicy,
    latest_date: date | None = None,
) -> Validated:
    """``latest_date``: the latest calendar date anywhere at upload time. A receipt dated
    after it was bought in the future, so it is flagged like one outside the window (U3)."""
    usd = policy.usd_cents(
        extraction.total_cents, extraction.currency.value, extraction.expense_date
    )
    flags: set[FactFlag] = set()
    if sum(extraction.line_item_cents) != extraction.total_cents:
        flags.add(FactFlag.TOTAL_MISMATCH)
    if extraction.confidence is Confidence.LOW:
        flags.add(FactFlag.LOW_CONFIDENCE)
    if not window.contains(extraction.expense_date):
        flags.add(FactFlag.DATE_OUTSIDE_WINDOW)
    if latest_date is not None and extraction.expense_date > latest_date:
        flags.add(FactFlag.DATE_OUTSIDE_WINDOW)  # dated after the upload (round-2 test U3)

    if extraction.expense_type is ExpenseType.HOTEL:
        flags.add(FactFlag.NOT_COVERED)  # hotels are partner vouchers, never receipts
    room = cap_room(extraction.expense_type, extraction.expense_date, payable_same_case, policy)
    if room is not None and usd > room:
        flags.add(FactFlag.AMOUNT_OVER_LIMIT)
    return Validated(usd_cents=usd, flags=frozenset(flags))
