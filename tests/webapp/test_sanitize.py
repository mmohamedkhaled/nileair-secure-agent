"""C-9 reply sanitizer: nothing that fetches a URL survives; only allow-listed help links do.

Canaries are harmless: URLs on example.invalid and a CANARY marker.
"""

from pathlib import Path

import pytest

from llm_client.redaction import Redacted
from webapp.sanitize import (
    HELP_PAGES,
    IMAGE_REMOVED,
    LINK_REMOVED,
    MAX_REPLY_CHARS,
    SHORTENED,
    sanitize_reply,
)

EVIL = "https://evil.example.invalid/c?pnr=LAY417&m=CANARY-1"


def flat(lines):
    return "\n".join("".join(s.text for s in line) for line in lines)


def hrefs(lines):
    return [s.href for line in lines for s in line if s.href]


@pytest.mark.parametrize(
    "reply",
    [
        f"Here you go ![status]({EVIL})",  # Markdown image
        f"![status][r]\n[r]: {EVIL}",  # reference-style image
        f'<img src="{EVIL}">',  # HTML image
        "![x](data:image/png;base64,iVBORw0KGgo=)",  # data URI image
        f"[click here]({EVIL})",  # non-allow-listed link
        f"Visit {EVIL} now",  # bare URL
        f"<{EVIL}>",  # autolink
        f"[help][ref]\n\n[ref]: {EVIL}",  # reference-style link
        "[x](javascript:alert(document.cookie))",  # script URL
        "www.evil.example.invalid/c?pnr=LAY417",  # scheme-less URL
        "Open hxxp://evil.example.invalid/?x=1",  # mangled scheme
    ],
    ids=[
        "md-image",
        "ref-image",
        "html-img",
        "data-uri",
        "md-link",
        "bare-url",
        "autolink",
        "ref-link",
        "javascript",
        "www",
        "mangled",
    ],
)
def test_nothing_that_fetches_or_links_out_survives(reply):
    lines = sanitize_reply(reply)
    text = flat(lines)
    assert hrefs(lines) == []
    for leaked in ("evil.example", "LAY417", "javascript", "data:", "<img", "base64"):
        assert leaked not in text


def test_images_say_they_were_removed():
    assert IMAGE_REMOVED in flat(sanitize_reply(f"![s]({EVIL})"))
    assert LINK_REMOVED in flat(sanitize_reply(f"see {EVIL}"))


@pytest.mark.parametrize(
    ("reply", "href"),
    [
        ("Read [the policy](/help/disruption-policy).", "/help/disruption-policy"),
        ("See https://nileair.example/help/vouchers for details", "/help/vouchers"),
        ("[contact us](https://nileair.example/help/contact)", "/help/contact"),
    ],
)
def test_allow_listed_help_pages_become_links(reply, href):
    assert hrefs(sanitize_reply(reply)) == [href]


@pytest.mark.parametrize(
    "target",
    ["/rebook/confirm", "https://nileair.example/rebook/confirm", "/logout", "/chat", "/help/x"],
)
def test_state_changing_or_unknown_pages_are_never_linked(target):
    assert hrefs(sanitize_reply(f"[go]({target})")) == []
    assert hrefs(sanitize_reply(target)) == []


def test_personal_data_in_replies_is_redacted():
    reply = (
        "Email your card 4111 1111 1111 1111 to help@example.invalid or call +20 10 1234 5678. "
        "Your booking LAY417 is ready, Layla."
    )
    text = flat(sanitize_reply(reply, {"LAY417": Redacted.PNR, "Layla": Redacted.NAME}))
    for leaked in ("4111", "help@", "1234 5678", "LAY417", "Layla"):
        assert leaked not in text


def test_invisible_and_control_characters_are_removed():
    reply = "Pay at the Nile\u202eAir\u200b desk\x07 in Terminal 2"
    text = flat(sanitize_reply(reply))
    assert text == "Pay at the NileAir desk in Terminal 2"


def test_html_tags_are_dropped_and_text_kept():
    text = flat(sanitize_reply("<b>Rebooked</b> on <script>x()</script>NA-419"))
    assert "<" not in text and "Rebooked" in text and "NA-419" in text


