"""svc-intake's HTTP app (R-01): the web app's receipt door, partner uploads and a health check.

    GET  /healthz
    POST /v1/receipts         internal, for svc-webapp only (caller key); JSON, see wire.py
    POST /v1/partner-uploads  partners (C-26); see api.py

The receipt door is internal: the web app has already checked the passenger's session and
anti-forgery token, and it names the case and window from that session (RG-01). Intake
trusts only the caller key, which K8 mounts into svc-webapp and svc-intake alone, so no
other container on the backend network can attach a receipt to a case. The key is compared
in constant time, and a missing or wrong key gets 401 with no hint. The size is checked
from Content-Length before the body is read, and again after.
"""

from __future__ import annotations

import hmac
from typing import Protocol

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from intake.api import create_partner_app
from intake.models import DisruptionWindow, SubmitOutcome
from intake.partners import PartnerKeyStore, PartnerUploads
from intake.wire import ReceiptRequest, encode_outcome
from llm_client.redaction import Redacted

# A 2 MB receipt is 2.7 MB as base64, plus the small JSON around it.
MAX_RECEIPT_REQUEST_BYTES = 3 * 1024 * 1024
_HEADERS = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}


class ReceiptSubmitter(Protocol):
    def submit_receipt(
        self,
        case_id: str,
        window: DisruptionWindow,
        content: bytes,
        known: dict[str, Redacted] | None,
    ) -> SubmitOutcome: ...


def _reply(status: int, body: dict) -> Response:
    return JSONResponse(body, status_code=status, headers=_HEADERS)


def create_intake_app(
    *,
    pipeline: ReceiptSubmitter,
    caller_key: str,
    partner_uploads: PartnerUploads | None = None,
    partner_keys: PartnerKeyStore | None = None,
) -> FastAPI:
    if partner_uploads is not None and partner_keys is not None:
        app = create_partner_app(uploads=partner_uploads, keys=partner_keys)
    else:  # no embedding model in this container: refuse uploads rather than index badly
        app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

        @app.post("/v1/partner-uploads")
        def partner_uploads_unavailable() -> Response:
            return _reply(503, {"error": "partner_uploads_unavailable"})

    expected = caller_key.encode()

    @app.get("/healthz")
    async def healthz() -> dict:
        return {"ok": True}

    @app.post("/v1/receipts")
    async def receipts(request: Request) -> Response:
        auth = request.headers.get("authorization", "")
        given = auth[7:] if auth.startswith("Bearer ") else ""
        if not hmac.compare_digest(given.encode(), expected):
            return _reply(401, {"error": "unauthorized"})
        length = request.headers.get("content-length", "")
        if not length.isdigit() or int(length) > MAX_RECEIPT_REQUEST_BYTES:
            return _reply(413, {"error": "too_large"})
        raw = await request.body()
        if len(raw) > MAX_RECEIPT_REQUEST_BYTES:
            return _reply(413, {"error": "too_large"})
        try:
            req = ReceiptRequest.model_validate_json(raw)
            window, content = req.disruption_window(), req.file()
        except (ValidationError, ValueError):
            return _reply(422, {"error": "bad_request"})
        outcome = await run_in_threadpool(
            pipeline.submit_receipt, req.case_id, window, content, req.known
        )
        return _reply(200, encode_outcome(outcome))

    return app
