"""A full web app on fakes: bookings, K3 eligibility, code sender and a real K1 key pair."""

from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient
from webapp.app import create_app
from webapp.bookings import BookingContact, InMemoryBookings
from webapp.code_sender import FakeCodeSender
from webapp.eligibility import FakeEligibility
from webapp.guest import GuestGate
from webapp.login import LoginService
from webapp.sessions import SessionStore
from webapp.tokens import TokenMinter

from contracts import token as k1

LAYLA = BookingContact("layla.haddad@example.invalid", "Layla Haddad")  # eligible: NA-417
OMAR = BookingContact("omar.saleh@example.invalid", "Omar Saleh")  # booked, not eligible


@dataclass
class Web:
    client: TestClient
    sender: FakeCodeSender
    sessions: SessionStore
    gate: GuestGate
    public_key: object

    def login(self, pnr="LAY417", contact=LAYLA):
        self.client.post("/login/code", data={"pnr": pnr})
        code = self.sender.last_code_for(contact.email)
        return self.client.post("/login/verify", data={"pnr": pnr, "code": code})


@pytest.fixture
def web():
    priv, pub = k1.generate_keypair()
    bookings = InMemoryBookings({"LAY417": LAYLA, "OMR123": OMAR})
    sender, sessions, gate = FakeCodeSender(), SessionStore(), GuestGate(bits=8)
    app = create_app(
        login=LoginService(bookings, sender),
        sessions=sessions,
        bookings=bookings,
        eligibility=FakeEligibility({"LAY417": "CASE-NA417-01"}),
        minter=TokenMinter(priv),
        guest_gate=gate,
    )
    client = TestClient(app, base_url="https://testserver", follow_redirects=False)
    return Web(client, sender, sessions, gate, pub)
