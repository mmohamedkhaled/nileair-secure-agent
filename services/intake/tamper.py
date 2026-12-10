"""Receipt tamper checks (C-34, T-28), on the parser's JSON and the upload records.

- Duplicate, in **any** case (RQ-33): the same file; the same receipt by its digits
  (``receipt_key``: a re-saved, re-photographed or re-typed copy keeps its date, time and
  amounts); or, when either has no digits to compare, a near-identical image (dHash).
  Receipts from one shop share a layout (1-22 dHash bits apart), so a near image with other
  digits is a copy only if it also *reads* the same: the same amount, currency and date, as a
  copy with a misread digit would. It is then flagged for a person, never blocked
  (``same_receipt`` blocks a staff approval; ``looks_alike`` only flags).
- Edited: editor names in the metadata, or a PDF modified after it was created.
- A random sample of payable facts is shown to staff after the fact (detection, not a block).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Callable
from datetime import date
from typing import NamedTuple, Protocol

from contracts.case_facts import FactFlag
from intake.limits import DHASH_MAX_DISTANCE, MIN_RECEIPT_KEY_DIGITS, REVIEW_SAMPLE_RATE
from intake.models import UploadStatus
from intake.ocr_digits import restore_misread_digits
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
    stored (D1 keeps no document text). An O or an l that OCR read among digits counts as the
    digit (``ocr_digits``), so a PDF and its photo agree when one pass misread it."""
    seen = restore_misread_digits(text)
    digits = "".join(str(unicodedata.decimal(c)) for c in seen if c.isdecimal())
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


# What the reader (or a staff member) read off a receipt: the total in the receipt's own
# currency, the currency and the date. Not secret: D2 holds it for every fact.
Reading = tuple[int, str, date]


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


def looks_alike(a: Receipt, b: Receipt, *, same_reading: bool) -> bool:
    """Worth a person's look: a copy, or a near-identical image that reads the same (amount,
    currency, date): the same receipt with a digit misread elsewhere. A near image that reads
    differently is another receipt from the same shop, and is not flagged (RQ-33)."""
    return same_receipt(a, b) or (same_reading and _near_image(a, b))


def _duplicate(
    mine: Receipt,
    uploads: UploadStore,
    upload_id: str,
    reading: Reading | None,
    read_of: Callable[[str], Reading | None] | None,
) -> bool:
    for other in uploads.all():
        if other.upload_id == upload_id or other.status is UploadStatus.REJECTED:
            continue  # a rejected attempt never became a fact, so a retry is not a copy
        same = (
            reading is not None
            and read_of is not None
            and other.fact_id is not None
            and read_of(other.fact_id) == reading
        )
        if looks_alike(mine, other, same_reading=same):
            return True
    return False


def tamper_flags(
    result: ParseResult,
    sha256: str,
    uploads: UploadStore,
    *,
    upload_id: str,
    receipt_key: str | None = None,
    reading: Reading | None = None,
    read_of: Callable[[str], Reading | None] | None = None,
) -> frozenset[FactFlag]:
    """``reading`` is what the reader read off this receipt; ``read_of`` gives the same for
    another upload's fact. Without them a near image counts only when digits are missing."""
    flags: set[FactFlag] = set()
    mine = ReceiptId(sha256, receipt_key, result.dhash)
    if _duplicate(mine, uploads, upload_id, reading, read_of):
        flags.add(FactFlag.DUPLICATE)
    if _edited(result):
        flags.add(FactFlag.EDITED)
    return frozenset(flags)


def sampled(rng: Callable[[], float], rate: int = REVIEW_SAMPLE_RATE) -> bool:
    """True for about 1 in ``rate`` calls."""
    return rng() < 1 / rate
