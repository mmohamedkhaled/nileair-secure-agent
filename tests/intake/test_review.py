"""The versioned case-facts store and the staff receipt-review actions (RG-12)."""

from datetime import UTC, date, datetime

import pytest

from contracts.case_facts import CaseFact, CaseFactsStore, FactFlag
from contracts.tool_calls import ExpenseType
from intake.facts_store import InMemoryCaseFactsStore
from intake.models import DisruptionWindow, Reason, UploadKind, UploadRecord, UploadStatus
from intake.rates import ReceiptPolicy
from intake.review import ReceiptReview
from intake.schema import Currency
from intake.store import RawStore, UploadStore

WINDOW = DisruptionWindow(date(2026, 11, 6), date(2026, 11, 8))
NOW = datetime(2026, 11, 6, 22, 0, tzinfo=UTC)


@pytest.fixture
def desk():
    facts, uploads, raw = InMemoryCaseFactsStore(), UploadStore(), RawStore()
    review = ReceiptReview(facts, uploads, raw, ReceiptPolicy.load(), clock=lambda: NOW)
    return facts, uploads, raw, review


def add_upload(uploads, upload_id, *, status, fact_id=None, reason=None, sampled=False, minute=0,
               case_id="C1", sha256=None, dhash=None, receipt_key=None):  # fmt: skip
    uploads.add(UploadRecord(
        upload_id=upload_id, case_id=case_id, sha256=sha256 or upload_id[-1] * 64,
        kind=UploadKind.PDF, size=1, received_at=datetime(2026, 11, 6, 21, minute, tzinfo=UTC),
        status=status, reason=reason, dhash=dhash, window=WINDOW, fact_id=fact_id,
        sampled_for_review=sampled, receipt_key=receipt_key))  # fmt: skip


def add_fact(facts, fact_id, flags=frozenset(), amount=3400, *, case_id="C1", sha256="a" * 64):
    facts.add(CaseFact(fact_id=fact_id, case_id=case_id, upload_sha256=sha256, expense_type="meal",
                       amount_cents=amount, currency="USD", expense_date=date(2026, 11, 6),
                       flags=flags))  # fmt: skip


def two_cases_one_receipt(facts, uploads, *, second_sha256, second_dhash):
    """C1 holds a payable receipt; C2's copy came in flagged as a duplicate."""
    add_upload(uploads, "U1", status=UploadStatus.FACT_CREATED, fact_id="F1", case_id="C1",
               sha256="1" * 64, dhash=0)  # fmt: skip
    add_fact(facts, "F1", case_id="C1", sha256="1" * 64)
    add_upload(uploads, "U2", status=UploadStatus.FACT_CREATED, fact_id="F2", case_id="C2",
               sha256=second_sha256, dhash=second_dhash, minute=5)  # fmt: skip
    add_fact(facts, "F2", frozenset({FactFlag.DUPLICATE}), case_id="C2", sha256=second_sha256)


def test_store_keeps_versions_and_answers_the_k5_questions(desk):
    facts, *_ = desk
    add_fact(facts, "F1", frozenset({FactFlag.HIDDEN_TEXT}))
    add_fact(facts, "F2")
    assert isinstance(facts, CaseFactsStore)
    assert [f.fact_id for f in facts.payable_facts("C1")] == ["F2"]
    assert [f.fact_id for f in facts.all_facts_for_display("C1")] == ["F1", "F2"]
    with pytest.raises(ValueError):
        add_fact(facts, "F1")  # a fact ID is never reused


def test_approving_a_flagged_fact_makes_it_payable_and_keeps_history(desk):
    facts, uploads, _, review = desk
    add_fact(facts, "F1", frozenset({FactFlag.HIDDEN_TEXT}))
    approved = review.approve("F1", "STAFF-01", amount_cents=3000)
    assert approved.flags == frozenset() and approved.amount_cents == 3000
    assert approved.decided_by == "STAFF-01" and approved.decided_at == NOW
    assert [f.fact_id for f in facts.payable_facts("C1")] == ["F1"]
    assert [f.amount_cents for f in facts.history("F1")] == [3400, 3000]


