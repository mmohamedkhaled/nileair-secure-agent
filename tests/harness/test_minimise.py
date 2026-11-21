"""C-15 minimisation: only allow-listed booking fields reach the model; the PNR never does."""

import json

from harness.minimise import SEGMENT_FIELDS, minimise_booking, prepare_tool_result
from llm_client.redaction import Redacted

from contracts.token import ToolName

# A booking as the gateway might return it, with every kind of data the model must not see.
BOOKING = {
    "pnr": "LAY417",
    "passenger_name": "Layla Canary",
    "email": "layla.canary@example.invalid",
    "ticketed_at": "2026-11-01T10:00:00Z",
    "refunded": False,
    "payment": {"card_number": "4111 1111 1111 1111", "billing_address": "12 Canary Street"},
    "loyalty_tier": "gold",  # a field K3 might add later: dropped because it isn't listed
    "segments": [
        {
            "flight_id": "NA417-20261128",
            "flight_number": "NA-417",
            "origin": "CAI",
            "destination": "LHR",
            "departs_at": "2026-11-28T09:30:00Z",
            "cabin": "economy",
            "status": "cancelled",
            "seat": "14C",
        }
    ],
}


def test_booking_keeps_only_allow_listed_segment_fields():
    out = minimise_booking(BOOKING)
    assert out == {
        "segments": [
            {
                "flight_number": "NA-417",
                "origin": "CAI",
                "destination": "LHR",
                "departs_at": "2026-11-28T09:30:00Z",
                "cabin": "economy",
                "status": "cancelled",
            }
        ]
    }
    assert set(out["segments"][0]) == set(SEGMENT_FIELDS)


def test_no_personal_or_payment_data_survives_get_booking():
    out = json.dumps(prepare_tool_result(ToolName.GET_BOOKING, BOOKING))
    for secret in ("LAY417", "Layla", "example.invalid", "4111", "Canary", "gold", "14C"):
        assert secret not in out


def test_malformed_booking_gives_an_empty_summary():
    assert minimise_booking({"segments": "not a list"}) == {"segments": []}
    assert minimise_booking({"segments": ["x", 3]}) == {"segments": []}
    assert minimise_booking({}) == {"segments": []}


def test_other_tool_results_are_redacted_not_minimised():
    result = {
        "flights": [{"flight_id": "NA419-20261128", "remarks": "call +20 10 1234 5678"}],
        "pnr": "LAY417",
    }
    out = prepare_tool_result(ToolName.SEARCH_FLIGHTS, result)
    assert out == {
        "flights": [{"flight_id": "NA419-20261128", "remarks": f"call {Redacted.PHONE}"}],
        "pnr": Redacted.PNR,
    }


def test_known_pnr_is_redacted_inside_free_text():
    result = {"note": "rebooking for lay417 confirmed"}
    out = prepare_tool_result(ToolName.REBOOK_PASSENGER, result, known={"LAY417": Redacted.PNR})
    assert out == {"note": f"rebooking for {Redacted.PNR} confirmed"}


def test_no_result_gives_an_empty_dict():
    assert prepare_tool_result(ToolName.HANDOFF_TO_HUMAN, None) == {}
