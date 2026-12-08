"""K5 - Case facts (data store D2). Provider: Ganna (intake). Consumer: Khalil (gateway).

Status: CONFIRMED by Ganna, 4 Dec 2026. Changed 4 Dec, additively, pending Khalil's approval
(RG-13): new flags, the original amount and currency, who decided a staff review, and the
read-only store Protocol below. Every new field has a default, so existing code still works.

What the validator writes after the tool-less extractor reads an upload. No free-text
fields (C-28): injected text in a receipt cannot reach the agent through this record.

``amount_cents`` is in **USD cents** and ``currency`` is always ``"USD"``: the validator
converts with a fixed rate table and keeps the receipt's own amount and currency in
``original_amount_cents`` / ``original_currency`` (design §6.6).

A fact with **any** flag is not payable. Anything that pays reads ``payable_facts`` only;
``all_facts_for_display`` is for the agent and staff, so they can see what is being checked.
Return facts through the gateway with ``facts_result`` (JSON mode): the harness drops a
Python ``date`` or ``frozenset`` it does not expect (RG-14).
"""

from __future__ import annotations

from datetime import date, datetime
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

from contracts.tool_calls import ExpenseType


class FactFlag(StrEnum):
    HIDDEN_TEXT = "hidden_text"  # C-6 check fired
    DATE_OUTSIDE_WINDOW = "date_outside_window"
    AMOUNT_OVER_LIMIT = "amount_over_limit"
    DUPLICATE = "duplicate"
    LOW_CONFIDENCE = "low_confidence"
    NOT_COVERED = "not_covered"  # e.g. a hotel receipt: hotels are partner vouchers
    TOTAL_MISMATCH = "total_mismatch"  # line items don't add up to the total
    EDITED = "edited"  # editor metadata found (C-34)
    DECLINED = "declined"  # a staff member decided not to pay it


class CaseFact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    fact_id: str
    case_id: str
    upload_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    expense_type: ExpenseType
    amount_cents: int = Field(ge=0, le=1_000_000)  # USD cents
    currency: str = Field(pattern=r"^[A-Z]{3}$")  # always "USD"
    expense_date: date
    flags: frozenset[FactFlag] = frozenset()
    original_amount_cents: int | None = Field(default=None, ge=0, le=100_000_000)
    original_currency: str | None = Field(default=None, pattern=r"^[A-Z]{3}$")
    decided_by: str | None = Field(default=None, max_length=64)  # staff ID, never agent input
    decided_at: datetime | None = None


@runtime_checkable
class CaseFactsStore(Protocol):
    """What the gateway reads from D2. Staff review actions live in intake, not here."""

    def all_facts_for_display(self, case_id: str) -> list[CaseFact]: ...
    def payable_facts(self, case_id: str) -> list[CaseFact]: ...


def facts_result(facts: list[CaseFact]) -> dict[str, Any]:
    """The ``get_case_facts`` result shape (RQ-02), in JSON types."""
    return {"facts": [f.model_dump(mode="json") for f in facts]}
