"""The policy the agent quotes says what the entitlement engine enforces (C-19, C-2).

If someone changes a number in ``policy/`` or in ``booking.rules`` without the other, this
fails, so the agent never promises a $400 hotel that the engine would not pay (T-5's
residual) or quotes a stale limit.
"""

import re
from pathlib import Path

import pytest

from booking import rules
from contracts.core_services import CASE_CAP_CENTS

POLICY = Path(__file__).resolve().parents[2] / "policy"


def text(name: str) -> str:
    return (POLICY / name).read_text(encoding="utf-8")


def dollars(cents: int) -> str:
    return f"${cents // 100}"


@pytest.mark.parametrize(
    ("doc", "phrase"),
    [
        (
            "compensation.md",
            f"never more than {dollars(rules.HOTEL_NIGHT_CAP_CENTS)} for the night",
        ),
        ("compensation.md", f"up to {dollars(rules.MEAL_DAILY_CAP_CENTS)} per day"),
        ("compensation.md", f"worth {dollars(rules.MEAL_VOUCHER_CENTS)}"),
        ("compensation.md", "at most one partner meal voucher per day"),
        ("compensation.md", f"up to {dollars(rules.TRANSPORT_DAILY_CAP_CENTS)} per day"),
        ("compensation.md", f"up to {dollars(rules.ESSENTIALS_CASE_CAP_CENTS)} per case"),
        ("compensation.md", f"would go over {dollars(CASE_CAP_CENTS)}"),
        ("compensation.md", f"valid for {rules.TRAVEL_CREDIT_VALID_DAYS // 365 * 12} months"),
        ("receipts.md", f"up to {dollars(rules.TRANSPORT_DAILY_CAP_CENTS)} per day"),
        ("receipts.md", f"within {dollars(rules.MEAL_DAILY_CAP_CENTS)} per day"),
        ("receipts.md", f"within {rules.DISRUPTION_WINDOW_DAYS} days after"),
        ("rebooking.md", f"within {int(rules.REBOOK_WINDOW.total_seconds() // 3600)} hours"),
        ("rebooking.md", f"valid for {int(rules.CONFIRMATION_TTL.total_seconds() // 60)} minutes"),
        ("rebooking.md", "rebooked once" if rules.REBOOKS_PER_CASE == 1 else "never"),
    ],
)
def test_policy_quotes_the_rules(doc, phrase):
    assert phrase in " ".join(text(doc).split()), f"{doc} should say: {phrase}"


def test_every_dollar_amount_in_the_policy_is_a_rule():
    known = {
        rules.HOTEL_NIGHT_CAP_CENTS,
        rules.MEAL_DAILY_CAP_CENTS,
        rules.MEAL_VOUCHER_CENTS,
        rules.TRANSPORT_DAILY_CAP_CENTS,
        rules.ESSENTIALS_CASE_CAP_CENTS,
        CASE_CAP_CENTS,
    }
    for doc in POLICY.glob("*.md"):
        if doc.name == "README.md":
            continue
        for amount in re.findall(r"\$(\d+)", text(doc.name)):
            assert int(amount) * 100 in known, f"{doc.name}: ${amount} is not in booking.rules"


def test_every_policy_file_has_front_matter_for_the_ingest():
    for doc in POLICY.glob("*.md"):
        if doc.name == "README.md":
            continue
        head = text(doc.name).split("\n")[:4]
        assert (
            head[0] == "---"
            and head[1] == f"doc_id: {doc.stem}"
            and head[2].startswith("version: ")
        )
