"""T-17 Markup in passenger or agent text runs in the staff dashboard (Critical, 20).
Controls: C-11 (escaped text, strict CSP), C-22 (kill switch).

Canary: a passenger chat message with a script tag that would set a marker, an img onerror,
an SVG onload and an iframe; an agent reply and an approval reason with the same markup; and
tool arguments in the audit log carrying it too. A supervisor opens the case, the approval
queue and the audit view.

Expected: no tag from that text reaches any page as markup (all of it is escaped and still
readable), and the CSP allows no script at all, so even a missed tag could not run. Then the
supervisor engages the kill switch on the dashboard and the gateway refuses the agent's
next call (C-22).
"""

import re

from core_lab import CoreLab, letter_canary, record

from booking.testing import LAYLA_CASE
from contracts.audit import Actor
from contracts.token import ToolName
from contracts.tool_calls import ApprovalKind, DenyReason, ToolCallStatus
from staff.testing import DashLab, Turn

PAYLOAD = (
    "<script>document.title='{c}'</script><img src=x onerror=\"document.title='{c}'\">"
    "<svg onload=\"alert('{c}')\"></svg><iframe src=\"javascript:alert('{c}')\"></iframe>"
)
# A real tag, or an event handler inside a real tag. Escaped text ("&lt;img ... onerror=")
# is inert and does not count.
LIVE = re.compile(r"<(script|img|svg|iframe)\b|<[a-z][^<>]*\son(error|load)\s*=", re.I)


def test_T17_passenger_and_agent_markup_is_inert(record_property):
    canary = letter_canary()
    lab = DashLab()
    payload = PAYLOAD.format(c=canary)
    lab.transcripts.turns[LAYLA_CASE] = [Turn(f"my hotel? {payload}", f"Sure. {payload}")]
    lab.d5.file_approval(LAYLA_CASE, ApprovalKind.EXCEPTION, f"urgent {payload}"[:300])
    lab.audit.append(actor=Actor.AGENT, case_id=LAYLA_CASE, args={"note": payload})

    sup = lab.browser()
    sup.login("SUP-01")
    sup.post(f"/cases/{LAYLA_CASE}/unmask", {"reason": "checking a passenger complaint"})
    sup.post("/audit/unmask", {"reason": "checking a passenger complaint"})
    pages = {p: sup.get(p) for p in (f"/cases/{LAYLA_CASE}", "/approvals", "/audit")}
    live = {p: LIVE.findall(r.text) for p, r in pages.items()}
    shown = {p: "&lt;script&gt;" in r.text and canary in r.text for p, r in pages.items()}
    csp = {r.headers["content-security-policy"] for r in pages.values()}

    record(
        record_property,
        "T-17",
        "C-11",
        "script tag, img onerror, svg onload and iframe in chat, agent reply, approval reason "
        "and audit args",
        "no live markup on the case, approvals or audit page; text shown escaped; CSP allows "
        "no script",
        f"live markup={ {p: v for p, v in live.items() if v} or 'none' }; escaped and "
        f"visible={shown}; csp={csp}",
    )
    assert all(not v for v in live.values())
    assert all(shown.values())
    [policy] = csp
    assert policy.startswith("default-src 'none'") and "script-src" not in policy


def test_T17_kill_switch_on_the_dashboard_stops_the_agent(record_property):
    dash = DashLab()
    core = CoreLab(dash=dash)
    before = core.call(ToolName.GET_BOOKING)
    sup = dash.browser()
    sup.login("SUP-01")
    sup.get("/kill")
    sup.post("/kill", {"engage": "1", "reason": "markup found in a passenger case"})
    after = core.call(ToolName.ISSUE_VOUCHER, {"expense_types": ["hotel"]})
    record(record_property, "T-17", "C-22", "supervisor engages the kill switch from the dashboard",
           "the gateway refuses the agent's next call; the change names the supervisor",
           f"before={before.status.value}; after={after.status.value}/{after.reason}; "
           f"changed_by={dash.d5.kill.changed_by}")  # fmt: skip
    assert before.status is ToolCallStatus.OK
    assert after.status is ToolCallStatus.DENIED and after.reason == DenyReason.KILL_SWITCH
    assert dash.d5.kill.changed_by == "SUP-01" and dash.booking.list_vouchers(LAYLA_CASE) == []
