"""The email note filter (C-10, T-12). Owner: Mansour.

The only model-written text that reaches an email is the optional ``note`` of
``send_email``. An injected model could use it for phishing ("call +20 100 ... to claim your
refund", "log in at nileair-refunds.example"), so the note is cut down to plain words:

1. Unicode is normalised (NFKC), so full-width letters and digits become plain ones, and
   control, zero-width and bidi characters are removed.
2. HTML tags and Markdown link and image syntax are removed (their visible text is kept).
3. Anything that addresses a place is replaced by ``[removed]``: URLs with any scheme,
   ``www.`` names, bare domain names (also written as ``name dot com``), email addresses
   and phone numbers (seven digits or more in any script, with any separators). ISO dates
   and clock times are kept, so "your flight on 2026-11-07 at 08:15" survives.
4. Whitespace is collapsed and the result is cut to 300 characters.

The result is still *text*: the HTML template escapes it again (Jinja2 autoescape), and the
plain-text part is plain. What remains is the M1 residual: wording that misleads without a
link or number (T-12, 4 x 2 = 8 Medium).
"""

from __future__ import annotations

import re
import unicodedata

MAX_CHARS = 300
REMOVED = "[removed]"

_INVISIBLE = re.compile(
    r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2060-\u2069\ufeff]"
)
_TAG = re.compile(r"<[^>]{0,500}>")
_MD_IMAGE = re.compile(r"!\[([^\]]{0,300})\]\([^)]{0,500}\)")
_MD_LINK = re.compile(r"\[([^\]]{0,300})\]\([^)]{0,500}\)")
_MD_REF = re.compile(r"^\s*\[[^\]]{1,100}\]:\s*\S+.*$", re.MULTILINE)
_SCHEME_URL = re.compile(r"\b[a-z][a-z0-9+.\-]{1,20}:/{1,3}\S*", re.IGNORECASE)
_MAILTO_LIKE = re.compile(
    r"\b(?:mailto|tel|sms|callto|whatsapp|javascript|data):\S*", re.IGNORECASE
)
_EMAIL = re.compile(r"\S+@\S+")
_WWW = re.compile(r"\bwww\d?\.\S*", re.IGNORECASE)
_DOMAIN = re.compile(
    r"\b(?:[a-z0-9](?:[a-z0-9\-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}\b(?:[/:?#]\S*)?",
    re.IGNORECASE,
)
_SPOKEN_DOMAIN = re.compile(
    r"\b[a-z0-9\-]+[\s*_]*[(\[{*_]*\s*dot\s*[)\]}*_]*[\s*_]*[a-z]{2,24}\b", re.IGNORECASE
)
_PHONE_CANDIDATE = re.compile(r"\+?\d[\d\s().,;*\-/\u2010-\u2015]{4,}\d")
_DOTS = str.maketrans({"\u3002": ".", "\uff61": "."})  # ideographic full stops: NFKC keeps them
_DATE_OR_TIME = re.compile(
    r"^(?:\d{4}-\d{2}-\d{2}(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?|\d{1,2}:\d{2}(?::\d{2})?)$"
)
_SPACES = re.compile(r"\s+")
_REPEATS = re.compile(r"(?:\[removed\][\s.,;:]*){2,}")

# Words that are domains only by accident of the regex: "e.g.", "i.e.", "a.m.", "p.m."
_NOT_DOMAINS = {"e.g", "i.e", "a.m", "p.m", "u.s", "u.k"}


def filter_note(note: str | None) -> str | None:
    """The note as it may appear in an email, or None if nothing is left."""
    if note is None:
        return None
    text = unicodedata.normalize("NFKC", note).translate(_DOTS)
    text = _INVISIBLE.sub("", text)
    text = _MD_IMAGE.sub(r"\1", text)
    text = _MD_LINK.sub(r"\1", text)
    text = _MD_REF.sub(" ", text)
    text = _TAG.sub(" ", text)
    for pattern in (_SCHEME_URL, _MAILTO_LIKE, _EMAIL, _WWW):
        text = pattern.sub(REMOVED, text)
    text = _DOMAIN.sub(_domain_or_keep, text)
    text = _SPOKEN_DOMAIN.sub(REMOVED, text)
    text = _PHONE_CANDIDATE.sub(_phone_or_keep, text)
    text = text.replace("<", " ").replace(">", " ")  # stray brackets from a broken tag
    text = _REPEATS.sub(REMOVED + " ", text)
    text = _SPACES.sub(" ", text).strip()
    if not text or text == REMOVED:
        return None
    return text[:MAX_CHARS].rstrip()


def _domain_or_keep(m: re.Match[str]) -> str:
    word = m.group(0)
    if word.lower().rstrip(".") in _NOT_DOMAINS or re.fullmatch(r"[\d\s.]+", word):
        return word  # an abbreviation or a number such as 12.50
    return REMOVED


def _phone_or_keep(m: re.Match[str]) -> str:
    candidate = m.group(0)
    digits = sum(ch.isdigit() for ch in candidate)
    if digits < 7 or _DATE_OR_TIME.fullmatch(candidate.strip()):
        return candidate
    return REMOVED
