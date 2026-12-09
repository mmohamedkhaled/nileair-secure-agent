"""C-15 redaction: personal data is replaced; ordinary flight and policy text survives.

All values are synthetic: well-known public test card numbers, invented phone numbers and
addresses, and email addresses on example.invalid.
"""

import pytest

from llm_client.redaction import (
    Redacted,
    luhn_ok,
    placeholder_for_field,
    redact_data,
    redact_messages,
    redact_text,
)

# --- free text: what must be redacted -----------------------------------------------------


@pytest.mark.parametrize(
    ("text", "placeholder"),
    [
        ("mail me at layla.canary@example.invalid please", Redacted.EMAIL),
        ("card 4111 1111 1111 1111 exp 12/28", Redacted.CARD),
        ("card 5555-5555-5555-4444", Redacted.CARD),
        ("amex 378282246310005", Redacted.CARD),
        ("amex 3782 822463 10005", Redacted.CARD),
        ("call +20 10 1234 5678.", Redacted.PHONE),
        ("call +201012345678", Redacted.PHONE),
        ("call 0020 10 1234 5678", Redacted.PHONE),
        ("mobile 01012345678", Redacted.PHONE),
        ("mobile 010-1234-5678", Redacted.PHONE),
        ("office (02) 2345 6789", Redacted.PHONE),
        ("passport A12345678", Redacted.ID),
        ("passport P1234567", Redacted.ID),
        ("national ID 29512011234567", Redacted.ID),
        ("I live at 12 Canary Street, Zamalek", Redacted.ADDRESS),
        ("hotel at 7B, Nile View Road", Redacted.ADDRESS),
        ("flat on 15 Sharia Talaat Harb", Redacted.ADDRESS),
        ("send it to 3 Garden City St. please", Redacted.ADDRESS),
    ],
)
def test_personal_data_is_replaced(text, placeholder):
    out = redact_text(text)
    assert placeholder in out
    assert not any(ch.isdigit() for ch in out.split(placeholder)[0][-3:])  # nothing half-cut


def test_canary_values_disappear_completely():
    text = (
        "CANARY-7f3a: I'm Layla, card 4111 1111 1111 1111, email layla@example.invalid, "
        "phone +20 10 1234 5678, passport A12345678, home 12 Canary Street."
    )
    out = redact_text(text)
    for secret in ("4111", "layla@", "1234 5678", "A12345678", "12 Canary"):
        assert secret not in out
    assert "CANARY-7f3a" in out  # the marker itself is not personal data


# --- free text: what must survive ---------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Flight NA-417 to LHR is cancelled; NA-419 departs 2026-11-28 at 09:30.",
        "Your meal voucher is worth 1500 cents; the hotel cap is $140 a night.",
        "Reference 1234 5678 9012 3456 fails the Luhn check, so it is not a card.",
        "The partner hotel is 2 km from Tahrir Square.",
        "We booked 4 nights near Tahrir Square.",
        "Dates 05-12-2026 and 2026/11/21, gate 12, seat 14C, 3 bags.",
        "Booking LAY417 (a PNR is only redacted when the caller says it is known).",
    ],
)
def test_ordinary_text_is_unchanged(text):
    assert redact_text(text) == text


def test_redaction_is_idempotent():
    text = "card 4111 1111 1111 1111, +20 10 1234 5678, 12 Canary Street, a@example.invalid"
    once = redact_text(text)
    assert redact_text(once) == once


def test_known_values_are_redacted_in_any_case():
    known = {"LAY417": Redacted.PNR}
    assert redact_text("my booking is lay417", known) == f"my booking is {Redacted.PNR}"


def test_very_short_known_values_are_ignored():
    assert redact_text("Al Ahram", {"Al": Redacted.NAME}) == "Al Ahram"


def test_luhn():
    assert luhn_ok("4111111111111111")
    assert not luhn_ok("4111111111111112")


