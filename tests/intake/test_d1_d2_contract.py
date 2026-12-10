"""D1 (uploads, raw files, previews) and D2 (case facts, K5) for the in-memory stores and the
Postgres ones, plus the Postgres roles: who may read and write what (M1 Table 13, C-11)."""

import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pgtest import migrated, needs_pg, wipe  # noqa: E402

from contracts.case_facts import CaseFact, FactFlag  # noqa: E402
from intake.facts_store import InMemoryCaseFactsStore  # noqa: E402
from intake.models import (  # noqa: E402
    DisruptionWindow,
    Reason,
    UploadKind,
    UploadRecord,
    UploadStatus,
)
from intake.store import RawStore, UploadStore  # noqa: E402

TABLES = ("d2_facts.fact_versions", "d1_documents.uploads", "d1_documents.raw_files",
          "d1_documents.previews")  # fmt: skip
WINDOW = DisruptionWindow(date(2026, 11, 6), date(2026, 11, 8))
AT = datetime(2026, 11, 6, 21, 0, tzinfo=UTC)
PNG = b"\x89PNG\r\n\x1a\n preview"  # the 8-byte PNG signature, then anything


def fact(fact_id, case_id="CASE-1", flags=frozenset(), amount=3400, **extra):
    return CaseFact(fact_id=fact_id, case_id=case_id, upload_sha256="a" * 64, expense_type="meal",
                    amount_cents=amount, currency="USD", expense_date=date(2026, 11, 6),
                    flags=frozenset(flags), **extra)  # fmt: skip


def upload(upload_id, case_id="CASE-1", status=UploadStatus.RECEIVED, reason=None, **extra):
    return UploadRecord(upload_id=upload_id, case_id=case_id, sha256=upload_id[-1] * 64,
                        kind=UploadKind.PDF, size=10, received_at=AT, status=status,
                        reason=reason, dhash=2**255 + 7, window=WINDOW, fact_id=None,
                        **extra)  # fmt: skip


def _postgres():
    import dbkit
    from contracts.runtime import Service
    from intake.pg_stores import PostgresCaseFactsStore, PostgresRawStore, PostgresUploadStore

    migrated()
    wipe(*TABLES)

    def connect():
        return dbkit.connect(Service.INTAKE)

    return PostgresCaseFactsStore(connect), PostgresUploadStore(connect), PostgresRawStore(connect)


@pytest.fixture(params=["memory", pytest.param("postgres", marks=needs_pg)])
def stores(request):
    if request.param == "memory":
        return InMemoryCaseFactsStore(), UploadStore(), RawStore()
    return _postgres()


def test_facts_are_versioned_and_only_unflagged_ones_are_payable(stores):
    facts, _, _ = stores
    facts.add(fact("F1", flags={FactFlag.HIDDEN_TEXT}))
    facts.add(fact("F2"))
    facts.add(fact("F3", case_id="CASE-2"))
    assert [f.fact_id for f in facts.payable_facts("CASE-1")] == ["F2"]
    assert [f.fact_id for f in facts.all_facts_for_display("CASE-1")] == ["F1", "F2"]
    approved = fact("F1", amount=3000, decided_by="STAFF-01", decided_at=AT)
    facts.replace(approved)
    assert facts.latest("F1") == approved
    assert [f.amount_cents for f in facts.history("F1")] == [3400, 3000]
    assert [f.fact_id for f in facts.payable_facts("CASE-1")] == ["F1", "F2"]
    with pytest.raises(ValueError):
        facts.add(fact("F1"))  # a fact ID is never reused


def test_uploads_round_trip_and_are_counted_per_case(stores):
    _, uploads, _ = stores
    uploads.add(upload("U1"))
    uploads.add(upload("U2", status=UploadStatus.REJECTED, reason=Reason.PARSER_UNAVAILABLE))
    uploads.add(upload("U3", case_id="CASE-2"))
    assert uploads.get("U1") == upload("U1") and uploads.get("nope") is None
    assert uploads.count_for_case("CASE-1") == 1 and uploads.attempts_for_case("CASE-1") == 2
    record = uploads.get("U1")
    record.status, record.fact_id = UploadStatus.FACT_CREATED, "F1"
    record.receipt_key = "c" * 64  # RQ-33: set once parsed, so it is an update
    uploads.update(record)
    assert uploads.get("U1").status is UploadStatus.FACT_CREATED
    assert uploads.get("U1").receipt_key == "c" * 64 and uploads.get("U3").receipt_key is None
    assert [r.upload_id for r in uploads.by_sha256("1" * 64)] == ["U1"]
    assert [r.upload_id for r in uploads.all()] == ["U1", "U2", "U3"]


