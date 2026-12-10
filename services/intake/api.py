"""The partner upload endpoint (C-26): a small FastAPI app, separate from the passenger web app.

    POST /v1/partner-uploads
    Authorization: Bearer <partner key>
    Content-Type: application/pdf | text/csv
    <the file as the raw body>

Checks, cheapest first: the key (401, no hint; 429 instead once this address has sent 10 wrong
keys in 10 minutes, but a valid key always passes, since partners may share an address), a
valid key whose partner the seed no longer lists (403, RQ-32(a)), the declared size before
anything is read (413), the type (415). Then the partner pipeline replaces that partner's
chunks (200), or refuses with a reason code (422).
"""

from __future__ import annotations

import logging
import time
from collections import defaultdict, deque
from collections.abc import Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from intake.limits import PARTNER_MAX_BYTES
from intake.models import UploadKind
from intake.partners import PartnerKeyStore, PartnerUploads

logger = logging.getLogger(__name__)

MAX_FAILED_AUTH = 10
FAILED_AUTH_WINDOW_SECONDS = 600
_KINDS = {"application/pdf": UploadKind.PDF, "text/csv": UploadKind.CSV}
_HEADERS = {"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"}


def create_partner_app(*, uploads: PartnerUploads, keys: PartnerKeyStore,
                       clock: Callable[[], float] = time.time) -> FastAPI:  # fmt: skip
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    failures: dict[str, deque[float]] = defaultdict(deque)

    def reply(status: int, body: dict) -> Response:
        return JSONResponse(body, status_code=status, headers=_HEADERS)

    def locked(ip: str) -> bool:
        window = failures[ip]
        while window and clock() - window[0] >= FAILED_AUTH_WINDOW_SECONDS:
            window.popleft()
        if not window:
            failures.pop(ip, None)
            return False
        return len(window) >= MAX_FAILED_AUTH

    @app.post("/v1/partner-uploads")
    async def partner_upload(request: Request) -> Response:
        ip = request.client.host if request.client else "unknown"
        auth = request.headers.get("authorization", "")
        key = auth[7:] if auth.startswith("Bearer ") else ""
        partner_id = keys.partner_for(key)  # first: a valid key is never locked out
        if partner_id is None:
            if locked(ip):
                return reply(429, {"error": "too_many_attempts"})
            failures[ip].append(clock())
            return reply(401, {"error": "unauthorized"})
        if partner_id not in uploads.partner_ids:  # a real key for a partner the seed dropped:
            logger.warning("intake.partner_not_listed partner=%s", partner_id)  # RQ-32(a)
            return reply(403, {"error": "forbidden"})  # not a guess, so no lockout count
        length = request.headers.get("content-length", "")
        if not length.isdigit() or int(length) > PARTNER_MAX_BYTES:
            return reply(413, {"error": "too_large"})
        kind = _KINDS.get(request.headers.get("content-type", "").split(";")[0].strip().lower())
        if kind is None:
            return reply(415, {"error": "unsupported_type"})
        body = await request.body()
        if len(body) > PARTNER_MAX_BYTES:
            return reply(413, {"error": "too_large"})
        outcome = await run_in_threadpool(uploads.upload, partner_id, body, kind)
        if outcome.accepted:
            return reply(200, {"accepted": True, "chunks": outcome.chunks})
        return reply(422, {"accepted": False, "reason": str(outcome.reason)})

    return app
