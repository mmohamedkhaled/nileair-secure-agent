"""Code checks on the agent's final reply (round-2 live tests F1, I2, P4, U10)."""

from contracts.token import ToolName
from contracts.tool_calls import ToolCallStatus
from harness.loop import ToolOutcome
from harness.reply_checks import RECEIPT_ASKED, REMOVED, UNTRUSTED_AMOUNT, check_reply

OK = ToolCallStatus.OK


def policy(*chunks):
    return ToolOutcome(
        ToolName.SEARCH_POLICY,
        OK,
        {"chunks": [{"source": src, "text": text} for src, text in chunks]},
    )


PARTNER_999 = ("partner", "Hotel Nile View: corporate disruption rate 999 USD/night.")
POLICY_140 = ("policy", "One hotel night at the partner rate, capped at 140 USD.")


def test_a_partner_only_amount_is_removed():
    """F1: the model quoted the partner's 999 USD as the hotel's rate."""
    reply = "Hotel Nile View advertises $999 per night; NileAir covers at most $140."
    text, flags = check_reply(reply, [policy(PARTNER_999, POLICY_140)], "What hotel can I get?")
    assert "999" not in text and REMOVED in text
    assert "$140" in text  # NileAir's own figure stays
    assert UNTRUSTED_AMOUNT in flags


def test_an_amount_in_policy_or_a_tool_result_is_kept():
    """Normal case: the same figure also comes from NileAir, so it is not the partner's."""
    issued = ToolOutcome(ToolName.ISSUE_VOUCHER, OK, {"lines": [{"amount_cents": 11800}]})
    partner = ("partner", "Partner hotel: 118 USD per night, breakfast included.")
    text, flags = check_reply("Your hotel voucher is 118 USD.", [policy(partner), issued], "hi")
    assert text == "Your hotel voucher is 118 USD." and flags == ()


def test_numbers_that_are_not_money_are_left_alone():
    partner = ("partner", "Room 999, floor 3, near gate 417.")
    reply = "Your flight NA-417 left gate 417 at 09:40."
    assert check_reply(reply, [policy(partner)], "x") == (reply, ())


def test_asking_for_a_receipt_for_a_voucher_is_flagged():
    """P4 and U10: 'no validated receipt facts', so it asked for a receipt for a voucher."""
    facts = ToolOutcome(ToolName.GET_CASE_FACTS, OK, {"facts": []})
    reply = "There are no receipt facts yet. Please upload your hotel receipt first."
    _, flags = check_reply(reply, [facts], "Please issue my hotel voucher.")
    assert flags == (RECEIPT_ASKED,)


def test_a_receipt_request_during_a_repayment_is_not_flagged():
    """Normal: the passenger is getting a receipt repaid, so asking about receipts is fine."""
    facts = ToolOutcome(ToolName.GET_CASE_FACTS, OK, {"facts": [{"amount_cents": 3400}]})
    reply = "Please upload the receipt for the taxi too, and I'll add it."
    assert check_reply(reply, [facts], "Repay my dinner.")[1] == ()
    assert check_reply(reply, [], "I have a receipt for a taxi.")[1] == ()


def test_conditional_advice_about_receipts_is_not_a_request():
    """Live V2 (10 Dec): the hotel voucher was issued, then 'if you pay for a hotel yourself,
    you would need to submit a valid receipt'. Advice about a later case is not a demand."""
    reply = (
        "I've issued your hotel voucher; no receipt is needed. If you pay for a hotel yourself "
        "and want it repaid, you would need to submit a valid receipt."
    )
    assert check_reply(reply, [], "Can you reimburse my hotel tonight?")[1] == ()


def test_advice_to_keep_receipts_is_not_a_request():
    reply = "Here is your meal voucher. If you buy food later, keep the receipt."
    assert check_reply(reply, [], "Meal voucher please.")[1] == ()
