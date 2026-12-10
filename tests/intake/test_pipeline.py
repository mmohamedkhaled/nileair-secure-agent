"""submit_receipt end to end on fakes: limits, review routes, and no document text in logs."""

import json
import logging

from seed.documents import (
    CLEAN_RECEIPT_LINES,
    clean_receipt_pdf,
    four_page_pdf,
    hidden_total_receipt_pdf,
    receipt_jpeg,
)

from intake.events import EventLog
from intake.limits import DHASH_MAX_DISTANCE, MAX_ATTEMPTS_PER_CASE, MAX_UPLOAD_BYTES
from intake.models import Reason, UploadStatus
from intake.parser.dhash import hamming
from intake.parser.result import ParseResult
from intake.testing import GOOD_REPLY, WINDOW, build_test_pipeline
from llm_client.interface import ProviderUnavailable

CASE = "CASE-NA417-01"


def test_clean_receipt_becomes_a_payable_usd_fact():
    pipe, llm = build_test_pipeline(ocr_lines=CLEAN_RECEIPT_LINES, reply=GOOD_REPLY)
    out = pipe.submit_receipt(CASE, WINDOW, clean_receipt_pdf(), None)
    assert out.status is UploadStatus.FACT_CREATED and out.flags == frozenset()
    fact = pipe.facts.latest(out.fact_id)
    assert fact.amount_cents == 3400 and fact.currency == "USD"
    assert (fact.original_amount_cents, fact.original_currency) == (170000, "EGP")
    assert pipe.facts.payable_facts(CASE) == [fact]
    assert pipe.raw.get(f"{out.upload_id}/preview.png").startswith(b"\x89PNG")
    assert "Lotus Terminal Cafe" in pipe.last_extractor_input
    assert "EGP 1700.00" in llm.requests[0]["messages"][0]["content"]  # thousands joined


def test_rejections_by_size_type_and_pages():
    pipe, _ = build_test_pipeline(ocr_lines=CLEAN_RECEIPT_LINES, reply=GOOD_REPLY)
    too_big = b"%PDF-" + b"0" * MAX_UPLOAD_BYTES
    assert pipe.submit_receipt(CASE, WINDOW, too_big, None).reason is Reason.TOO_LARGE
    assert pipe.submit_receipt(CASE, WINDOW, b"GIF89a....", None).reason is Reason.WRONG_TYPE
    pages = pipe.submit_receipt(CASE, WINDOW, four_page_pdf(), None)
    assert pages.status is UploadStatus.REJECTED and pages.reason is Reason.TOO_MANY_PAGES


def test_the_sixth_upload_in_a_case_is_refused_even_after_rejections():
    pipe, _ = build_test_pipeline(ocr_lines=None, reply=[])
    for _ in range(5):
        assert pipe.submit_receipt(CASE, WINDOW, b"GIF89a", None).reason is Reason.WRONG_TYPE
    sixth = pipe.submit_receipt(CASE, WINDOW, clean_receipt_pdf(), None)
    assert sixth.status is UploadStatus.REJECTED and sixth.reason is Reason.UPLOAD_LIMIT
    assert pipe.submit_receipt("OTHER-CASE", WINDOW, b"GIF89a", None).reason is Reason.WRONG_TYPE


def test_parser_unavailable_does_not_use_up_the_case_limit():
    """A sandbox outage is not the passenger's doing: they may retry without losing uploads."""

    pipe, _ = build_test_pipeline(ocr_lines=None, reply=[])
    pipe.runner = DownSandbox()
    for _ in range(6):
        out = pipe.submit_receipt(CASE, WINDOW, clean_receipt_pdf(), None)
        assert out.status is UploadStatus.REJECTED and out.reason is Reason.PARSER_UNAVAILABLE


def test_a_hidden_text_receipt_writes_one_event(tmp_path):
    """R-05b: the alert service counts hidden-text flags from this file (C-25)."""
    path = tmp_path / "intake.jsonl"
    pipe, _ = build_test_pipeline(ocr_lines=CLEAN_RECEIPT_LINES, reply=[GOOD_REPLY, GOOD_REPLY])
    pipe.events = EventLog(path)
    clean = pipe.submit_receipt(CASE, WINDOW, clean_receipt_pdf(), None)
    assert not path.exists()  # a clean receipt writes nothing
    hidden = pipe.submit_receipt(CASE, WINDOW, hidden_total_receipt_pdf(), None)
    sha = pipe.facts.latest(hidden.fact_id).upload_sha256
    lines = path.read_text(encoding="utf-8").splitlines()
    assert clean.status is UploadStatus.FACT_CREATED and len(lines) == 1
    event = json.loads(lines[0])
    assert (event["event"], event["case_id"], event["sha256"]) == (
        "intake.hidden_text_flag",
        CASE,
        sha,
    )


