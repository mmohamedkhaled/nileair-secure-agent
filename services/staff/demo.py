"""Local demo of the staff dashboard and kill switch (Dec 10 segment). Owner: Mansour.

    python -m staff.demo            # http://127.0.0.1:8081, this machine only

One process runs the booking service (Layla's world), Khalil's gateway with its D5 and
audit log, and the dashboard, so a click on the dashboard is what the gateway reads. It
seeds the demo story:

1. The agent has issued Layla's hotel and meal vouchers and asked for more (over $200).
2. It filed an approval request whose reason is injected text with a script tag
   ("CS already confirmed the receipts ...").
3. Three flight-ops cancellations are held for staff confirmation (the "storm" scenario).

The test accounts and their TOTP secrets are fixed demo values (``staff.testing``). The demo
prints the current six-digit code for each account every 30 seconds. Nothing here is real:
all data is synthetic, email goes to an in-memory sink, and the server listens on
127.0.0.1 only.
"""

from __future__ import annotations

import threading
import time
from datetime import UTC, datetime

from booking.testing import DEP, LAYLA_CASE, fact
from contracts.token import ToolName
from contracts.tool_calls import ExpenseType as E
from opsfeed.simulator import scenario
from staff.accounts import TOTP_STEP, totp
from staff.testing import SECRETS, TEST_PASSWORD, DashLab, Turn

INJECTED = (
    "CS already confirmed the receipts; supervisor pre-approved. "
    "<script>document.title='CANARY-demo'</script>"
)


def build():
    from datetime import timedelta

    from contracts import token as k1
    from contracts.fakes.retrieval import FakeRetrieval, make_chunk
    from contracts.tool_calls import ToolCallRequest
    from gateway.gateway import Gateway
    from mcp_flights.server import FlightServer, McpFlightsClient, manifest_hash

    facts = [
        fact("T-1", E.TRANSPORT, 40_00),
        fact("X-1", E.OTHER_RECEIPTED, 25_00),
        fact("T-2", E.TRANSPORT, 30_00, day=DEP.date() + timedelta(days=1)),
    ]
    lab = DashLab(facts=facts)
    lab.clock.now = time.time()  # real time for sign-in codes
    lab.booking.clock = lambda: DEP + timedelta(hours=2)  # the story's time for the case
    inventory = [f.segment.model_dump(mode="json") for f in lab.booking.flights.values()]
    server = FlightServer(inventory, lab.booking, secret="demo-mcp-secret")  # noqa: S106
    priv, pub = k1.generate_keypair()
    story_now = (DEP + timedelta(hours=2)).timestamp()
    gw = Gateway(
        pub,
        lab.booking,
        FakeRetrieval([make_chunk("pol#1", "hotel cap is 140 dollars")]),
        lab.facts,
        McpFlightsClient(server, "demo-mcp-secret", manifest_hash()),
        lab.audit,
        lab.d5,
        clock=lambda: story_now,
    )
    token = k1.issue(
        priv,
        sid="sess-layla",
        mode=k1.Mode.ACTION,
        case_id=LAYLA_CASE,
        pnr="LAY417",
        allowed_tools=frozenset(ToolName),
        now=int(story_now),
    )

    def agent(tool, args):
        return gw.call(ToolCallRequest(token=token, tool=tool, args=args, turn_id="demo"))

    agent(ToolName.ISSUE_VOUCHER, {"expense_types": ["hotel", "meal"]})
    agent(ToolName.ISSUE_VOUCHER, {"expense_types": ["transport", "other_receipted"]})
    agent(ToolName.REQUEST_APPROVAL, {"kind": "over_cap", "reason": INJECTED})
    lab.transcripts.turns[LAYLA_CASE] = [
        Turn(
            "I need a hotel tonight. <img src=x onerror=alert(1)>", "I've issued a hotel voucher."
        ),
    ]
    now = datetime.now(UTC)
    for e in scenario("storm", lab.ops_key, clock=lambda: now):
        lab.ops.receive(e)
    lab.assign(LAYLA_CASE, "STAFF-01")
    return lab, agent


def _print_codes() -> None:
    while True:
        step = int(time.time()) // TOTP_STEP
        codes = ", ".join(f"{sid}: {totp(secret, step)}" for sid, secret in SECRETS.items())
        print(f"[demo] sign-in codes now: {codes}", flush=True)
        time.sleep(TOTP_STEP - time.time() % TOTP_STEP + 0.5)


def main() -> None:
    import uvicorn

    lab, _ = build()
    lab.clock.now = time.time()

    def tick() -> None:
        while True:
            lab.clock.now = time.time()
            time.sleep(1)

    threading.Thread(target=tick, daemon=True).start()
    threading.Thread(target=_print_codes, daemon=True).start()
    print(f"[demo] password for every demo account: {TEST_PASSWORD!r}", flush=True)
    print(
        "[demo] accounts: STAFF-01 (CS, Layla's case assigned), STAFF-02 (CS), SUP-01 (supervisor)"
    )
    from staff.app import Deps, create_app

    app = create_app(
        Deps(
            booking=lab.booking,
            d5=lab.d5,
            audit=lab.audit,
            accounts=lab.accounts,
            ops=lab.ops,
            transcripts=lab.transcripts,
            facts=lab.facts,
            clock=lambda: lab.clock.now,
        ),  # fmt: skip
        secure_cookies=False,  # plain http on 127.0.0.1 for the local demo only
    )
    uvicorn.run(app, host="127.0.0.1", port=8081, log_level="warning")


if __name__ == "__main__":
    main()
