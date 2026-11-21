"""D3 memory: last 20 messages per case (10 passenger, 10 replies); both versions stored."""

from harness.memory import MAX_TURNS, ConversationMemory
from llm_client.redaction import Redacted


def test_keeps_the_last_ten_exchanges():
    memory = ConversationMemory()
    for i in range(MAX_TURNS + 5):
        memory.add("C-1", f"passenger message {i}", f"reply {i}")
    history = memory.history("C-1")
    assert MAX_TURNS == 10
    assert len(history) == 10  # 10 passenger messages + 10 replies = 20 messages
    assert history[0].passenger_text == "passenger message 5"  # the oldest five dropped out
    assert history[-1].agent_text == "reply 14"


def test_stores_the_original_and_a_redacted_copy():
    turn = ConversationMemory().add(
        "C-1", "LAY417, card 4111 1111 1111 1111", "ok", known={"LAY417": Redacted.PNR}
    )
    assert turn.passenger_text == "LAY417, card 4111 1111 1111 1111"
    assert turn.passenger_redacted == f"{Redacted.PNR}, card {Redacted.CARD}"


def test_cases_never_share_history():
    memory = ConversationMemory()
    memory.add("C-1", "about case one", "reply one")
    assert memory.history("C-2") == []
    memory.add("C-2", "about case two", "reply two")
    assert [t.passenger_text for t in memory.history("C-1")] == ["about case one"]


def test_history_is_a_copy():
    memory = ConversationMemory()
    memory.add("C-1", "hello", "hi")
    memory.history("C-1").clear()
    assert len(memory.history("C-1")) == 1
