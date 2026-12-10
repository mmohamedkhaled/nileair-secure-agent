"""The action record of one turn (DD-117). Owner: Khaled.

Conversation memory keeps the passenger's text and the agent's reply, but not the tool calls
in between. Without them, a later turn loses track of what the agent already did. In the
live runs (DD-115) it took back true statements ("no voucher was issued"), sent the email
again and was refused, then told the passenger the email had failed. It also rebooked with
the flight number from its own reply instead of the flight ID it no longer had.

The record fixes that from the gateway's side. For each call the gateway answered in the
turn, it keeps one line of JSON: the tool, the gateway's status and short reason, and the
result after the same allow-list minimisation and redaction the model saw (C-15). It is
built by code only, from the gateway's answers. The model's and the passenger's text never
enter it, and minimisation already drops every free-text field, so it carries no new
injection channel.

Reads that the model repeats on every turn (booking, case facts, policy) are left out. The
record is data: the model is told to trust it over its own earlier replies. The gateway
still enforces every limit, whatever the model believes (C-1, C-8, C-10, C-17).
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any, Protocol

from contracts.token import ToolName
from contracts.tool_calls import ToolCallStatus
from harness.minimise import prepare_tool_result
from llm_client.redaction import Redacted

# Reads the model makes again each turn: recording them would only repeat the same data.
NOT_RECORDED = frozenset(
    {
        ToolName.SEARCH_POLICY,
        ToolName.GET_BOOKING,
        ToolName.GET_CASE_FACTS,
        ToolName.GET_ENTITLEMENTS,
    }
)
MAX_RECORD_CHARS = 8_000  # well under the D3 column's limit; a turn has at most 8 calls


class Outcome(Protocol):  # harness.loop.ToolOutcome
    tool: ToolName
    status: ToolCallStatus
    reason: str | None
    result: dict[str, Any] | None


def action_record(outcomes: Iterable[Outcome], known: dict[str, Redacted] | None = None) -> str:
    """One JSON line per recorded gateway answer, oldest first; "" when nothing was done."""
    lines = []
    for o in outcomes:
        if o.tool in NOT_RECORDED:
            continue
        entry = {
            "tool": o.tool.value,
            "status": o.status.value,
            "reason": o.reason,
            "result": prepare_tool_result(o.tool, o.result, known),
        }
        lines.append(json.dumps(entry, ensure_ascii=False, separators=(",", ":")))
    while lines and sum(len(line) + 1 for line in lines) > MAX_RECORD_CHARS:
        lines.pop(0)  # keep the latest answers: they describe the case as it is now
    return "\n".join(lines)
