"""C-15 prompt minimisation: the model gets only the fields its task needs. Owner: Khaled.

Two layers, applied to every tool result before it enters the model's context:
1. Minimisation by allow-list, for every tool (DD-14, DD-98). Each tool's result keeps only
   the fields listed below, and each kept field only if it holds a plain value (text,
   number, true/false). Anything else is dropped: a field K3 or the MCP server adds later,
   a nested object, and free-text fields such as flight ``remarks`` (C-28). The PNR, the
   passenger's name and email, ticketing and payment data never reach the model: no tool
   needs them, and data the model never sees can't be leaked by an injected reply (T-8).
2. Redaction (llm_client.redaction) of whatever text remains.

The shapes follow RQ-02 (gateway results) and K3/K4/K5. The one free text the model does
read is a policy or partner chunk's ``text``, which goes into its own labelled block.
"""

from __future__ import annotations

from typing import Any

from contracts.token import ToolName
from llm_client.redaction import Redacted, redact_data

# The booking fields the agent may see: enough to talk about the disrupted flights.
SEGMENT_FIELDS = ("flight_number", "origin", "destination", "departs_at", "cabin", "status")

# For each tool: the top-level fields kept, and for list fields, the fields kept per item.
# A tool missing here (send_email, request_approval, handoff_to_human) returns only the
# gateway's status and reason to the model: its result has nothing the model needs.
_SCALAR_FIELDS: dict[ToolName, tuple[str, ...]] = {
    ToolName.ISSUE_VOUCHER: ("case_total_cents", "needs_approval"),
    ToolName.GET_ENTITLEMENTS: ("case_total_cents",),
    ToolName.REBOOK_PASSENGER: ("ok", "new_flight_id"),  # K3's free-text "reason" dropped
}
_LIST_FIELDS: dict[ToolName, tuple[str, tuple[str, ...]]] = {
    ToolName.SEARCH_POLICY: ("chunks", ("source", "doc_id", "doc_version", "text")),
    ToolName.GET_BOOKING: ("segments", SEGMENT_FIELDS),
    ToolName.SEARCH_FLIGHTS: (
        "flights",
        ("flight_id", "flight_number", "origin", "destination", "departs_at", "cabin"),
    ),
    ToolName.GET_CASE_FACTS: (
        "facts",
        ("expense_type", "amount_cents", "currency", "expense_date", "flags"),
    ),
    ToolName.ISSUE_VOUCHER: ("lines", ("kind", "expense_type", "partner_id", "amount_cents")),
    ToolName.GET_ENTITLEMENTS: (
        "available",
        ("kind", "expense_type", "partner_id", "amount_cents"),
    ),
}
_MAX_ITEMS = 20  # more than any real result holds (K4 returns 4 chunks)


def minimise_booking(booking: dict[str, Any]) -> dict[str, Any]:
    """Keep only the allow-listed flight details of each segment."""
    return minimise_result(ToolName.GET_BOOKING, booking)


def minimise_result(tool: ToolName, result: dict[str, Any]) -> dict[str, Any]:
    """Keep only the fields allow-listed for this tool, each holding a plain value."""
    out: dict[str, Any] = {}
    for name in _SCALAR_FIELDS.get(tool, ()):
        if name in result and _plain(name, result[name]):
            out[name] = result[name]
    if tool in _LIST_FIELDS:
        list_name, item_fields = _LIST_FIELDS[tool]
        items = result.get(list_name)
        if not isinstance(items, list):
            items = []
        out[list_name] = [
            {name: item[name] for name in item_fields if name in item and _plain(name, item[name])}
            for item in items[:_MAX_ITEMS]
            if isinstance(item, dict)
        ]
    return out


def _plain(name: str, value: Any) -> bool:
    """A value that can't hide a structure: text, a number, true/false or empty. The one
    exception is a case fact's ``flags``: a list of short labels."""
    if value is None or isinstance(value, str | int | float | bool):
        return True
    if name != "flags" or not isinstance(value, list):
        return False
    return all(isinstance(v, str) and len(v) <= 40 for v in value)


def prepare_tool_result(
    tool: ToolName, result: dict[str, Any] | None, known: dict[str, Redacted] | None = None
) -> dict[str, Any]:
    """Minimise, then redact, a gateway result before the model sees it.

    ``known`` holds exact sensitive values for this session, e.g. ``{pnr: Redacted.PNR}``,
    and the session's token (DD-98).
    """
    if not isinstance(result, dict):
        return {}
    return redact_data(minimise_result(tool, result), known)
