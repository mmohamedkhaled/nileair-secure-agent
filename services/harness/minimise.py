"""C-15 prompt minimisation: the model gets only the fields its task needs. Owner: Khaled.

Two layers, applied to every tool result before it enters the model's context:
1. Minimisation by allow-list. For the booking, only the flight details listed below are
   kept. Anything else is dropped, including any field added to K3 later. The PNR, the
   passenger's name and email, ticketing and payment data never reach the model: no tool
   needs them, and data the model never sees can't be leaked by an injected reply (T-8).
2. Redaction (llm_client.redaction) of whatever text remains.
"""

from __future__ import annotations

from typing import Any

from llm_client.redaction import Redacted, redact_data

from contracts.token import ToolName

# The booking fields the agent may see: enough to talk about the disrupted flights.
SEGMENT_FIELDS = ("flight_number", "origin", "destination", "departs_at", "cabin", "status")


def minimise_booking(booking: dict[str, Any]) -> dict[str, Any]:
    """Keep only the allow-listed flight details of each segment."""
    segments = booking.get("segments")
    if not isinstance(segments, list):
        segments = []
    return {
        "segments": [
            {name: segment[name] for name in SEGMENT_FIELDS if name in segment}
            for segment in segments
            if isinstance(segment, dict)
        ]
    }


def prepare_tool_result(
    tool: ToolName, result: dict[str, Any] | None, known: dict[str, Redacted] | None = None
) -> dict[str, Any]:
    """Minimise, then redact, a gateway result before the model sees it.

    ``known`` holds exact sensitive values for this session, e.g. ``{pnr: Redacted.PNR}``.
    """
    if result is None:
        return {}
    if tool is ToolName.GET_BOOKING:
        result = minimise_booking(result)
    return redact_data(result, known)
