"""Where the web app looks up a booking's email and passenger name. Owner: Khaled.

A local adapter: the login flow needs only the email and the passenger's name for a PNR,
so it depends on this one-method interface. ``CoreServicesBookings`` adapts K3 (Mansour)
once a real or fake CoreServices exists; ``InMemoryBookings`` is the test fake. The email
is used only to send the code; it is never shown on a page or sent to the model. The name
is used only to redact it from chat text before the model sees it (DD-44).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from contracts.core_services import CoreServices


@dataclass(frozen=True)
class BookingContact:
    email: str
    passenger_name: str


class BookingDirectory(Protocol):
    def lookup(self, pnr: str) -> BookingContact | None: ...


class InMemoryBookings:
    def __init__(self, contacts: dict[str, BookingContact]) -> None:
        self._contacts = dict(contacts)

    def lookup(self, pnr: str) -> BookingContact | None:
        return self._contacts.get(pnr)


class CoreServicesBookings:
    """K3 adapter. Assumes get_booking raises LookupError for an unknown PNR (to confirm)."""

    def __init__(self, core: CoreServices) -> None:
        self.core = core

    def lookup(self, pnr: str) -> BookingContact | None:
        try:
            booking = self.core.get_booking(pnr)
        except LookupError:
            return None
        return BookingContact(email=booking.email, passenger_name=booking.passenger_name)
