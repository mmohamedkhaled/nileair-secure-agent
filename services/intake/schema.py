"""The final receipt-extraction schema (C-4, C-28). Owner: Ganna.

Adapted from Khaled's draft (``llm_client/receipt_schema.py``, RQ-14) with one addition,
``readable``, so a non-receipt does not force the model to invent values. Numbers, a date,
booleans and enums only: text planted in a receipt has no field to travel in (T-27).

``RECEIPT_SCHEMA`` is what the model is forced to answer in; structured outputs cannot express
ranges, so ``ReceiptExtraction`` re-checks every field, with bounds, on the way back (C-5).
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field

from contracts.tool_calls import ExpenseType

MAX_CENTS = 100_000_000
MAX_LINE_ITEMS = 50


class Currency(StrEnum):
    EGP = "EGP"
    USD = "USD"
    EUR = "EUR"


class Confidence(StrEnum):
    HIGH = "high"
    LOW = "low"


class ReceiptExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    readable: bool
    expense_type: ExpenseType
    currency: Currency
    expense_date: date
    total_cents: int = Field(ge=0, le=MAX_CENTS)
    line_item_cents: list[Annotated[int, Field(ge=0, le=MAX_CENTS)]] = Field(
        max_length=MAX_LINE_ITEMS
    )
    confidence: Confidence


RECEIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "readable",
        "expense_type",
        "currency",
        "expense_date",
        "total_cents",
        "line_item_cents",
        "confidence",
    ],
    "properties": {
        "readable": {"type": "boolean"},
        "expense_type": {"type": "string", "enum": [t.value for t in ExpenseType]},
        "currency": {"type": "string", "enum": [c.value for c in Currency]},
        "expense_date": {"type": "string", "format": "date"},
        "total_cents": {"type": "integer"},
        "line_item_cents": {"type": "array", "items": {"type": "integer"}},
        "confidence": {"type": "string", "enum": [c.value for c in Confidence]},
    },
}