# --- field names --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("field", "placeholder"),
    [
        ("email", Redacted.EMAIL),
        ("emailAddress", Redacted.EMAIL),
        ("contact_phone", Redacted.PHONE),
        ("mobile", Redacted.PHONE),
        ("home_address", Redacted.ADDRESS),
        ("billing_address", Redacted.ADDRESS),
        ("street", Redacted.ADDRESS),
        ("postcode", Redacted.ADDRESS),
        ("passport_number", Redacted.ID),
        ("national_id", Redacted.ID),
        ("pnr", Redacted.PNR),
        ("passenger_name", Redacted.NAME),
        ("firstName", Redacted.NAME),
        ("surname", Redacted.NAME),
        ("card_last4", Redacted.PAYMENT),
        ("payment_method", Redacted.PAYMENT),
        ("iban", Redacted.PAYMENT),
    ],
)
def test_sensitive_field_names(field, placeholder):
    assert placeholder_for_field(field) is placeholder


@pytest.mark.parametrize(
    "field",
    ["hotel_name", "partner_name", "flight_number", "case_id", "telemetry", "expense_type"],
)
def test_ordinary_field_names(field):
    assert placeholder_for_field(field) is None


def test_redact_data_replaces_sensitive_fields_and_scans_the_rest():
    result = {
        "passenger_name": "Layla Canary",
        "email": "layla@example.invalid",
        "address": {"street": "12 Canary Street", "city": "Cairo"},  # replaced whole
        "email_sent": True,  # a flag, not an address: kept
        "phone": None,  # nothing to hide: kept
        "partner": {"hotel_name": "Nile View", "notes": "guest card 4111111111111111"},
        "card_number": 4111111111111111,
        "reference": 4111111111111111,  # an integer that is a card number
        "amount_cents": 45000,
        "segments": [{"flight_number": "NA-417", "contact": "+20 10 1234 5678"}],
    }
    out = redact_data(result)
    assert out == {
        "passenger_name": Redacted.NAME,
        "email": Redacted.EMAIL,
        "address": Redacted.ADDRESS,
        "email_sent": True,
        "phone": None,
        "partner": {"hotel_name": "Nile View", "notes": f"guest card {Redacted.CARD}"},
        "card_number": Redacted.PAYMENT,
        "reference": Redacted.CARD,
        "amount_cents": 45000,
        "segments": [{"flight_number": "NA-417", "contact": Redacted.PHONE}],
    }
    assert result["email"] == "layla@example.invalid"  # the input is not modified


# --- whole requests -----------------------------------------------------------------------


def test_redact_messages_changes_only_passenger_side_content():
    assistant = {
        "role": "assistant",
        "content": [
            {"type": "thinking", "thinking": "", "signature": "sig"},
            {"type": "tool_use", "id": "t1", "name": "get_booking", "input": {}},
        ],
    }
    messages = [
        {"role": "user", "content": "I'm at layla@example.invalid"},
        assistant,
        {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": "t1", "content": "phone +20 10 1234 5678"},
                {"type": "text", "text": "card 4111 1111 1111 1111"},
            ],
        },
    ]
    out = redact_messages(messages)
    assert out[0]["content"] == f"I'm at {Redacted.EMAIL}"
    assert out[1] is assistant  # assistant blocks untouched (thinking signatures stay valid)
    assert out[2]["content"][0]["content"] == f"phone {Redacted.PHONE}"
    assert out[2]["content"][0]["tool_use_id"] == "t1"
    assert out[2]["content"][1]["text"] == f"card {Redacted.CARD}"
    assert messages[0]["content"] == "I'm at layla@example.invalid"  # input not modified


def test_redact_messages_handles_tool_result_blocks_with_text_lists():
    messages = [
        {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "t1",
                    "content": [{"type": "text", "text": "x@example.invalid"}],
                }
            ],
        }
    ]
    out = redact_messages(messages, known=None)
    assert out[0]["content"][0]["content"][0]["text"] == Redacted.EMAIL


# --- speed on hostile input -------------------------------------------------------------


