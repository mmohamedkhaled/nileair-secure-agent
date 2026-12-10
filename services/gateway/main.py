"""svc-gateway entrypoint (R-01): ``uvicorn gateway.main:app``. Owner: Khalil.

Written 8 Dec 2026 on the Postgres branch. Everything comes from K8:

- the token public key (secret ``token_signing.pub``): the gateway only verifies (K1);
- the audit log (D6) and D5 in Postgres, as svc_gateway: insert-only audit rows, and no
  write access to decisions or the kill switch (R-03);
- case facts (D2) read as svc_gateway (TB-7a);
- policy search through svc-retrieval (``HttpRetrieval``, caller key ``retrieval_caller_key``);
- K3 in process, on the shared Postgres booking service (as svc_gateway, with the grants of
  Mansour's booking/sql/003, so the booking role's password stays in svc-booking, C-38),
  with receipts read from D2 and email through svc-notify (``notify_caller_key``);
- the MCP flight server in process behind its identity and pinned manifest (C-16), with the
  bookable flights as its inventory. Compose's separate svc-mcp is not used yet.
"""

from __future__ import annotations

import os

from fastapi import FastAPI

import dbkit
from booking.notify_client import NOTIFY_CALLER_SECRET, HttpNotifier
from booking.pg_service import PostgresBookingService
from contracts import token as k1
from contracts.runtime import Secret, Service, read_secret, secret_path
from gateway.app import create_app
from gateway.audit_pg import PostgresAuditLog
from gateway.d5_pg import PostgresD5
from gateway.gateway import Gateway
from intake.pg_stores import PostgresCaseFactsStore
from mcp_flights.pin import PINNED_MANIFEST_SHA256
from mcp_flights.server import FlightServer, McpFlightsClient
from retrieval.client import HttpRetrieval

NOTIFY_URL_ENV = "NILEAIR_NOTIFY_URL"


def build() -> FastAPI:
    def gateway_db():
        return dbkit.connect(Service.GATEWAY)

    core = PostgresBookingService(  # K3 in process, as svc_gateway (booking/sql/003, C-38)
        gateway_db,
        facts=PostgresCaseFactsStore(gateway_db),  # RG-08: K3 reads payable facts itself
        mailer=HttpNotifier(
            os.environ.get(NOTIFY_URL_ENV, "http://svc-notify:8000"),
            read_secret(NOTIFY_CALLER_SECRET),
        ),
    )
    identity = read_secret(Secret.MCP_GATEWAY_IDENTITY)
    inventory = [s.model_dump(mode="json") for s in core.bookable_flights()]
    server = FlightServer(inventory, core, identity)
    flights = McpFlightsClient(server, identity, PINNED_MANIFEST_SHA256)
    gateway = Gateway(
        k1.load_public_key(secret_path(Secret.TOKEN_SIGNING_PUB)),
        core,
        HttpRetrieval.from_env(),
        PostgresCaseFactsStore(gateway_db),
        flights,
        PostgresAuditLog(gateway_db),
        PostgresD5(gateway_db),
    )
    app = create_app(gateway)
    app.state.gateway = gateway
    return app


_app: FastAPI | None = None


def __getattr__(name: str) -> FastAPI:  # build only when uvicorn asks for ``app``, not on import
    global _app
    if name == "app":
        if _app is None:
            _app = build()
        return _app
    raise AttributeError(name)
