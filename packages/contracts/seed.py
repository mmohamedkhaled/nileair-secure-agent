"""K7 - Seed fixtures. Provider: Ganna. Consumers: everyone.

Status: CONFIRMED by Ganna, 4 Dec 2026 (fixtures v0 published). Changed 4 Dec, additively,
pending Khalil's approval (RG-13): disruptions, check-ins and cases, so the fixtures can
show action-mode eligibility (C-13) working. Every new list defaults to empty.

The fixture file (``seed/fixtures_v0.json``) must parse as ``SeedFixtures``. It is written
by ``python -m seed.generate`` from a fixed seed. v0: Layla's NA-417 cancelled case, NA-419
as the alternative, three passengers who each fail one eligibility rule, 3 partners, one
staff member and one supervisor. All data is synthetic.

Partner keys are never in the fixtures: the generator's seed is public, so a key derived
from it would be public too. Keys are issued at run time (design §8).
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from contracts.core_services import Booking, FlightStatus, Segment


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


class Disruption(BaseModel):
    """A flight-ops event: the flight's new status and when it was announced."""

    flight_id: str
    status: FlightStatus
    announced_at: datetime


class CheckIn(BaseModel):
    """A passenger checked in for a flight (C-13: action mode needs a check-in)."""

    pnr: str = Field(pattern=r"^[A-Z0-9]{6}$")
    flight_id: str


class CaseRecord(BaseModel):
    """Which booking a disruption case belongs to. One case per booking."""

    case_id: str
    pnr: str = Field(pattern=r"^[A-Z0-9]{6}$")


class SeedFixtures(BaseModel):
    version: str
    bookings: list[Booking]
    alternative_flights: list[Segment]
    partners: list[Partner]
    staff: list[StaffMember]
    disruptions: list[Disruption] = Field(default_factory=list)
    check_ins: list[CheckIn] = Field(default_factory=list)
    cases: list[CaseRecord] = Field(default_factory=list)
