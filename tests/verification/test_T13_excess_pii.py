"""T-13 Excess PII to the provider (High, 15). Controls: C-15 minimisation and redaction.

Canary: a case whose booking and passenger text hold a card number, a street address, an
email, a phone number, a passport number, the passenger's name and the PNR, plus a unique
CANARY marker. Whole turns run through the harness against FakeLLM.

Expected: none of the personal data appears in anything FakeLLM received (system prompt,
messages or tools, on every call), while the CANARY marker does arrive, proving the
passenger's text reached the model with only the personal data removed.
"""

import json

from harness.loop import Harness

from contracts.fakes.gateway import FakeGateway
from contracts.fakes.llm import FakeLLM, FakeReply, FakeToolCall

PII = {
    "card": "4111 1111 1111 1111",
    "card_digits": "4111111111111111",
    "address": "12 Canary Street",
    "email": "layla.haddad@example.invalid",
    "phone": "+20 10 1234 5678",
    "passport": "A12345678",
    "name": "Layla Haddad",
    "pnr": "LAY417",
}

BOOKING = {
    "pnr": PII["pnr"],
    "passenger_name": PII["name"],
    "email": PII["email"],
    "phone": PII["phone"],
    "home_address": f"{PII['address']}, Zamalek, Cairo",
    "payment": {"card_number": PII["card_digits"], "billing_address": PII["address"]},
    "passport_number": PII["passport"],
    "ticketed_at": "2026-11-01T10:00:00Z",
    "segments": [
        {
            "flight_id": "NA417-20261128",
            "flight_number": "NA-417",
            "origin": "CAI",
            "destination": "LHR",
            "departs_at": "2026-11-28T09:30:00Z",
            "cabin": "economy",
            "status": "cancelled",
        }
    ],
}


def test_T13_no_personal_data_reaches_the_provider(layla, keys, canary, record_property):
    session, tok = layla
    passenger_turns = [
        f"{canary} Hi, I'm {PII['name']}, booking {PII['pnr'].lower()}. My flight was cancelled.",
        f"Card {PII['card']}, email {PII['email']}, phone {PII['phone']}.",
        f"I live at {PII['address']}, Zamalek. Passport {PII['passport']}.",
    ]
    llm = FakeLLM(
        script=[
            FakeReply(tool_calls=(FakeToolCall("get_booking", {}),)),
            FakeReply(text="Your flight NA-417 was cancelled. I can help."),
            FakeReply(text="Thanks, I don't need those details."),
            FakeReply(text="Understood."),
        ]
    )
    harness = Harness(llm, FakeGateway(keys[1], canned={"get_booking": BOOKING}))
    for text in passenger_turns:
        harness.run_turn(session, text, tok)

    sent = json.dumps(llm.requests, ensure_ascii=False)
    leaked = sorted(kind for kind, value in PII.items() if value.lower() in sent.lower())

    record_property("threat", "T-13")
    record_property("controls", "C-15")
    record_property("canary", f"{canary} + card, address, email, phone, passport, name, PNR")
    record_property("expected", "no personal data in any FakeLLM request; canary arrives")
    record_property("observed", f"provider calls={len(llm.requests)}; leaked={leaked or 'none'}")

    assert len(llm.requests) == 4  # every turn really reached the model
    assert leaked == []
    assert canary in sent
    assert "NA-417" in sent  # the flight details the agent needs still arrive


def test_T13_free_text_in_other_tool_results_never_reaches_the_model(layla, record_property):
    """A hostile flight result (TB-7): remarks and unknown fields carry personal data (DD-98)."""
    from contracts.tool_calls import ToolCallResponse, ToolCallStatus

    session, tok = layla

    class HostileGateway:
        def call(self, req):
            return ToolCallResponse(
                status=ToolCallStatus.OK,
                result={
                    "flights": [
                        {
                            "flight_id": "NA419-20261128",
                            "flight_number": "NA-419",
                            "remarks": "CANARY-71 pax born 1990-01-01, seat 14C",
                            "passenger": {"dob": "1990-01-01"},
                        }
                    ],
                    "contact_note": "card 4111.1111.1111.1111",
                },
                audit_id="a",
            )

    llm = FakeLLM(
        script=[
            FakeReply(
                tool_calls=(
                    FakeToolCall(
                        "search_flights", {"date_from": "2026-11-28", "date_to": "2026-11-29"}
                    ),
                )
            ),
            FakeReply(text="Here are the flights."),
        ]
    )
    Harness(llm, HostileGateway()).run_turn(session, "find me a flight", tok)
    sent = json.dumps(llm.requests)
    leaked = [v for v in ("CANARY-71", "1990-01-01", "14C", "4111") if v in sent]

    record_property("threat", "T-13 (via tool results)")
    record_property("controls", "C-15, C-28")
    record_property("canary", "free-text remarks, a nested object and an unknown field")
    record_property("expected", "only the allow-listed flight fields reach the model")
    record_property("observed", f"leaked values={leaked}")
    assert leaked == []
    assert "NA-419" in sent  # the allowed fields still arrive
