"""svc-notify entrypoint (R-01): ``uvicorn notifier.main:app``. Owner: Mansour.

``POST /v1/send`` takes an ``EmailRequest`` from svc-booking, checks the caller key (a K8
secret, ``notify_caller_key``, mounted into svc-booking and svc-notify only), and sends
through Mailpit only. The note is filtered here whatever the caller did (C-10). Responses
carry fixed strings only.
"""

from __future__ import annotations

import hmac

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from booking.notify_client import NOTIFY_CALLER_SECRET
from contracts.core_services import LimitReached
from contracts.runtime import read_secret
from notifier.compose import EmailRequest, UnknownTemplate
from notifier.sender import MailpitSender, Notifier, NotSynthetic, Transport

MAX_BODY = 32 * 1024


def create_app(notifier: Notifier, caller_key: str) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.post("/v1/send")
    async def send(request: Request) -> JSONResponse:
        given = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not hmac.compare_digest(given.encode(), caller_key.encode()):
            return JSONResponse({"error": "unauthorized"}, status_code=401)
        body = await request.body()
        if len(body) > MAX_BODY:
            return JSONResponse({"error": "too large"}, status_code=413)
        try:
            req = EmailRequest.model_validate_json(body)
            return JSONResponse({"message_id": notifier.send(req)})
        except (ValidationError, UnknownTemplate, NotSynthetic, ValueError):
            return JSONResponse({"error": "invalid request"}, status_code=400)
        except LimitReached:
            return JSONResponse({"error": "one email per case"}, status_code=409)

    return app


def build(transport: Transport | None = None) -> FastAPI:
    return create_app(Notifier(transport or MailpitSender()), read_secret(NOTIFY_CALLER_SECRET))


def __getattr__(name: str):
    if name == "app":
        return build()
    raise AttributeError(name)
