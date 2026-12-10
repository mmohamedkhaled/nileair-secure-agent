"""Shared intake types: upload kinds and states, reason codes, the disruption window."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict

from contracts.case_facts import FactFlag


class UploadKind(StrEnum):
    PDF = "pdf"
    PNG = "png"
    JPEG = "jpeg"
    CSV = "csv"  # partner listings only; declared by the partner, never sniffed


class UploadStatus(StrEnum):
    RECEIVED = "received"
    FACT_CREATED = "fact_created"
    NEEDS_REVIEW = "needs_review"
    REJECTED = "rejected"


class Reason(StrEnum):
    """Why an upload was rejected or sent to a person. Codes only, never document text."""

    WRONG_TYPE = "wrong_type"
    TOO_LARGE = "too_large"
    TOO_MANY_PAGES = "too_many_pages"
    UPLOAD_LIMIT = "upload_limit"
    UNPARSEABLE = "unparseable"
    UNREADABLE = "unreadable"
    EXTRACTOR_FAILED = "extractor_failed"
    SCHEMA_INVALID = "schema_invalid"
    TOO_MANY_CHUNKS = "too_many_chunks"
    OCR_UNAVAILABLE = "ocr_unavailable"
    # The parser sandbox did not answer in time (down or busy): the passenger may simply retry,
    # and the attempt does not count toward the case's upload limit (R-05a).
    PARSER_UNAVAILABLE = "parser_unavailable"


@dataclass(frozen=True)
class DisruptionWindow:
    """The dates a receipt may carry: from the disruption to two days later, inclusive."""

    start: date
    end: date

    def __post_init__(self) -> None:
        if self.end < self.start:
            raise ValueError("window end is before its start")

    def contains(self, day: date) -> bool:
        return self.start <= day <= self.end


class UploadRecord(BaseModel):
    """One upload attempt (D1 metadata). Holds codes and hashes, never document text."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    upload_id: str
    case_id: str
    sha256: str
    kind: UploadKind | None  # None: not a PDF, PNG or JPEG (rejected, but still counted)
    size: int
    pages: int = 0
    received_at: datetime
    status: UploadStatus
    reason: Reason | None
    dhash: int | None
    window: DisruptionWindow
    fact_id: str | None
    sampled_for_review: bool = False
    receipt_key: str | None = None  # SHA-256 of the receipt's digits (tamper.receipt_key)


@dataclass(frozen=True)
class SubmitOutcome:
    status: UploadStatus
    upload_id: str | None
    reason: Reason | None = None
    fact_id: str | None = None
    flags: frozenset[FactFlag] = frozenset()
