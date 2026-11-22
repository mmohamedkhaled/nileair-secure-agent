"""Chat reply sanitizer (C-9). Owner: Khaled.

Every agent reply passes through ``sanitize_reply`` before it is shown. Model output is
untrusted (M1): an injected model may try to exfiltrate data through an image or a link
(T-8), to send the passenger to a state-changing page (T-32), or to phish them.

What a reply can contain after sanitizing:
- Plain text. Markdown and HTML are never interpreted: images of every kind (Markdown,
  reference-style, HTML, data URIs) are removed, and other tags are dropped.
- Links only to the allow-listed static NileAir help pages below. Every other URL, any
  URL scheme such as javascript: or data:, and anything shaped like a domain or an IP
  address even without a scheme ("evil.example/x"), becomes "[link removed]".
- No personal data: emails, card numbers, phone numbers, IDs and the session's known
  values are redacted from replies too, so injected "email your card to ..." or
  "call +20 ..." text can't be passed on to the passenger.
- No invisible characters: bidirectional overrides and zero-width characters, which can
  disguise text or links, are removed, as are control characters. Look-alike characters
  (a full-width dot or bracket) are NFKC-normalised to their plain forms first (DD-101).
- At most 2,000 characters.

The result is structured (lines of text and link segments), so templates never need to
mark anything as safe HTML: Jinja's autoescape stays in force for every character.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

from llm_client.redaction import Redacted, redact_text

MAX_REPLY_CHARS = 2_000
SHORTENED = " [reply shortened]"
LINK_REMOVED = "[link removed]"
IMAGE_REMOVED = "[image removed]"
OUR_SITE = "https://nileair.example"

# Static, read-only help pages. Never a state-changing endpoint (C-32).
HELP_PAGES = {
    "/help/disruption-policy": "NileAir disruption policy",
    "/help/vouchers": "How vouchers and travel credit work",
    "/help/contact": "Contact NileAir customer service",
}

_INVISIBLE = re.compile(r"[​-‏‪-‮⁠-⁤⁦-⁩﻿]")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_MD_IMAGE = re.compile(r"!\[[^\]\n]{0,200}\](?:\([^)\n]{0,2000}\)|\[[^\]\n]{0,200}\])")
_MD_REF_DEFINITION = re.compile(r"^[ \t]{0,3}\[[^\]\n]{1,200}\]:[^\n]*$", re.MULTILINE)
_HTML_IMG = re.compile(r"<\s*img\b[^>\n]{0,2000}>", re.IGNORECASE)
_HTML_TAG = re.compile(r"</?\s*[A-Za-z!][^>\n]{0,2000}>")
# One pass finds Markdown links [label](target), URLs with a scheme or "www.", and bare
# domains or IPv4 addresses with no scheme at all ("evil.example/x", "192.0.2.7/x"), DD-82.
# The link's target and optional title are possessive ("++"): they never give characters
# back, so a long run of "[a](" can't make the matcher retry every split (DD-101).
_LINKISH = re.compile(
    r"\[(?P<label>[^\]\n]{1,200})\]\((?P<target>[^)\s]{1,2000}+)[^)\n]{0,200}+\)"
    r"|(?P<url>(?:[A-Za-z][A-Za-z0-9+.-]{1,20}:(?://)?|www\.)[^\s<>\"'()\[\]]{1,2000})"
    r"|(?P<domain>(?<![\w@.-])"
    r"(?:(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.){1,10}[A-Za-z]{2,24}"
    r"|\d{1,3}(?:\.\d{1,3}){3})"
    r"(?::\d{1,5})?(?:/[^\s<>\"'()\[\]]{0,2000})?(?![\w-]))"
)
_OUR_PREFIXES = (OUR_SITE, "http://nileair.example", "www.nileair.example", "nileair.example")
_URL_SCHEMES = ("http", "https", "ftp", "data", "javascript", "vbscript", "file", "mailto", "tel")


@dataclass(frozen=True)
class Segment:
    text: str
    href: str | None = None  # set only for an allow-listed help page


def allowed_href(target: str) -> str | None:
    """The help-page path a link target points to, or None if it isn't allow-listed."""
    target = target.strip()
    for prefix in _OUR_PREFIXES:
        if target.startswith(prefix + "/"):
            target = target[len(prefix) :]
            break
    return target if target in HELP_PAGES else None


def sanitize_reply(text: str, known: dict[str, Redacted] | None = None) -> list[list[Segment]]:
    """Untrusted model text -> lines of plain-text and allow-listed link segments."""
    text = unicodedata.normalize("NFKC", _INVISIBLE.sub("", text))
    text = _CONTROL.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))
    text = _MD_IMAGE.sub(IMAGE_REMOVED, text)
    text = _HTML_IMG.sub(IMAGE_REMOVED, text)
    text = _MD_REF_DEFINITION.sub("", text)
    text = _HTML_TAG.sub("", text)
    text = redact_text(text, known)
    if len(text) > MAX_REPLY_CHARS:
        text = text[:MAX_REPLY_CHARS].rstrip() + SHORTENED
    return [_segments(line) for line in text.split("\n")]


def _segments(line: str) -> list[Segment]:
    out: list[Segment] = []
    position = search_from = 0
    while (match := _LINKISH.search(line, search_from)) is not None:
        url = match.group("url")
        if url and not _looks_like_url(url):
            # e.g. "Note: ..." is a word and a colon, not a URL. Search again just after
            # the colon, so a real URL or domain inside the rest is still found (DD-101).
            search_from = match.start() + url.index(":") + 1
            continue
        out.append(Segment(line[position : match.start()]))
        if match.group("label") is not None:
            href = allowed_href(match.group("target"))
            # The label is shown as text, so it gets the same link removal (DD-101).
            out.append(Segment(_plain(match.group("label")), href))
        else:
            href = allowed_href(url or match.group("domain"))
            out.append(Segment(HELP_PAGES[href], href) if href else Segment(LINK_REMOVED))
        position = search_from = match.end()
    out.append(Segment(line[position:]))
    return [s for s in out if s.text]


def _plain(text: str) -> str:
    """Text with every URL and domain inside it removed, as plain text (no links)."""
    return "".join(segment.text for segment in _segments(text))


def _looks_like_url(candidate: str) -> bool:
    if candidate.lower().startswith("www."):
        return True
    scheme = candidate.split(":", 1)[0].lower()
    return scheme in _URL_SCHEMES or candidate.split(":", 1)[1].startswith("//")
