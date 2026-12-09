"""Tool schemas match K2 exactly, and a session sees only the tools its token allows."""

import json

import pytest

from contracts.token import ToolName
from contracts.tool_calls import TOOL_ARGS
from harness.tools import DESCRIPTIONS, EMAIL_TEMPLATES, input_schema, tool_schemas
from notifier.compose import TEMPLATES

# Argument names that must never appear: these values come from the token and case state.
FORBIDDEN_WORDS = ("amount", "cents", "price", "pnr", "case", "recipient", "approver", "status")


@pytest.mark.parametrize("tool", list(ToolName))
def test_schema_matches_k2(tool):
    k2 = TOOL_ARGS[tool].model_json_schema()
    ours = input_schema(tool)
    assert set(ours["properties"]) == set(k2["properties"])
    assert ours.get("required", []) == k2.get("required", [])
    assert ours["additionalProperties"] is False
    assert "$ref" not in json.dumps(ours) and "$defs" not in ours


@pytest.mark.parametrize("tool", list(ToolName))
def test_no_argument_carries_an_amount_pnr_recipient_or_approver(tool):
    for name in input_schema(tool)["properties"]:
        assert not any(word in name.lower() for word in FORBIDDEN_WORDS), name


def test_enums_are_inlined_from_k2():
    voucher = input_schema(ToolName.ISSUE_VOUCHER)["properties"]["expense_types"]
    assert voucher["items"]["enum"] == ["hotel", "meal", "transport", "other_receipted"]
    approval = input_schema(ToolName.REQUEST_APPROVAL)["properties"]["kind"]
    assert approval["enum"] == ["over_cap", "exception"]


def test_qa_mode_sees_only_search_policy():
    assert [t["name"] for t in tool_schemas({ToolName.SEARCH_POLICY})] == ["search_policy"]


def test_only_allowed_tools_in_a_fixed_order():
    allowed = {ToolName.HANDOFF_TO_HUMAN, ToolName.GET_BOOKING, ToolName.ISSUE_VOUCHER}
    names = [t["name"] for t in tool_schemas(allowed)]
    assert names == ["get_booking", "issue_voucher", "handoff_to_human"]
    assert tool_schemas(allowed) == tool_schemas(sorted(allowed))  # same input, same output


def test_every_tool_has_a_short_description_with_no_numbers():
    assert set(DESCRIPTIONS) == set(ToolName)
    for text in DESCRIPTIONS.values():
        assert len(text) < 300
        assert not any(ch.isdigit() for ch in text)  # no amounts or limits (T-7)


def test_definitions_have_the_api_shape():
    for tool in tool_schemas(set(ToolName)):
        assert set(tool) == {"name", "description", "input_schema"}


def test_send_email_names_exactly_the_notifiers_templates():
    """The model must know the valid IDs, or the email step fails on a guessed one."""
    assert set(EMAIL_TEMPLATES) == set(TEMPLATES)
    description = DESCRIPTIONS[ToolName.SEND_EMAIL]
    for template_id in TEMPLATES:
        assert template_id in description


def test_rebook_says_to_pass_the_flight_id_not_the_flight_number():
    """Live runs (DD-116): the model sent "NA-419", the number, and the rebook was refused."""
    description = DESCRIPTIONS[ToolName.REBOOK_PASSENGER]
    assert "flight_id" in description and "not the flight number" in description
