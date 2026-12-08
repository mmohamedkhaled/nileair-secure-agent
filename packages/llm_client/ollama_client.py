"""An LLM client for a local Ollama server: for the end-to-end test run only. Owner: Khaled.

Added 8 Dec 2026 so the overnight Docker Compose run can drive the real harness, gateway
and extractor with Omar's local models (qwen2.5:7b) instead of the Anthropic API. It is
chosen only by ``NILEAIR_LLM_PROVIDER=ollama`` in the test-only ``infra/compose.e2e.yaml``;
production stays on ``AnthropicClient``.

Same interface as ``AnthropicClient``: the harness's conversation (Anthropic-style content
blocks: text, tool_use, tool_result) is translated to Ollama's chat format, and the reply
comes back as Anthropic-style blocks with tool_use IDs, which the harness appends to the
conversation as it is. ``extract_json`` sends no tools and forces the schema through
Ollama's structured outputs (C-4). Every failure is an ``LLMError``, as the harness expects.
"""

from __future__ import annotations

import json
import secrets
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any
from urllib.parse import urlsplit

from llm_client.interface import (
    ChatReply,
    JsonReply,
    ProviderError,
    ProviderUnavailable,
    ToolCall,
    Usage,
)

# (url, payload, timeout) -> (HTTP status, body). Tests pass a recorder.
Send = Callable[[str, dict[str, Any], float], tuple[int, bytes]]
TIMEOUT_S = 180.0  # a local 7B model is slower than the API


def _post(url: str, payload: dict[str, Any], timeout: float) -> tuple[int, bytes]:
    request = urllib.request.Request(  # noqa: S310 - http(s) only, checked in __init__
        url, data=json.dumps(payload).encode(), method="POST",
        headers={"Content-Type": "application/json"},
    )  # fmt: skip
    try:
        with urllib.request.urlopen(request, timeout=timeout) as resp:  # noqa: S310
            return resp.status, resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.read()


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") for b in content if b.get("type") == "text")


class OllamaClient:
    def __init__(
        self,
        base_url: str,
        *,
        agent_model: str | None = None,
        extractor_model: str | None = None,
        timeout_s: float = TIMEOUT_S,
        send: Send = _post,
    ) -> None:
        if urlsplit(base_url).scheme not in ("http", "https"):
            raise ValueError("Ollama URL must be http or https")
        self.url = base_url.rstrip("/") + "/api/chat"
        self.agent_model, self.extractor_model = agent_model, extractor_model
        self.timeout_s, self.send = timeout_s, send

    # --- the harness's conversation -> Ollama --------------------------------------------

    @staticmethod
    def _messages(system: str, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = [{"role": "system", "content": system}]
        tool_names: dict[str, str] = {}
        for message in messages:
            content = message["content"]
            if message["role"] == "assistant":
                blocks = (
                    [{"type": "text", "text": content}] if isinstance(content, str) else content
                )
                calls = []
                for b in blocks:
                    if b.get("type") == "tool_use":
                        tool_names[b["id"]] = b["name"]
                        calls.append({"function": {"name": b["name"], "arguments": b["input"]}})
                entry: dict[str, Any] = {"role": "assistant", "content": _text(blocks)}
                if calls:
                    entry["tool_calls"] = calls
                out.append(entry)
                continue
            if isinstance(content, str):
                out.append({"role": "user", "content": content})
                continue
            for b in content:
                if b.get("type") == "tool_result":
                    out.append({"role": "tool", "content": _text(b.get("content", "")),
                                "tool_name": tool_names.get(b["tool_use_id"], "")})  # fmt: skip
                elif b.get("type") == "text":
                    out.append({"role": "user", "content": b["text"]})
        return out

    def _call(self, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            status, body = self.send(self.url, payload, self.timeout_s)
        except OSError as e:  # refused, unreachable, timed out
            raise ProviderUnavailable("Ollama unreachable") from e
        if status == 429 or status >= 500:
            raise ProviderUnavailable(f"Ollama answered {status}")
        if status != 200:
            raise ProviderError(f"Ollama answered {status}")
        try:
            return json.loads(body)
        except ValueError as e:
            raise ProviderError("Ollama answered something else") from e

    @staticmethod
    def _usage(reply: dict[str, Any]) -> Usage:
        return Usage(input_tokens=int(reply.get("prompt_eval_count") or 0),
                     output_tokens=int(reply.get("eval_count") or 0))  # fmt: skip

    def chat(
        self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> ChatReply:
        if not self.agent_model:
            raise ProviderError("NILEAIR_AGENT_MODEL is not set")
        reply = self._call({
            "model": self.agent_model,
            "messages": self._messages(system, messages),
            "tools": [{"type": "function", "function": {
                "name": t["name"], "description": t.get("description", ""),
                "parameters": t["input_schema"]}} for t in tools],
            "stream": False,
        })  # fmt: skip
        message = reply.get("message") or {}
        text = message.get("content") or ""
        calls, blocks = [], ([{"type": "text", "text": text}] if text else [])
        for c in message.get("tool_calls") or []:
            fn = c.get("function") or {}
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            call = ToolCall(id=f"toolu_{secrets.token_hex(12)}", tool=fn.get("name", ""),
                            args=args if isinstance(args, dict) else {})  # fmt: skip
            calls.append(call)
            blocks.append({"type": "tool_use", "id": call.id, "name": call.tool,
                           "input": call.args})  # fmt: skip
        if calls:
            stop = "tool_use"
        else:
            stop = "max_tokens" if reply.get("done_reason") == "length" else "end_turn"
        return ChatReply(text=text, tool_calls=tuple(calls), usage=self._usage(reply),
                         stop_reason=stop, content=tuple(blocks))  # fmt: skip

    def extract_json(
        self, *, system: str, messages: list[dict[str, Any]], schema: dict[str, Any]
    ) -> JsonReply:
        if not self.extractor_model:
            raise ProviderError("NILEAIR_EXTRACTOR_MODEL is not set")
        reply = self._call({
            "model": self.extractor_model,
            "messages": self._messages(system, messages),
            "format": schema,  # structured output: the forced schema (C-4); no tools
            "stream": False,
            "options": {"temperature": 0},
        })  # fmt: skip
        try:
            data = json.loads((reply.get("message") or {}).get("content") or "")
        except ValueError as e:
            raise ProviderError("the extractor's reply is not JSON") from e
        if not isinstance(data, dict):
            raise ProviderError("the extractor's reply is not a JSON object")
        return JsonReply(data=data, usage=self._usage(reply), stop_reason="end_turn")
