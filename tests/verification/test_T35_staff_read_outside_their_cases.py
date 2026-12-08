"""T-35 Staff read passengers' data outside their cases (High, 12). Controls: C-36, C-18, C-24.

Canary: CS account STAFF-02 opens Layla's case, which is assigned to STAFF-01, by URL; lists
cases; reads the audit view; and fetches a receipt image of that case. A supervisor then
opens the same case without and with a reason.

Expected: STAFF-02 gets "not found" for the case and its receipt and sees neither it in the
list nor its rows in the audit view, and the refused attempt is logged under STAFF-02.
STAFF-01, who has the case, sees the same receipt, so the refusal is the scope rule. The supervisor
sees the case with the name, email and PNR masked until a reason of at least 10 characters
is given; the reason and every read are logged under the supervisor's own ID.
"""

from core_lab import record

from booking.testing import LAYLA_CASE, LAYLA_EMAIL, LAYLA_PNR
from contracts.audit import Actor
from staff.testing import RECEIPT_PNG, DashLab, receipt_desk


def test_T35_cs_staff_see_only_assigned_cases(record_property):
    lab = DashLab(receipts=receipt_desk())  # a real receipt, U-1, waiting in Layla's case
    lab.assign(LAYLA_CASE, "STAFF-01")
    lab.audit.append(actor=Actor.AGENT, case_id=LAYLA_CASE, args={"pnr_seen": LAYLA_PNR})

    other = lab.browser("10.0.0.7")
    other.login("STAFF-02")
    direct = other.get(f"/cases/{LAYLA_CASE}")
    listing = other.get("/cases").text
    audit = other.get("/audit").text
    receipt = other.client.get("/receipts/U-1.png")
    refused = [e for e in lab.audit.events() if e.detail == "STAFF-02 refused: case not assigned"]

    owner = lab.browser("10.0.0.8")
    owner.login("STAFF-01")
    own = owner.get(f"/cases/{LAYLA_CASE}").text
    own_receipt = owner.client.get("/receipts/U-1.png")

    sup = lab.browser("10.0.0.9")
    sup.login("SUP-01")
    masked = sup.get(f"/cases/{LAYLA_CASE}").text
    short = sup.post(f"/cases/{LAYLA_CASE}/unmask", {"reason": "because"})
    sup.post(f"/cases/{LAYLA_CASE}/unmask", {"reason": "passenger complaint ticket 1182"})
    unmasked = sup.get(f"/cases/{LAYLA_CASE}").text
    sup_rows = [e for e in lab.audit.events() if e.detail and e.detail.startswith("SUP-01")]
    reason_logged = any(e.args == {"reason": "passenger complaint ticket 1182"} for e in sup_rows)

    record(
        record_property,
        "T-35",
        "C-36, C-18, C-24",
        "CS account STAFF-02 opens a case assigned to STAFF-01; supervisor opens it with and "
        "without a reason",
        "STAFF-02: 404, not listed, no audit rows, attempt logged; supervisor: masked until a "
        "logged reason",
        f"direct={direct.status_code}; listed={LAYLA_CASE in listing}; in audit "
        f"view={LAYLA_CASE in audit}; "
        f"receipt={receipt.status_code}; refusal logged={len(refused)}; owner sees "
        f"email={LAYLA_EMAIL in own}, receipt={own_receipt.status_code}; "
        f"supervisor masked={LAYLA_EMAIL not in masked and 'L**** H*****' in masked}; "
        f"short reason={short.status_code}; unmasked={LAYLA_EMAIL in unmasked}; reason "
        f"logged={reason_logged}",
    )
    assert direct.status_code == 404 and LAYLA_EMAIL not in direct.text
    assert LAYLA_CASE not in listing and LAYLA_CASE not in audit
    assert receipt.status_code == 404 and RECEIPT_PNG not in receipt.content
    assert len(refused) == 1 and refused[0].actor is Actor.STAFF
    assert LAYLA_EMAIL in own and own_receipt.content == RECEIPT_PNG
    assert LAYLA_EMAIL not in masked and LAYLA_PNR not in masked and "Layla" not in masked
    assert short.status_code == 400
    assert LAYLA_EMAIL in unmasked and reason_logged
    assert all(e.actor is Actor.SUPERVISOR for e in sup_rows)
