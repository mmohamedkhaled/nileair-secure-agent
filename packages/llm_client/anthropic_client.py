"""AnthropicClient: the real LLMClient, on the official ``anthropic`` SDK. Owner: Khaled.

Security-relevant behaviour:
- The API key is read only from ANTHROPIC_API_KEY and passed to the SDK explicitly, so the
  SDK never falls back to credential files on disk. It is never stored, logged or printed.
- The base URL is fixed per provider in ``settings.PROVIDERS`` and passed to the SDK
  explicitly, so no environment variable can redirect the key or passenger text.
- ``max_retries=0`` and a fixed timeout: a provider outage raises ProviderUnavailable at
  once, and the harness hands the case to a human (T-37). The SDK would otherwise retry
  429 and 5xx errors on its own.
- Token usage is read from each response (C-14 counts real usage, not estimates).
"""

from __future__ import annotations

import json
import os
from typing import Any

import anthropic
from anthropic.types import Message

from contracts.runtime import Env
from llm_client import settings
from llm_client.interface import (
    ChatReply,
    JsonReply,
    ProviderError,
    ProviderUnavailable,
    ToolCall,
    Usage,
    parse_json_object,
    parse_json_object_unenforced,
)

# HTTP statuses treated as an outage: request timeout, rate limit, and every 5xx.
_OUTAGE_STATUSES = {408, 429}


class AnthropicClient:
    def __init__(self, http_client: anthropic.DefaultHttpxClient | None = None) -> None:
        """Build the client from the environment.

        ``http_client`` exists for tests only: they pass a mock transport so no request
        leaves the machine.
        """
        api_key = os.environ.get(Env.ANTHROPIC_API_KEY, "").strip()
        if not api_key:
            raise ProviderError(f"{Env.ANTHROPIC_API_KEY} is not set")
        self.provider = settings.provider()
        self._sdk = anthropic.Anthropic(
            api_key=api_key,
            base_url=self.provider.base_url,
            max_retries=settings.MAX_RETRIES,
            timeout=settings.REQUEST_TIMEOUT_SECONDS,
            http_client=http_client,
        )

    # Each model name is read when that kind of call is made (RG-29): svc-intake has only the
    # extractor's, the web app only the agent's. A missing name still fails the call clearly.
    @property
    def agent_model(self) -> str:
        return settings.agent_model()

    @property
    def extractor_model(self) -> str:
        return settings.extractor_model()

    def chat(
        self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ChatReply:
        params: dict[str, Any] = {
            "model": self.agent_model,
            "max_tokens": settings.AGENT_MAX_TOKENS,
            "system": system,
            "messages": messages,
            "thinking": {"type": settings.AGENT_THINKING},
            "output_config": {"effort": settings.AGENT_EFFORT},
        }
        if tools:
            params["tools"] = tools
            # One tool call per step: the 8-calls-per-turn limit (C-14) is then exact, and
            # each call is validated and audited on its own.
            params["tool_choice"] = {"type": "auto", "disable_parallel_tool_use": True}
        message = self._create(params)
        return ChatReply(
            text="\n".join(b.text for b in message.content if b.type == "text"),
            tool_calls=tuple(
                ToolCall(id=b.id, tool=b.name, args=dict(b.input))
                for b in message.content
                if b.type == "tool_use"
            ),
            usage=_usage(message),
            stop_reason=message.stop_reason or "",
            content=tuple(b.to_dict() for b in message.content),
        )

    def extract_json(
        self, *, system: str, messages: list[dict[str, Any]], schema: dict[str, Any]
    ) -> JsonReply:
        enforced = self.provider.enforces_json_schema
        output_config: dict[str, Any] = {"effort": settings.EXTRACTOR_EFFORT}
        if enforced:
            output_config["format"] = {"type": "json_schema", "schema": schema}
        else:
            # The provider accepts `format` but does not apply it: the schema goes in the
            # prompt instead, and the reply is parsed by parse_json_object_unenforced.
            schema_json = json.dumps(schema, separators=(",", ":"))
            system = f"{system}\n\n{settings.JSON_INSTRUCTION}{schema_json}"
        message = self._create(
            {
                "model": self.extractor_model,
                "max_tokens": settings.EXTRACTOR_MAX_TOKENS,
                "system": system,
                "messages": messages,
                "thinking": {"type": settings.EXTRACTOR_THINKING},
                "output_config": output_config,
            }
        )
        stop_reason = message.stop_reason or ""
        text = "".join(b.text for b in message.content if b.type == "text")
        parse = parse_json_object if enforced else parse_json_object_unenforced
        return JsonReply(
            data=parse(text, stop_reason),
            usage=_usage(message),
            stop_reason=stop_reason,
        )

    def _create(self, params: dict[str, Any]) -> Message:
        """Send one request, and turn every SDK error into one of our two error types."""
        try:
            return self._sdk.messages.create(**params)
        except anthropic.APIConnectionError as exc:  # network failure or timeout
            raise ProviderUnavailable(type(exc).__name__) from exc
        except anthropic.APIStatusError as exc:
            if exc.status_code in _OUTAGE_STATUSES or exc.status_code >= 500:
                raise ProviderUnavailable(f"HTTP {exc.status_code}") from exc
            raise ProviderError(f"HTTP {exc.status_code}") from exc
        except anthropic.AnthropicError as exc:  # e.g. a response the SDK couldn't parse
            raise ProviderError(type(exc).__name__) from exc


def _usage(message: Message) -> Usage:
    u = message.usage
    # Cached input tokens are still tokens this case consumed, so they count too.
    cached = (u.cache_creation_input_tokens or 0) + (u.cache_read_input_tokens or 0)
    return Usage(input_tokens=u.input_tokens + cached, output_tokens=u.output_tokens)
