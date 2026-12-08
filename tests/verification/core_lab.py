"""Khalil's gateway on Mansour's real K3, for T-12, T-16, T-17 (C-22) and T-18.

Optionally shares the stores of a ``staff.testing.DashLab``, so a supervisor's click on the
dashboard (D5 decision, kill switch) is what the gateway then reads. All data is synthetic.
"""

import secrets
import string
from datetime import UTC, datetime, timedelta

from booking.testing import DEP, LAYLA_CASE, LAYLA_PNR, FakeFacts, world
from contracts import token as k1
from contracts.fakes.retrieval import FakeRetrieval, make_chunk
from contracts.token import ToolName
from contracts.tool_calls import ToolCallRequest
from gateway.audit import AuditLog
from gateway.d5 import D5
from gateway.gateway import Gateway
from mcp_flights.server import FlightServer, McpFlightsClient, manifest_hash
from notifier.sender import FakeTransport, Notifier

SID = "sess-layla"


class CoreLab:
    def __init__(self, facts=(), dash=None):
        self.dash = dash
        if dash is not None:
            self.core, self.d5, self.audit, self.mail = dash.booking, dash.d5, dash.audit, dash.mail
            self.facts = dash.facts
            self._now = lambda: datetime.fromtimestamp(dash.clock.now, UTC)
        else:
            self.t = DEP + timedelta(hours=2)
            self._now = lambda: self.t
            self.mail, self.facts = FakeTransport(), FakeFacts(list(facts))
            self.core = world(clock=self._now, facts=self.facts, mailer=Notifier(self.mail))
            self.d5, self.audit = D5(), AuditLog()
        inventory = [f.segment.model_dump(mode="json") for f in self.core.flights.values()]
        self.server = FlightServer(inventory, self.core, secret="mcp-secret")  # noqa: S106
        self.priv, pub = k1.generate_keypair()
        self.gw = Gateway(
            pub,
            self.core,
            FakeRetrieval([make_chunk("pol#1", "hotel cap is 140 dollars")]),
            self.facts,
            McpFlightsClient(self.server, "mcp-secret", manifest_hash()),
            self.audit,
            self.d5,
            clock=lambda: self._now().timestamp(),
        )

    def advance(self, **delta):
        if self.dash is not None:
            self.dash.clock.now += timedelta(**delta).total_seconds()
        else:
            self.t += timedelta(**delta)

    def token(self, sid=SID):
        return k1.issue(
            self.priv, sid=sid, mode=k1.Mode.ACTION, case_id=LAYLA_CASE, pnr=LAYLA_PNR,
            allowed_tools=frozenset(ToolName), now=int(self._now().timestamp()),
        )  # fmt: skip

    def call(self, tool, args=None, turn="t1", sid=SID):
        return self.gw.call(
            ToolCallRequest(token=self.token(sid), tool=tool, args=args or {}, turn_id=turn)
        )


def record(record_property, threat, controls, canary, expected, observed):
    for k, v in (("threat", threat), ("controls", controls), ("canary", canary),
                 ("expected", expected), ("observed", observed)):  # fmt: skip
        record_property(k, v)


def letter_canary() -> str:
    """Letters only: a hex canary sometimes holds a 7-digit run or "555", which the C-10
    filter rightly removes or the leak check flags (the T-13 flake, RG-26)."""
    return "CANARY-" + "".join(secrets.choice(string.ascii_lowercase) for _ in range(8))
