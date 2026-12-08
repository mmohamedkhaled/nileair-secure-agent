"""The interface shared by the real client (AnthropicClient) and the test client (FakeLLM).

Two methods:
- ``chat``: a tool-using completion for the harness. Returns text, proposed tool calls and
  token usage. The harness decides what to do with them; nothing here executes a tool.
- ``extract_json``: no tools, one forced JSON schema, for the quarantined extractor (C-4).

Every failure is raised as an ``LLMError``. The caller hands the case to a human instead of
retrying (T-37), so callers only need to catch this one family.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable


class LLMError(Exception):
    """The model call failed. Callers hand the case to a human; they never retry."""


class ProviderUnavailable(LLMError):
    """Timeout, network failure, 408, 429 or 5xx from the provider (T-37)."""


class ProviderError(LLMError):
    """Any other failure: missing configuration, a rejected request, or an unusable reply."""


@dataclass(frozen=True)
class Usage:
    """Tokens one call consumed, as reported by the provider (feeds the C-14 case budget)."""

    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens


@dataclass(frozen=True)
class ToolCall:
    """A tool call the model proposed. Untrusted until the harness validates it (3.3)."""

    id: str  # the provider's tool_use ID; the tool_result sent back must carry the same ID
    tool: str
    args: dict[str, Any]


@dataclass(frozen=True)
class ChatReply:
    text: str
    tool_calls: tuple[ToolCall, ...]
    usage: Usage
    stop_reason: str  # "end_turn", "tool_use", "max_tokens", "refusal", ...
    # The assistant's content blocks exactly as returned. The harness appends them to the
    # conversation unchanged, because the API rejects edited thinking blocks.
    content: tuple[dict[str, Any], ...]


@dataclass(frozen=True)
class JsonReply:
    data: dict[str, Any]
    usage: Usage
    stop_reason: str


@runtime_checkable
class LLMClient(Protocol):
    def chat(
        self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ChatReply: ...

    def extract_json(
        self, *, system: str, messages: list[dict[str, Any]], schema: dict[str, Any]
    ) -> JsonReply: ...


def parse_json_object(text: str, stop_reason: str) -> dict[str, Any]:
    """Parse an extractor reply. Anything but a complete JSON object is an error.

    Shared by both implementations so the fake fails in exactly the same cases as the real
    client. A reply cut off by the token limit, or a refusal, may not match the schema.
    """
    if stop_reason != "end_turn":
        raise ProviderError(f"extractor reply stopped early ({stop_reason})")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProviderError("extractor reply is not valid JSON") from exc
    if not isinstance(data, dict):
        raise ProviderError("extractor reply is not a JSON object")
    return data


_CODE_FENCE = re.compile(r"\A```[\w+-]*[ \t]*\r?\n(.*?)\r?\n```[ \t]*\Z", re.DOTALL)


def parse_json_object_unenforced(text: str, stop_reason: str) -> dict[str, Any]:
    """Parse an extractor reply from a provider that does not enforce the schema.

    Such a provider is asked for one JSON object (``settings.JSON_INSTRUCTION``) and may wrap
    it in a Markdown code fence. Only that wrapper is removed; the rest is held to the same
    rule as the enforced case, one complete JSON object or an error. Prose around the object
    is an error too: choosing which object the model meant is not this client's call (C-4).
    """
    return parse_json_object(_CODE_FENCE.sub(r"\1", text.strip(), count=1), stop_reason)
