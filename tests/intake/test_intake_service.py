"""svc-intake's internal receipt door and the web app's client (R-01, RG-01)."""

import base64
import urllib.parse
from datetime import date

import pytest
from fastapi.testclient import TestClient

from contracts.case_facts import FactFlag
from intake.client import HttpReceiptIntake
from intake.models import DisruptionWindow, Reason, SubmitOutcome, UploadStatus
from intake.service import MAX_RECEIPT_REQUEST_BYTES, create_intake_app
from llm_client.redaction import Redacted

KEY = "intake-caller-key-for-tests-0123456789abcd"
AUTH = {"Authorization": f"Bearer {KEY}"}
CASE = "CASE-NA417-01"
WINDOW = DisruptionWindow(date(2026, 11, 6), date(2026, 11, 8))
OUTCOME = SubmitOutcome(
    UploadStatus.FACT_CREATED, "U-1", None, "F-1", frozenset({FactFlag.HIDDEN_TEXT})
)
TRY_AGAIN = SubmitOutcome(UploadStatus.REJECTED, None, Reason.PARSER_UNAVAILABLE)


class RecordingPipeline:
    def __init__(self, outcome: SubmitOutcome) -> None:
        self.outcome, self.calls = outcome, []

    def submit_receipt(self, case_id, window, content, known):
        self.calls.append((case_id, window, content, known))
        return self.outcome


@pytest.fixture
def door():
    pipe = RecordingPipeline(OUTCOME)
    return TestClient(create_intake_app(pipeline=pipe, caller_key=KEY)), pipe


def body(content=b"%PDF-1.7 receipt", case_id=CASE, known=None, **extra):
    return {
        "case_id": case_id,
        "window": {"start": "2026-11-06", "end": "2026-11-08"},
        "known": known,
        "content": base64.b64encode(content).decode(),
        **extra,
    }


def via(test_client):
    """A client transport that hands the request to a TestClient instead of the network."""

    def send(request, timeout):
        path = urllib.parse.urlsplit(request.full_url).path
        r = test_client.request(
            request.get_method(), path, content=request.data, headers=dict(request.header_items())
        )
        return r.status_code, r.content

    return send


def test_health_and_no_api_explorer(door):
    client, _ = door
    assert client.get("/healthz").json() == {"ok": True}
    assert client.get("/docs").status_code == 404 and client.get("/openapi.json").status_code == 404


def test_a_receipt_needs_the_callers_key(door):
    client, pipe = door
    for headers in ({}, {"Authorization": "Bearer wrong"}, {"Authorization": f"Bearer {KEY}x"},
                    {"Authorization": KEY}):  # fmt: skip
        r = client.post("/v1/receipts", json=body(), headers=headers)
        assert r.status_code == 401 and r.json() == {"error": "unauthorized"}
    assert pipe.calls == []


def test_receipt_body_over_the_cap_is_refused(door):
    client, pipe = door
    r = client.post("/v1/receipts", content=b"x" * (MAX_RECEIPT_REQUEST_BYTES + 1), headers=AUTH)
    assert r.status_code == 413 and pipe.calls == []


@pytest.mark.parametrize(
    "bad",
    [
        body(case_id="../other-case"),
        {**body(), "content": "not base64 !!"},
        body(extra_field="x"),
        {**body(), "window": {"start": "2026-11-08", "end": "2026-11-06"}},
        body(known={"layla@example.invalid": "not a placeholder"}),
    ],
)
def test_malformed_receipt_requests_are_refused(door, bad):
    client, pipe = door
    r = client.post("/v1/receipts", json=bad, headers=AUTH)
    assert r.status_code == 422 and r.json() == {"error": "bad_request"} and pipe.calls == []


def test_the_door_passes_the_receipt_to_the_pipeline(door):
    client, pipe = door
    known = {"layla@example.invalid": "[REDACTED-EMAIL]"}
    r = client.post("/v1/receipts", json=body(known=known), headers=AUTH)
    assert r.status_code == 200
    expected = {"layla@example.invalid": Redacted.EMAIL}
    assert pipe.calls == [(CASE, WINDOW, b"%PDF-1.7 receipt", expected)]
    assert r.json() == {
        "status": "fact_created",
        "upload_id": "U-1",
        "reason": None,
        "fact_id": "F-1",
        "flags": ["hidden_text"],
    }


def test_the_web_apps_client_round_trip(door):
    client, pipe = door
    intake = HttpReceiptIntake("http://svc-intake:8000", KEY, send=via(client))
    out = intake.submit_receipt(CASE, WINDOW, b"%PDF-1.7 receipt", {"PNR123": Redacted.PNR})
    assert out == OUTCOME and pipe.calls[0][3] == {"PNR123": Redacted.PNR}


@pytest.mark.parametrize(
    "transport",
    [
        lambda request, timeout: (_ for _ in ()).throw(OSError("connection refused")),
        lambda request, timeout: (500, b"oops"),
        lambda request, timeout: (401, b'{"error": "unauthorized"}'),
        lambda request, timeout: (200, b"not json"),
        lambda request, timeout: (200, b'{"status": "paid", "upload_id": null}'),
    ],
)
def test_the_client_says_try_again_when_intake_fails(transport):
    intake = HttpReceiptIntake("http://svc-intake:8000", KEY, send=transport)
    assert intake.submit_receipt(CASE, WINDOW, b"%PDF-1.7", None) == TRY_AGAIN


def test_the_client_is_built_from_k8_settings(tmp_path, monkeypatch):
    (tmp_path / "intake_caller_key").write_text(KEY + "\n", encoding="utf-8")
    monkeypatch.setenv("NILEAIR_SECRETS_DIR", str(tmp_path))
    monkeypatch.setenv("NILEAIR_INTAKE_URL", "http://intake.internal:8000")
    intake = HttpReceiptIntake.from_env()
    assert intake.url == "http://intake.internal:8000/v1/receipts" and intake.caller_key == KEY


def test_the_client_only_speaks_http(tmp_path):
    with pytest.raises(ValueError):
        HttpReceiptIntake("file:///etc/passwd", KEY)


def test_partner_uploads_answer_503_when_disabled(door):
    client, _ = door
    r = client.post("/v1/partner-uploads", content=b"a,b\n", headers={"Content-Type": "text/csv"})
    assert r.status_code == 503 and r.json() == {"error": "partner_uploads_unavailable"}


def test_the_client_logs_why_intake_failed(caplog):
    """A wrong caller key must not look like a flaky parser in the logs (review of step 3)."""
    caplog.set_level("WARNING", logger="webapp")
    intake = HttpReceiptIntake("http://svc-intake:8000", KEY, send=lambda r, t: (401, b""))
    intake.submit_receipt(CASE, WINDOW, b"%PDF-1.7", None)
    assert "cause=http_401" in caplog.text and KEY not in caplog.text


def test_the_health_check_never_waits_for_receipt_work(door):
    """Receipts hold worker threads for up to ~70 s; /healthz must not queue behind them, or
    Compose would restart a busy service and lose its in-memory stores (review of step 3)."""
    import inspect

    client, _ = door
    endpoint = next(r.endpoint for r in client.app.routes if getattr(r, "path", "") == "/healthz")
    assert inspect.iscoroutinefunction(endpoint)  # runs on the event loop, not the thread pool
