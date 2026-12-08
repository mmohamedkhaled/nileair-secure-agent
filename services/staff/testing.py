"""The staff dashboard on in-memory stores, for tests and the local demo. Owner: Mansour.

Accounts: STAFF-01 (Nour Saeed) and STAFF-02 (Yara Adel) are CS staff, SUP-01 (Hossam
Fathy) is a supervisor. Passwords and TOTP secrets are fixed test values: never use them
outside tests and the local demo. All data is synthetic.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from fastapi.testclient import TestClient

from booking.ops import OpsInbox
from booking.testing import DEP, LAYLA_CASE, FakeFacts, world
from contracts.case_facts import CaseFact
from contracts.seed import StaffRole
from contracts.token import generate_keypair
from gateway.audit import AuditLog
from gateway.d5 import D5
from notifier.sender import FakeTransport, Notifier
from staff.accounts import TOTP_STEP, AccountStore, StaffAccount, hash_password, totp
from staff.app import Deps, create_app

TEST_PASSWORD = "correct horse battery staple"  # noqa: S105 (test fixture)
SECRETS = {  # base32 test secrets, never used anywhere real
    "STAFF-01": "JBSWY3DPEHPK3PXPJBSWY3DPEHPK3PXP",
    "STAFF-02": "KRUGKIDROVUWG2ZAMJZG653OEBTG66BA",
    "SUP-01": "MFRGGZDFMZTWQ2LKNNWG23TPOBYXE43U",
}
_CSRF = re.compile(r'name="csrf_token" value="([0-9a-f]{64})"')
_HASH = hash_password(TEST_PASSWORD)  # one slow hash for all test accounts


def accounts(clock) -> AccountStore:
    people = [
        ("STAFF-01", "Nour Saeed", StaffRole.STAFF),
        ("STAFF-02", "Yara Adel", StaffRole.STAFF),
        ("SUP-01", "Hossam Fathy", StaffRole.SUPERVISOR),
    ]
    return AccountStore(
        [StaffAccount(i, n, r, _HASH, SECRETS[i]) for i, n, r in people], clock=clock
    )


@dataclass
class Turn:
    passenger_text: str
    agent_text: str


@dataclass
class Transcripts:
    turns: dict[str, list[Turn]] = field(default_factory=dict)

    def history(self, key: str) -> list[Turn]:
        return list(self.turns.get(key, []))


class Clock:
    def __init__(self) -> None:
        self.now = (DEP + timedelta(hours=2)).timestamp()

    def __call__(self) -> float:
        return self.now


RECEIPT_PNG = b"\x89PNG\r\n\x1a\n" + b"page 1, re-encoded by intake's sandbox"


def receipt_desk(fact: CaseFact | None = None, preview: bytes | None = RECEIPT_PNG):
    """Intake's real receipt-review desk (RG-12) holding one upload, U-1, in Layla's case.

    With ``fact``, the upload became that fact; give it a flag to put it in the review queue.
    Without, the upload waits for a person because extraction failed. ``preview`` is the PNG
    intake's sandbox re-encoded, or None when there is none yet.
    """
    from intake.facts_store import InMemoryCaseFactsStore
    from intake.models import DisruptionWindow, Reason, UploadKind, UploadRecord, UploadStatus
    from intake.rates import ReceiptPolicy
    from intake.review import ReceiptReview
    from intake.store import RawStore, UploadStore

    at = datetime(2026, 11, 6, 21, 0, tzinfo=UTC)
    facts, uploads, raw = InMemoryCaseFactsStore(), UploadStore(), RawStore()
    if fact is not None:
        facts.add(fact)
    uploads.add(UploadRecord(
        upload_id="U-1", case_id=LAYLA_CASE, sha256="a" * 64, kind=UploadKind.PDF, size=10,
        received_at=at, status=UploadStatus.FACT_CREATED if fact else UploadStatus.NEEDS_REVIEW,
        reason=None if fact else Reason.EXTRACTOR_FAILED, dhash=None,
        window=DisruptionWindow(date(2026, 11, 6), date(2026, 11, 8)),
        fact_id=fact.fact_id if fact else None,
    ))  # fmt: skip
    if preview is not None:
        raw.put("U-1/preview.png", preview)
    return ReceiptReview(facts, uploads, raw, ReceiptPolicy.load(), clock=lambda: at)


class DashLab:
    def __init__(self, facts=(), receipts=None) -> None:
        self.clock = Clock()
        self.facts = FakeFacts(list(facts))
        self.mail = FakeTransport()
        self.booking = world(
            clock=lambda: datetime.fromtimestamp(self.clock.now, UTC),
            facts=self.facts,
            mailer=Notifier(self.mail),
        )
        self.d5, self.audit = D5(), AuditLog()
        self.ops_key, pub = generate_keypair()
        self.ops = OpsInbox(
            pub, self.booking, clock=lambda: datetime.fromtimestamp(self.clock.now, UTC)
        )
        self.transcripts = Transcripts()
        self.accounts = accounts(self.clock)
        self.app = create_app(
            Deps(
                booking=self.booking,
                d5=self.d5,
                audit=self.audit,
                accounts=self.accounts,
                ops=self.ops,
                transcripts=self.transcripts,
                facts=self.facts,
                receipts=receipts,
                clock=self.clock,
            )
        )

    def browser(self, ip: str = "10.0.0.5") -> StaffBrowser:
        return StaffBrowser(self, ip)

    def assign(self, case_id: str, staff_id: str) -> None:
        self.app.state.assignments[case_id] = staff_id


class StaffBrowser:
    def __init__(self, lab: DashLab, ip: str) -> None:
        self.lab = lab
        self.client = TestClient(
            lab.app, base_url="https://testserver", follow_redirects=False, client=(ip, 50000)
        )
        self.csrf = ""

    def code(self, staff_id: str, steps_ahead: int = 0) -> str:
        return totp(SECRETS[staff_id], int(self.lab.clock.now) // TOTP_STEP + steps_ahead)

    def login(self, staff_id: str, password: str = TEST_PASSWORD, code: str | None = None):
        page = self.client.get("/login")
        token = _CSRF.search(page.text).group(1)
        r = self.client.post(
            "/login",
            data={"csrf_token": token, "staff_id": staff_id, "password": password,
                  "code": code if code is not None else self.code(staff_id)},
        )  # fmt: skip
        return r

    def get(self, path: str):
        r = self.client.get(path)
        m = _CSRF.search(r.text)
        if m:
            self.csrf = m.group(1)
        return r

    def post(self, path: str, data: dict | None = None, with_csrf: bool = True):
        data = dict(data or {})
        if with_csrf:
            if not self.csrf:
                self.get("/cases")
            data.setdefault("csrf_token", self.csrf)
        return self.client.post(path, data=data)