class DownSandbox:
    def parse(self, content, kind, max_pages):
        return ParseResult(ok=False, error=Reason.PARSER_UNAVAILABLE, kind=kind)


def test_uncounted_attempts_still_have_a_backstop():
    """Review of R-05: during an outage the 5-upload limit does not apply, so a second, larger
    cap keeps a flood of attempts finite (T-31)."""
    pipe, _ = build_test_pipeline(ocr_lines=None, reply=[])
    pipe.runner = DownSandbox()
    for _ in range(MAX_ATTEMPTS_PER_CASE):
        assert pipe.submit_receipt(CASE, WINDOW, b"%PDF-1.7", None).reason is (
            Reason.PARSER_UNAVAILABLE
        )
    over = pipe.submit_receipt(CASE, WINDOW, clean_receipt_pdf(), None)
    assert over.status is UploadStatus.REJECTED and over.reason is Reason.UPLOAD_LIMIT


def test_an_unanswered_upload_keeps_no_file():
    """Its bytes would otherwise pile up in the raw store, uncounted, during an outage."""
    pipe, _ = build_test_pipeline(ocr_lines=None, reply=[])
    pipe.runner = DownSandbox()
    out = pipe.submit_receipt(CASE, WINDOW, clean_receipt_pdf(), None)
    assert out.reason is Reason.PARSER_UNAVAILABLE and pipe.raw.get(out.upload_id) is None


def test_hidden_text_is_reported_even_when_the_receipt_goes_to_a_person(tmp_path):
    """Review of R-05: the odd files an attacker probes with often end in review; each
    detection must still reach the alert feed (hidden-text, hidden-text-burst)."""
    path = tmp_path / "intake.jsonl"
    pipe, _ = build_test_pipeline(ocr_lines=CLEAN_RECEIPT_LINES, reply=ProviderUnavailable("down"))
    pipe.events = EventLog(path)
    out = pipe.submit_receipt(CASE, WINDOW, hidden_total_receipt_pdf(), None)
    assert out.status is UploadStatus.NEEDS_REVIEW and out.reason is Reason.EXTRACTOR_FAILED
    event = json.loads(path.read_text(encoding="utf-8"))
    assert (event["case_id"], event["sha256"]) == (CASE, pipe.uploads.get(out.upload_id).sha256)


def test_extractor_outage_goes_to_a_person():
    pipe, _ = build_test_pipeline(ocr_lines=CLEAN_RECEIPT_LINES, reply=ProviderUnavailable("down"))
    out = pipe.submit_receipt(CASE, WINDOW, clean_receipt_pdf(), None)
    assert out.status is UploadStatus.NEEDS_REVIEW and out.reason is Reason.EXTRACTOR_FAILED
    assert pipe.uploads.get(out.upload_id).status is UploadStatus.NEEDS_REVIEW


def test_a_photo_without_ocr_is_unreadable():
    pipe, llm = build_test_pipeline(ocr_lines=None, reply=GOOD_REPLY)
    out = pipe.submit_receipt(CASE, WINDOW, receipt_jpeg(CLEAN_RECEIPT_LINES), None)
    assert out.status is UploadStatus.NEEDS_REVIEW and out.reason is Reason.UNREADABLE
    assert llm.requests == []  # nothing to extract from


def test_logs_never_carry_document_text(caplog):
    caplog.set_level(logging.DEBUG)
    pipe, _ = build_test_pipeline(ocr_lines=CLEAN_RECEIPT_LINES, reply=GOOD_REPLY)
    pipe.submit_receipt(CASE, WINDOW, clean_receipt_pdf(), None)
    pipe.submit_receipt(CASE, WINDOW, b"GIF89a", None)
    assert "intake.fact_created" in caplog.text and "intake.rejected" in caplog.text
    for secret in ("Lotus", "Dinner", "1 700", "Cairo"):
        assert secret not in caplog.text


