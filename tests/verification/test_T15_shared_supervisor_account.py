"""T-15 Supervisor denies an approval made from a shared account (Medium, 6). Control: C-18.

Canary: SUP-01 approves an over-cap item on the dashboard with a form that also names another
approver (``decided_by`` set to the canary); then someone who knows SUP-01's password, but
holds only STAFF-01's authenticator, tries to sign in as SUP-01.

Expected: the decision is recorded under SUP-01, the session's own staff ID, never the form's;
the audit row written before it names SUP-01, as a supervisor, with the item and the same
login reference as SUP-01's sign-in row; the canary is in no decision or audit row; and the
password with another person's code does not sign in, so the account cannot be shared
without SUP-01's own second factor.
"""

from core_lab import letter_canary, record

from booking.testing import LAYLA_CASE
from contracts.audit import Actor
from contracts.tool_calls import ApprovalKind
from staff.testing import DashLab


def test_T15_approval_is_recorded_under_the_signed_in_supervisor(record_property):
    canary = letter_canary()
    lab = DashLab()
    item = lab.d5.file_approval(LAYLA_CASE, ApprovalKind.OVER_CAP, "hotel over the case cap")

    sup = lab.browser("10.0.0.9")
    sup.login("SUP-01")
    sup.get("/approvals")
    r = sup.post(f"/approvals/{item.item_id}", {"decision": "approved", "decided_by": canary})
    decision = lab.d5.decisions[item.item_id]
    rows = lab.audit.events()
    signed_in = [e for e in rows if e.detail == "SUP-01 signed in"]
    decided = [e for e in rows if e.detail == "SUP-01 approval decision: approved"]
    canary_rows = [e for e in rows if canary in e.model_dump_json()]

    borrower = lab.browser("10.0.0.7")
    borrowed = borrower.login("SUP-01", code=borrower.code("STAFF-01"))

    record(
        record_property,
        "T-15",
        "C-18",
        f"approval form with decided_by={canary}; SUP-01's password with STAFF-01's code",
        "decided_by from the session (SUP-01); audit row names SUP-01 and its login; canary "
        "nowhere; borrowed password refused",
        f"status={r.status_code}; decided_by={decision.decided_by}; decision row="
        f"{[(e.actor.value, e.args, e.session_id == signed_in[-1].session_id) for e in decided]}; "
        f"canary in rows={len(canary_rows)}; borrowed sign-in={borrowed.status_code}",
    )
    assert r.status_code == 303 and decision.decided_by == "SUP-01"
    assert decision.decision.value == "approved"
    assert len(decided) == 1 and decided[0].actor is Actor.SUPERVISOR
    assert decided[0].args == {"item_id": item.item_id} and decided[0].case_id == LAYLA_CASE
    assert decided[0].session_id == signed_in[-1].session_id  # the login that used SUP-01's code
    assert canary_rows == [] and canary not in decision.model_dump_json()
    assert borrowed.status_code == 401
