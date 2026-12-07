"""In-memory raw-file store (D1) and upload records. Postgres versions come later (RG-18).

The same methods will be kept by the database versions, so nothing else changes then.
"""

from __future__ import annotations

from intake.models import Reason, UploadRecord, UploadStatus


class RawStore:
    """Raw uploaded bytes and parser previews, by key."""

    def __init__(self) -> None:
        self._data: dict[str, bytes] = {}

    def put(self, key: str, data: bytes) -> None:
        self._data[key] = data

    def get(self, key: str) -> bytes | None:
        return self._data.get(key)

    def delete(self, key: str) -> None:
        self._data.pop(key, None)


class UploadStore:
    def __init__(self) -> None:
        self._records: dict[str, UploadRecord] = {}

    def add(self, record: UploadRecord) -> None:
        self._records[record.upload_id] = record.model_copy()

    def get(self, upload_id: str) -> UploadRecord | None:
        record = self._records.get(upload_id)
        return record.model_copy() if record else None

    def update(self, record: UploadRecord) -> None:
        if record.upload_id not in self._records:
            raise KeyError(record.upload_id)
        self._records[record.upload_id] = record.model_copy()

    def count_for_case(self, case_id: str) -> int:
        """Uploads that count toward the case's limit: all but those the parser sandbox never
        answered, which were not the passenger's doing (R-05a)."""
        return sum(
            r.case_id == case_id
            and not (r.status is UploadStatus.REJECTED and r.reason is Reason.PARSER_UNAVAILABLE)
            for r in self._records.values()
        )

    def attempts_for_case(self, case_id: str) -> int:
        """Every upload for the case, unanswered ones included: the backstop's count."""
        return sum(r.case_id == case_id for r in self._records.values())

    def by_sha256(self, sha256: str) -> list[UploadRecord]:
        return [r.model_copy() for r in self._records.values() if r.sha256 == sha256]

    def all(self) -> list[UploadRecord]:
        return [r.model_copy() for r in self._records.values()]
