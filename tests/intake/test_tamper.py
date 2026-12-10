"""C-34, T-28: duplicates across cases (exact or near-identical) and editor metadata."""

from datetime import UTC, date, datetime

from contracts.case_facts import FactFlag
from intake.models import DisruptionWindow, UploadKind, UploadRecord, UploadStatus
from intake.parser.result import ParseResult
from intake.store import UploadStore
from intake.tamper import ReceiptId, looks_alike, receipt_key, same_receipt, sampled, tamper_flags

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
    far = (1 << 40) - 1  # 40 bits differ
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


RECEIPT = "Lotus Cafe\nDate: 2026-11-06 13:10\nDinner set menu\nTotal EGP 1 700.00"


def test_the_receipt_key_keeps_the_digits_and_drops_fonts_spacing_and_script():
    """RQ-33: a re-typed or re-photographed copy reads the same digits in a new layout."""
    key = receipt_key(RECEIPT)
    assert key is not None and len(key) == 64
    assert receipt_key("Lotus Cafe\n2026-11-06  13:10\nTotal: EGP 1,700.00") == key
    assert receipt_key("مقهى لوتس ٢٠٢٦-١١-٠٦ ١٣:١٠ الإجمالي ١٬٧٠٠٫٠٠ ج.م") == key  # Eastern Arabic
    assert receipt_key(RECEIPT.replace("13:10", "13:11")) != key  # another receipt
    assert receipt_key(RECEIPT.replace("1 700.00", "1 750.00")) != key
    assert receipt_key(RECEIPT.replace("Lotus Cafe", "Lotus Cafe, Gate 7")) != key  # digits count


def test_the_receipt_key_reads_an_o_or_an_l_among_digits_as_the_digit_ocr_misread():
    """Round 3 (10 Dec): OCR read a PDF's "A-3B0E30" as "A-3BOE30" and its photo's
    correctly, so the photo copy got another key (1 of 30 receipts)."""

    def key(number: str) -> str | None:
        return receipt_key(f"Receipt No. {number}\n{RECEIPT}")

    assert key("A-3BOE30") == key("A-3B0E30")
    assert key("A-3BoE30") == key("A-3B0E30")
    assert key("INV-10I7") == key("INV-l0l7") == key("INV-1017")
    assert key("A-3BOE30") != key("A-3B8E30")  # a real other digit is another receipt
    assert receipt_key(f"{RECEIPT}\nLOTUS OIL") == receipt_key(RECEIPT)  # words keep their letters


def test_too_few_digits_give_no_key():
    assert receipt_key("Cairo Taxi Co\nFare 300.00") is None  # 5 digits
    assert receipt_key("") is None


def test_a_copy_is_the_same_file_or_the_same_digits_and_a_near_image_only_looks_alike():
    paid = ReceiptId(SHA_A, "k" * 64, 0)
    retyped = ReceiptId(SHA_B, "k" * 64, (1 << 60) - 1)  # 60 bits away: no image match
    same_shop = ReceiptId(SHA_B, "m" * 64, 0b1111)  # 4 bits away, other digits
    unreadable = ReceiptId(SHA_B, None, 0b1111)  # no digits to compare
    assert same_receipt(paid, retyped) and looks_alike(paid, retyped, same_reading=False)
    assert same_receipt(paid, unreadable)  # the image hash decides, as before RQ-33
    # one shop's layout, other digits: another receipt, unless it also reads the same
    assert not same_receipt(paid, same_shop)
    assert not looks_alike(paid, same_shop, same_reading=False)
    assert looks_alike(paid, same_shop, same_reading=True)  # a copy with a misread digit
    assert not looks_alike(paid, ReceiptId(SHA_B, "m" * 64, (1 << 60) - 1), same_reading=True)


def test_the_same_digits_in_another_case_are_a_duplicate_even_with_a_far_image():
    s = store_with(("u1", "C1", SHA_A, 0))
    s.update(s.get("u1").model_copy(update={"receipt_key": "k" * 64}))
    far = parsed(dhash=(1 << 60) - 1)
    assert FactFlag.DUPLICATE in tamper_flags(far, SHA_B, s, upload_id="u2", receipt_key="k" * 64)
    assert tamper_flags(far, SHA_B, s, upload_id="u2", receipt_key="m" * 64) == frozenset()
