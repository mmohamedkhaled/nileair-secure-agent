"""K7 - Seed fixtures. Provider: Ganna. Consumers: everyone.

Status: DRAFT - Ganna to publish fixtures v0 by Fri 20 Nov 2026.

The fixture file (``seed/fixtures_v0.json``) must parse as ``SeedFixtures``. Minimum v0:
Layla's NA-417 cancelled case, NA-419 as the alternative, 3 partners, one staff member
and one supervisor. All data is synthetic.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel

from contracts.core_services import Booking, Segment


class PartnerKind(StrEnum):
    HOTEL = "hotel"
    MEAL = "meal"


class Partner(BaseModel):
    partner_id: str
    name: str
    kind: PartnerKind
    city: str


class StaffRole(StrEnum):
    STAFF = "staff"
    SUPERVISOR = "supervisor"


class StaffMember(BaseModel):
    staff_id: str
    name: str
    role: StaffRole


class SeedFixtures(BaseModel):
    version: str
    bookings: list[Booking]
    alternative_flights: list[Segment]
    partners: list[Partner]
    staff: list[StaffMember]
