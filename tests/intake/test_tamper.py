"""C-34, T-28: duplicates across cases (exact or near-identical) and editor metadata."""

from datetime import UTC, date, datetime

from intake.models import DisruptionWindow, UploadKind, UploadRecord, UploadStatus
from intake.parser.result import ParseResult
from intake.store import UploadStore
from intake.tamper import sampled, tamper_flags

from contracts.case_facts import FactFlag

WINDOW = DisruptionWindow(date(2026, 11, 6), date(2026, 11, 8))
SHA_A, SHA_B = "a" * 64, "b" * 64


def store_with(*records):
    s = UploadStore()
    for upload_id, case, sha, dh in records:
        s.add(UploadRecord(upload_id=upload_id, case_id=case, sha256=sha, kind=UploadKind.PDF,
                           size=1, received_at=datetime.now(UTC), status=UploadStatus.FACT_CREATED,
                           reason=None, dhash=dh, window=WINDOW, fact_id=None))  # fmt: skip
    return s


def parsed(dhash=0, **meta):
    return ParseResult(ok=True, kind=UploadKind.PDF, page_count=1, dhash=dhash, **meta)


def test_same_file_in_another_case_is_a_duplicate():
    s = store_with(("u1", "C1", SHA_A, 0), ("u2", "C2", SHA_A, 0))
    assert FactFlag.DUPLICATE in tamper_flags(parsed(), SHA_A, s, upload_id="u2")


def test_near_identical_image_is_a_duplicate_but_a_different_one_is_not():
    s = store_with(("u1", "C1", SHA_A, 0b1111), ("u2", "C2", SHA_B, 0))
    assert FactFlag.DUPLICATE in tamper_flags(parsed(dhash=0), SHA_B, s, upload_id="u2")  # 4 bits
    far = (1 << 20) - 1  # 20 bits differ
    s2 = store_with(("u1", "C1", SHA_A, far), ("u2", "C2", SHA_B, 0))
    assert tamper_flags(parsed(dhash=0), SHA_B, s2, upload_id="u2") == frozenset()


def test_an_upload_is_never_its_own_duplicate():
    s = store_with(("u1", "C1", SHA_A, 0))
    assert tamper_flags(parsed(), SHA_A, s, upload_id="u1") == frozenset()


def test_same_case_double_upload_is_duplicate():  # Review Focus 3
    s = store_with(("u1", "C1", SHA_A, 0), ("u2", "C1", SHA_A, 0))
    assert FactFlag.DUPLICATE in tamper_flags(parsed(), SHA_A, s, upload_id="u2")
    # the first upload's own check (made before u2 existed) found nothing
    assert tamper_flags(parsed(), SHA_A, store_with(("u1", "C1", SHA_A, 0)), upload_id="u1") == (
        frozenset()
    )


def test_editor_metadata_marks_edited():
    s = UploadStore()
    for meta in [
        {"producer": "Adobe Photoshop 25.0"},
        {"creator": "GIMP 2.10"},
        {"software": "Canva"},
        {"creation_date": "D:20261106210500+02'00'", "mod_date": "D:20261107090000+02'00'"},
    ]:
        assert FactFlag.EDITED in tamper_flags(parsed(**meta), SHA_A, s, upload_id="u1")
    clean = {"producer": "NileAir seed", "creation_date": "D:20261106210500+02'00'"}
    assert tamper_flags(parsed(**clean), SHA_A, s, upload_id="u1") == frozenset()


def test_sampling():
    assert sampled(lambda: 0.01) and not sampled(lambda: 0.5)


def test_a_rejected_earlier_attempt_is_not_a_duplicate():
    s = store_with(("u1", "C1", SHA_A, 0), ("u2", "C1", SHA_A, 0))
    first = s.get("u1")
    first.status = UploadStatus.REJECTED  # e.g. refused for size, never became a fact
    s.update(first)
    assert FactFlag.DUPLICATE not in tamper_flags(parsed(), SHA_A, s, upload_id="u2")