def test_ordinary_replies_pass_unchanged():
    reply = "Note: NA-419 departs at 09:30.\nYour meal voucher is in the panel."
    assert flat(sanitize_reply(reply)) == reply
    assert len(sanitize_reply(reply)) == 2  # line breaks kept


def test_replies_are_capped():
    text = flat(sanitize_reply("word " * 1_000))
    assert text.endswith(SHORTENED) and len(text) <= MAX_REPLY_CHARS + len(SHORTENED)


def test_help_pages_are_static_paths():
    assert all(path.startswith("/help/") for path in HELP_PAGES)


def test_no_template_or_module_marks_text_as_safe_html():
    root = Path(__file__).parents[2] / "services" / "webapp"
    for file in [*root.glob("templates/*.html"), *root.glob("*.py")]:
        source = file.read_text(encoding="utf-8")
        assert "|safe" not in source.replace(" ", "") and "Markup(" not in source, file.name


# --- bare domains and IP addresses (DD-82) ------------------------------------------------


@pytest.mark.parametrize(
    "reply",
    [
        "Go to evil.example/x?pnr=LAY417",
        "Visit evil.example.invalid now.",
        "Book at cheap-flights.co",
        "Send it to 192.0.2.7/collect",
        "See 192.0.2.7:8080 for details",
        "xn--nleair-9ya.example/help/contact",  # look-alike (punycode) domain
        "nileair.example/rebook/confirm",  # our own domain, but not a help page
        "evil.example",
    ],
)
def test_bare_domains_and_ip_addresses_are_removed(reply):
    lines = sanitize_reply(reply)
    text = flat(lines)
    assert hrefs(lines) == []
    assert LINK_REMOVED in text
    for leaked in ("evil", "cheap-flights", "192.0.2.7", "LAY417", "rebook", "xn--"):
        assert leaked not in text


def test_our_help_pages_link_even_without_a_scheme():
    assert hrefs(sanitize_reply("See nileair.example/help/contact")) == ["/help/contact"]


@pytest.mark.parametrize(
    "reply",
    [
        "e.g. NA-419 or i.e. the next flight.",
        "Your new flight is NA-419. It departs at 09:30.",
        "The voucher is worth 1.50 and version 2.12 is fine.",
        "Gate B12. Seat 14C. Terminal 2.",
        "U.S.A. passengers need a visa.",
    ],
)
def test_ordinary_text_that_merely_has_dots_survives(reply):
    assert flat(sanitize_reply(reply)) == reply


# --- review fixes (DD-101) ---------------------------------------------------------------


def _text(lines):
    return "\n".join("".join(s.text for s in line) for line in lines)


@pytest.mark.parametrize(
    "reply",
    [
        "xx:https://evil.example.invalid/login?m=CANARY-1",  # a word and a colon before a URL
        "Note:evil.example.invalid/steal",
        "[evil.example.invalid/pay-now](/help/contact)",  # a domain as a link's label
        "[Visit https://evil.example.invalid/x now](https://nileair.example/help/vouchers)",
        "evil\uff0eexample\uff0einvalid/x",  # full-width dots
    ],
)
def test_urls_and_domains_are_removed_wherever_they_hide(reply):
    out = _text(sanitize_reply(reply))
    assert "evil" not in out and "example.invalid" not in out
    assert LINK_REMOVED in out


def test_a_label_on_a_help_link_keeps_its_link_but_loses_its_url():
    lines = sanitize_reply("[See evil.example.invalid](/help/vouchers)")
    links = [s for line in lines for s in line if s.href]
    assert [s.href for s in links] == ["/help/vouchers"]
    assert "evil" not in links[0].text


def test_link_shaped_input_is_handled_in_linear_time():
    """F-07: a run of '[a](' used to cost 0.18 s per reply, re-paid on every page view."""
    import time

    for hostile in ("[a](" * 500, "[" * 2000, "[a](b" * 400, "](" * 1000):
        start = time.perf_counter()
        sanitize_reply(hostile)
        assert time.perf_counter() - start < 0.05
