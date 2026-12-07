"""Intake basics: file types by magic bytes, the disruption window, and the upload store."""

from datetime import UTC, date, datetime

import pytest

from intake.filetypes import sniff
from intake.models import DisruptionWindow, UploadKind, UploadRecord, UploadStatus
from intake.store import RawStore, UploadStore

WINDOW = DisruptionWindow(date(2026, 11, 6), date(2026, 11, 8))


def record(upload_id, case, sha="f" * 64):
    return UploadRecord(
        upload_id=upload_id,
        case_id=case,
        sha256=sha,
        kind=UploadKind.PDF,
        size=1,
        received_at=datetime.now(UTC),
        status=UploadStatus.RECEIVED,
        reason=None,
        dhash=None,
        window=WINDOW,
        fact_id=None,
    )


def test_sniff_uses_magic_bytes_only():
    assert sniff(b"%PDF-1.7 ...") is UploadKind.PDF
    assert sniff(b"\x89PNG\r\n\x1a\n...") is UploadKind.PNG
    assert sniff(b"\xff\xd8\xff\xe0...") is UploadKind.JPEG
    assert sniff(b"GIF89a") is None and sniff(b"") is None
    assert sniff(b"name,rate\nLotus,90\n") is None  # CSV is declared by partners, never sniffed


def test_window_is_inclusive_and_ordered():
    assert WINDOW.contains(date(2026, 11, 6)) and WINDOW.contains(date(2026, 11, 8))
    assert not WINDOW.contains(date(2026, 11, 9)) and not WINDOW.contains(date(2026, 11, 5))
    with pytest.raises(ValueError):
        DisruptionWindow(date(2026, 11, 8), date(2026, 11, 6))


def test_upload_store_counts_per_case_and_finds_sha():
    s = UploadStore()
    for i, case in enumerate(["A", "A", "B"]):
        s.add(record(f"u{i}", case))
    s.add(record("u9", "B", sha="0" * 64))
    assert s.count_for_case("A") == 2 and s.count_for_case("C") == 0
    assert {r.upload_id for r in s.by_sha256("f" * 64)} == {"u0", "u1", "u2"}
    r = s.get("u1")
    r.status = UploadStatus.REJECTED
    s.update(r)
    assert s.get("u1").status is UploadStatus.REJECTED and len(s.all()) == 4


def test_raw_store_round_trip():
    raw = RawStore()
    raw.put("u1", b"bytes")
    assert raw.get("u1") == b"bytes" and raw.get("missing") is None
