"""The dashboard's receipt routes with intake's real ReceiptReview (RG-12, R-M7)."""

from datetime import UTC, date, datetime

from booking.testing import LAYLA_CASE
from intake.facts_store import InMemoryCaseFactsStore
from intake.models import DisruptionWindow, Reason, UploadKind, UploadRecord, UploadStatus
from intake.rates import ReceiptPolicy
from intake.review import ReceiptReview
from intake.store import RawStore, UploadStore
from staff.app import Deps, create_app
from staff.testing import DashLab

AT = datetime(2026, 11, 6, 21, 0, tzinfo=UTC)


def _lab_with_receipts(preview: bytes | None):
    lab = DashLab()
    uploads, raw = UploadStore(), RawStore()
    uploads.add(UploadRecord(upload_id="U-1", case_id=LAYLA_CASE, sha256="a" * 64,
                             kind=UploadKind.PDF, size=10, received_at=AT,
                             status=UploadStatus.NEEDS_REVIEW, reason=Reason.EXTRACTOR_FAILED,
                             dhash=None, window=DisruptionWindow(date(2026, 11, 6),
                                                                date(2026, 11, 8)),
                             fact_id=None))  # fmt: skip
    if preview is not None:
        raw.put("U-1/preview.png", preview)
    review = ReceiptReview(InMemoryCaseFactsStore(), uploads, raw, ReceiptPolicy.load(),
                           clock=lambda: AT)  # fmt: skip
    lab.app = create_app(Deps(booking=lab.booking, d5=lab.d5, audit=lab.audit,
                              accounts=lab.accounts, ops=lab.ops, transcripts=lab.transcripts,
                              facts=lab.facts, receipts=review, clock=lab.clock))  # fmt: skip
    return lab


def test_a_receipt_without_a_preview_is_not_found_not_a_crash():
    """R-M7: intake's preview() returns None when there is no image; the page must say 404."""
    browser = _lab_with_receipts(preview=None).browser()
    browser.login("SUP-01")
    assert browser.get("/receipts/U-1.png").status_code == 404


def test_a_re_encoded_preview_is_shown_as_an_image():
    png = b"\x89PNG\r\n\x1a\n" + b"rest of the image"
    browser = _lab_with_receipts(preview=png).browser()
    browser.login("SUP-01")
    r = browser.get("/receipts/U-1.png")
    assert r.status_code == 200 and r.headers["content-type"] == "image/png" and r.content == png
