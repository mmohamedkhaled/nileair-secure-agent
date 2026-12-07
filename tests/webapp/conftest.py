"""A full web app on fakes: bookings, K3 eligibility, code sender, harness and a real K1 key."""

import re
from dataclasses import dataclass
from datetime import date

import pytest
from fastapi.testclient import TestClient
from harness.loop import Harness
from intake.models import DisruptionWindow
from webapp.app import create_app
from webapp.bookings import BookingContact, InMemoryBookings
from webapp.code_sender import FakeCodeSender
from webapp.core_adapters import FakeConfirmations, FakeLedger
from webapp.eligibility import FakeEligibility
from webapp.guest import GuestGate
from webapp.login import LoginService
from webapp.ratelimit import TurnLimiter
from webapp.receipts import FakeDisruptionWindows, FakeReceiptIntake
from webapp.sessions import SessionStore
from webapp.tokens import TokenMinter

from contracts import token as k1
from contracts.fakes.gateway import FakeGateway
from contracts.fakes.llm import FakeLLM

LAYLA = BookingContact("layla.haddad@example.invalid", "Layla Haddad")  # eligible: NA-417
OMAR = BookingContact("omar.saleh@example.invalid", "Omar Saleh")  # booked, not eligible
WINDOW = DisruptionWindow(date(2026, 11, 6), date(2026, 11, 8))  # Layla's NA-417
_CSRF = re.compile(r'name="csrf_token" value="([0-9a-f]{64})"')


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


@dataclass
class Web:
    client: TestClient
    sender: FakeCodeSender
    sessions: SessionStore
    gate: GuestGate
    public_key: object
    llm: FakeLLM
    gateway: FakeGateway
    clock: Clock
    confirmations: FakeConfirmations
    ledger: FakeLedger
    login_service: LoginService | None = None
    receipts: FakeReceiptIntake | None = None  # receipt uploads (RG-01, Ganna)
    windows: FakeDisruptionWindows | None = None

    def csrf_token(self) -> str:
        """Read the token from a form, as a browser would (this also sets the device cookie)."""
        return _CSRF.search(self.client.get("/login").text).group(1)

    def post(self, path, data, with_csrf=True):
        data = dict(data)
        if with_csrf:
            data.setdefault("csrf_token", self.csrf_token())
        return self.client.post(path, data=data)

    def login(self, pnr="LAY417", contact=LAYLA):
        self.post("/login/code", {"pnr": pnr})
        code = self.sender.last_code_for(contact.email)
        return self.post("/login/verify", {"pnr": pnr, "code": code})

    def say(self, message):
        self.clock.now += 5  # past the 3-second turn limit
        return self.post("/chat", {"message": message})


@pytest.fixture
def web():
    priv, pub = k1.generate_keypair()
    bookings = InMemoryBookings({"LAY417": LAYLA, "OMR123": OMAR})
    sender, sessions, gate, clock = FakeCodeSender(), SessionStore(), GuestGate(bits=8), Clock()
    llm, gateway = FakeLLM(script=[]), FakeGateway(pub)
    confirmations, ledger = FakeConfirmations(), FakeLedger()
    login_service = LoginService(bookings, sender)
    receipts = FakeReceiptIntake()
    windows = FakeDisruptionWindows({"LAY417": WINDOW})
    app = create_app(
        login=login_service,
        sessions=sessions,
        bookings=bookings,
        eligibility=FakeEligibility({"LAY417": "CASE-NA417-01"}),
        minter=TokenMinter(priv),
        guest_gate=gate,
        harness=Harness(llm, gateway),
        confirmations=confirmations,
        ledger=ledger,
        turns=TurnLimiter(clock),
        receipts=receipts,
        windows=windows,
    )
    client = TestClient(app, base_url="https://testserver", follow_redirects=False)
    return Web(
        client,
        sender,
        sessions,
        gate,
        pub,
        llm,
        gateway,
        clock,
        confirmations,
        ledger,
        login_service,
        receipts=receipts,
        windows=windows,
    )
