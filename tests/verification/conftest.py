"""Shared setup for the agent and web app verification tests (Khaled's slice).

- ``layla``: a real K1 token and a CaseSession for Layla's NA-417 case (harness tests).
- ``lab``: the whole web app on fakes, with a controllable clock and separate "browsers",
  each with its own device cookie and IP address (web tests).

All data is synthetic.
"""

import re
import secrets
import string

import pytest
from fastapi.testclient import TestClient

from contracts import token as k1
from contracts.fakes.gateway import FakeGateway
from contracts.fakes.llm import FakeLLM
from contracts.token import Mode, ToolName
from harness.loop import CaseSession, Harness
from webapp.app import create_app
from webapp.bookings import BookingContact, InMemoryBookings
from webapp.code_sender import FakeCodeSender
from webapp.core_adapters import FakeConfirmations, FakeLedger
from webapp.eligibility import FakeEligibility
from webapp.guest import GuestGate
from webapp.login import LoginService
from webapp.ratelimit import TurnLimiter
from webapp.sessions import SESSION_COOKIE, SessionStore
from webapp.tokens import TokenMinter

ACTION_TOOLS = frozenset(ToolName)
LAYLA_EMAIL = "layla.haddad@example.invalid"
_CSRF = re.compile(r'name="csrf_token" value="([0-9a-f]{64})"')


@pytest.fixture
def keys():
    return k1.generate_keypair()


@pytest.fixture
def canary():
    """A harmless marker, unique per test run. Letters only: a hex canary sometimes held a
    run of digits that redaction rightly removed, failing T-8 and T-13 at random (RG-26)."""
    return "CANARY-" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(8))


@pytest.fixture
def layla(keys):
    """Layla's logged-in, eligible action-mode session and its token."""
    priv, _ = keys
    session = CaseSession(
        session_id="sess-layla",
        mode=Mode.ACTION,
        allowed_tools=ACTION_TOOLS,
        case_id="CASE-NA417-01",
        pnr="LAY417",
        passenger_name="Layla Haddad",
    )
    tok = k1.issue(
        priv,
        sid=session.session_id,
        mode=Mode.ACTION,
        case_id=session.case_id,
        pnr=session.pnr,
        allowed_tools=ACTION_TOOLS,
    )
    return session, tok


# --- the web lab ------------------------------------------------------------------------


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


class Browser:
    """One browser: its own device cookie and IP address."""

    def __init__(self, lab, ip):
        self.lab = lab
        self.client = TestClient(
            lab.app, base_url="https://testserver", follow_redirects=False, client=(ip, 50000)
        )

    def csrf_token(self):
        return _CSRF.search(self.client.get("/login").text).group(1)

    def post(self, path, data, with_csrf=True):
        data = dict(data)
        if with_csrf:
            data.setdefault("csrf_token", self.csrf_token())
        return self.client.post(path, data=data)

    def login(self, pnr="LAY417", code=None):
        if code is None:
            self.post("/login/code", {"pnr": pnr})
            code = self.lab.sender.last_code_for(LAYLA_EMAIL)
        return self.post("/login/verify", {"pnr": pnr, "code": code})

    def say(self, message):
        self.lab.clock.now += 5  # past the 3-second turn limit
        return self.post("/chat", {"message": message})

    def session(self):
        return self.lab.sessions.get(self.client.cookies.get(SESSION_COOKIE))


class Lab:
    def __init__(self):
        priv, pub = k1.generate_keypair()
        bookings = InMemoryBookings({"LAY417": BookingContact(LAYLA_EMAIL, "Layla Haddad")})
        self.clock = Clock()
        self.sender = FakeCodeSender()
        self.sessions = SessionStore(self.clock)
        self.llm = FakeLLM(script=[])
        self.gateway = FakeGateway(pub)
        self.confirmations = FakeConfirmations()
        self.ledger = FakeLedger()
        self.app = create_app(
            login=LoginService(bookings, self.sender, self.clock),
            sessions=self.sessions,
            bookings=bookings,
            eligibility=FakeEligibility({"LAY417": "CASE-NA417-01"}),
            minter=TokenMinter(priv),
            guest_gate=GuestGate(clock=self.clock, bits=8),
            harness=Harness(self.llm, self.gateway),
            confirmations=self.confirmations,
            ledger=self.ledger,
            turns=TurnLimiter(self.clock),
        )

    def browser(self, ip="198.51.100.10"):
        return Browser(self, ip)


@pytest.fixture
def lab():
    return Lab()
