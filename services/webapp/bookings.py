"""Where the web app looks up a booking's email for login. Owner: Khaled.

A local adapter: the login flow needs only "the email for this PNR", so it depends on this
one-method interface. ``CoreServicesBookings`` adapts K3 (Mansour) once a real or fake
CoreServices exists; ``InMemoryBookings`` is the test fake. The email is used only to send
the code; it is never shown on a page or sent to the model.
"""

from __future__ import annotations

from typing import Protocol

from contracts.core_services import CoreServices


class BookingDirectory(Protocol):
    def email_for(self, pnr: str) -> str | None: ...


class InMemoryBookings:
    def __init__(self, emails: dict[str, str]) -> None:
        self._emails = dict(emails)

    def email_for(self, pnr: str) -> str | None:
        return self._emails.get(pnr)


class CoreServicesBookings:
    """K3 adapter. Assumes get_booking raises LookupError for an unknown PNR (to confirm)."""

    def __init__(self, core: CoreServices) -> None:
        self.core = core

    def email_for(self, pnr: str) -> str | None:
        try:
            return self.core.get_booking(pnr).email
        except LookupError:
            return None