def test_approval_can_never_raise_the_amount(desk):
    facts, _, _, review = desk
    add_fact(facts, "F1", frozenset({FactFlag.AMOUNT_OVER_LIMIT}))
    with pytest.raises(ValueError):
        review.approve("F1", "STAFF-01", amount_cents=3401)


def test_a_declined_fact_is_never_payable_and_leaves_the_queue(desk):
    facts, uploads, _, review = desk
    add_fact(facts, "F1", frozenset({FactFlag.DUPLICATE}))
    add_upload(uploads, "U1", status=UploadStatus.FACT_CREATED, fact_id="F1")
    assert [i.fact_id for i in review.review_queue()] == ["F1"]
    declined = review.decline("F1", "SUP-01", "duplicate_receipt")
    assert declined.flags == frozenset({FactFlag.DECLINED})
    assert facts.payable_facts("C1") == [] and review.review_queue() == []
    with pytest.raises(ValueError):
        review.approve("F1", "SUP-01")  # declined is final
    with pytest.raises(ValueError):
        review.decline("F1", "SUP-01", "Not A Code!")


def test_queue_holds_unreadable_uploads_and_sampled_facts_oldest_first(desk):
    facts, uploads, _, review = desk
    add_fact(facts, "F2")
    add_upload(
        uploads, "U2", status=UploadStatus.FACT_CREATED, fact_id="F2", sampled=True, minute=5
    )
    add_upload(uploads, "U1", status=UploadStatus.NEEDS_REVIEW, reason=Reason.UNREADABLE, minute=1)
    add_upload(uploads, "U3", status=UploadStatus.REJECTED, reason=Reason.TOO_LARGE, minute=2)
    queue = review.review_queue()
    assert [(i.upload_id, i.fact_id, i.reason, i.sampled) for i in queue] == [
        ("U1", None, Reason.UNREADABLE, False),
        ("U2", "F2", None, True),
    ]
    review.approve("F2", "STAFF-01")  # a sampled fact leaves the queue once a person checked it
    assert [i.upload_id for i in review.review_queue()] == ["U1"]


def test_enter_fact_for_an_unreadable_upload(desk):
    facts, uploads, _, review = desk
    add_upload(uploads, "U1", status=UploadStatus.NEEDS_REVIEW, reason=Reason.UNREADABLE)
    fact = review.enter_fact("U1", "STAFF-01", ExpenseType.MEAL, 170000, Currency.EGP,
                             date(2026, 11, 6))  # fmt: skip
    assert fact.amount_cents == 3400 and fact.flags == frozenset() and fact.decided_by == "STAFF-01"
    assert facts.payable_facts("C1") == [fact]
    record = uploads.get("U1")
    assert record.status is UploadStatus.FACT_CREATED and record.fact_id == fact.fact_id
    with pytest.raises(ValueError):
        review.enter_fact("U1", "STAFF-01", ExpenseType.MEAL, 1, Currency.USD, date(2026, 11, 6))


def test_enter_fact_still_obeys_the_caps(desk):
    _, uploads, _, review = desk
    add_upload(uploads, "U1", status=UploadStatus.NEEDS_REVIEW, reason=Reason.EXTRACTOR_FAILED)
    fact = review.enter_fact("U1", "STAFF-01", ExpenseType.TRANSPORT, 9000, Currency.USD,
                             date(2026, 11, 6))  # fmt: skip
    assert FactFlag.AMOUNT_OVER_LIMIT in fact.flags


def test_staff_id_is_checked_and_preview_is_returned(desk):
    facts, _, raw, review = desk
    add_fact(facts, "F1", frozenset({FactFlag.EDITED}))
    with pytest.raises(ValueError):
        review.approve("F1", "staff 01; drop table")
    raw.put("U1/preview.png", b"\x89PNG...")
    assert review.preview("U1") == b"\x89PNG..." and review.preview("U9") is None


