"""The validator (C-5): converts to USD and decides a fact's flags. Any flag = not payable.

No check drops a fact silently: every failure adds a flag, so the agent can tell the
passenger that a person is checking it, and staff can see why.
"""

from __future__ import annotations

from dataclasses import dataclass

from contracts.case_facts import CaseFact, FactFlag
from contracts.tool_calls import ExpenseType
from intake.models import DisruptionWindow
from intake.rates import ReceiptPolicy
from intake.schema import Confidence, ReceiptExtraction


@dataclass(frozen=True)
class Validated:
    usd_cents: int
    flags: frozenset[FactFlag]


def _paid(payable: list[CaseFact], expense_type: ExpenseType, extraction: ReceiptExtraction,
          *, same_day: bool) -> int:  # fmt: skip
    return sum(
        f.amount_cents
        for f in payable
        if f.expense_type is expense_type
        and (not same_day or f.expense_date == extraction.expense_date)
    )


def validate(
    extraction: ReceiptExtraction,
    window: DisruptionWindow,
    payable_same_case: list[CaseFact],
    policy: ReceiptPolicy,
) -> Validated:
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

    kind = extraction.expense_type
    if kind is ExpenseType.HOTEL:
        flags.add(FactFlag.NOT_COVERED)  # hotels are partner vouchers, never receipts
    elif kind is ExpenseType.MEAL:
        if usd + _paid(payable_same_case, kind, extraction, same_day=True) > policy.meal_per_day:
            flags.add(FactFlag.AMOUNT_OVER_LIMIT)
    elif kind is ExpenseType.TRANSPORT:
        already = _paid(payable_same_case, kind, extraction, same_day=True)
        if usd + already > policy.transport_per_day:
            flags.add(FactFlag.AMOUNT_OVER_LIMIT)
    elif kind is ExpenseType.OTHER_RECEIPTED:
        already = _paid(payable_same_case, kind, extraction, same_day=False)
        if usd + already > policy.other_receipted_per_case:
            flags.add(FactFlag.AMOUNT_OVER_LIMIT)
    return Validated(usd_cents=usd, flags=frozenset(flags))
