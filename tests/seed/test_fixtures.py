"""K7 seed fixtures v0: Layla's NA-417 case, the eligibility data, and values that survive
redaction and the Confirm-button checks. All data is synthetic."""

import json
import re

from llm_client.redaction import redact_text

from contracts.seed import SeedFixtures
from seed.generate import FIXTURES_PATH, build_fixtures

FX = SeedFixtures.model_validate_json(FIXTURES_PATH.read_text(encoding="utf-8"))


def test_committed_fixtures_equal_generator_output():
    committed = json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))
    assert committed == json.loads(build_fixtures().model_dump_json())


def test_layla_case_and_disruption():
    layla = next(b for b in FX.bookings if b.pnr == "LAY417")
    assert layla.email == "layla.haddad@example.invalid" and layla.passenger_name == "Layla Haddad"
    assert ("CASE-NA417-01", "LAY417") in {(c.case_id, c.pnr) for c in FX.cases}
    assert any(d.flight_id == "NA417-20261106" and d.status == "cancelled" for d in FX.disruptions)
    assert ("LAY417", "NA417-20261106") in {(c.pnr, c.flight_id) for c in FX.check_ins}


def test_each_failing_passenger_breaks_exactly_one_rule():
    announced = next(d.announced_at for d in FX.disruptions)
    checked = {c.pnr for c in FX.check_ins}
    cases = {c.pnr for c in FX.cases}
    on_417 = [b for b in FX.bookings if any(s.flight_id == "NA417-20261106" for s in b.segments)]
    fails = [(b.ticketed_at >= announced) + (b.pnr not in checked) + b.refunded for b in on_417]
    assert sorted(fails) == [0] * (len(on_417) - 3) + [1, 1, 1]
    assert all((f == 0) == (b.pnr in cases) for f, b in zip(fails, on_417, strict=True))


def test_ids_survive_redaction_and_k2_rules():
    ids = {s.flight_id for b in FX.bookings for s in b.segments}
    ids |= {s.flight_id for s in FX.alternative_flights}
    assert all(redact_text(i) == i and re.fullmatch(r"[A-Z0-9-]{3,16}", i) for i in ids)
    assert all(b.email.endswith("@example.invalid") for b in FX.bookings)
    assert all(re.fullmatch(r"[A-Z0-9]{6}", b.pnr) for b in FX.bookings)


def test_v0_minimums():
    assert {p.kind for p in FX.partners} == {"hotel", "meal"} and len(FX.partners) == 3
    assert {s.role for s in FX.staff} == {"staff", "supervisor"}
    assert [s.flight_number for s in FX.alternative_flights] == ["NA-419"]


def test_generator_is_deterministic_and_scales():
    assert build_fixtures() == build_fixtures()
    big = build_fixtures(extra_passengers=50)
    assert len({b.pnr for b in big.bookings}) == len(big.bookings)  # PNRs are unique
