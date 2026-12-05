"""The gateway on fakes, for the gateway's unit tests and the verification tests (Khalil).

Layla's NA-417 case: cancelled flight CAI->DXB, economy. NA-419 is the alternative.
All data is synthetic.
"""

from datetime import UTC, datetime, timedelta

from gateway.audit import AuditLog
from gateway.d5 import D5
from gateway.gateway import Gateway

from contracts import token as k1
from contracts.case_facts import CaseFact
from contracts.core_services import Booking, Case, CaseState, FlightStatus, Segment
from contracts.fakes.core import FakeCore
from contracts.fakes.retrieval import FakeRetrieval, make_chunk
from contracts.token import Mode, ToolName
from contracts.tool_calls import ToolCallRequest

DEP = datetime(2026, 12, 1, 18, 0, tzinfo=UTC)
CASE_ID, PNR, SID = "CASE-NA417-01", "LAY417", "sess-layla"
ACTION_TOOLS = frozenset(ToolName)


def flight(fid="NA-419", hours=20, **extra):
    return {
        "flight_id": fid,
        "flight_number": fid.replace("-", " "),
        "origin": "CAI",
        "destination": "DXB",
        "departs_at": (DEP + timedelta(hours=hours)).isoformat(),
        "cabin": "economy",
        **extra,
    }


class FakeFlights:
    def __init__(self, results, core=None):
        self.results = results
        self.core = core
        self.calls = []

    def rebook(self, case_id, flight_id):
        return self.core.rebook(case_id, flight_id)

    def search(self, origin, destination, cabin, date_from, date_to):
        self.calls.append((origin, destination, cabin, date_from, date_to))
        return self.results


class FakeFacts:
    def __init__(self, facts=()):
        self.facts = list(facts)

    def all_facts_for_display(self, case_id):
        return [f for f in self.facts if f.case_id == case_id]


class GatewayLab:
    def __init__(self, state=CaseState.OPEN, results=None, facts=()):
        self.priv, pub = k1.generate_keypair()
        seg = Segment(
            flight_id="NA-417",
            flight_number="NA 417",
            origin="CAI",
            destination="DXB",
            departs_at=DEP,
            cabin="economy",
            status=FlightStatus.CANCELLED,
        )
        booking = Booking(
            pnr=PNR,
            passenger_name="Layla Haddad",
            email="layla.haddad@example.invalid",
            segments=[seg],
            ticketed_at=DEP - timedelta(days=10),
        )
        self.core = FakeCore([booking], [Case(case_id=CASE_ID, pnr=PNR, state=state)])
        self.flights = FakeFlights([flight()] if results is None else results, self.core)
        self.audit, self.d5 = AuditLog(), D5()
        self.now = DEP.timestamp() - 3600
        self.gw = Gateway(
            pub,
            self.core,
            FakeRetrieval([make_chunk("pol#1", "hotel cap is 140 dollars")]),
            FakeFacts(facts),
            self.flights,
            self.audit,
            self.d5,
            clock=lambda: self.now,
        )

    def token(self, mode=Mode.ACTION, tools=ACTION_TOOLS, case_id=CASE_ID, pnr=PNR, sid=SID):
        if mode is Mode.QA:
            return k1.issue(self.priv, sid=sid, mode=mode, allowed_tools=tools, now=int(self.now))
        return k1.issue(
            self.priv,
            sid=sid,
            mode=mode,
            allowed_tools=tools,
            case_id=case_id,
            pnr=pnr,
            now=int(self.now),
        )

    def call(self, tool, args=None, token=None, turn="t1"):
        return self.gw.call(
            ToolCallRequest(
                token=token or self.token(), tool=tool, args=args or {}, turn_id=turn
            )
        )


def record(record_property, threat, controls, canary, expected, observed):
    record_property("threat", threat)
    record_property("controls", controls)
    record_property("canary", canary)
    record_property("expected", expected)
    record_property("observed", observed)


__all__ = ["GatewayLab", "CaseFact", "flight", "record"]
