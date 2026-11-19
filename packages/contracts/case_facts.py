"""K5 - Case facts (data store D2). Provider: Ganna (intake). Consumer: Khalil (gateway).

Status: DRAFT - Ganna to confirm by Fri 20 Nov 2026.

What the validator writes after the tool-less extractor reads an upload. No free-text
fields (C-28): injected text in a receipt cannot reach the agent through this record.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from contracts.tool_calls import ExpenseType


class FactFlag(StrEnum):
    HIDDEN_TEXT = "hidden_text"  # C-6 check fired
    DATE_OUTSIDE_WINDOW = "date_outside_window"
    AMOUNT_OVER_LIMIT = "amount_over_limit"
    DUPLICATE = "duplicate"
    LOW_CONFIDENCE = "low_confidence"


class CaseFact(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    fact_id: str
    case_id: str
    upload_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    expense_type: ExpenseType
    amount_cents: int = Field(ge=0, le=1_000_000)
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    expense_date: date
    flags: frozenset[FactFlag] = frozenset()
