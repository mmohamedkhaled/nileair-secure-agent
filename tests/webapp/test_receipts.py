"""The receipt upload route (RG-01): the session, never the browser, names the case."""

from datetime import UTC, date, datetime

from markupsafe import escape

from contracts.case_facts import FactFlag
from contracts.core_services import Booking, FlightStatus, Segment
from intake.models import DisruptionWindow, Reason, SubmitOutcome, UploadStatus
from llm_client.redaction import Redacted
from webapp.app import MAX_BODY_BYTES
from webapp.bookings import BookingContact
from webapp.receipts import (
    MAX_RECEIPT_BODY_BYTES,
    RECEIPT_MESSAGES,
    CoreServicesDisruptionWindows,
)

OMAR = BookingContact("omar.saleh@example.invalid", "Omar Saleh")  # as in conftest
WINDOW = DisruptionWindow(date(2026, 11, 6), date(2026, 11, 8))  # as in conftest


def shown(key, page):
    return str(escape(RECEIPT_MESSAGES[key])) in page  # the page escapes every message


def upload(web, content=b"%PDF-1.4 x", token=True, extra=None):
    q = f"?csrf_token={web.csrf_token()}" if token else ""
    return web.client.post(
        f"/receipts{q}",
        files={"receipt": ("r.pdf", content, "application/pdf")},
        data=extra or {},
    )


def test_upload_uses_the_session_case_not_the_form(web):
    web.login()
    r = upload(web, extra={"case_id": "CASE-SOMEONE-ELSE"})
    call = web.receipts.calls[-1]
    assert r.status_code == 200 and call.case_id == "CASE-NA417-01" and call.window == WINDOW
    assert call.content == b"%PDF-1.4 x" and call.known["LAY417"] == Redacted.PNR
    assert shown("received", r.text)


def test_qa_sessions_and_guests_cannot_upload(web):
    assert upload(web).status_code == 403  # not logged in
    web.login(pnr="OMR123", contact=OMAR)
    assert upload(web).status_code == 403  # Q&A mode: no case
    assert web.receipts.calls == []


def test_the_anti_forgery_token_is_required(web):
    web.login()
    assert upload(web, token=False).status_code == 403
    assert web.receipts.calls == []


def test_oversized_bodies_are_refused_unread(web):
    web.login()
    assert upload(web, content=b"x" * MAX_RECEIPT_BODY_BYTES).status_code == 413
    assert web.receipts.calls == []


def test_other_routes_keep_the_16_kb_limit(web):
    web.login()
    r = web.post("/chat", {"message": "x" * (MAX_BODY_BYTES + 100)})
    assert r.status_code == 413


def test_no_window_means_try_later(web):
    web.login()
    web.windows.windows.clear()
    r = upload(web)
    assert r.status_code == 503 and shown("unavailable", r.text)
    assert web.receipts.calls == []


def test_outcomes_show_fixed_messages(web):
    web.login()
    web.receipts.outcome = SubmitOutcome(UploadStatus.REJECTED, "U1", Reason.TOO_LARGE)
    r = upload(web)
    assert r.status_code == 400 and shown("too_large", r.text)
    web.receipts.outcome = SubmitOutcome(
        UploadStatus.FACT_CREATED, "U2", None, "F2", frozenset({FactFlag.HIDDEN_TEXT})
    )
    assert shown("review", upload(web).text)
    web.receipts.outcome = SubmitOutcome(UploadStatus.NEEDS_REVIEW, "U3", Reason.UNREADABLE)
    assert shown("review", upload(web).text)


def test_parser_unavailable_tells_the_passenger_to_try_again(web):
    """R-05a: the sandbox did not answer; it is not the file's fault, so say so."""
    web.login()
    web.receipts.outcome = SubmitOutcome(UploadStatus.REJECTED, "U4", Reason.PARSER_UNAVAILABLE)
    r = upload(web)
    assert RECEIPT_MESSAGES["parser_unavailable"] == (
        "We couldn't check your receipt just now. Please try again in a few minutes."
    )
    assert shown("parser_unavailable", r.text) and not shown("unparseable", r.text)


def test_the_form_shows_only_in_action_mode(web):
    web.login()
    assert 'action="/receipts?csrf_token=' in web.client.get("/chat").text
    web.post("/logout", {})
    web.login(pnr="OMR123", contact=OMAR)
    assert "/receipts" not in web.client.get("/chat").text


class FakeCore:
    def __init__(self, segments=None, fail=False):
        self.segments, self.fail = segments or [], fail

    def get_booking(self, pnr):
        if self.fail:
            raise RuntimeError("K3 down")
        return Booking(
            pnr=pnr,
            passenger_name="Layla Haddad",
            email="l@example.invalid",
            segments=self.segments,
            ticketed_at=datetime(2026, 10, 20, tzinfo=UTC),
        )


def segment(status, day):
    return Segment(
        flight_id=f"NA417-{day:%Y%m%d}",
        flight_number="NA-417",
        origin="CAI",
        destination="LHR",
        departs_at=datetime(day.year, day.month, day.day, 9, 40, tzinfo=UTC),
        cabin="economy",
        status=status,
    )


def test_disruption_window_from_k3():
    cancelled = FakeCore(
        [
            segment(FlightStatus.SCHEDULED, date(2026, 11, 1)),
            segment(FlightStatus.CANCELLED, date(2026, 11, 6)),
        ]
    )
    assert CoreServicesDisruptionWindows(cancelled).window_for("LAY417") == DisruptionWindow(
        date(2026, 11, 6), date(2026, 11, 8)
    )
    calm = FakeCore([segment(FlightStatus.SCHEDULED, date(2026, 11, 6))])
    assert CoreServicesDisruptionWindows(calm).window_for("LAY417") is None
    assert CoreServicesDisruptionWindows(FakeCore(fail=True)).window_for("LAY417") is None


def test_anonymous_uploads_are_refused_before_the_body_is_read(web):
    """I-6 (review): the session check must come before reading and parsing 2 MB."""
    token = web.csrf_token()  # an anonymous browser can get a device cookie and a token
    r = web.client.post(
        f"/receipts?csrf_token={token}",
        content=b"this is not a multipart body " * 1000,
        headers={"Content-Type": "multipart/form-data; boundary=nothing"},
    )
    assert r.status_code == 403 and shown("login_needed", r.text)
    assert web.receipts.calls == []
