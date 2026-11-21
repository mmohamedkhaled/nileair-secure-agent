"""DRAFT receipt-extraction schema for the quarantined extractor (C-4, C-28).

Status: PROPOSAL by Khaled, for discussion with Ganna. Ganna owns the extractor, the
validator and the final schema (services/intake). No service uses this file yet.

Rules the draft follows:
- Numbers, dates, booleans and enums only. There is no free-text string, so text planted
  in a receipt (a merchant name, a note to the agent) has no field to travel in (C-28, T-27).
- No minimum/maximum bounds: structured outputs don't support them. The validator (C-5)
  checks ranges, per-type caps, the disruption date window, and that the line items sum
  to the total.
- Every field is required and no other field is allowed, so the model can't add or drop one.

How it maps onto a K5 CaseFact: expense_type -> expense_type, total_cents -> amount_cents,
currency -> currency, expense_date -> expense_date, confidence "low" -> FactFlag.LOW_CONFIDENCE.
"""

from __future__ import annotations

from typing import Any

from contracts.tool_calls import ExpenseType

CURRENCIES = ("EGP", "USD", "EUR")  # assumption: currencies a Cairo passenger pays in

RECEIPT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": [
        "expense_type",
        "currency",
        "expense_date",
        "total_cents",
        "line_item_cents",
        "confidence",
    ],
    "properties": {
        "expense_type": {"type": "string", "enum": [t.value for t in ExpenseType]},
        "currency": {"type": "string", "enum": list(CURRENCIES)},
        "expense_date": {"type": "string", "format": "date"},
        "total_cents": {"type": "integer"},
        "line_item_cents": {"type": "array", "items": {"type": "integer"}},
        "confidence": {"type": "string", "enum": ["high", "low"]},
    },
}
