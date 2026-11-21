"""FakeLLM: the new interface methods work, and existing behaviour is unchanged."""

import pytest
from llm_client.interface import LLMClient, ProviderError, ProviderUnavailable

from contracts.fakes.llm import FakeLLM, FakeReply, FakeToolCall


def test_complete_is_backwards_compatible():
    msgs = [{"role": "user", "content": "x"}]
    llm = FakeLLM(script=[FakeReply(text="hi", tool_calls=(FakeToolCall("get_booking", {}),))])
    reply = llm.complete(msgs, temperature=0)
    assert reply.text == "hi"
    assert reply.tool_calls[0] == FakeToolCall("get_booking", {})
    assert llm.calls == [msgs]
    with pytest.raises(AssertionError, match="exhausted"):
        llm.complete([])


def test_chat_returns_scripted_tool_calls_with_ids_and_usage():
    llm = FakeLLM(
        script=[
            FakeReply(
                tool_calls=(FakeToolCall("search_policy", {"query": "meals"}),),
                input_tokens=500,
                output_tokens=40,
            ),
            FakeReply(text="Done.", input_tokens=700, output_tokens=60),
        ]
    )
    first = llm.chat(system="S", messages=[], tools=[])
    assert first.stop_reason == "tool_use"
    assert first.tool_calls[0].tool == "search_policy"
    assert first.tool_calls[0].id.startswith("toolu_fake_")
    assert first.content[0]["type"] == "tool_use"
    assert first.content[0]["id"] == first.tool_calls[0].id
    assert (first.usage.input_tokens, first.usage.output_tokens) == (500, 40)

    second = llm.chat(system="S", messages=[], tools=[])
    assert (second.text, second.stop_reason, second.tool_calls) == ("Done.", "end_turn", ())
    assert (llm.input_tokens, llm.output_tokens, llm.total_tokens) == (1200, 100, 1300)


def test_chat_keeps_a_scripted_tool_call_id_and_stop_reason():
    llm = FakeLLM(
        script=[
            FakeReply(
                tool_calls=(FakeToolCall("get_booking", {}, id="toolu_x"),),
                stop_reason="max_tokens",
            )
        ]
    )
    reply = llm.chat(system="S", messages=[], tools=[])
    assert reply.tool_calls[0].id == "toolu_x"
    assert reply.stop_reason == "max_tokens"


def test_requests_record_everything_sent_as_it_was_at_call_time():
    messages = [{"role": "user", "content": "first"}]
    tools = [{"name": "search_policy"}]
    llm = FakeLLM(script=[FakeReply(text="ok")])
    llm.chat(system="SYSTEM PROMPT", messages=messages, tools=tools)
    messages.append({"role": "user", "content": "added later"})  # the caller mutates its list
    assert llm.requests == [
        {
            "method": "chat",
            "system": "SYSTEM PROMPT",
            "messages": [{"role": "user", "content": "first"}],
            "tools": tools,
        }
    ]
    assert llm.calls == [[{"role": "user", "content": "first"}]]


def test_a_scripted_exception_is_raised_to_simulate_an_outage():
    llm = FakeLLM(script=[ProviderUnavailable("HTTP 529")])
    with pytest.raises(ProviderUnavailable):
        llm.chat(system="S", messages=[], tools=[])
    assert len(llm.requests) == 1  # the attempt is still recorded


def test_extract_json_parses_the_scripted_text():
    llm = FakeLLM(script=[FakeReply(text='{"total_cents": 900}', input_tokens=50)])
    reply = llm.extract_json(system="S", messages=[], schema={"type": "object"})
    assert reply.data == {"total_cents": 900}
    assert reply.usage.input_tokens == 50
    assert llm.requests[0]["method"] == "extract_json"
    assert llm.requests[0]["schema"] == {"type": "object"}


@pytest.mark.parametrize(
    "reply",
    [FakeReply(text="not json"), FakeReply(text='{"a": 1}', stop_reason="max_tokens")],
)
def test_extract_json_fails_like_the_real_client(reply):
    with pytest.raises(ProviderError):
        FakeLLM(script=[reply]).extract_json(system="S", messages=[], schema={})


def test_conforms_to_the_interface():
    assert isinstance(FakeLLM(script=[]), LLMClient)