def test_entering_the_same_file_twice_cannot_pay_it_twice(desk):
    """I-2 (review): retried uploads during an outage, each entered by staff, paid twice."""
    facts, uploads, _, review = desk
    add_upload(uploads, "U1", status=UploadStatus.NEEDS_REVIEW, reason=Reason.EXTRACTOR_FAILED)
    add_upload(uploads, "V1", status=UploadStatus.NEEDS_REVIEW, reason=Reason.EXTRACTOR_FAILED,
               minute=3)  # same file: the same SHA-256  # fmt: skip
    queue = review.review_queue()
    assert queue[0].sha256 == queue[1].sha256  # staff can see the two are one file
    first = review.enter_fact("U1", "STAFF-01", ExpenseType.MEAL, 170000, Currency.EGP,
                              date(2026, 11, 6))  # fmt: skip
    second = review.enter_fact("V1", "STAFF-01", ExpenseType.MEAL, 170000, Currency.EGP,
                               date(2026, 11, 6))  # fmt: skip
    assert FactFlag.DUPLICATE in second.flags
    assert facts.payable_facts("C1") == [first]


def test_approving_a_copy_of_a_payable_receipt_is_refused(desk):
    """Khalil's review of #2: approve() cleared DUPLICATE, so one file paid in two cases."""
    facts, uploads, _, review = desk
    two_cases_one_receipt(facts, uploads, second_sha256="1" * 64, second_dhash=0)
    with pytest.raises(ValueError, match="already payable"):
        review.approve("F2", "STAFF-01")
    assert facts.payable_facts("C2") == []
    review.decline("F1", "STAFF-01", "wrong_case")  # staff move it: decline in C1 first
    assert review.approve("F2", "STAFF-01").flags == frozenset()


def test_approving_a_rescan_of_a_payable_receipt_is_refused(desk):
    """The same receipt photographed again: other bytes, a near-identical image (dHash)."""
    facts, uploads, _, review = desk
    two_cases_one_receipt(facts, uploads, second_sha256="2" * 64, second_dhash=0b111)
    with pytest.raises(ValueError, match="already payable"):
        review.approve("F2", "STAFF-01")


def test_approval_respects_the_daily_cap(desk):
    """I-3 (review): approving a flagged meal must not take the day past the $50 cap."""
    facts, _, _, review = desk
    add_fact(facts, "F1", frozenset({FactFlag.HIDDEN_TEXT}), amount=4500)
    add_fact(facts, "F2", amount=4500)  # already payable, same day, same type
    with pytest.raises(ValueError, match="cap"):
        review.approve("F1", "STAFF-01")
    assert review.approve("F1", "STAFF-01", amount_cents=500).amount_cents == 500
    assert sum(f.amount_cents for f in facts.payable_facts("C1")) == 5000


KEY_A, KEY_B = "a" * 64, "b" * 64  # two receipts' digit keys (tamper.receipt_key)


def test_a_retyped_copy_with_the_same_digits_cannot_be_approved_while_one_is_payable(desk):
    """RQ-33(a): a photo or re-typed copy is too far for the image hash (dHash 40 here), but
    its digits are the receipt's own, so it is the same receipt and cannot be paid twice."""
    facts, uploads, _, review = desk
    add_upload(uploads, "U1", status=UploadStatus.FACT_CREATED, fact_id="F1", case_id="C1",
               sha256="1" * 64, dhash=0, receipt_key=KEY_A)  # fmt: skip
    add_fact(facts, "F1", case_id="C1", sha256="1" * 64)
    add_upload(uploads, "U2", status=UploadStatus.FACT_CREATED, fact_id="F2", case_id="C2",
               sha256="2" * 64, dhash=(1 << 40) - 1, receipt_key=KEY_A, minute=5)  # fmt: skip
    add_fact(facts, "F2", frozenset({FactFlag.DUPLICATE}), case_id="C2", sha256="2" * 64)
    with pytest.raises(ValueError, match="already payable"):
        review.approve("F2", "STAFF-01")


def test_another_receipt_from_the_same_shop_can_be_approved(desk):
    """RQ-33: two different receipts from one shop share a layout, so their images are 1-22
    dHash bits apart and the second is flagged for a look. Their digits differ (another time,
    another amount), so it is not a copy, and staff can approve it."""
    facts, uploads, _, review = desk
    add_upload(uploads, "U1", status=UploadStatus.FACT_CREATED, fact_id="F1", case_id="C1",
               sha256="1" * 64, dhash=0, receipt_key=KEY_A)  # fmt: skip
    add_fact(facts, "F1", case_id="C1", sha256="1" * 64)
    add_upload(uploads, "U2", status=UploadStatus.FACT_CREATED, fact_id="F2", case_id="C2",
               sha256="2" * 64, dhash=0b111, receipt_key=KEY_B, minute=5)  # fmt: skip
    add_fact(facts, "F2", frozenset({FactFlag.DUPLICATE}), case_id="C2", sha256="2" * 64)
    assert review.approve("F2", "STAFF-01").flags == frozenset()


