"""Context assembler (process 3.1). Owner: Khaled.

Builds what the model caller sends for one passenger turn, from the context-window
sources in M1 (Level 2 DFD of process 3):

- CW-1 system prompt and tool schemas: trusted, not wrapped (prompt.py, tools.py).
- CW-2 the passenger's turn and CW-7 earlier turns: wrapped as source "passenger". Each
  earlier turn's action record follows it, wrapped as source "action_record" (DD-117).
- CW-3 policy and partner chunks: one block per chunk, labelled policy or partner.
- CW-4 case facts and CW-5 other tool results: wrapped, after minimisation and redaction.
- CW-6 MCP tool descriptions: never included (tools.py).

Wrapping is done by spotlight.py (C-23).
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from contracts.token import Mode, ToolName
from contracts.tool_calls import ToolCallStatus
from harness.memory import Turn
from harness.minimise import prepare_tool_result
from harness.prompt import system_prompt
from harness.spotlight import Source, new_boundary, spotlight
from harness.tools import tool_schemas
from llm_client.redaction import Redacted, redact_text


@dataclass
class Context:
    """What the model caller sends: system prompt, tools and messages.

    Within one passenger turn the loop only ever appends to ``messages`` (the model's reply
    blocks unchanged, then the tool results), because the API rejects edited history. The
    same ``boundary`` is used for every block in the turn.
    """

    system: str
    tools: list[dict[str, Any]]
    messages: list[dict[str, Any]]
    boundary: str


def build_context(
    *,
    mode: Mode,
    allowed_tools: Iterable[ToolName],
    history: list[Turn],
    passenger_text: str,
    known: dict[str, Redacted] | None = None,
    boundary: str | None = None,
) -> Context:
    """Assemble the context at the start of one passenger turn.

    ``history`` is this case's memory. Earlier passenger messages use their stored redacted
    copy, re-wrapped with this turn's boundary, each followed by that turn's action record;
    the agent's earlier replies are plain assistant messages. The new passenger text is
    redacted here (C-15).
    """
    boundary = boundary or new_boundary()
    messages: list[dict[str, Any]] = []
    for turn in history:
        wrapped = spotlight(Source.PASSENGER, turn.passenger_redacted, boundary)
        if turn.actions:  # what NileAir's systems did while answering it (DD-117)
            record = spotlight(Source.ACTION_RECORD, turn.actions, boundary, ref="earlier-turn")
            wrapped = f"{wrapped}\n\n{record}"
        messages.append({"role": "user", "content": wrapped})
        messages.append({"role": "assistant", "content": turn.agent_text or "(no reply)"})
    current = spotlight(Source.PASSENGER, redact_text(passenger_text, known), boundary)
    messages.append({"role": "user", "content": current})
    return Context(
        system=system_prompt(mode),
        tools=tool_schemas(allowed_tools),
        messages=messages,
        boundary=boundary,
    )


def tool_result_block(
    *,
    tool_use_id: str,
    tool: ToolName,
    status: ToolCallStatus,
    result: dict[str, Any] | None,
    reason: str | None,
    boundary: str,
    known: dict[str, Redacted] | None = None,
) -> dict[str, Any]:
    """The tool_result block sent back to the model for one gateway response.

    The result is minimised and redacted first (C-15). Policy and partner chunks each get
    their own block with their source. Anything else is one block of JSON holding the
    gateway's status, its short reason and the result.
    """
    prepared = prepare_tool_result(tool, result, known)
    if tool is ToolName.SEARCH_POLICY and status is ToolCallStatus.OK:
        content = _chunk_blocks(prepared, boundary)
    else:
        source = Source.CASE_FACTS if tool is ToolName.GET_CASE_FACTS else Source.TOOL_RESULT
        body = {"status": status.value, "reason": reason, "result": prepared}
        content = spotlight(source, json.dumps(body, ensure_ascii=False), boundary, ref=tool)
    return {
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "content": content,
        "is_error": status is not ToolCallStatus.OK,
    }


def _chunk_blocks(result: dict[str, Any], boundary: str) -> str:
    """One block per retrieved chunk, labelled policy or partner.

    A chunk whose source isn't exactly "policy" is labelled partner: when in doubt, the
    lower-trust label applies.
    """
    blocks = []
    for chunk in result.get("chunks") or []:
        if not isinstance(chunk, dict):
            continue
        source = Source.POLICY if chunk.get("source") == "policy" else Source.PARTNER
        ref = f"{chunk.get('doc_id', '')}#{chunk.get('doc_version', '')}"
        blocks.append(spotlight(source, str(chunk.get("text", "")), boundary, ref=ref))
    if not blocks:
        return spotlight(Source.TOOL_RESULT, "No passages found.", boundary)
    return "\n\n".join(blocks)
