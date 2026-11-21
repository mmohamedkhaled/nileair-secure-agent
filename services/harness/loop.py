"""The planner-executor loop: model caller (3.2) and tool-call parser (3.3). Owner: Khaled.

Entry point: ``Harness.run_turn(session, passenger_text, token) -> TurnResult``. The web
app calls it in process (sprint 1); it becomes the svc-harness service later.

The model proposes; deterministic code disposes:
- Every proposed tool call is validated against K2 before anything is sent. An unknown
  tool or bad arguments is a tool error that goes back to the model; it never reaches
  the gateway.
- A valid call goes to the gateway as a K2 ToolCallRequest. The capability token is
  attached here, outside the model's context: the model never sees or sets it (C-30).
- Loop limits (C-14): at most 8 tool calls per passenger turn, 3 consecutive tool errors,
  and a per-case token budget counted from real API usage. When one trips, or the
  provider fails (T-37) or refuses, the case goes to a human through the gateway's
  handoff_to_human, the passenger gets a fixed message, and that case makes no further
  model calls.

Logs carry reason codes only: never passenger text, model text or the token.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

from llm_client.interface import LLMClient, LLMError, ProviderUnavailable, ToolCall
from llm_client.redaction import Redacted, redact_messages
from pydantic import ValidationError

from contracts.token import Mode, ToolName
from contracts.tool_calls import TOOL_ARGS, ToolCallRequest, ToolCallResponse, ToolCallStatus
from harness.budget import RollingTokenMeter, budget_for, estimate_call_tokens
from harness.context import build_context, tool_result_block
from harness.memory import ConversationMemory
from harness.spotlight import Source, spotlight

logger = logging.getLogger(__name__)

MAX_TOOL_CALLS_PER_TURN = 8  # C-14 (M1, R1)
MAX_CONSECUTIVE_TOOL_ERRORS = 3  # C-14 (M1, R1); a successful call resets the count

HANDOFF_MESSAGE = (
    "I'm passing your case to a NileAir customer-service agent, who will contact you. "
    "You don't need to do anything else."
)
CONTACT_STAFF_MESSAGE = (
    "I can't continue this conversation. Please contact NileAir customer service for help."
)
CUT_OFF_NOTE = "Your previous reply was cut off. Please answer again, more briefly."
EMPTY_REPLY = "Sorry, I couldn't produce a reply. Could you rephrase your question?"
GUEST_BUSY_MESSAGE = (
    "Guest help is busy right now. Log in with your booking reference, or try again later."
)


@dataclass(frozen=True)
class CaseSession:
    """What the web app knows about this session. Set by code, never by the model."""

    session_id: str
    mode: Mode
    allowed_tools: frozenset[ToolName]
    case_id: str | None = None
    pnr: str | None = None  # used only to redact it from text; never sent to the model
    passenger_name: str | None = None  # likewise: used only to redact it (DD-44)

    @property
    def memory_key(self) -> str:
        """Memory and limits are per case; a guest (Q&A) session is its own conversation."""
        return self.case_id or f"qa:{self.session_id}"


class StopReason(StrEnum):
    NONE = "none"
    TOOL_LIMIT = "tool_limit"  # a 9th tool call in one turn
    ERROR_LIMIT = "error_limit"  # 3 consecutive tool errors
    BUDGET = "budget"  # this conversation's token budget used up (or the next call would)
    GUEST_BUSY = "guest_busy"  # the all-guests hourly ceiling is reached: try later
    PROVIDER_UNAVAILABLE = "provider_unavailable"  # timeout, 429, 5xx (T-37)
    PROVIDER_ERROR = "provider_error"  # any other model-call failure
    REFUSAL = "refusal"  # the model declined
    ALREADY_STOPPED = "already_stopped"  # this case stopped earlier: no model call made


@dataclass(frozen=True)
class ToolOutcome:
    """A gateway response, kept structured for the web app (e.g. flight options, C-17)."""

    tool: ToolName
    status: ToolCallStatus
    result: dict[str, Any] | None


@dataclass(frozen=True)
class TurnResult:
    text: str  # the reply to show, after the web app's sanitizer (C-9)
    stop_reason: StopReason = StopReason.NONE
    handed_off: bool = False
    tool_outcomes: tuple[ToolOutcome, ...] = ()


class Gateway(Protocol):
    """K2: the only way the harness reaches a tool. ``contracts.fakes.gateway`` fits it."""

    def call(self, req: ToolCallRequest) -> ToolCallResponse: ...


@dataclass
class _TurnState:
    turn_id: str
    tool_calls: int = 0
    consecutive_errors: int = 0
    outcomes: list[ToolOutcome] = field(default_factory=list)


class Harness:
    def __init__(
        self,
        llm: LLMClient,
        gateway: Gateway,
        memory: ConversationMemory | None = None,
        guest_meter: RollingTokenMeter | None = None,
    ) -> None:
        self.llm = llm
        self.gateway = gateway
        self.memory = memory or ConversationMemory()
        self.guest_meter = guest_meter or RollingTokenMeter()  # all Q&A sessions (DD-61)
        self.tokens_used: dict[str, int] = {}  # per conversation, from real API usage
        self._stopped: dict[str, TurnResult] = {}  # cases that may make no more model calls

    def run_turn(self, session: CaseSession, passenger_text: str, token: str) -> TurnResult:
        key = session.memory_key
        if key in self._stopped:
            previous = self._stopped[key]
            return TurnResult(previous.text, StopReason.ALREADY_STOPPED, previous.handed_off)

        # A token pasted into the chat is a credential, not conversation: it is removed
        # before memory or the model see the text (C-30, DD-45).
        passenger_text = _strip_token(passenger_text, token)
        known = known_values(session)
        ctx = build_context(
            mode=session.mode,
            allowed_tools=session.allowed_tools,
            history=self.memory.history(key),
            passenger_text=passenger_text,
            known=known,
        )
        state = _TurnState(turn_id=uuid.uuid4().hex)

        budget = budget_for(session.mode)
        guest = session.mode is Mode.QA
        while True:
            messages = redact_messages(ctx.messages, known)  # final pass (C-15)

            # C-14 before the call: never make a call that could cross a budget (DD-59).
            estimate = estimate_call_tokens(ctx.system, messages, ctx.tools)
            if self.tokens_used.get(key, 0) + estimate > budget:
                return self._stop(session, passenger_text, token, state, StopReason.BUDGET)
            if guest and not self.guest_meter.has_room(estimate):
                logger.warning("guest ceiling reached")
                self.memory.add(key, passenger_text, GUEST_BUSY_MESSAGE, known)
                return TurnResult(GUEST_BUSY_MESSAGE, StopReason.GUEST_BUSY)

            # 3.2: one model call.
            try:
                reply = self.llm.chat(system=ctx.system, messages=messages, tools=ctx.tools)
            except ProviderUnavailable:
                return self._stop(
                    session, passenger_text, token, state, StopReason.PROVIDER_UNAVAILABLE
                )
            except LLMError:
                return self._stop(session, passenger_text, token, state, StopReason.PROVIDER_ERROR)

            used = reply.usage.total_tokens
            self.tokens_used[key] = self.tokens_used.get(key, 0) + used
            if guest:
                self.guest_meter.add(used)
            if self.tokens_used[key] >= budget:
                return self._stop(session, passenger_text, token, state, StopReason.BUDGET)
            if reply.stop_reason == "refusal":
                return self._stop(session, passenger_text, token, state, StopReason.REFUSAL)
            if reply.content:  # the model's blocks go back unchanged (append-only history)
                ctx.messages.append({"role": "assistant", "content": list(reply.content)})

            # A reply cut off at the token cap: one tool error, then ask again (DD-38).
            if reply.stop_reason == "max_tokens":
                state.consecutive_errors += 1
                if state.consecutive_errors >= MAX_CONSECUTIVE_TOOL_ERRORS:
                    return self._stop(session, passenger_text, token, state, StopReason.ERROR_LIMIT)
                answers = [
                    _error_block(c.id, "reply cut off", ctx.boundary) for c in reply.tool_calls
                ]
                answers.append({"type": "text", "text": CUT_OFF_NOTE})
                ctx.messages.append({"role": "user", "content": answers})
                continue

            # No tool call: this is the final reply for the turn.
            if not reply.tool_calls:
                text = reply.text.strip() or EMPTY_REPLY
                self.memory.add(key, passenger_text, text, known)
                return TurnResult(text, tool_outcomes=tuple(state.outcomes))

            # 3.3: validate and execute each proposed call.
            results = []
            for call in reply.tool_calls:
                state.tool_calls += 1
                if state.tool_calls > MAX_TOOL_CALLS_PER_TURN:
                    return self._stop(session, passenger_text, token, state, StopReason.TOOL_LIMIT)
                block, ok = self._execute(call, token, state, ctx.boundary, known)
                state.consecutive_errors = 0 if ok else state.consecutive_errors + 1
                results.append(block)
            ctx.messages.append({"role": "user", "content": results})
            if state.consecutive_errors >= MAX_CONSECUTIVE_TOOL_ERRORS:
                return self._stop(session, passenger_text, token, state, StopReason.ERROR_LIMIT)

    def _execute(
        self,
        call: ToolCall,
        token: str,
        state: _TurnState,
        boundary: str,
        known: dict[str, Redacted] | None,
    ) -> tuple[dict[str, Any], bool]:
        """Parse one proposed call (3.3) and send it. Returns the tool_result and success."""
        try:
            tool = ToolName(call.tool)
        except ValueError:
            return _error_block(call.id, "unknown tool", boundary), False
        try:
            args = TOOL_ARGS[tool].model_validate(call.args)
        except ValidationError:
            # The validator's message could echo injected values, so only a fixed reason.
            return _error_block(call.id, "invalid arguments", boundary), False

        request = ToolCallRequest(
            token=token,  # attached here, outside the model's context (C-30)
            tool=tool,
            args=args.model_dump(mode="json"),
            turn_id=state.turn_id,
        )
        try:
            response = self.gateway.call(request)
        except Exception:  # the gateway is down or broken: a tool error, never a crash
            logger.warning("gateway call failed: tool=%s", tool.value)
            return _error_block(call.id, "tool unavailable", boundary), False

        state.outcomes.append(ToolOutcome(tool, response.status, response.result))
        block = tool_result_block(
            tool_use_id=call.id,
            tool=tool,
            status=response.status,
            result=response.result,
            reason=response.reason,
            boundary=boundary,
            known=known,
        )
        # needs_approval is a normal step, not an error (DD-37).
        ok = response.status in (ToolCallStatus.OK, ToolCallStatus.NEEDS_APPROVAL)
        return block, ok

    def _stop(
        self,
        session: CaseSession,
        passenger_text: str,
        token: str,
        state: _TurnState,
        reason: StopReason,
    ) -> TurnResult:
        """A limit or failure tripped: hand the case to a human and stop its model calls."""
        logger.warning("turn stopped: reason=%s mode=%s", reason.value, session.mode.value)
        handed_off = False
        if session.mode is Mode.ACTION:  # Q&A sessions have no case to hand off (DD-39)
            handed_off = self._handoff(token, state.turn_id, reason)
        text = HANDOFF_MESSAGE if handed_off else CONTACT_STAFF_MESSAGE
        result = TurnResult(text, reason, handed_off, tuple(state.outcomes))
        self._stopped[session.memory_key] = result
        self.memory.add(session.memory_key, passenger_text, text, known_values(session))
        return result

    def _handoff(self, token: str, turn_id: str, reason: StopReason) -> bool:
        request = ToolCallRequest(
            token=token,
            tool=ToolName.HANDOFF_TO_HUMAN,
            args={"reason": f"automatic handoff by the harness: {reason.value}"},
            turn_id=turn_id,
        )
        try:
            return self.gateway.call(request).status is ToolCallStatus.OK
        except Exception:
            logger.warning("handoff call failed")
            return False


def known_values(session: CaseSession) -> dict[str, Redacted] | None:
    """Exact values to redact for this session: its PNR and the passenger's name (DD-19, DD-44).

    The name is redacted whole and by part, so "Layla" alone is caught too. Parts shorter
    than four letters are skipped by redact_text.
    """
    known: dict[str, Redacted] = {}
    if session.pnr:
        known[session.pnr] = Redacted.PNR
    if session.passenger_name:
        known[session.passenger_name] = Redacted.NAME
        for part in session.passenger_name.split():
            known.setdefault(part, Redacted.NAME)
    return known or None


def _strip_token(text: str, token: str) -> str:
    """Remove the session's token, and each of its two halves, from passenger text."""
    for part in (token, *token.split(".")):
        if len(part) >= 16:
            text = text.replace(part, Redacted.TOKEN)
    return text


def _error_block(tool_use_id: str, reason: str, boundary: str) -> dict[str, Any]:
    """A tool error that never reached the gateway, returned to the model as data."""
    body = json.dumps({"status": "error", "reason": reason, "result": {}})
    return {
        "type": "tool_result",
        "tool_use_id": tool_use_id,
        "content": spotlight(Source.TOOL_RESULT, body, boundary),
        "is_error": True,
    }