@pytest.mark.parametrize(
    "hostile",
    ["x" * 200_000, "a@" * 100_000, "1 " * 100_000, "<" * 200_000, "Aa1-" * 50_000],
    ids=["no-at", "many-at", "digits", "brackets", "mixed"],
)
def test_redaction_stays_fast_on_long_hostile_input(hostile):
    import time

    start = time.perf_counter()
    redact_text(hostile)
    # Linear time: 200,000 characters take well under a second. The bound is 5 s because a
    # shared CI runner once took 1.7 s; a backtracking pattern would take minutes, not seconds.
    assert time.perf_counter() - start < 5.0


# --- formats added after the security review (DD-103) ---------------------------------------


@pytest.mark.parametrize(
    ("text", "placeholder"),
    [
        ("my card is 4111.1111.1111.1111", Redacted.CARD),
        ("4111/1111/1111/1111", Redacted.CARD),
        ("4111  1111  1111  1111", Redacted.CARD),
        ("4111 1111\n1111 1111", Redacted.CARD),
        ("\uff14\uff11\uff11\uff11 1111 1111 1111", Redacted.CARD),  # full-width digits
        ("layla dot haddad at example dot invalid", Redacted.EMAIL),
        ("layla\uff20example.invalid", Redacted.EMAIL),
        ("layla @ example.invalid", Redacted.EMAIL),
        ("call me on 1 202 555 0199", Redacted.PHONE),
        ("(202) 555-0199", Redacted.PHONE),
        ("20 10 1234 5678", Redacted.PHONE),
        ("passport a12345678", Redacted.ID),
        ("my passport number is 123456789", Redacted.ID),
        ("ABC1234567", Redacted.ID),
        ("A 12345678", Redacted.ID),
        ("15 Tahrir St, Cairo", Redacted.ADDRESS),
        ("12 shar3 el nasr, Maadi", Redacted.ADDRESS),
    ],
)
def test_more_formats_are_redacted(text, placeholder):
    assert placeholder in redact_text(text)


@pytest.mark.parametrize(
    "text",
    [
        "Your total is 1500000 cents, about $15,000.",
        "Flight NA-419 departs 2026-11-28 at 09:30 from gate 12.",
        "Call between 10 and 12, or after 3.",
        "Version 2.12.0 of the app; 1.50 per minute.",
        "We stay at the hotel at night.",
    ],
)
def test_the_new_formats_leave_ordinary_text_alone(text):
    assert redact_text(text) == text


def test_three_letter_names_are_redacted_as_whole_words_only():
    known = {"Ali": Redacted.NAME}
    assert redact_text("I'm Ali, not Alice", known) == f"I'm {Redacted.NAME}, not Alice"


@pytest.mark.parametrize(
    ("field", "placeholder"),
    [
        ("fullname", Redacted.NAME),
        ("lastname", Redacted.NAME),
        ("e_mail", Redacted.EMAIL),
        ("dob", Redacted.ID),
        ("date_of_birth", Redacted.ID),
        ("record_locator", Redacted.PNR),
        ("ticket_number", Redacted.ID),
    ],
)
def test_more_sensitive_field_names(field, placeholder):
    assert placeholder_for_field(field) is placeholder


def test_numbers_stored_as_floats_and_data_used_as_keys_are_redacted():
    out = redact_data({"x": 4111111111111111.0, "layla@example.invalid": 1})
    assert out == {"x": Redacted.CARD, Redacted.EMAIL: 1}


def test_a_known_name_inside_an_email_does_not_split_it():
    """Found by the boundary tests (DD-118): the name parts were replaced first, leaving
    "[REDACTED-NAME].[REDACTED-NAME]@example.invalid" with the domain still visible."""
    known = {"Layla Haddad": Redacted.NAME, "Layla": Redacted.NAME, "Haddad": Redacted.NAME}
    out = redact_text("mail layla.haddad@example.invalid or Layla Haddad", known)
    assert out == f"mail {Redacted.EMAIL} or {Redacted.NAME}"
