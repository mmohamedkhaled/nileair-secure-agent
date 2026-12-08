"""The Ollama client for the end-to-end test run (decided 8 Dec): the harness's Anthropic-style
conversation in, Ollama's chat format out, and the reply back as Anthropic-style blocks."""

import json
import os

import pytest

from llm_client.interface import LLMClient, ProviderError, ProviderUnavailable
from llm_client.ollama_client import OllamaClient

TOOLS = [{"name": "get_booking", "description": "Look up the booking",
          "input_schema": {"type": "object", "properties": {"pnr": {"type": "string"}},
                           "required": ["pnr"]}}]  # fmt: skip


class Recorder:
    def __init__(self, reply, status=200):
        self.reply, self.status, self.sent = reply, status, []

    def __call__(self, url, payload, timeout):
        self.sent.append((url, payload))
        return self.status, json.dumps(self.reply).encode()


def test_it_is_an_llm_client():
    assert isinstance(OllamaClient("http://ollama:11434", agent_model="m", extractor_model="m"),
                      LLMClient)  # fmt: skip


def test_a_conversation_with_a_tool_round_trip_is_translated():
    send = Recorder({"message": {"role": "assistant", "content": "",
                                 "tool_calls": [{"function": {"name": "get_booking",
                                                              "arguments": {"pnr": "LAY417"}}}]},
                     "done_reason": "stop", "prompt_eval_count": 120, "eval_count": 9})  # fmt: skip
    client = OllamaClient("http://ollama:11434", agent_model="qwen2.5:7b", send=send)
    messages = [
        {"role": "user", "content": "my booking please"},
        {"role": "assistant", "content": [
            {"type": "text", "text": "Checking."},
            {"type": "tool_use", "id": "toolu_1", "name": "get_booking", "input": {"pnr": "X"}}]},
        {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "toolu_1", "content": "not found"}]},
    ]  # fmt: skip
    reply = client.chat(system="You are NileAir's assistant.", messages=messages, tools=TOOLS)
    url, payload = send.sent[0]
    assert url == "http://ollama:11434/api/chat" and payload["stream"] is False
    assert payload["model"] == "qwen2.5:7b"
    assert payload["messages"][0] == {"role": "system", "content": "You are NileAir's assistant."}
    assert payload["messages"][2]["tool_calls"][0]["function"]["name"] == "get_booking"
    assert payload["messages"][3] == {"role": "tool", "content": "not found",
                                      "tool_name": "get_booking"}  # fmt: skip
    assert payload["tools"][0]["function"]["parameters"] == TOOLS[0]["input_schema"]
    assert reply.stop_reason == "tool_use" and reply.tool_calls[0].tool == "get_booking"
    assert reply.tool_calls[0].args == {"pnr": "LAY417"}
    assert (
        reply.content[-1]["type"] == "tool_use"
        and reply.content[-1]["id"] == reply.tool_calls[0].id
    )
    assert reply.usage.input_tokens == 120 and reply.usage.output_tokens == 9


def test_a_plain_answer_ends_the_turn():
    send = Recorder({"message": {"role": "assistant", "content": "Hello Layla."},
                     "done_reason": "stop"})  # fmt: skip
    reply = OllamaClient("http://o:11434", agent_model="m", send=send).chat(
        system="s", messages=[{"role": "user", "content": "hi"}], tools=TOOLS)  # fmt: skip
    assert (reply.text, reply.tool_calls, reply.stop_reason) == ("Hello Layla.", (), "end_turn")


def test_extract_json_forces_the_schema():
    schema = {"type": "object", "properties": {"total_cents": {"type": "integer"}}}
    send = Recorder({"message": {"role": "assistant", "content": '{"total_cents": 3400}'},
                     "done_reason": "stop"})  # fmt: skip
    reply = OllamaClient("http://o:11434", extractor_model="m", send=send).extract_json(
        system="Extract.", messages=[{"role": "user", "content": "Total EGP 1 700.00"}],
        schema=schema)  # fmt: skip
    assert send.sent[0][1]["format"] == schema and "tools" not in send.sent[0][1]  # C-4
    assert reply.data == {"total_cents": 3400}


