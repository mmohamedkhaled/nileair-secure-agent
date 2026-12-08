"""Receipt dates, times and amounts survive redaction; personal data still does not."""

from intake.protect import redact_receipt_text
from llm_client.redaction import Redacted, redact_text


def test_the_shared_redaction_still_eats_date_and_time():
    """The bug this module works around (RG-24). If Khaled fixes it, this test tells us."""
    assert redact_text("Date: 2026-11-06 14:32") != "Date: 2026-11-06 14:32"


def test_dates_times_and_amounts_survive():
    for s in [
        "Date: 2026-11-06 14:32",
        "06.11.2026 21:05 Total EGP 1 700.00",
        "Total: EGP 1,700.00",
        "06/11/2026 09:15:30 Dinner 35.00",
    ]:
        assert redact_receipt_text(s, None) == s


def test_arabic_indic_date_time_survives():  # Review Focus 2
    s = "التاريخ ٢٠٢٦-١١-٠٦ ١٤:٣٢ المجموع ١٧٠٠.٠٠"
    assert redact_receipt_text(s, None) == s


def test_personal_data_is_still_redacted():
    known = {"Layla Haddad": Redacted.NAME, "Layla": Redacted.NAME, "Haddad": Redacted.NAME}
    out = redact_receipt_text(
        "Card 4111 1111 1111 1111 call +20 100 555 0199 mail a.b@example.invalid "
        "guest Layla Haddad on 2026-11-06 14:32",
        known,
    )
    assert "4111" not in out and "0199" not in out and "example.invalid" not in out
    assert "Layla" not in out and "Haddad" not in out
    assert "2026-11-06 14:32" in out


def test_no_sentinel_leaks_and_attacker_lookalikes_stay_text():
    out = redact_receipt_text("Date: 2026-11-06 14:32 Total 35.00 zzabcdefghazz", None)
    assert out == "Date: 2026-11-06 14:32 Total 35.00 zzabcdefghazz"


def test_a_card_number_cannot_hide_as_an_amount():
    out = redact_receipt_text("Paid with 4111 1111 1111 1111.11 thanks", None)
    assert "4111" not in out and "1111.11" not in out
