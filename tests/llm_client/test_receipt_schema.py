"""The DRAFT receipt schema keeps C-28: no free-text field can carry text into a case fact."""

from llm_client.receipt_schema import RECEIPT_SCHEMA

from contracts.case_facts import CaseFact
from contracts.fakes.llm import FakeLLM, FakeReply
from contracts.tool_calls import ExpenseType

# Constraints structured outputs rejects or strips; "pattern" isn't on its supported list
# either (see docs/milestone-2/model-settings.md). Bounds belong in the validator (C-5).
UNSUPPORTED = {"minimum", "maximum", "multipleOf", "minLength", "maxLength", "pattern"}


def walk(schema):
    """Yield the schema and every sub-schema in it."""
    yield schema
    for sub in schema.get("properties", {}).values():
        yield from walk(sub)
    if "items" in schema:
        yield from walk(schema["items"])


def test_no_free_text_strings():
    for node in walk(RECEIPT_SCHEMA):
        if node.get("type") == "string":
            assert "enum" in node or node.get("format") == "date", node


def test_objects_are_closed_and_fully_required():
    for node in walk(RECEIPT_SCHEMA):
        if node.get("type") == "object":
            assert node["additionalProperties"] is False
            assert set(node["required"]) == set(node["properties"])


def test_uses_only_constraints_structured_outputs_supports():
    for node in walk(RECEIPT_SCHEMA):
        assert not UNSUPPORTED & set(node), node


def test_matches_the_k2_and_k5_contracts():
    props = RECEIPT_SCHEMA["properties"]
    assert props["expense_type"]["enum"] == [t.value for t in ExpenseType]
    for name in ("expense_type", "currency", "expense_date"):
        assert name in CaseFact.model_fields
    assert "amount_cents" in CaseFact.model_fields  # filled from total_cents


def test_works_with_extract_json():
    sample = (
        '{"expense_type": "transport", "currency": "EGP", "expense_date": "2026-11-28",'
        ' "total_cents": 45000, "line_item_cents": [45000], "confidence": "high"}'
    )
    llm = FakeLLM(script=[FakeReply(text=sample)])
    reply = llm.extract_json(system="S", messages=[], schema=RECEIPT_SCHEMA)
    assert set(reply.data) == set(RECEIPT_SCHEMA["properties"])