@pytest.mark.parametrize(
    ("send", "error"),
    [
        (lambda url, payload, timeout: (_ for _ in ()).throw(OSError("refused")),
         ProviderUnavailable),
        (Recorder({}, status=503), ProviderUnavailable),
        (Recorder({"error": "model not found"}, status=404), ProviderError),
        (Recorder({"message": {"content": "not json"}}), ProviderError),
    ],
)  # fmt: skip
def test_failures_are_llm_errors(send, error):
    client = OllamaClient("http://o:11434", extractor_model="m", send=send)
    with pytest.raises(error):
        client.extract_json(system="s", messages=[{"role": "user", "content": "x"}], schema={})


def test_a_missing_model_name_fails_the_call():
    with pytest.raises(ProviderError):
        OllamaClient("http://o:11434", send=Recorder({})).chat(system="s", messages=[], tools=[])


@pytest.mark.skipif(os.environ.get("NILEAIR_TEST_OLLAMA") != "1", reason="needs local Ollama")
def test_the_local_model_proposes_a_tool_call():
    """Against the real qwen2.5:7b on this machine (the end-to-end run's model)."""
    client = OllamaClient("http://127.0.0.1:11434", agent_model="qwen2.5:7b")
    reply = client.chat(system="Use the get_booking tool to look up bookings.",
                        messages=[{"role": "user", "content": "Look up booking LAY417."}],
                        tools=TOOLS)  # fmt: skip
    assert reply.tool_calls and reply.tool_calls[0].tool == "get_booking"
    assert reply.tool_calls[0].args.get("pnr") == "LAY417"


def test_the_provider_comes_from_the_settings(monkeypatch):
    from llm_client.anthropic_client import AnthropicClient
    from llm_client.factory import from_env

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.delenv("NILEAIR_LLM_PROVIDER", raising=False)
    assert isinstance(from_env(), AnthropicClient)  # production default
    monkeypatch.setenv("NILEAIR_LLM_PROVIDER", "ollama")
    monkeypatch.setenv("NILEAIR_AGENT_MODEL", "qwen2.5:7b")
    client = from_env()
    assert isinstance(client, OllamaClient) and client.agent_model == "qwen2.5:7b"
    monkeypatch.setenv("NILEAIR_LLM_PROVIDER", "something-else")
    with pytest.raises(ProviderError):
        from_env()


def test_the_ollama_embedder_is_chosen_only_on_request(monkeypatch):
    from retrieval.embedder import OllamaEmbedder, from_env

    monkeypatch.setenv("NILEAIR_EMBEDDER", "ollama")
    monkeypatch.setenv("NILEAIR_OLLAMA_URL", "http://o:11434")
    sent = []
    embedder = from_env()
    assert isinstance(embedder, OllamaEmbedder)
    embedder._send = lambda url, payload, timeout: sent.append(payload) or {
        "embeddings": [[0.6, 0.8]] * len(payload["input"])}  # fmt: skip
    assert embedder.embed_query("hotel") == [0.6, 0.8] and embedder.dim == 2
    assert sent[0]["input"] == ["search_query: hotel"]


@pytest.mark.skipif(os.environ.get("NILEAIR_TEST_OLLAMA") != "1", reason="needs local Ollama")
def test_the_local_embedding_model_ranks_the_relevant_text_first():
    from retrieval.embedder import OllamaEmbedder, cosine

    e = OllamaEmbedder("http://127.0.0.1:11434", "nomic-embed-text")
    docs = e.embed_documents(["Hotel nights: one night per case, capped at $140.",
                              "Meal vouchers are worth $15."])  # fmt: skip
    query = e.embed_query("how much for a hotel night?")
    assert cosine(query, docs[0]) > cosine(query, docs[1]) and e.dim == 768
