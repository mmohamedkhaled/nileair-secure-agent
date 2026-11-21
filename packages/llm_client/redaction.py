"""C-15 redaction: strip personal data from anything sent to the model provider. Owner: Khaled.

Redaction is the second layer. The first is minimisation: callers send only allow-listed
fields (see services/harness/minimise.py). Redaction then catches personal data inside
whatever text remains, such as a passenger typing a card number into the chat.

Three entry points:
- ``redact_text``: free text (passenger messages, text inside tool results).
- ``redact_data``: structured data (tool results). Fields whose *name* says they hold
  personal data are replaced whole; every other string is passed through ``redact_text``.
- ``redact_messages``: the final pass over a whole request, run before every provider call.

The patterns are best effort, tuned to common formats: a free-form address with no street
word, an address typed all in lower case, or a phone number in an unusual layout can get
through. Placeholders contain no
digits and no "@", so redacting twice changes nothing.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Any


class Redacted(StrEnum):
    """Typed placeholders: the model still knows a value was there, and of what kind."""

    EMAIL = "[REDACTED-EMAIL]"
    CARD = "[REDACTED-CARD]"
    PHONE = "[REDACTED-PHONE]"
    ID = "[REDACTED-ID]"
    ADDRESS = "[REDACTED-ADDRESS]"
    PNR = "[REDACTED-PNR]"
    NAME = "[REDACTED-NAME]"
    PAYMENT = "[REDACTED-PAYMENT]"
    TOKEN = "[REDACTED-TOKEN]"  # noqa: S105 - a placeholder label, not a secret (C-30)


# --- free-text patterns ---------------------------------------------------------------

# Each part is bounded to the lengths real addresses allow (64 before the "@"). Unbounded
# "+" made matching take time growing with the square of the text length on long input
# without an "@" — a slowdown an attacker could trigger with partner-written text.
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,24}")

# Card-number candidates: groups of four (4111 1111 1111 1111), the Amex 4-6-5 layout, or
# 13-19 digits written together. Only candidates that pass the Luhn check are redacted.
_CARD = re.compile(
    r"(?<!\d)(?:\d{4}[ -]){3}\d{1,7}(?!\d)"
    r"|(?<!\d)\d{4}[ -]\d{6}[ -]\d{5}(?!\d)"
    r"|(?<!\d)\d{13,19}(?!\d)"
)

# Passport-like IDs: one or two capital letters then 6-9 digits (e.g. A12345678); and
# 14-digit Egyptian national ID numbers, which start with 2 or 3.
_PASSPORT = re.compile(r"\b[A-Z]{1,2}\d{6,9}\b")
_NATIONAL_ID = re.compile(r"(?<!\d)[23]\d{13}(?!\d)")

# Phone-number candidates start with "+", "00" or a local "0" (optionally in brackets).
# _is_phone then checks the digit count, so dates and amounts are left alone.
_PHONE = re.compile(r"(?<![\w+])(?:\+|00|\(?0)[\d ().-]{6,20}\d(?!\w)")

# Street addresses: a house number, up to four capitalised words, then a street word in any
# letter case ("12 Canary Street", "15 Sharia Talaat Harb"). Requiring capitals keeps
# ordinary text such as "2 km from Tahrir Square" intact.
_STREET_WORDS = (
    r"(?i:street|st\.|road|rd\.|avenue|ave\.|boulevard|blvd\.|lane|square|sharia|corniche)"
)
_ADDRESS = re.compile(
    rf"\b\d{{1,5}}[A-Za-z]?,?\s+(?:[A-Z][A-Za-z'-]*\s+){{0,4}}{_STREET_WORDS}(?![A-Za-z])"
)

_MIN_KNOWN_LENGTH = 4  # shorter known values (e.g. "Al") would redact ordinary words


def redact_text(text: str, known: dict[str, Redacted] | None = None) -> str:
    """Replace personal data in free text with typed placeholders.

    ``known`` maps exact values the caller already knows are sensitive (for example this
    session's PNR) to their placeholder. They are replaced wherever they appear, in any
    letter case, which catches formats the patterns would miss.
    """
    for value, placeholder in (known or {}).items():
        if len(value) >= _MIN_KNOWN_LENGTH:
            text = re.sub(re.escape(value), placeholder, text, flags=re.I)
    text = _EMAIL.sub(Redacted.EMAIL, text)
    text = _CARD.sub(_card_or_keep, text)
    text = _NATIONAL_ID.sub(Redacted.ID, text)
    text = _PASSPORT.sub(Redacted.ID, text)
    text = _PHONE.sub(_phone_or_keep, text)
    text = _ADDRESS.sub(Redacted.ADDRESS, text)
    return text


def _card_or_keep(match: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", match.group())
    return Redacted.CARD if luhn_ok(digits) else match.group()


def luhn_ok(digits: str) -> bool:
    """The Luhn checksum every payment card number satisfies (and most other numbers don't)."""
    total = 0
    for position, char in enumerate(reversed(digits)):
        d = int(char)
        if position % 2 == 1:  # double every second digit from the right
            d = d * 2 - 9 if d > 4 else d * 2
        total += d
    return total % 10 == 0


def _phone_or_keep(match: re.Match[str]) -> str:
    text = match.group()
    digits = re.sub(r"\D", "", text)
    international = text.startswith(("+", "00"))
    if international and 8 <= len(digits) <= 15:
        return Redacted.PHONE
    if not international and 10 <= len(digits) <= 11:  # Egyptian local formats
        return Redacted.PHONE
    return text


# --- field names --------------------------------------------------------------------------

# A field is sensitive when one of the words in its name is listed here. Names are split
# into words ("emailAddress" -> email, address), so "hotel" never matches "tel". Words are
# checked in this order, so "emailAddress" is an email and "billing_address" an address.
_SENSITIVE_WORDS: dict[str, Redacted] = {
    "email": Redacted.EMAIL,
    "phone": Redacted.PHONE,
    "mobile": Redacted.PHONE,
    "telephone": Redacted.PHONE,
    "tel": Redacted.PHONE,
    "whatsapp": Redacted.PHONE,
    "card": Redacted.PAYMENT,
    "pan": Redacted.PAYMENT,
    "iban": Redacted.PAYMENT,
    "cvv": Redacted.PAYMENT,
    "cvc": Redacted.PAYMENT,
    "passport": Redacted.ID,
    "national": Redacted.ID,
    "pnr": Redacted.PNR,
    "address": Redacted.ADDRESS,
    "street": Redacted.ADDRESS,
    "postcode": Redacted.ADDRESS,
    "zip": Redacted.ADDRESS,
    "zipcode": Redacted.ADDRESS,
    "payment": Redacted.PAYMENT,
    "billing": Redacted.PAYMENT,
    "surname": Redacted.NAME,
}
# "name" alone is not sensitive (a partner hotel's name is fine); a person's name is.
_PERSON_NAME_WORDS = {"passenger", "first", "last", "full", "given", "family", "customer"}


def placeholder_for_field(name: str) -> Redacted | None:
    """The placeholder for a field whose name marks it as personal data, else None."""
    words = set(re.findall(r"[a-z]+", re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", name).lower()))
    for word, placeholder in _SENSITIVE_WORDS.items():
        if word in words:
            return placeholder
    if "name" in words and words & _PERSON_NAME_WORDS:
        return Redacted.NAME
    return None


def redact_data(value: Any, known: dict[str, Redacted] | None = None) -> Any:
    """Redact structured data (a tool result): returns a new object, the input is unchanged.

    A sensitive field is replaced whole, whatever it holds (a string, a number or a nested
    address object). True/false flags and empty values are kept, so a flag such as
    ``email_sent`` still tells the agent what happened without revealing the address.
    """
    if isinstance(value, str):
        return redact_text(value, known)
    if isinstance(value, int) and not isinstance(value, bool):
        # A card or ID number stored as an integer: check its digits like text.
        as_text = redact_text(str(value), known)
        return value if as_text == str(value) else as_text
    if isinstance(value, dict):
        out: dict[Any, Any] = {}
        for key, item in value.items():
            placeholder = placeholder_for_field(str(key))
            if placeholder is not None and item is not None and not isinstance(item, bool):
                out[key] = str(placeholder)
            else:
                out[key] = redact_data(item, known)
        return out
    if isinstance(value, list | tuple):
        return [redact_data(item, known) for item in value]
    return value


# --- whole requests -------------------------------------------------------------------------


def redact_messages(
    messages: list[dict[str, Any]], known: dict[str, Redacted] | None = None
) -> list[dict[str, Any]]:
    """Final pass before every provider call: redact all passenger-side content.

    Only ``user`` messages are changed: the passenger's text and the tool results the
    harness sends back. Assistant messages are left exactly as the provider returned them,
    because the API rejects edited thinking blocks, and the model only ever saw redacted
    input anyway. Returns new lists; the caller's messages are not modified.
    """
    out = []
    for message in messages:
        if message.get("role") == "user":
            message = {**message, "content": _redact_content(message["content"], known)}
        out.append(message)
    return out


def _redact_content(content: Any, known: dict[str, Redacted] | None) -> Any:
    if isinstance(content, str):
        return redact_text(content, known)
    blocks = []
    for block in content:
        if block.get("type") == "text":
            block = {**block, "text": redact_text(block["text"], known)}
        elif block.get("type") == "tool_result" and "content" in block:
            block = {**block, "content": _redact_content(block["content"], known)}
        blocks.append(block)
    return blocks
