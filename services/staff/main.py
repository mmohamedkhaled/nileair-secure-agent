"""svc-staff entrypoint (R-01): ``uvicorn staff.main:app``. Owner: Mansour.

Accounts come from the K8 secret ``staff_accounts.json`` (request R-M3), created with
``python -m staff.accounts add ...``.

Postgres version, 8 Dec 2026: the dashboard now works on the same data as the other
containers.
- **D5 (approvals, decisions, kill switch):** as svc_staff. A supervisor's decision or kill
  switch therefore reaches svc-gateway on its next call.
- **The audit log (D6):** the same append-only chain the gateway writes (R-M4d).
- **K3 bookings and ledger:** Mansour's tables, through the shared booking service, as
  svc_staff (booking/sql/003).
- **Transcripts (D3):** read only.
- **Case facts and the receipt queue (D1/D2):** previews only, never raw uploads (C-11).

- **Held flight-ops events (C-21):** the ones svc-booking's inbox held, from the same
  Postgres tables (booking/ops_pg.py). svc_staff may list them and take one to confirm or
  discard (RG-45: before 10 Dec 2026 they stayed in svc-booking's memory, out of reach).

For the one-process demo, use ``python -m staff.demo``.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime

import dbkit
from booking.notify_client import NOTIFY_CALLER_SECRET, HttpNotifier
from booking.ops import HeldEvents
from booking.ops_pg import PostgresOpsState
from booking.pg_service import PostgresBookingService
from contracts.runtime import Service, read_secret
from gateway.audit_pg import PostgresAuditLog
from gateway.d5_pg import PostgresD5
from harness.memory_pg import PostgresConversationMemory
from intake.pg_stores import PostgresCaseFactsStore, PostgresRawStore, PostgresUploadStore
from intake.rates import ReceiptPolicy
from intake.review import ReceiptReview
from staff.accounts import AccountStore
from staff.app import Deps, create_app


def build():
    def staff_db():
        return dbkit.connect(Service.STAFF)

    booking = PostgresBookingService(  # K3 in process, as svc_staff (C-38)
        staff_db,
        facts=PostgresCaseFactsStore(staff_db),
        mailer=HttpNotifier(
            os.environ.get("NILEAIR_NOTIFY_URL", "http://svc-notify:8000"),
            read_secret(NOTIFY_CALLER_SECRET),
        ),
    )
    review = ReceiptReview(
        PostgresCaseFactsStore(staff_db),
        PostgresUploadStore(staff_db),
        PostgresRawStore(staff_db),
        ReceiptPolicy.load(),
        clock=lambda: datetime.now(UTC),
    )
    deps = Deps(
        booking=booking,  # type: ignore[arg-type] - the same K3 methods, on Postgres
        d5=PostgresD5(staff_db),
        audit=PostgresAuditLog(staff_db),  # type: ignore[arg-type]
        accounts=AccountStore.from_file(),
        transcripts=PostgresConversationMemory(staff_db),
        facts=PostgresCaseFactsStore(staff_db),
        receipts=review,
        ops=HeldEvents(PostgresOpsState(staff_db), booking),  # type: ignore[arg-type]
    )
    # NILEAIR_COOKIE_SECURE=0 only for a local plain-HTTP run (infra/compose.e2e.yaml).
    return create_app(deps, secure_cookies=os.environ.get("NILEAIR_COOKIE_SECURE", "1") != "0")


_app = None


def __getattr__(name: str):
    global _app
    if name == "app":
        if _app is None:
            _app = build()
        return _app
    raise AttributeError(name)
