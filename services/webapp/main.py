"""svc-webapp entrypoint (R-01): ``uvicorn webapp.main:app``. Owner: Khaled.

Written 8 Dec 2026 on the Postgres branch. The web app hosts the agent harness in process
(RQ-28) and builds everything from K8:

- tokens minted with ``token_signing.key`` (only this container holds it, K1);
- the harness: the LLM client from its settings (``llm_client.factory``), the gateway over
  HTTP (``HttpGateway``), conversation memory in Postgres as svc_harness with one case per
  transaction (R-02);
- K3 in process, on the shared Postgres booking service (as svc_webapp): eligibility, the
  booking directory, rebooking confirmations with the session (R-M6a), the ledger (R-M6b),
  disruption windows for receipts;
- login-code emails through Mailpit; rate limits and the login backoff in Postgres
  (webapp_state), so a restart keeps them (T-1, T-36);
- receipts sent to svc-intake (``HttpReceiptIntake``, caller key ``intake_caller_key``).

Sessions stay in this process: each holds its K1 token, a credential kept out of any
database (C-30). ``NILEAIR_COOKIE_SECURE=0`` is for a local plain-HTTP run only.
"""

from __future__ import annotations

import os

from fastapi import FastAPI

import dbkit
from booking.pg_service import PostgresBookingService
from contracts.runtime import Service
from harness.gateway_client import HttpGateway
from harness.loop import Harness
from harness.memory_pg import PostgresConversationMemory
from intake.client import HttpReceiptIntake
from llm_client.factory import from_env as llm_from_env
from webapp.app import create_app
from webapp.bookings import CoreServicesBookings
from webapp.code_sender import BackgroundCodeSender, SmtpCodeSender
from webapp.core_adapters import CoreServicesConfirmations, CoreServicesLedger
from webapp.eligibility import CoreServicesEligibility
from webapp.guest import GuestGate
from webapp.login import LoginService
from webapp.ratelimit import TurnLimiter
from webapp.receipts import CoreServicesDisruptionWindows
from webapp.sessions import SessionStore
from webapp.state_pg import PostgresBackoff, postgres_limits
from webapp.tokens import TokenMinter

COOKIE_SECURE_ENV = "NILEAIR_COOKIE_SECURE"


def build() -> FastAPI:
    def webapp_db():
        return dbkit.connect(Service.WEBAPP)

    core = PostgresBookingService(webapp_db)  # K3 in process, as svc_webapp (C-38)
    limits = postgres_limits(webapp_db)
    harness = Harness(
        llm=llm_from_env(),
        gateway=HttpGateway.from_env(),
        memory=PostgresConversationMemory(lambda: dbkit.connect(Service.HARNESS)),
    )
    bookings = CoreServicesBookings(core)
    return create_app(
        login=LoginService(
            bookings,
            BackgroundCodeSender(SmtpCodeSender()),
            limits=limits,
            backoff=PostgresBackoff(webapp_db),
        ),
        sessions=SessionStore(),
        bookings=bookings,
        eligibility=CoreServicesEligibility(core),
        minter=TokenMinter.from_env(),
        guest_gate=GuestGate(limits=limits),
        harness=harness,
        confirmations=CoreServicesConfirmations(core),
        ledger=CoreServicesLedger(core),
        turns=TurnLimiter(limits=limits),
        secure_cookies=os.environ.get(COOKIE_SECURE_ENV, "1") != "0",
        receipts=HttpReceiptIntake.from_env(),
        windows=CoreServicesDisruptionWindows(core),
    )


_app: FastAPI | None = None


def __getattr__(name: str) -> FastAPI:  # build only when uvicorn asks for ``app``, not on import
    global _app
    if name == "app":
        if _app is None:
            _app = build()
        return _app
    raise AttributeError(name)
