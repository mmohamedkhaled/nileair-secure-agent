"""D3 conversation memory for the in-memory store and the Postgres one, and R-02: in
Postgres the harness's role sees only the case it is working on, whatever the query."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pgtest import migrated, needs_pg, wipe  # noqa: E402

from harness.memory import MAX_TURNS, ConversationMemory  # noqa: E402
from llm_client.redaction import Redacted  # noqa: E402


def _postgres(service=None):
    import dbkit
    from contracts.runtime import Service
    from harness.memory_pg import PostgresConversationMemory

    migrated()
    wipe("d3_memory.turns")
    return PostgresConversationMemory(lambda: dbkit.connect(service or Service.HARNESS))


@pytest.fixture(params=["memory", pytest.param("postgres", marks=needs_pg)])
def memory(request):
    return ConversationMemory() if request.param == "memory" else _postgres()


def test_turns_are_kept_per_case_oldest_first_and_redacted(memory):
    known = {"layla.haddad@example.invalid": Redacted.EMAIL}
    memory.add("CASE-1", "my email is layla.haddad@example.invalid", "noted", known)
    memory.add("CASE-2", "other case", "reply")
    memory.add("CASE-1", "second", "reply 2")
    turns = memory.history("CASE-1")
    assert [t.agent_text for t in turns] == ["noted", "reply 2"]
    assert "example.invalid" in turns[0].passenger_text  # the original, for staff
    assert "example.invalid" not in turns[0].passenger_redacted  # what the model sees
    assert memory.history("CASE-3") == []


def test_only_the_last_turns_are_kept(memory):
    for i in range(MAX_TURNS + 3):
        memory.add("CASE-1", f"q{i}", f"a{i}")
    turns = memory.history("CASE-1")
    assert len(turns) == MAX_TURNS and turns[0].agent_text == "a3" and turns[-1].agent_text == "a12"


def test_forget_drops_one_conversation(memory):
    memory.add("qa:S1", "guest question", "answer")
    memory.add("CASE-1", "q", "a")
    memory.forget("qa:S1")
    assert memory.history("qa:S1") == [] and len(memory.history("CASE-1")) == 1


@needs_pg
def test_the_harness_role_sees_only_the_case_it_declares():
    """R-02 / M1 Table 13: even a query with no filter returns only this case's rows."""
    import psycopg

    import dbkit
    from contracts.runtime import Service

    memory = _postgres()
    memory.add("CASE-1", "mine", "a")
    memory.add("CASE-2", "someone else's", "b")
    with dbkit.connect(Service.HARNESS) as conn:
        assert conn.execute("SELECT count(*) FROM d3_memory.turns").fetchone()[0] == 0
        conn.execute("SELECT set_config('nileair.case_id', 'CASE-1', true)")
        rows = conn.execute("SELECT passenger_text FROM d3_memory.turns").fetchall()
        assert rows == [("mine",)]
    with (
        dbkit.connect(Service.HARNESS) as conn,
        pytest.raises(psycopg.errors.InsufficientPrivilege),
    ):
        conn.execute("SELECT set_config('nileair.case_id', 'CASE-1', true)")
        conn.execute(  # a row for another case than the one declared
            "INSERT INTO d3_memory.turns (key, passenger_text, passenger_redacted, agent_text) "
            "VALUES ('CASE-2', 'x', 'x', 'x')"
        )


@needs_pg
def test_staff_read_every_transcript():
    """Process 5 reads D3; which cases a staff member may open is the dashboard's rule (C-36)."""
    import dbkit
    from contracts.runtime import Service
    from harness.memory_pg import PostgresConversationMemory

    _postgres().add("CASE-1", "q", "a")
    reader = PostgresConversationMemory(lambda: dbkit.connect(Service.STAFF))
    assert [t.agent_text for t in reader.history("CASE-1")] == ["a"]


def test_each_turn_keeps_its_action_record(memory):  # DD-117
    memory.add("CASE-1", "issue my help", "done", None, '{"tool":"send_email","status":"ok"}')
    memory.add("CASE-1", "thanks", "you're welcome")
    first, second = memory.history("CASE-1")
    assert first.actions == '{"tool":"send_email","status":"ok"}'
    assert second.actions == ""
