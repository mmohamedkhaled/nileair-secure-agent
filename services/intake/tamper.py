"""Receipt tamper checks (C-34, T-28), on the parser's JSON and the upload records.

- Duplicate: the same file, or a near-identical image (dHash), in **any** case.
- Edited: editor names in the metadata, or a PDF modified after it was created.
- A random sample of payable facts is shown to staff after the fact (detection, not a block).
"""

from __future__ import annotations

import re
from collections.abc import Callable

from contracts.case_facts import FactFlag
from intake.limits import DHASH_MAX_DISTANCE, REVIEW_SAMPLE_RATE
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


def _duplicate(result: ParseResult, sha256: str, uploads: UploadStore, upload_id: str) -> bool:
    for other in uploads.all():
        if other.upload_id == upload_id or other.status is UploadStatus.REJECTED:
            continue  # a rejected attempt never became a fact, so a retry is not a copy
        if other.sha256 == sha256:
            return True
        if (
            result.dhash is not None
            and other.dhash is not None
            and hamming(result.dhash, other.dhash) <= DHASH_MAX_DISTANCE
        ):
            return True
    return False


def tamper_flags(
    result: ParseResult, sha256: str, uploads: UploadStore, *, upload_id: str
) -> frozenset[FactFlag]:
    flags: set[FactFlag] = set()
    if _duplicate(result, sha256, uploads, upload_id):
        flags.add(FactFlag.DUPLICATE)
    if _edited(result):
        flags.add(FactFlag.EDITED)
    return frozenset(flags)


def sampled(rng: Callable[[], float], rate: int = REVIEW_SAMPLE_RATE) -> bool:
    """True for about 1 in ``rate`` calls."""
    return rng() < 1 / rate
