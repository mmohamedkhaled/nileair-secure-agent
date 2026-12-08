"""AnthropicClient against a mock HTTP transport: the real SDK code path, no network, no key.

The transport plays the API: it records each request body and returns a canned response.
"""

import json

import anthropic
import httpx2
import pytest

from llm_client import settings
from llm_client.anthropic_client import AnthropicClient
from llm_client.interface import LLMClient, ProviderError, ProviderUnavailable
from llm_client.receipt_schema import RECEIPT_SCHEMA

DUMMY_KEY = "dummy-test-value-not-a-key"


@pytest.fixture(autouse=True)
def env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", DUMMY_KEY)
    monkeypatch.setenv("NILEAIR_AGENT_MODEL", "claude-sonnet-5-5")
    monkeypatch.setenv("NILEAIR_EXTRACTOR_MODEL", "claude-haiku-5-5")
    monkeypatch.delenv("NILEAIR_LLM_PROVIDER", raising=False)  # Anthropic unless a test says


def message(content, stop_reason="end_turn", **usage):
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-sonnet-5-5",
        "content": content,
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 100, "output_tokens": 20, **usage},
    }


class FakeAPI:
    """Mock transport: records each request body and where it was sent, and answers with the
    next canned response."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.bodies = []
        self.urls = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.bodies.append(json.loads(request.content))
        self.urls.append(str(request.url))
        r = self.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        status, body = r
        return httpx2.Response(status, json=body)

    def client(self) -> AnthropicClient:
        transport = httpx2.MockTransport(self)
        return AnthropicClient(http_client=anthropic.DefaultHttpxClient(transport=transport))


def error_body(kind="api_error"):
    return {"type": "error", "error": {"type": kind, "message": "test"}}


TOOLS = [{"name": "get_booking", "description": "d", "input_schema": {"type": "object"}}]
MESSAGES = [{"role": "user", "content": "hello"}]


# --- request shape -------------------------------------------------------------------


def test_chat_sends_the_documented_settings():
    api = FakeAPI((200, message([{"type": "text", "text": "hi"}])))
    api.client().chat(system="SYS", messages=MESSAGES, tools=TOOLS)
    body = api.bodies[0]
    assert body["model"] == "claude-sonnet-5-5"  # from NILEAIR_AGENT_MODEL, not code
    assert body["max_tokens"] == 1024
    assert body["thinking"] == {"type": "between_tools"}
    assert body["output_config"] == {"effort": "medium"}
    assert body["tool_choice"] == {"type": "auto", "disable_parallel_tool_use": True}
    assert body["system"] == "SYS"
    assert body["messages"] == MESSAGES
    assert body["tools"] == TOOLS
    for sampling in ("temperature", "top_p", "top_k"):
        assert sampling not in body


def test_chat_without_tools_sends_no_tool_fields():
    api = FakeAPI((200, message([{"type": "text", "text": "hi"}])))
    api.client().chat(system="SYS", messages=MESSAGES, tools=[])
    assert "tools" not in api.bodies[0]
    assert "tool_choice" not in api.bodies[0]


def test_extract_json_sends_one_schema_and_no_tools():
    data = {"expense_type": "meal", "total_cents": 1250}
    api = FakeAPI((200, message([{"type": "text", "text": json.dumps(data)}])))
    reply = api.client().extract_json(system="SYS", messages=MESSAGES, schema=RECEIPT_SCHEMA)
    body = api.bodies[0]
    assert body["model"] == "claude-haiku-5-5"  # from NILEAIR_EXTRACTOR_MODEL
    assert body["max_tokens"] == 1024
    assert body["thinking"] == {"type": "disabled"}
    assert body["output_config"] == {
        "effort": "low",
        "format": {"type": "json_schema", "schema": RECEIPT_SCHEMA},
    }
    assert "tools" not in body and "tool_choice" not in body
    assert "temperature" not in body
    assert reply.data == data


# --- reply parsing -------------------------------------------------------------------


def test_chat_returns_text_tool_calls_usage_and_unchanged_blocks():
    blocks = [
        {"type": "thinking", "thinking": "", "signature": "sig-abc"},
        {"type": "text", "text": "Checking your booking."},
        {"type": "tool_use", "id": "toolu_1", "name": "get_booking", "input": {}},
    ]
    usage = {"cache_read_input_tokens": 30, "cache_creation_input_tokens": 5}
    api = FakeAPI((200, message(blocks, stop_reason="tool_use", **usage)))
    reply = api.client().chat(system="SYS", messages=MESSAGES, tools=TOOLS)
    assert reply.text == "Checking your booking."
    assert len(reply.tool_calls) == 1
    call = reply.tool_calls[0]
    assert (call.id, call.tool, call.args) == ("toolu_1", "get_booking", {})
    assert reply.stop_reason == "tool_use"
    assert reply.usage.input_tokens == 100 + 30 + 5  # cached input counts toward the budget
    assert reply.usage.output_tokens == 20
    assert list(reply.content) == blocks  # thinking signature preserved for the next step


@pytest.mark.parametrize(
    ("text", "stop_reason"),
    [("not json", "end_turn"), ("[1, 2]", "end_turn"), ('{"a": 1', "max_tokens"), ("", "refusal")],
)
def test_extract_json_rejects_unusable_replies(text, stop_reason):
    api = FakeAPI((200, message([{"type": "text", "text": text}], stop_reason=stop_reason)))
    with pytest.raises(ProviderError):
        api.client().extract_json(system="S", messages=MESSAGES, schema=RECEIPT_SCHEMA)


# --- errors (T-37) -----------------------------------------------------------------


@pytest.mark.parametrize("status", [408, 429, 500, 503, 529])
def test_outage_statuses_raise_provider_unavailable_without_retrying(status):
    api = FakeAPI((status, error_body()), (200, message([{"type": "text", "text": "late"}])))
    with pytest.raises(ProviderUnavailable, match=str(status)):
        api.client().chat(system="S", messages=MESSAGES, tools=TOOLS)
    assert len(api.bodies) == 1  # max_retries=0: exactly one request, no retry loop


@pytest.mark.parametrize(
    "exc",
    [httpx2.ReadTimeout("timed out"), httpx2.ConnectError("refused")],
    ids=["timeout", "network"],
)
def test_timeout_and_network_errors_raise_provider_unavailable(exc):
    api = FakeAPI(exc, (200, message([{"type": "text", "text": "late"}])))
    with pytest.raises(ProviderUnavailable):
        api.client().chat(system="S", messages=MESSAGES, tools=TOOLS)
    assert len(api.bodies) == 1


@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_other_statuses_raise_provider_error(status):
    api = FakeAPI((status, error_body("invalid_request_error")))
    with pytest.raises(ProviderError) as info:
        api.client().chat(system="S", messages=MESSAGES, tools=TOOLS)
    assert not isinstance(info.value, ProviderUnavailable)
    assert DUMMY_KEY not in str(info.value)


# --- configuration -----------------------------------------------------------------


def test_api_key_comes_only_from_the_environment(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    with pytest.raises(ProviderError, match="ANTHROPIC_API_KEY is not set"):
        AnthropicClient()


@pytest.mark.parametrize(
    ("var", "attr"),
    [("NILEAIR_AGENT_MODEL", "agent_model"), ("NILEAIR_EXTRACTOR_MODEL", "extractor_model")],
)
def test_model_ids_come_only_from_the_environment(monkeypatch, var, attr):
    """A missing model name fails the call that needs it (RG-29: not the whole client)."""
    monkeypatch.delenv(var)
    client = AnthropicClient()
    with pytest.raises(ProviderError, match=var):
        getattr(client, attr)


def test_sdk_client_has_no_retries_and_a_fixed_timeout():
    client = AnthropicClient()
    assert client._sdk.max_retries == settings.MAX_RETRIES == 0
    assert client._sdk.timeout == settings.REQUEST_TIMEOUT_SECONDS


def test_conforms_to_the_interface():
    assert isinstance(AnthropicClient(), LLMClient)


# --- provider (M1, R7): who serves the Messages API ----------------------------------

ZAI = settings.PROVIDERS["zai"]
ANTHROPIC = settings.PROVIDERS["anthropic"]


def test_anthropic_is_the_provider_unless_another_is_named(monkeypatch):
    # The SDK follows ANTHROPIC_BASE_URL when the client leaves the URL to it. The client
    # doesn't: the URL comes from settings.PROVIDERS, so this value changes nothing.
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://stray-env-value.example")
    api = FakeAPI((200, message([{"type": "text", "text": "hi"}])))
    api.client().chat(system="SYS", messages=MESSAGES, tools=TOOLS)
    assert api.urls == [f"{ANTHROPIC.base_url}/v1/messages"]


def test_zai_provider_sends_to_zais_endpoint(monkeypatch):
    monkeypatch.setenv("NILEAIR_LLM_PROVIDER", "zai")
    api = FakeAPI((200, message([{"type": "text", "text": "hi"}])))
    api.client().chat(system="SYS", messages=MESSAGES, tools=TOOLS)
    assert api.urls == [f"{ZAI.base_url}/v1/messages"]


@pytest.mark.parametrize("value", ["openai", "Z AI", "bedrock", "z.ai"])
def test_a_provider_the_client_does_not_know_refuses_to_start(monkeypatch, value):
    monkeypatch.setenv("NILEAIR_LLM_PROVIDER", value)
    with pytest.raises(ProviderError, match="NILEAIR_LLM_PROVIDER must be one of"):
        AnthropicClient()


def test_provider_names_ignore_case_and_surrounding_space(monkeypatch):
    monkeypatch.setenv("NILEAIR_LLM_PROVIDER", "  ZAI ")
    assert AnthropicClient().provider == ZAI


def test_a_blank_provider_means_anthropic(monkeypatch):
    monkeypatch.setenv("NILEAIR_LLM_PROVIDER", "   ")
    assert AnthropicClient().provider == ANTHROPIC


# --- extractor on a provider that does not enforce the schema (C-4) -------------------

THINKING = {"type": "thinking", "thinking": "Reading the receipt.", "signature": "sig-abc"}
DATA = {"expense_type": "meal", "total_cents": 1250}


def test_extract_json_on_zai_puts_the_schema_in_the_prompt(monkeypatch):
    monkeypatch.setenv("NILEAIR_LLM_PROVIDER", "zai")
    api = FakeAPI((200, message([THINKING, {"type": "text", "text": json.dumps(DATA)}])))
    reply = api.client().extract_json(system="SYS", messages=MESSAGES, schema=RECEIPT_SCHEMA)
    body = api.bodies[0]
    assert body["output_config"] == {"effort": "low"}  # `format` would be accepted, not applied
    assert body["system"].startswith("SYS\n\n" + settings.JSON_INSTRUCTION)
    assert body["system"].endswith(json.dumps(RECEIPT_SCHEMA, separators=(",", ":")))
    assert "tools" not in body and "tool_choice" not in body
    assert reply.data == DATA  # the thinking block is left out; only the text is parsed


@pytest.mark.parametrize(
    "fence", ["```json\n{}\n```", "```\n{}\n```", "```JSON\r\n{}\r\n```", "  {}\n"]
)
def test_extract_json_on_zai_accepts_the_object_even_inside_a_code_fence(monkeypatch, fence):
    monkeypatch.setenv("NILEAIR_LLM_PROVIDER", "zai")
    api = FakeAPI((200, message([{"type": "text", "text": fence.format(json.dumps(DATA))}])))
    reply = api.client().extract_json(system="S", messages=MESSAGES, schema=RECEIPT_SCHEMA)
    assert reply.data == DATA


@pytest.mark.parametrize(
    ("text", "stop_reason"),
    [
        (f"Sure, here it is:\n```json\n{json.dumps(DATA)}\n```", "end_turn"),  # prose first
        (f"```json\n{json.dumps(DATA)}\n```\nHope that helps.", "end_turn"),  # prose after
        ("```json\n[1, 2]\n```", "end_turn"),  # not an object
        ('```json\n{"a": 1', "max_tokens"),  # cut off
        ("", "refusal"),
    ],
)
def test_extract_json_on_zai_rejects_anything_but_one_object(monkeypatch, text, stop_reason):
    monkeypatch.setenv("NILEAIR_LLM_PROVIDER", "zai")
    api = FakeAPI((200, message([{"type": "text", "text": text}], stop_reason=stop_reason)))
    with pytest.raises(ProviderError):
        api.client().extract_json(system="S", messages=MESSAGES, schema=RECEIPT_SCHEMA)


def test_extract_json_on_anthropic_keeps_the_forced_schema_and_bare_json_only():
    # Nothing changes for Anthropic: the schema is enforced by the API and the reply is
    # held to bare JSON, so a code fence is still an error.
    fenced = f"```json\n{json.dumps(DATA)}\n```"
    api = FakeAPI((200, message([{"type": "text", "text": fenced}])))
    with pytest.raises(ProviderError, match="not valid JSON"):
        api.client().extract_json(system="SYS", messages=MESSAGES, schema=RECEIPT_SCHEMA)
    assert api.bodies[0]["system"] == "SYS"  # no instruction added
    assert api.bodies[0]["output_config"]["format"]["schema"] == RECEIPT_SCHEMA


def test_the_extractor_side_starts_with_only_its_own_model_name(monkeypatch):
    """RG-29: svc-intake gets NILEAIR_EXTRACTOR_MODEL only; building the client must not
    demand the agent's model too. A call that needs a missing name still fails clearly."""
    from llm_client.anthropic_client import AnthropicClient
    from llm_client.interface import ProviderError

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.delenv("NILEAIR_AGENT_MODEL", raising=False)
    monkeypatch.setenv("NILEAIR_EXTRACTOR_MODEL", "claude-haiku-5-5")
    client = AnthropicClient()
    assert client.extractor_model == "claude-haiku-5-5"
    with pytest.raises(ProviderError, match="NILEAIR_AGENT_MODEL"):
        client.chat(system="s", messages=[{"role": "user", "content": "hi"}], tools=[])


@pytest.mark.parametrize("value", ["zai", "anthropic", " ZAI ", ""])
def test_the_factory_builds_the_messages_api_client_for_every_listed_provider(monkeypatch, value):
    from llm_client import factory

    monkeypatch.setenv("NILEAIR_LLM_PROVIDER", value)
    client = factory.from_env()
    assert isinstance(client, AnthropicClient)
    assert client.provider == settings.provider()
