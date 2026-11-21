"""FakeLLM - scripted model for tests. Owner: Khaled. Used by the harness and the extractor.

Tests never need an API key: they script exactly what the "model" says, including
malicious outputs (e.g. a tool call with injected arguments), and assert that the
deterministic code around it holds.

FakeLLM implements the same interface as the real client (``llm_client.interface.LLMClient``):
``chat()`` for the harness and ``extract_json()`` for the extractor. The original
``complete()`` method is unchanged, and every new field has a default, so existing scripts
work as before.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any

from llm_client.interface import ChatReply, JsonReply, ToolCall, Usage, parse_json_object


@dataclass(frozen=True)
class FakeToolCall:
    tool: str
    args: dict[str, Any]
    id: str = ""  # chat() fills in "toolu_fake_<n>" when left empty


@dataclass(frozen=True)
class FakeReply:
    text: str = ""
    tool_calls: tuple[FakeToolCall, ...] = ()
    # Scripted token usage, so tests can drive the per-case token budget (C-14).
    input_tokens: int = 0
    output_tokens: int = 0
    # "" means: "tool_use" if there are tool calls, otherwise "end_turn".
    stop_reason: str = ""


@dataclass
class FakeLLM:
    """Returns scripted replies in order and records every prompt it was given.

    A script entry may also be an exception, such as ``ProviderUnavailable``. It is raised
    instead of returning a reply: that is how tests simulate a provider outage (T-37).
    """

    script: list[FakeReply | Exception]
    calls: list[list[dict[str, Any]]] = field(default_factory=list)
    # Everything chat() and extract_json() were sent (system prompt, messages, tools or
    # schema), deep-copied at call time. Tests search it for leaked data (T-13, C-30).
    requests: list[dict[str, Any]] = field(default_factory=list)
    # Running token totals over every reply returned so far.
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def complete(self, messages: list[dict[str, Any]], **_: Any) -> FakeReply:
        self.calls.append(messages)
        return self._next()

    def chat(
        self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ChatReply:
        self._record("chat", system=system, messages=messages, tools=tools)
        reply = self._next()
        tool_calls = tuple(
            ToolCall(id=c.id or f"toolu_fake_{len(self.requests)}_{i}", tool=c.tool, args=c.args)
            for i, c in enumerate(reply.tool_calls)
        )
        content: list[dict[str, Any]] = []
        if reply.text:
            content.append({"type": "text", "text": reply.text})
        for c in tool_calls:
            content.append({"type": "tool_use", "id": c.id, "name": c.tool, "input": c.args})
        return ChatReply(
            text=reply.text,
            tool_calls=tool_calls,
            usage=Usage(reply.input_tokens, reply.output_tokens),
            stop_reason=reply.stop_reason or ("tool_use" if tool_calls else "end_turn"),
            content=tuple(content),
        )

    def extract_json(
        self, *, system: str, messages: list[dict[str, Any]], schema: dict[str, Any]
    ) -> JsonReply:
        """Script the reply's ``text`` as the JSON string the model would return."""
        self._record("extract_json", system=system, messages=messages, schema=schema)
        reply = self._next()
        stop_reason = reply.stop_reason or "end_turn"
        return JsonReply(
            data=parse_json_object(reply.text, stop_reason),
            usage=Usage(reply.input_tokens, reply.output_tokens),
            stop_reason=stop_reason,
        )

    def _record(self, method: str, **request: Any) -> None:
        request = copy.deepcopy(request)  # later changes by the caller don't alter the record
        self.calls.append(request["messages"])
        self.requests.append({"method": method, **request})

    def _next(self) -> FakeReply:
        if not self.script:
            raise AssertionError("FakeLLM script exhausted: the code under test looped")
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        self.input_tokens += item.input_tokens
        self.output_tokens += item.output_tokens
        return item
