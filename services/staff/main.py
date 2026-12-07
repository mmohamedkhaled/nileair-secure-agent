"""svc-staff entrypoint (R-01): ``uvicorn staff.main:app``. Owner: Mansour.

Accounts come from the K8 secret ``staff_accounts.json`` (request R-M3), created with
``python -m staff.accounts add ...``.

Status, stated plainly: D5 (approvals, kill switch) and D6 (audit) are in-memory objects in
Khalil's gateway today, and K3 is in memory in the booking service. Until their Postgres
versions exist, separate containers cannot share them. So this entrypoint runs the
dashboard on its **own** in-process stores: the pages, sign-in and every control work, but a
kill switch pressed here does not reach a gateway in another container. For the end-to-end
demo, use ``python -m staff.demo``, which runs the dashboard, the booking service and the
gateway's D5 and audit log in one process.
"""

from __future__ import annotations

import os
from pathlib import Path

from booking.service import BookingService
from gateway.audit import AuditLog
from gateway.d5 import D5
from staff.accounts import AccountStore
from staff.app import Deps, create_app


def build():
    seed = Path(os.environ.get("NILEAIR_SEED_FILE", "seed/fixtures_v0.json"))
    booking = BookingService.from_fixtures(seed) if seed.exists() else BookingService(bookings={})
    deps = Deps(booking=booking, d5=D5(), audit=AuditLog(), accounts=AccountStore.from_file())
    return create_app(deps)


def __getattr__(name: str):
    if name == "app":
        return build()
    raise AttributeError(name)