def test_raw_files_and_previews(stores):
    _, _, raw = stores
    raw.put("U1", b"%PDF-1.7 raw")
    raw.put("U1/preview.png", PNG)
    assert raw.get("U1") == b"%PDF-1.7 raw" and raw.get("U1/preview.png") == PNG
    raw.delete("U1")
    assert raw.get("U1") is None and raw.get("missing") is None


@needs_pg
def test_facts_cannot_be_rewritten_only_versioned():
    import psycopg

    import dbkit
    from contracts.runtime import Service

    facts, _, _ = _postgres()
    facts.add(fact("F1"))
    with dbkit.connect(Service.INTAKE) as conn, pytest.raises(psycopg.errors.InsufficientPrivilege):
        conn.execute("UPDATE d2_facts.fact_versions SET amount_cents = 1")


@needs_pg
def test_who_reads_facts_and_files():
    """Gateway and booking read facts (TB-7a, RG-08); staff see previews, never raw PDFs."""
    import psycopg

    import dbkit
    from contracts.runtime import Service
    from intake.pg_stores import PostgresCaseFactsStore, PostgresRawStore

    facts, _, raw = _postgres()
    facts.add(fact("F1"))
    raw.put("U1", b"%PDF-1.7 raw")
    raw.put("U1/preview.png", PNG)
    for service in (Service.GATEWAY, Service.BOOKING):
        store = PostgresCaseFactsStore(lambda s=service: dbkit.connect(s))
        assert [f.fact_id for f in store.payable_facts("CASE-1")] == ["F1"]
    staff_raw = PostgresRawStore(lambda: dbkit.connect(Service.STAFF))
    assert staff_raw.get("U1/preview.png") == PNG
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        staff_raw.get("U1")
    gateway_facts = PostgresCaseFactsStore(lambda: dbkit.connect(Service.GATEWAY))
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        gateway_facts.add(fact("F9"))


@needs_pg
def test_the_pipeline_and_staff_review_work_on_postgres():
    """A hidden-text receipt goes through the real pipeline into Postgres, and a staff member
    working as svc_staff sees it in the queue, previews it and approves it."""
    from seed.documents import CLEAN_RECEIPT_LINES, hidden_total_receipt_pdf

    import dbkit
    from contracts.runtime import Service
    from intake.pg_stores import PostgresCaseFactsStore, PostgresRawStore, PostgresUploadStore
    from intake.rates import ReceiptPolicy
    from intake.review import ReceiptReview
    from intake.testing import GOOD_REPLY, build_test_pipeline

    facts, uploads, raw = _postgres()
    pipe, _ = build_test_pipeline(ocr_lines=CLEAN_RECEIPT_LINES, reply=GOOD_REPLY)
    pipe.facts, pipe.uploads, pipe.raw = facts, uploads, raw
    out = pipe.submit_receipt("CASE-1", WINDOW, hidden_total_receipt_pdf(), None)
    assert FactFlag.HIDDEN_TEXT in facts.latest(out.fact_id).flags

    def staff():
        return dbkit.connect(Service.STAFF)

    desk = ReceiptReview(PostgresCaseFactsStore(staff), PostgresUploadStore(staff),
                         PostgresRawStore(staff), ReceiptPolicy.load(),
                         clock=lambda: AT)  # fmt: skip
    queue = desk.review_queue()
    assert [i.upload_id for i in queue] == [out.upload_id]
    assert desk.preview(out.upload_id).startswith(b"\x89PNG")
    desk.approve(out.fact_id, "STAFF-01")
    assert [f.fact_id for f in facts.payable_facts("CASE-1")] == [out.fact_id]


@needs_pg
def test_only_a_png_can_be_stored_as_a_preview():
    """C-11: staff see receipts only as images the sandbox re-encoded; the table enforces it."""
    import psycopg

    _, _, raw = _postgres()
    with pytest.raises(psycopg.errors.CheckViolation):
        raw.put("U1/preview.png", b"%PDF-1.7 a PDF posing as a preview")
