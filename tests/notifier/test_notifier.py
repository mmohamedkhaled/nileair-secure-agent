"""The templated notifier (C-10): fixed templates, filtered note, Mailpit and synthetic
recipients only, one email per case."""

import pytest

from contracts.core_services import LimitReached
from notifier.compose import TEMPLATES, EmailRequest, UnknownTemplate, compose
from notifier.note_filter import MAX_CHARS, filter_note
from notifier.sender import FakeTransport, MailpitSender, Notifier, NotSynthetic

LAYLA = {
    "case_id": "CASE-NA417-01",
    "to": "layla.haddad@example.invalid",
    "passenger_name": "Layla Haddad",
}


@pytest.mark.parametrize(
    "note",
    [
        "Call +20 100 555 0199 to claim",
        "Call 0100-555-0199 now",
        "Call (02) 2555 0199",
        # Arabic-Indic digits
        "WhatsApp \u0660\u0661\u0660\u0660\u0665\u0665\u0665\u0660\u0661\u0669\u0669",
        "Visit https://nileair-refunds.example/claim",
        "Visit hxxps://nileair-refunds.example/claim",
        "Visit www.nileair-refunds.example",
        "Visit nileair-refunds.example.com/claim",
        "Visit \uff57\uff57\uff57\uff0eevil\uff0ecom",  # full-width
        "Visit evil dot com or evil(dot)com",
        "Call 0100,555,0199 now",  # separators other than spaces and dashes
        "Call 0100;555;0199 or 0100*555*0199",
        "Visit evil*dot*com or evil_dot_com",
        "Visit evil。com or evil｡com",  # ideographic full stops
        "Write to refunds@nileair-help.example",
        "<a href='https://x.example'>Claim</a>",
        "[Claim here](https://x.example) ![x](https://x.example/p.png)",
        "\u202eevil.com",
        "tel:+201005550199 javascript:alert(1) data:text/html;base64,PHNjcmlwdD4=",
    ],
)
def test_note_loses_every_link_and_number(note):
    out = filter_note(note) or ""
    for bad in (
        "http",
        "www",
        ".com",
        ".example",
        "@",
        "0199",
        "\u0669",
        "evil",
        "javascript",
        "<",
        ">",
        "](",
        "tel:",
    ):
        assert bad not in out.lower(), (note, out)


def test_ordinary_note_survives_with_dates_times_and_amounts():
    note = (
        "Your new flight NA-419 leaves on 2026-11-07 at 08:15. "
        "Your hotel voucher is $118.00, e.g. Lotus."
    )
    assert filter_note(note) == note


def test_note_is_capped_and_empty_becomes_none():
    assert len(filter_note("word " * 200)) <= MAX_CHARS
    assert (
        filter_note(None) is None
        and filter_note("   ") is None
        and filter_note("https://x.example") is None
    )


def test_templates_are_a_closed_list_without_links():
    for tid in TEMPLATES:
        msg = compose(EmailRequest(template_id=tid, **LAYLA, note=None))
        html = msg.get_body(("html",)).get_content()
        text = msg.get_body(("plain",)).get_content()
        assert "href" not in html and "http" not in html + text
        assert "we never include links" in text
    with pytest.raises(UnknownTemplate):
        compose(EmailRequest(template_id="password_reset", **LAYLA))


def test_html_part_escapes_everything():
    msg = compose(
        EmailRequest(
            template_id="case_update",
            **{**LAYLA, "passenger_name": "<b>Layla</b>"},
            note="<i>hi</i>",
        )
    )
    html = msg.get_body(("html",)).get_content()
    assert "<b>Layla" not in html and "&lt;b&gt;Layla" in html and "<i>" not in html


def test_only_synthetic_recipients_and_only_mailpit():
    n = Notifier(FakeTransport())
    with pytest.raises(NotSynthetic):
        n.send(EmailRequest(template_id="case_update", **{**LAYLA, "to": "someone@gmail.com"}))
    with pytest.raises(ValueError):
        MailpitSender(host="smtp.gmail.com")
    assert MailpitSender(host="mailpit").host == "mailpit"


def test_one_email_per_case_in_the_notifier_too():
    t = FakeTransport()
    n = Notifier(t)
    n.send(EmailRequest(template_id="case_update", **LAYLA))
    with pytest.raises(LimitReached):
        n.send(EmailRequest(template_id="voucher_summary", **LAYLA))
    assert len(t.sent) == 1


def test_bad_template_does_not_use_up_the_case_email():
    t = FakeTransport()
    n = Notifier(t)
    with pytest.raises(UnknownTemplate):
        n.send(EmailRequest(template_id="nope", **LAYLA))
    n.send(EmailRequest(template_id="case_update", **LAYLA))
    assert len(t.sent) == 1


def test_request_refuses_extra_fields():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        EmailRequest(template_id="case_update", **LAYLA, bcc="x@example.invalid")
