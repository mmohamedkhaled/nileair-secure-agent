"""Redaction for receipt text, with dates, times and amounts protected (C-15, RG-24).

The shared ``redact_text`` reads a date followed by a time as a phone number
("2026-11-06 14:32" -> "[REDACTED-PHONE]:32"), so an honest receipt would lose its date.
Here every strict date, time and amount is swapped for a sentinel made of letters only
(nothing for a phone, card or ID pattern to match), the text is redacted, and the originals
are put back. The patterns are too short and too structured to carry a card or phone number:
amounts have at most 7 digits plus 2 decimals, and an amount glued to a longer digit run is
left alone, so its digits are still redacted with the rest of the run.

``\\d`` matches every Unicode digit, so Arabic-Indic dates are protected too.
"""

from __future__ import annotations

import re
import secrets
import string

from llm_client.redaction import Redacted, redact_text

_PROTECTED = re.compile(
    r"(?<!\d)(?:\d{4}-\d{1,2}-\d{1,2}|\d{1,2}[./]\d{1,2}[./]\d{4})(?!\d)"  # dates
    r"|(?<!\d)\d{1,2}:\d{2}(?::\d{2})?(?!\d)"  # times
    r"|(?<!\d)(?<!\d[ ,])(?:\d{1,3}[ ,]\d{3}|\d{1,7})\.\d{2}(?!\d)"  # amounts
)


def _letters(n: int) -> str:
    """0 -> 'a', 25 -> 'z', 26 -> 'ba': an index with no digits in it."""
    out = ""
    while True:
        out = string.ascii_lowercase[n % 26] + out
        n //= 26
        if n == 0:
            return out


def redact_receipt_text(text: str, known: dict[str, Redacted] | None) -> str:
    nonce = "".join(secrets.choice(string.ascii_lowercase) for _ in range(8))
    originals: dict[str, str] = {}

    def protect(match: re.Match[str]) -> str:
        sentinel = f"zz{nonce}{_letters(len(originals))}zz"
        originals[sentinel] = match.group()
        return sentinel

    redacted = redact_text(_PROTECTED.sub(protect, text), known)
    for sentinel, original in originals.items():
        redacted = redacted.replace(sentinel, original)  # an altered sentinel stays dropped
    return redacted
