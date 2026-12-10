"""Receipt tamper checks (C-34, T-28), on the parser's JSON and the upload records.

- Duplicate, in **any** case (RQ-33): the same file; the same receipt by its digits
  (``receipt_key``: a re-saved, re-photographed or re-typed copy keeps its date, time and
  amounts); or a near-identical image (dHash). Receipts from one shop share a layout, so a
  near image alone is only a reason for a person to look: it flags, and never blocks a staff
  approval, unless one of the two has no digits to compare (``same_receipt`` against
  ``looks_alike``).
- Edited: editor names in the metadata, or a PDF modified after it was created.
- A random sample of payable facts is shown to staff after the fact (detection, not a block).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Callable
from typing import NamedTuple, Protocol

from contracts.case_facts import FactFlag
from intake.limits import DHASH_MAX_DISTANCE, MIN_RECEIPT_KEY_DIGITS, REVIEW_SAMPLE_RATE
from intake.models import UploadStatus
from intake.parser.dhash import hamming
from intake.parser.result import ParseResult
from intake.store import UploadStore

EDITOR_MARKERS = (
    "photoshop",
    "gimp",
    "illustrator",
    "canva",
    "paint.net",
    "pixelmator",
    "affinity",
    "inkscape",
)
_PDF_DATE = re.compile(r"D:(\d{14})")


def _pdf_date(value: str | None) -> str | None:
    match = _PDF_DATE.search(value or "")
    return match.group(1) if match else None


def _edited(result: ParseResult) -> bool:
    names = " ".join(v for v in (result.producer, result.creator, result.software) if v).lower()
    if any(marker in names for marker in EDITOR_MARKERS):
        return True
    created, modified = _pdf_date(result.creation_date), _pdf_date(result.mod_date)
    return bool(created and modified and modified > created)


def receipt_key(text: str) -> str | None:
    """SHA-256 of every digit the receipt shows, in order, with Arabic-Indic and other decimal
    digits as ASCII: spacing, punctuation, fonts and layout drop out. ``text`` is what a person
    sees (``hidden_text.visible_text``), so hidden text cannot change it. None below
    ``MIN_RECEIPT_KEY_DIGITS``: too few digits to tell two receipts apart. Only the hash is
    stored (D1 keeps no document text)."""
    digits = "".join(str(unicodedata.decimal(c)) for c in text if c.isdecimal())
    if len(digits) < MIN_RECEIPT_KEY_DIGITS:
        return None
    return hashlib.sha256(digits.encode("ascii")).hexdigest()


class Receipt(Protocol):  # an UploadRecord, or a ReceiptId for an upload not stored yet
    @property
    def sha256(self) -> str: ...
    @property
    def receipt_key(self) -> str | None: ...
    @property
    def dhash(self) -> int | None: ...


class ReceiptId(NamedTuple):
    sha256: str
    receipt_key: str | None
    dhash: int | None


def _near_image(a: Receipt, b: Receipt) -> bool:
    return (
        a.dhash is not None
        and b.dhash is not None
        and hamming(a.dhash, b.dhash) <= DHASH_MAX_DISTANCE
    )


def same_receipt(a: Receipt, b: Receipt) -> bool:
    """A copy of one receipt: the same file, or the same digits. Only when either has no
    digits to compare does a near-identical image count, as before RQ-33. This one blocks: a
    staff approval is refused while a copy is payable."""
    if a.sha256 == b.sha256:
        return True
    if a.receipt_key is not None and b.receipt_key is not None:
        return a.receipt_key == b.receipt_key
    return _near_image(a, b)


def looks_alike(a: Receipt, b: Receipt) -> bool:
    """Worth a person's look: a copy, or a near-identical image whose digits differ (two
    receipts from one shop are 1-22 dHash bits apart, so this alone never blocks)."""
    return same_receipt(a, b) or _near_image(a, b)


def _duplicate(mine: Receipt, uploads: UploadStore, upload_id: str) -> bool:
    return any(
        looks_alike(mine, other)
        for other in uploads.all()
        # a rejected attempt never became a fact, so a retry is not a copy
        if other.upload_id != upload_id and other.status is not UploadStatus.REJECTED
    )


def tamper_flags(
    result: ParseResult,
    sha256: str,
    uploads: UploadStore,
    *,
    upload_id: str,
    receipt_key: str | None = None,
) -> frozenset[FactFlag]:
    flags: set[FactFlag] = set()
    if _duplicate(ReceiptId(sha256, receipt_key, result.dhash), uploads, upload_id):
        flags.add(FactFlag.DUPLICATE)
    if _edited(result):
        flags.add(FactFlag.EDITED)
    return frozenset(flags)


def sampled(rng: Callable[[], float], rate: int = REVIEW_SAMPLE_RATE) -> bool:
    """True for about 1 in ``rate`` calls."""
    return rng() < 1 / rate
