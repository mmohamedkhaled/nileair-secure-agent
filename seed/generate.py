"""Synthetic seed generator (K7). Owner: Ganna. All data is invented.

    python -m seed.generate              # writes seed/fixtures_v0.json (committed)
    python -m seed.generate --large 500  # writes data/generated/fixtures_large.json (gitignored)

The output is fully determined by the seed, so the committed file can be checked against the
generator in CI. Layla's case and the three "fails one rule" passengers are fixed by hand;
Faker only chooses the extra passengers' names, booking references and ticketing times.
Partner keys are never generated here (design §8).
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

from faker import Faker

from contracts.core_services import Booking, FlightStatus, Segment
from contracts.seed import (
    CaseRecord,
    CheckIn,
    Disruption,
    Partner,
    PartnerKind,
    SeedFixtures,
    StaffMember,
    StaffRole,
)

ROOT = Path(__file__).resolve().parent.parent
FIXTURES_PATH = Path(__file__).resolve().parent / "fixtures_v0.json"
LARGE_PATH = ROOT / "data" / "generated" / "fixtures_large.json"

CAIRO = timezone(timedelta(hours=2))
VERSION = "v0"
# PNR letters: no I or O, so a reference never looks like 1 or 0.
PNR_LETTERS = "ABCDEFGHJKLMNPQRSTUVWXYZ"
FIRST_NAMES = ["Ahmed", "Mona", "Youssef", "Nour", "Karim", "Salma", "Hana", "Tarek",
               "Mariam", "Hossam", "Dina", "Sherif"]  # fmt: skip
LAST_NAMES = ["Fathy", "Saeed", "Nasser", "Farouk", "Gaber", "Hamdy", "Shawky", "Lotfy",
              "Ezzat", "Zaki"]  # fmt: skip

NA417 = Segment(
    flight_id="NA417-20261106",
    flight_number="NA-417",
    origin="CAI",
    destination="LHR",
    departs_at=datetime(2026, 11, 6, 9, 40, tzinfo=CAIRO),
    cabin="economy",
    status=FlightStatus.CANCELLED,
)
NA419 = Segment(
    flight_id="NA419-20261107",
    flight_number="NA-419",
    origin="CAI",
    destination="LHR",
    departs_at=datetime(2026, 11, 7, 8, 15, tzinfo=CAIRO),
    cabin="economy",
    status=FlightStatus.SCHEDULED,
)
NA305 = Segment(
    flight_id="NA305-20261106",
    flight_number="NA-305",
    origin="CAI",
    destination="DXB",
    departs_at=datetime(2026, 11, 6, 13, 20, tzinfo=CAIRO),
    cabin="economy",
    status=FlightStatus.SCHEDULED,
)
ANNOUNCED = datetime(2026, 11, 6, 6, 0, tzinfo=CAIRO)
TICKETING_FROM = datetime(2026, 9, 1, 9, 0, tzinfo=CAIRO)

PARTNERS = [
    Partner(
        partner_id="P-HTL-01", name="Lotus Transit Hotel", kind=PartnerKind.HOTEL, city="Cairo"
    ),
    Partner(partner_id="P-HTL-02", name="Sahara Gate Hotel", kind=PartnerKind.HOTEL, city="Cairo"),
    Partner(
        partner_id="P-MEAL-01", name="Falcon Bites Terminal 2", kind=PartnerKind.MEAL, city="Cairo"
    ),
]


class _Names:
    """Seeded choices: unique PNRs and unique e-mail addresses."""

    def __init__(self, seed: int) -> None:
        self.fake = Faker("en_US")
        self.fake.seed_instance(seed)
        self.pnrs = {"LAY417", "OMR123"}
        self.emails = {"layla.haddad@example.invalid", "omar.saleh@example.invalid"}

    def pnr(self) -> str:
        while True:
            pnr = self.fake.bothify("??????", letters=PNR_LETTERS)
            if pnr not in self.pnrs:
                self.pnrs.add(pnr)
                return pnr

    def person(self) -> tuple[str, str]:
        first = self.fake.random_element(FIRST_NAMES)
        last = self.fake.random_element(LAST_NAMES)
        email = f"{first}.{last}@example.invalid".lower()
        n = 2
        while email in self.emails:
            email = f"{first}.{last}{n}@example.invalid".lower()
            n += 1
        self.emails.add(email)
        return f"{first} {last}", email

    def ticketed_before_announcement(self) -> datetime:
        return TICKETING_FROM + timedelta(hours=self.fake.random_int(0, 24 * 60))


def _booking(pnr: str, name: str, email: str, segment: Segment, ticketed: datetime,
             refunded: bool = False) -> Booking:  # fmt: skip
    return Booking(
        pnr=pnr,
        passenger_name=name,
        email=email,
        segments=[segment],
        ticketed_at=ticketed,
        refunded=refunded,
    )


def build_fixtures(seed: int = 417, extra_passengers: int = 3) -> SeedFixtures:
    """The whole synthetic world. Same seed, same output."""
    names = _Names(seed)
    layla = _booking(
        "LAY417",
        "Layla Haddad",
        "layla.haddad@example.invalid",
        NA417,
        datetime(2026, 10, 20, 12, 0, tzinfo=CAIRO),
    )
    omar = _booking(
        "OMR123",
        "Omar Saleh",
        "omar.saleh@example.invalid",
        NA305,
        datetime(2026, 10, 15, 10, 0, tzinfo=CAIRO),
    )
    late = _booking(names.pnr(), *names.person(), NA417, datetime(2026, 11, 6, 7, 0, tzinfo=CAIRO))
    no_check_in = _booking(
        names.pnr(), *names.person(), NA417, names.ticketed_before_announcement()
    )
    refunded = _booking(
        names.pnr(), *names.person(), NA417, names.ticketed_before_announcement(), refunded=True
    )
    extras = [
        _booking(names.pnr(), *names.person(), NA417, names.ticketed_before_announcement())
        for _ in range(extra_passengers)
    ]
    eligible = [layla, *extras]
    staff_name, _ = names.person()
    supervisor_name, _ = names.person()
    return SeedFixtures(
        version=VERSION,
        bookings=[layla, omar, late, no_check_in, refunded, *extras],
        alternative_flights=[NA419],
        partners=PARTNERS,
        staff=[
            StaffMember(staff_id="STAFF-01", name=staff_name, role=StaffRole.STAFF),
            StaffMember(staff_id="SUP-01", name=supervisor_name, role=StaffRole.SUPERVISOR),
        ],
        disruptions=[
            Disruption(
                flight_id=NA417.flight_id, status=FlightStatus.CANCELLED, announced_at=ANNOUNCED
            )
        ],
        check_ins=[
            CheckIn(pnr=b.pnr, flight_id=NA417.flight_id) for b in [*eligible, late, refunded]
        ],
        cases=[
            CaseRecord(case_id=f"CASE-NA417-{i:02d}", pnr=b.pnr) for i, b in enumerate(eligible, 1)
        ],
    )


def write(fixtures: SeedFixtures, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(fixtures.model_dump_json(indent=2) + "\n", encoding="utf-8", newline="\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate NileAir's synthetic seed fixtures.")
    parser.add_argument("--large", type=int, metavar="N", help="also write N extra passengers")
    args = parser.parse_args(argv)
    write(build_fixtures(), FIXTURES_PATH)
    print(f"wrote {FIXTURES_PATH}")
    if args.large:
        write(build_fixtures(extra_passengers=args.large), LARGE_PATH)
        print(f"wrote {LARGE_PATH} (gitignored)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
