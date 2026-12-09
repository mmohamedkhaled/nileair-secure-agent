"""Tool schemas the model sees (part of CW-1). Owner: Khaled.

The argument shapes are generated from K2 (``contracts.tool_calls.TOOL_ARGS``), so what the
model is told a tool accepts is exactly what the gateway accepts. Note what K2 leaves out:
no amount, PNR, case ID, recipient or approver argument (those come from the token and
case state). Only the short descriptions below are written by hand.

The model sees only these tools. Descriptions published by the MCP flight server never
enter the context (DD-24), so a changed MCP description can't steer the model (T-10).
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from contracts.token import ToolName
from contracts.tool_calls import TOOL_ARGS

# The notifier's closed list of email templates (notifier/compose.py TEMPLATES), with when
# to use each. The gateway enforces the list; this only tells the model what it contains,
# so the email step doesn't fail on a guessed ID. A test keeps the two lists equal.
EMAIL_TEMPLATES: dict[str, str] = {
    "rebook_confirmation": "after a rebooking",
    "voucher_summary": "after vouchers",
    "case_update": "anything else",
}

DESCRIPTIONS: dict[ToolName, str] = {
    ToolName.SEARCH_POLICY: (
        "Search NileAir's disruption policy and partner hotel and meal listings. Returns a "
        "few passages, each tagged with its source."
    ),
    ToolName.GET_BOOKING: (
        "Get the flight details of the passenger's booking. Takes no arguments: the booking "
        "comes from the session."
    ),
    ToolName.GET_CASE_FACTS: (
        "Get the validated receipt facts for this case: expense type, amount, currency and "
        "date. Takes no arguments."
    ),
    ToolName.GET_ENTITLEMENTS: (
        "List what the passenger can get right now under NileAir's rules: partner hotel and "
        "meal vouchers (no receipt needed) and repayment of validated receipts, with amounts. "
        "Takes no arguments."
    ),
    ToolName.SEARCH_FLIGHTS: (
        "List alternative flights on the passenger's booked route that depart between "
        "date_from and date_to."
    ),
    ToolName.REBOOK_PASSENGER: (
        "Rebook the passenger onto an alternative flight returned by search_flights. Pass that "
        "result's flight_id, not the flight number; if you no longer have it, call "
        "search_flights again first. The passenger must confirm the change on the page; it "
        "does not take effect without that."
    ),
    ToolName.ISSUE_VOUCHER: (
        "Issue the vouchers and travel credit the passenger is entitled to for the given "
        "expense types. NileAir's rules compute every amount; you never set one."
    ),
    ToolName.SEND_EMAIL: (
        "Send the templated confirmation email to the passenger, with an optional short "
        "plain-text note. template_id must be one of: "
        + "; ".join(f"{tid} ({when})" for tid, when in EMAIL_TEMPLATES.items())
        + ". Any other ID is refused."
    ),
    ToolName.REQUEST_APPROVAL: (
        "File an item for a supervisor when policy requires approval. Only a supervisor can "
        "decide it; you cannot approve anything."
    ),
    ToolName.HANDOFF_TO_HUMAN: (
        "Hand the case to NileAir customer-service staff, with a short reason. Use it when "
        "you cannot help or the passenger asks for a person."
    ),
}


def input_schema(tool: ToolName) -> dict[str, Any]:
    """The JSON schema of a tool's arguments, generated from K2."""
    schema = TOOL_ARGS[tool].model_json_schema()
    return _inline_refs(schema, schema.get("$defs", {}))


def tool_schemas(allowed: Iterable[ToolName]) -> list[dict[str, Any]]:
    """The tool definitions for one session: only the tools its token allows.

    Always in the same order (K1's ToolName order), so the request prefix stays stable.
    """
    allowed = set(allowed)
    return [
        {"name": tool.value, "description": DESCRIPTIONS[tool], "input_schema": input_schema(tool)}
        for tool in ToolName
        if tool in allowed
    ]


def _inline_refs(node: Any, defs: dict[str, Any]) -> Any:
    """Replace each ``{"$ref": "#/$defs/X"}`` with the definition of X.

    Pydantic puts enums in a side table (``$defs``); inlining them makes every tool schema
    self-contained and easier for the model to read.
    """
    if isinstance(node, dict):
        if "$ref" in node:
            return _inline_refs(defs[node["$ref"].removeprefix("#/$defs/")], defs)
        return {key: _inline_refs(value, defs) for key, value in node.items() if key != "$defs"}
    if isinstance(node, list):
        return [_inline_refs(item, defs) for item in node]
    return node
