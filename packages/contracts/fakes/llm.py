"""FakeLLM - scripted model for tests. Owner: Khaled. Used by the harness and the extractor.

Tests never need an API key: they script exactly what the "model" says, including
malicious outputs (e.g. a tool call with injected arguments), and assert that the
deterministic code around it holds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class FakeToolCall:
    tool: str
    args: dict[str, Any]


@dataclass(frozen=True)
class FakeReply:
    text: str = ""
    tool_calls: tuple[FakeToolCall, ...] = ()


@dataclass
class FakeLLM:
    """Returns scripted replies in order and records every prompt it was given."""

    script: list[FakeReply]
    calls: list[list[dict[str, Any]]] = field(default_factory=list)

    def complete(self, messages: list[dict[str, Any]], **_: Any) -> FakeReply:
        self.calls.append(messages)
        if not self.script:
            raise AssertionError("FakeLLM script exhausted: the code under test looped")
        return self.script.pop(0)