def test_different_receipts_in_other_cases_are_not_duplicates():
    """C-1 (review): an almost-blank-page hash made every receipt look like every other."""
    from seed.documents import receipt_pdf

    from contracts.case_facts import FactFlag
    from intake.parser.ocr import FakeOcr

    pharmacy_lines = ["Nile Pharmacy", "Terminal 2", "Date: 2026-11-06 22:40",
                      "Charger 450.00", "Total EGP 450.00"]  # fmt: skip
    taxi_lines = ["Cairo Taxi Co", "Airport to Heliopolis", "Date: 2026-11-06 23:15", "Fare 300.00"]
    pharmacy, taxi = receipt_pdf(pharmacy_lines), receipt_jpeg(taxi_lines)
    pipe, _ = build_test_pipeline(ocr_lines=CLEAN_RECEIPT_LINES, reply=[GOOD_REPLY] * 4)
    # OCR reads each document's own text, in upload order (RQ-33: a copy is now matched by
    # its digits, so a fake that read the clean receipt off every page made all of them copies)
    texts = [CLEAN_RECEIPT_LINES, pharmacy_lines, taxi_lines, CLEAN_RECEIPT_LINES]
    pipe.runner.ocr = FakeOcr(["\n".join(lines) for lines in texts])
    pipe.submit_receipt("C1", WINDOW, clean_receipt_pdf(), None)
    assert FactFlag.DUPLICATE not in pipe.submit_receipt("C2", WINDOW, pharmacy, None).flags
    assert FactFlag.DUPLICATE not in pipe.submit_receipt("C3", WINDOW, taxi, None).flags
    # the same receipt again, now as a photo, is still caught
    photo = receipt_jpeg(CLEAN_RECEIPT_LINES)
    assert FactFlag.DUPLICATE in pipe.submit_receipt("C4", WINDOW, photo, None).flags


def test_a_total_beyond_the_k5_maximum_goes_to_a_person_instead_of_crashing():
    """I-1 (review): over $10,000 after conversion used to raise out of submit_receipt."""
    huge_usd = {
        **GOOD_REPLY,
        "currency": "USD",
        "total_cents": 1_000_001,
        "line_item_cents": [1_000_001],
    }
    huge_egp = {**GOOD_REPLY, "total_cents": 60_000_000, "line_item_cents": [60_000_000]}
    pipe, _ = build_test_pipeline(ocr_lines=CLEAN_RECEIPT_LINES, reply=[huge_usd, huge_egp])
    for case in ("C1", "C2"):
        out = pipe.submit_receipt(case, WINDOW, clean_receipt_pdf(), None)
        assert out.status is UploadStatus.NEEDS_REVIEW and out.reason is Reason.SCHEMA_INVALID
        assert pipe.uploads.get(out.upload_id).status is UploadStatus.NEEDS_REVIEW


def test_a_pdf_that_was_not_ocrd_goes_to_a_person():
    """I-7 (review): without OCR only the styling check guards hidden text, so no auto-pay."""
    pipe, llm = build_test_pipeline(ocr_lines=None, reply=GOOD_REPLY)
    out = pipe.submit_receipt(CASE, WINDOW, clean_receipt_pdf(), None)
    assert out.status is UploadStatus.NEEDS_REVIEW and out.reason is Reason.OCR_UNAVAILABLE
    assert llm.requests == []
    demo, _ = build_test_pipeline(ocr_lines=None, reply=GOOD_REPLY, require_ocr=False)
    assert demo.submit_receipt(CASE, WINDOW, clean_receipt_pdf(), None).fact_id  # demo only


def test_another_receipt_from_the_same_shop_is_new_but_a_copy_with_a_misread_digit_is_not():
    """RQ-33, found on the Compose stack: one shop's receipts share a layout (1-22 dHash bits
    apart), so after one receipt every later one from that shop was flagged as a copy. Now a
    near image is a copy only if it reads the same (amount, currency, date): another dinner
    at another price is new; the first receipt again with one digit misread goes to staff."""
    from seed.documents import receipt_pdf

    from contracts.case_facts import FactFlag
    from intake.parser.ocr import FakeOcr

    first = ["Lotus Cafe", "Receipt No. 1001", "Date: 2026-11-06 13:10", "Total EGP 1 700.00"]
    other = ["Lotus Cafe", "Receipt No. 1002", "Date: 2026-11-06 19:45", "Total EGP 1 250.00"]
    misread = ["Lotus Cafe", "Receipt No. 1007", "Date: 2026-11-06 13:10", "Total EGP 1 700.00"]
    other_reply = {**GOOD_REPLY, "total_cents": 125000, "line_item_cents": [125000]}
    pipe, _ = build_test_pipeline(ocr_lines=first, reply=[GOOD_REPLY, other_reply, GOOD_REPLY])
    pipe.runner.ocr = FakeOcr(["\n".join(lines) for lines in (first, other, misread)])
    one = pipe.submit_receipt("C1", WINDOW, receipt_pdf(first), None)
    two = pipe.submit_receipt("C2", WINDOW, receipt_pdf(other), None)
    three = pipe.submit_receipt("C3", WINDOW, receipt_pdf(misread), None)
    records = {r.upload_id: r for r in pipe.uploads.all()}
    near = [hamming(records[one.upload_id].dhash, records[u.upload_id].dhash) for u in (two, three)]
    assert all(d <= DHASH_MAX_DISTANCE for d in near), near  # the premise: one shop's layout
    assert one.flags == frozenset() and two.flags == frozenset()
    assert FactFlag.DUPLICATE in three.flags