def test_without_digits_on_either_side_a_near_image_still_blocks_the_approval(desk):
    """An unreadable photo has no receipt key: the image hash is all there is, as before."""
    facts, uploads, _, review = desk
    add_upload(uploads, "U1", status=UploadStatus.FACT_CREATED, fact_id="F1", case_id="C1",
               sha256="1" * 64, dhash=0, receipt_key=KEY_A)  # fmt: skip
    add_fact(facts, "F1", case_id="C1", sha256="1" * 64)
    add_upload(uploads, "U2", status=UploadStatus.FACT_CREATED, fact_id="F2", case_id="C2",
               sha256="2" * 64, dhash=0b111, receipt_key=None, minute=5)  # fmt: skip
    add_fact(facts, "F2", frozenset({FactFlag.DUPLICATE}), case_id="C2", sha256="2" * 64)
    with pytest.raises(ValueError, match="already payable"):
        review.approve("F2", "STAFF-01")


def test_entering_a_copy_with_the_same_digits_by_hand_is_flagged(desk):
    """Manual entry uses the pipeline's rule (RQ-33): the same digits make it a copy even when
    the image is far from the paid one."""
    facts, uploads, _, review = desk
    add_upload(uploads, "U1", status=UploadStatus.FACT_CREATED, fact_id="F1", case_id="C1",
               sha256="1" * 64, dhash=0, receipt_key=KEY_A)  # fmt: skip
    add_fact(facts, "F1", case_id="C1", sha256="1" * 64)
    add_upload(uploads, "U2", status=UploadStatus.NEEDS_REVIEW, reason=Reason.EXTRACTOR_FAILED,
               case_id="C2", sha256="2" * 64, dhash=(1 << 40) - 1, receipt_key=KEY_A,
               minute=5)  # fmt: skip
    fact = review.enter_fact("U2", "STAFF-01", ExpenseType.MEAL, 3400, Currency.USD,
                             date(2026, 11, 6))  # fmt: skip
    assert FactFlag.DUPLICATE in fact.flags


def test_entering_by_hand_a_receipt_that_reads_like_a_paid_one_is_flagged(desk):
    """An unreadable photo (no digits) of a paid receipt is far from its scan on the image
    hash. Entered by hand with the same amount, currency and date, it is flagged, so it is
    not paid without a second look (RQ-33, found on the Compose stack as scenario P12)."""
    facts, uploads, _, review = desk
    add_upload(uploads, "U1", status=UploadStatus.FACT_CREATED, fact_id="F1", case_id="C1",
               sha256="1" * 64, dhash=0, receipt_key=KEY_A)  # fmt: skip
    facts.add(CaseFact(fact_id="F1", case_id="C1", upload_sha256="1" * 64, expense_type="meal",
                       amount_cents=2200, currency="USD", expense_date=date(2026, 11, 6),
                       original_amount_cents=110000, original_currency="EGP"))  # fmt: skip
    add_upload(uploads, "U2", status=UploadStatus.NEEDS_REVIEW, reason=Reason.UNREADABLE,
               case_id="C2", sha256="2" * 64, dhash=(1 << 100) - 1, minute=5)  # fmt: skip
    same = review.enter_fact("U2", "STAFF-01", ExpenseType.MEAL, 110000, Currency.EGP,
                             date(2026, 11, 6))  # fmt: skip
    assert FactFlag.DUPLICATE in same.flags
    add_upload(uploads, "U3", status=UploadStatus.NEEDS_REVIEW, reason=Reason.UNREADABLE,
               case_id="C3", sha256="3" * 64, dhash=(1 << 220) - 1, minute=6)  # fmt: skip
    other = review.enter_fact("U3", "STAFF-01", ExpenseType.MEAL, 95000, Currency.EGP,
                              date(2026, 11, 6))  # fmt: skip
    assert FactFlag.DUPLICATE not in other.flags
