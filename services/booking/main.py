"""svc-booking entrypoint (R-01): ``uvicorn booking.main:app``. Owner: Mansour.

Over HTTP this service exposes only two things:

- ``GET /healthz``;
- ``POST /v1/ops-events``: signed flight-ops events from svc-opsfeed (C-21). The signature,
  not the network, is what makes an event trusted.

K3 itself is **not** exposed over HTTP. The gateway and the web app call it in process, as
they call retrieval (RG-16). An unauthenticated K3 endpoint on the backend network would let
any container there call ``issue_vouchers(approved=True)``. K3 goes behind HTTP only together
with a service identity (request R-M4 in the requests file).

Configuration comes only from K8: the seed file path, ``opsfeed_signing.pub`` and
``notify_caller_key`` (secrets requested from Rinal in R-M1/R-M2), and the notifier's URL.
A missing secret stops the service from starting.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from cryptography.hazmat.primitives.serialization import load_pem_public_key
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import dbkit
from booking.notify_client import NOTIFY_CALLER_SECRET, HttpNotifier
from booking.ops import OpsInbox
from booking.ops_pg import PostgresOpsState
from booking.pg_service import PostgresBookingService
from contracts.runtime import Service, read_secret
from intake.pg_stores import PostgresCaseFactsStore

OPS_PUBLIC_KEY_SECRET = "opsfeed_signing.pub"  # noqa: S105 (a file name)
SEED_FILE_ENV = "NILEAIR_SEED_FILE"
NOTIFY_URL_ENV = "NILEAIR_NOTIFY_URL"
MAX_EVENT_BYTES = 4096


def build() -> tuple[PostgresBookingService, OpsInbox]:
    """K3 on Postgres (8 Dec 2026): Mansour's tables, shared with every container that calls
    K3. The K7 fixtures are loaded once, into an empty database."""

    def booking_db():
        return dbkit.connect(Service.BOOKING)

    mailer = HttpNotifier(
        os.environ.get(NOTIFY_URL_ENV, "http://svc-notify:8000"), read_secret(NOTIFY_CALLER_SECRET)
    )
    service = PostgresBookingService(
        booking_db, facts=PostgresCaseFactsStore(booking_db), mailer=mailer
    )
    seed = Path(os.environ.get(SEED_FILE_ENV, "seed/fixtures_v0.json"))
    if seed.exists():
        service.seed(seed)  # no-op once bookings exist
    public_key = load_pem_public_key(read_secret(OPS_PUBLIC_KEY_SECRET).encode())
    # the inbox's state in Postgres: replays stay refused across restarts (RG-46), and
    # svc-staff lists and confirms the same held events (RG-45)
    state = PostgresOpsState(booking_db)
    return service, OpsInbox(public_key, service, state=state)  # type: ignore[arg-type]


def create_app(service: PostgresBookingService, inbox: OpsInbox) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.booking, app.state.ops = service, inbox

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    @app.post("/v1/ops-events")
    async def ops_event(request: Request) -> JSONResponse:
        body = await request.body()
        if len(body) > MAX_EVENT_BYTES:
            return JSONResponse({"outcome": "malformed"}, status_code=413)
        try:
            raw = json.loads(body)
        except ValueError:
            return JSONResponse({"outcome": "malformed"}, status_code=400)
        outcome = inbox.receive(raw if isinstance(raw, dict) else {})
        status = 202 if outcome.value in ("applied", "held_for_staff") else 400
        return JSONResponse({"outcome": outcome.value}, status_code=status)

    return app


def __getattr__(name: str):  # build only when uvicorn asks for ``app``, not on import
    if name == "app":
        return create_app(*build())
    raise AttributeError(name)
