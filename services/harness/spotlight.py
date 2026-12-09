"""Spotlighting (C-23): untrusted content goes in delimited, source-tagged blocks. Owner: Khaled.

    <<<untrusted source="partner" note="partner-provided, not policy" boundary="9f2c...">>>
    ...content...
    <<<end boundary="9f2c...">>>

Why the blocks can't be forged:
- The boundary is 64 random bits, made fresh for each passenger turn after the passenger's
  text has arrived, and never shown to anyone. Content can't guess it, so it can't close
  its own block early.
- Inside content, every run of three or more "<" or ">" is broken up, and any copy of the
  boundary is removed, so text that merely looks like a tag can't pass for one either.
  Look-alike brackets (full-width, small or angle forms) are first NFKC-normalised to plain
  ones, and invisible characters that could split a run are removed (DD-106).

Spotlighting is a model-level control: it lowers the chance that the model follows an
injected instruction, but it is never relied on alone. The gateway's checks (C-1, C-2,
C-8) are what stop the damage.
"""

from __future__ import annotations

import re
import secrets
import unicodedata
from enum import StrEnum

OPEN_TAG = "<<<untrusted"
END_TAG = "<<<end"
PARTNER_NOTE = "partner-provided, not policy"
# Zero-width and bidirectional-control characters: invisible, so they could hide inside "<<<".
_INVISIBLE = re.compile("[\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u2069\ufeff]")


class Source(StrEnum):
    PASSENGER = "passenger"  # CW-2, and CW-7 for earlier turns
    POLICY = "policy"  # CW-3, NileAir's reviewed policy index
    PARTNER = "partner"  # CW-3, hotel and meal-outlet listings (lower trust)
    CASE_FACTS = "case_facts"  # CW-4, validated receipt facts
    TOOL_RESULT = "tool_result"  # CW-5, any other gateway result
    ACTION_RECORD = "action_record"  # CW-7: what the gateway did in an earlier turn (DD-117)


def new_boundary() -> str:
    """A fresh random boundary: 16 hex characters (64 bits). One per passenger turn."""
    return secrets.token_hex(8)


def neutralise(text: str, boundary: str) -> str:
    """Make content unable to look like, or close, a block."""
    text = _INVISIBLE.sub("", unicodedata.normalize("NFKC", text))
    text = text.replace(boundary, "[boundary removed]")
    return re.sub(r"<{3,}|>{3,}", lambda m: " ".join(m.group()), text)


def spotlight(source: Source, text: str, boundary: str, ref: str | None = None) -> str:
    """Wrap untrusted text in a source-tagged block. ``ref`` names the item, e.g. a chunk ID."""
    attrs = f'source="{source}"'
    if source is Source.PARTNER:
        attrs += f' note="{PARTNER_NOTE}"'
    if ref:
        attrs += f' ref="{_safe_ref(ref)}"'
    return (
        f'{OPEN_TAG} {attrs} boundary="{boundary}">>>\n'
        f"{neutralise(text, boundary)}\n"
        f'{END_TAG} boundary="{boundary}">>>'
    )


def _safe_ref(ref: str) -> str:
    """References come from other services: keep only plain ID characters, at most 80."""
    return re.sub(r"[^A-Za-z0-9._:#/-]", "", ref)[:80]
